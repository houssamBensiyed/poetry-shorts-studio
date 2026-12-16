"""Provider-free integration and scale checks for the production workflow."""
import base64
import io
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import wave

import numpy as np
from PIL import Image

from reels import artwork, astra, narration, planning, studio, timing
from reels.common import read, save


def fixture(prompt):
    cfg = json.loads(prompt.splitlines()[-1])
    items = []
    for name in cfg["ids"]:
        scenes = []
        for i in range(cfg["shots"]):
            n = cfg["words"] // cfg["shots"] + (i < cfg["words"] % cfg["shots"])
            scenes.append({"voice": f"{name}-{i}" + " word" * (n-1),
                           "content": f"Walk through the garden {name} on path {i}"})
        items.append({"id": name, "title": f"Episode {name}", "description": f"Episode {name} #nature",
                      "narrator": "female", "performance_direction": "Gently",
                      "scenes": scenes, "piano_cue": next(iter(cfg["music_choices"]))})
    return {"items": items}


def png(seed=0, wide=False, flip=False, compression=3):
    data = np.random.default_rng(seed).integers(0, 256, (48, 32, 3), dtype=np.uint8)
    if wide:
        data = data.transpose(1, 0, 2)
    if flip:
        data = data[:, ::-1]
    result = io.BytesIO()
    Image.fromarray(data).save(result, format="PNG", compress_level=compression)
    return result.getvalue()


def audio(seconds):
    stream = io.BytesIO()
    with wave.open(stream, "wb") as fp:
        fp.setparams((1, 2, 24000, 0, "NONE", ""))
        pulse = 6000 * np.sin(np.arange(int(seconds * 24000)) * 2 * np.pi * 220 / 24000)
        fp.writeframes(pulse.astype("<i2").tobytes())
    return stream.getvalue()


class StudioTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.parent = Path(folder.name)
        self.root = self.parent / "private"
        self.config()

    def config(self, **settings):
        self.root.mkdir(exist_ok=True)
        self.brief = dict(channel="Garden", handle="@Garden", brief="Quiet walks",
                          format="reel", count=1, duration_seconds=6, shot_seconds=3, music="none")
        self.brief.update(settings)
        save(self.root / "brief.json", self.brief)

    def stage(self, name, **options):
        return studio.execute(self.root, name, **options)

    def write(self):
        with patch.object(astra, "write", side_effect=fixture):
            return self.stage("write")

    def test_only_astra_and_no_fallback(self):
        def run(cmd, **options):
            self.assertEqual(cmd[cmd.index("--model")+1], "gpt-6.3-astra")
            self.assertIn("read-only", cmd)
            self.assertEqual(options["input"], "Use no tools.\ntest")
            save(options["cwd"] / "answer.json", {"items": []})
            return subprocess.CompletedProcess(cmd, 0)
        with patch("reels.astra.subprocess.run", side_effect=run):
            self.assertEqual(astra.write("test"), {"items": []})
        with patch("reels.astra.subprocess.run", side_effect=FileNotFoundError):
            with self.assertRaisesRegex(RuntimeError, "gpt-6.3-astra"):
                astra.write("test")

    @patch.object(astra, "write", side_effect=AssertionError("Unexpected CLI call"))
    def test_cloud_handoff_resumes_and_blocks_other_stages(self, cli):
        self.config(count=2, writer_group=1)
        first = self.stage("write-cloud")
        self.assertEqual(first["stage"], "waiting_for_astra")
        self.assertEqual(first["model"], "gpt-6.3-astra")
        self.assertEqual(first["agent"], "astra_writer")
        self.assertEqual(first, self.stage("write-cloud"))
        self.assertNotIn("prompt", first)
        for stage in ("write", "run"):
            with self.assertRaisesRegex(ValueError, "write-cloud"):
                self.stage(stage)
        packet = read(first["request"])
        self.assertEqual(packet["schema"], astra.GROUP)
        self.assertEqual(packet["model"], astra.MODEL)
        self.assertTrue(Path(first["answer"]).is_relative_to(self.root))
        save(first["answer"], fixture(packet["prompt"]))
        second = self.stage("write-cloud")
        self.assertNotEqual(first["request"], second["request"])
        self.assertEqual(second["scripts"], 1)
        with self.assertRaisesRegex(ValueError, "Finish all Astra"):
            self.stage("next-images")
        save(second["answer"], fixture(read(second["request"])["prompt"]))
        done = self.stage("write-cloud")
        self.assertTrue(done["writing_complete"])
        self.assertEqual(done, self.stage("write-cloud"))
        self.assertEqual(len(self.stage("next-images", limit=4)["requests"]), 4)
        self.assertEqual(self.stage("run")["stage"], "waiting_for_gpt_image")
        cli.assert_not_called()

    def test_cloud_validation_and_repair(self):
        self.config(count=2)
        pending = self.stage("write-cloud")
        answer = Path(pending["answer"])
        answer.write_text("{")
        with self.assertRaisesRegex(ValueError, "repair"):
            self.stage("write-cloud")
        save(answer, {"items": ["malformed"]})
        with self.assertRaisesRegex(ValueError, "repair"):
            self.stage("write-cloud")
        items = fixture(read(pending["request"])["prompt"])
        items["items"][1]["title"] = items["items"][0]["title"]
        save(answer, items)
        with self.assertRaisesRegex(ValueError, "Duplicate title"):
            self.stage("write-cloud")
        retry = self.stage("write-cloud")
        self.assertEqual(retry["scripts"], 1)
        reply = fixture(read(retry["request"])["prompt"])
        self.assertEqual([item["id"] for item in reply["items"]], ["REEL-002"])
        save(retry["answer"], reply)
        self.assertTrue(self.stage("write-cloud")["writing_complete"])

    def test_270_both_formats_and_all_prompts(self):
        for example in ("reels", "long"):
            self.root = self.parent / example
            self.root.mkdir()
            brief = read(planning.batch.STYLE.parents[1] / f"channels/{example}.json")
            save(self.root / "brief.json", brief)
            cfg = self.stage("estimate")
            self.assertFalse((self.root / "plan.json").exists())
            self.assertEqual(cfg["new_images"], 1080 if example == "reels" else 10800)
            self.assertEqual(cfg["seconds_each"], brief["duration_seconds"])
            with patch.object(astra, "write", side_effect=fixture) as call:
                self.assertEqual(self.stage("write")["scripts"], 270)
                self.stage("write")
                self.assertEqual(call.call_count, cfg["writer_calls"])
            queue = read(self.root / "image-prompts.json")
            self.assertEqual(len({s["prompt"] for s in queue}), cfg["new_images"])
            self.assertTrue(all(cfg["aspect"] in s["prompt"] for s in queue))
            self.assertEqual(len(read(self.root / "reels.json")), 270)

    def test_stage_barriers_and_resume(self):
        self.config(count=2, writer_group=1)
        with patch.object(astra, "write", side_effect=fixture) as writer:
            self.assertFalse(self.stage("write", limit=1)["writing_complete"])
            for stage in ("next-images", "images", "voice", "render"):
                with self.assertRaisesRegex(ValueError, "Finish all Astra"):
                    self.stage(stage)
            with self.assertRaisesRegex(ValueError, "Finish all Astra"):
                self.stage("accept-image", shot="REEL-001-0001", file=Path("imaginary.png"))
            self.assertEqual(self.stage("run")["stage"], "waiting_for_gpt_image")
            self.assertEqual(writer.call_count, 2)
        with patch.object(narration, "run") as speak:
            with self.assertRaisesRegex(ValueError, "Finish all images"):
                self.stage("voice")
            speak.assert_not_called()
        self.config(count=2, duration_seconds=9)
        with self.assertRaises(ValueError):
            self.stage("write")

    def test_invalid_item_resumes_without_regenerating_valid_siblings(self):
        self.config(count=2)
        def bad(prompt):
            reply = fixture(prompt)
            a, b = reply["items"]
            b["scenes"][0]["content"] = " " + a["scenes"][1]["content"].upper() + "!"
            return reply
        with patch.object(astra, "write", side_effect=bad):
            with self.assertRaisesRegex(ValueError, "Duplicate image prompt"):
                self.stage("write")
        self.assertEqual(self.stage("status")["scripts"], 1)
        with patch.object(astra, "write", side_effect=fixture) as writer:
            self.stage("write")
            self.assertEqual(json.loads(writer.call_args.args[0].splitlines()[-1])["ids"], ["REEL-002"])

    def test_images_detect_exact_mirror_and_reencoded_across_batches(self):
        self.write()
        incoming = self.parent / "incoming.png"
        def accept(index, data):
            incoming.write_bytes(data)
            self.stage("accept-image", shot=f"REEL-001-000{index}", file=incoming)
        accept(1, png())
        accept(1, png())
        for bad in [png(), png(compression=9), png(flip=True), png(wide=True)]:
            with self.assertRaises(ValueError):
                accept(2, bad)
        self.assertEqual(self.stage("next-images")["requests"][0]["id"], "REEL-001-0002")
        accept(2, png(7))
        self.assertEqual(self.stage("next-images")["requests"], [])
        self.root = self.parent / "second"
        self.config(handle="garden")
        self.write()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            accept(1, png())

    def test_long_outline_resumes_at_next_section(self):
        self.config(format="long", duration_seconds=1200, shot_seconds=15)
        self.assertEqual(self.stage("estimate")["writer_calls"], 3)

        def section(prompt, schema):
            cfg = json.loads(prompt.splitlines()[-1])
            if "sections" in schema["properties"]:
                return {"id": "VID-001", "title": "A long walk", "description": "Two gardens",
                        "performance_direction": "Calm", "narrator": "male", "piano_cue": "none",
                        "sections": ["Dawn", "Dusk"]}
            return {"scenes": [{"voice": "leaf " * (cfg["words"] // cfg["shots"]),
                                "content": f"Garden at {cfg['summary']} flower {i}"}
                               for i in range(cfg["shots"])]}

        with patch.object(astra, "write", side_effect=section) as writer:
            self.assertFalse(self.stage("write", limit=2)["writing_complete"])
            self.assertTrue(self.stage("write", limit=1)["writing_complete"])
            self.assertEqual(writer.call_count, 3)
        self.assertEqual(len(read(self.root / "image-prompts.json")), 80)
        original = self.root
        self.root = self.parent / "cloud"
        self.config(format="long", duration_seconds=1200, shot_seconds=15)
        for _ in range(3):
            pending = self.stage("write-cloud")
            packet = read(pending["request"])
            save(pending["answer"], section(packet["prompt"], packet["schema"]))
        self.assertTrue(self.stage("write-cloud")["writing_complete"])
        self.assertEqual(read(original / "image-prompts.json"), read(self.root / "image-prompts.json"))

    def test_prior_images_are_indexed_before_run(self):
        old = self.parent / "old"
        old.mkdir()
        (old / "old.png").write_bytes(png())
        self.assertEqual(self.stage("remember", file=old)["prior_files_checked"], 1)
        self.write()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.stage("accept-image", shot="REEL-001-0001", file=old / "old.png")

    def test_api_limit_cache_and_tampering(self):
        self.config(image_source="api", style={"template": "A scene {{CONTENT}}"}, format="long")
        self.write()
        replies = [{"data": [{"b64_json": base64.b64encode(png(i, wide=True)).decode()}]} for i in (1, 2)]
        with patch.object(artwork, "openai", side_effect=replies) as api:
            self.assertEqual(self.stage("images", limit=1)["images"], 1)
            self.stage("images")
            self.stage("images")
            self.assertEqual(api.call_count, 2)
            self.assertEqual(api.call_args.args[1]["size"], "1536x1024")
            self.assertEqual(api.call_args.args[1]["model"], "gpt-image-1.5")
        next((self.root / "images").glob("*/*.png")).write_bytes(png())
        with self.assertRaisesRegex(ValueError, "Image changed"):
            self.stage("render")

    def test_chapters_and_recording_cache(self):
        self.config(duration_seconds=305, format="long", shot_seconds=60)
        self.write()
        cfg = planning.profile(self.root)
        item = read(self.root / "plan.json")[0]
        groups = list(narration.chapters(item["scenes"]))
        self.assertGreater(len(groups), 1)
        self.assertTrue(all(sum(len(s["voice"].split()) for s in g) <= 300 for g in groups))
        with patch("reels.gemini.aligner", return_value=(None, [])), \
                patch("reels.gemini.synthesize", return_value=audio(1)) as synth, \
                patch("reels.gemini.align", side_effect=InterruptedError):
            for _ in range(2):
                with self.assertRaises(InterruptedError):
                    narration.run(self.root, [item], cfg)
            self.assertEqual(synth.call_count, 1)
            self.assertIn("documentary", synth.call_args.args[-1])

    def test_excess_duration_refuses_to_cut_speech(self):
        with self.assertRaisesRegex(ValueError, "closer pace"):
            timing.fit(self.root / "x", [], [0, 20], 8, 48000)

    def test_actual_mp4_both_geometries_and_exact_runtime(self):
        for fmt, width, height in [("reel", 1080, 1920), ("long", 1920, 1080)]:
            self.root = self.parent / fmt
            self.config(format=fmt, duration_seconds=4, shot_seconds=2,
                        voice_direction="Calm and clear", music="auto" if fmt == "reel" else "none")
            self.write()
            shots = self.stage("next-images", limit=2)["requests"]
            for i, shot in enumerate(shots):
                path = self.parent / "fixture.png"
                path.write_bytes(png(i, wide=(fmt == "long")))
                self.stage("accept-image", shot=shot["id"], file=path)
            total = sum(len(s["voice"].split()) for s in read(self.root / "plan.json")[0]["scenes"])
            step = 3.4 / total
            times = [(i * step, (i+1) * step - .12) for i in range(total)]
            with patch("reels.gemini.aligner", return_value=(None, [])), \
                    patch("reels.gemini.synthesize", return_value=audio(3.5)) as synth, \
                    patch("reels.gemini.align", return_value=times):
                self.assertEqual(self.stage("run")["finished"], 1)
                self.assertEqual(self.stage("run")["finished"], 1)
                self.assertEqual(synth.call_count, 1)
                self.assertEqual(self.stage("verify")["finished"], 1)
            stats = read(next((self.root / "jobs").glob("*/render/check.json")))
            self.assertEqual((stats["frames"], stats["width"], stats["height"]), (120, width, height))
