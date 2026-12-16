"""Provider-free integration and scale checks for the production workflow."""
import base64
import io
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import wave

import numpy as np
from PIL import Image

from reels import artwork, astra, narration, planning, studio, timing
from reels.common import read, save, signature


def fixture(prompt, schema=None):
    cfg = json.loads(prompt.splitlines()[-1])
    if "episodes" in cfg:
        return {"items": [{"id": shot["id"], "content": "Garden path at " + shot["id"], "reference": "none"}
                          for episode in cfg["episodes"] for shot in episode["shots"]]}
    items = []
    for name in cfg["ids"]:
        scenes = []
        for i in range(cfg["shots"]):
            n = cfg["words"] // cfg["shots"] + (i < cfg["words"] % cfg["shots"])
            scenes.append({"voice": f"{name}-{i}" + " word" * (n-1)})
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

    def worker(self, job):
        return self.stage("work-cloud", file=Path(job["job"]))

    def fill_images(self):
        for i, shot in enumerate(read(self.root / "image-prompts.json")):
            path = self.parent / "test.png"
            path.write_bytes(png(i))
            self.stage("accept-image", file=path, shot=shot["id"])

    def fake_voice(self, item):
        folder = self.root / "jobs" / item["id"] / "voice"
        folder.mkdir()
        tracks = []
        for i, scene in enumerate(item["scenes"]):
            name = f"{i}.wav"
            (folder / name).write_bytes(audio(3))
            labels = scene["voice"].split()
            words = [{"text": text, "start": n / 5, "end": (n+1) / 5} for n, text in enumerate(labels)]
            tracks.append({"audio": name, "words": words})
        save(folder / "manifest.json", tracks)
        return folder

    @patch.object(astra, "write", side_effect=AssertionError("Unexpected CLI writer"))
    def test_five_batch_assignments_with_multiple_pages_each(self, cli):
        self.config(count=3, writer_group=1)
        self.assertEqual(self.stage("estimate")["cloud_agent_assignments"], 5)
        source = self.root / "brief.json"
        for role in ("script_writer", "prompt_writer"):
            job = self.stage("cloud")
            self.assertEqual(job["agent"], role)
            self.assertEqual(job["source"], str(source))
            self.assertEqual(job["model"], astra.MODEL)
            guides = set()
            for i in range(3):
                page = self.worker(job)
                self.assertEqual(self.stage("cloud"), job)
                self.assertEqual(page, self.worker(job))
                self.assertEqual(page["stage"], "write")
                self.assertNotIn("brief", page["data"])
                self.assertNotIn("schema", page)
                guides.add(page["guide"])
                guide = read(page["guide"])
                data = {**guide["defaults"], **page["data"]}
                save(page["answer"], fixture(json.dumps(data)))
            self.assertEqual(len(guides), 1)
            self.assertEqual(self.worker(job)["stage"], "stage_complete")
            source = Path(job["output"])
            self.assertTrue(source.exists())
            if role == "script_writer":
                self.approve()
                self.assertFalse((self.root / "visuals").exists())
                self.assertEqual(self.stage("status")["prompts"], 0)
        job = self.stage("cloud")
        self.assertEqual(job["agent"], "image_generator")
        self.assertEqual(job["source"], str(source))
        self.assertEqual(job["target"], 6)
        self.assertNotIn("requests", job)
        imported = []
        for count in [1] * 6:
            page = self.worker(job)
            self.assertEqual(page["stage"], "illustrate")
            self.assertEqual(len(page["shots"]), count)
            for shot in page["shots"]:
                path = self.parent / "img.png"
                path.write_bytes(png(len(imported)))
                self.stage("accept-image", shot=shot, file=path)
                imported.append(shot)
        self.assertEqual(len(set(imported)), 6)
        self.assertEqual(self.worker(job)["stage"], "stage_complete")
        voice = self.stage("cloud")
        self.assertEqual(voice["agent"], "gemini_narrator")
        with self.assertRaisesRegex(ValueError, "Gemini"):
            self.stage("finish")
        def record(root, items, cfg):
            for item in items:
                self.fake_voice(item)
        with patch.object(narration, "run", side_effect=record) as speak:
            self.assertEqual(self.worker(voice)["stage"], "stage_complete")
            speak.assert_called_once()
        self.assertEqual(self.stage("cloud")["stage"], "ready_to_finish")
        cli.assert_not_called()

    def test_preview_survives_resume_and_limits_the_full_job(self):
        self.config(count=3)
        self.write()
        job = self.stage("cloud", limit=3)
        for i in range(3):
            page = self.worker(job)
            shot, = page["shots"]
            path = self.parent / "img.png"
            path.write_bytes(png(i))
            self.stage("accept-image", shot=shot, file=path)
            if i == 0:
                self.assertEqual(self.stage("cloud"), job)
                self.assertEqual(self.worker(job)["shots"], ["REEL-001-0002"])
        self.assertEqual(self.worker(job)["stage"], "stage_complete")
        self.assertEqual(self.stage("cloud"), {"stage": "preview_complete", "target": 3})
        more = self.stage("cloud", limit=6)
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.worker(job)
        self.assertEqual(self.worker(more)["shots"], ["REEL-002-0002"])

    def test_preview_budget_applies_to_all_manual_commands(self):
        self.write()
        self.stage("cloud", limit=1)
        self.assertEqual(len(self.stage("next-images", limit=4)["requests"]), 1)
        self.assertEqual(self.stage("images-cloud", limit=4)["shots"], ["REEL-001-0001"])
        path = self.parent / "test.png"
        path.write_bytes(png(1))
        with self.assertRaisesRegex(ValueError, "preview"):
            self.stage("accept-image", file=path, shot="REEL-001-0002")
        self.stage("accept-image", file=path, shot="REEL-001-0001")
        self.assertEqual(self.stage("next-images")["requests"], [])
        with patch.object(narration, "run") as voice:
            self.assertEqual(self.stage("run")["stage"], "preview_complete")
            with self.assertRaisesRegex(ValueError, "preview"):
                self.stage("voice")
            voice.assert_not_called()

    def test_incomplete_image_and_receipt_recovery(self):
        self.write()
        self.fill_images()
        image = self.root / "images/REEL-001/REEL-001-0001.png"
        receipt = image.with_suffix(".json")
        expected = read(receipt)
        receipt.unlink()
        self.assertEqual(self.stage("cloud")["agent"], "gemini_narrator")
        self.assertEqual(read(receipt), expected)
        image.unlink()
        self.assertEqual(self.stage("status")["images"], 1)
        with self.assertRaisesRegex(ValueError, "Missing image"):
            self.stage("cloud")
        image.write_bytes(png(30))
        with patch.object(narration, "run") as voice:
            for stage in ("cloud", "voice"):
                with self.assertRaisesRegex(ValueError, "Image changed"):
                    self.stage(stage)
            voice.assert_not_called()

    def test_image_after_reservation_crash_is_not_charged_twice(self):
        self.config(image_source="api", shot_seconds=6)
        self.write()
        with patch.object(artwork, "api_image", return_value=png(8)) as request:
            with patch("reels.artwork.os.link", side_effect=InterruptedError):
                with self.assertRaises(InterruptedError):
                    self.stage("images")
            self.assertEqual(self.stage("images")["images"], 1)
            request.assert_called_once()
        self.assertFalse(list((self.root / "images").glob("*/*.pending")))

    def test_config_and_locked_script_validation_after_writing(self):
        for setting in [{"prefix": "-x"}, {"style": {"template": "{{CONTENT}}", "references": None}}]:
            self.config(**setting)
            with self.assertRaises(ValueError):
                self.stage("estimate")
        self.config()
        self.write()
        script = self.root / "scripts/REEL-001.json"
        save(script, dict(read(script), title="Changed"))
        for stage in ("cloud", "next-images", "voice"):
            with self.assertRaisesRegex(ValueError, "Locked script"):
                self.stage(stage)
        self.config(handle="other")
        with self.assertRaisesRegex(ValueError, "profile"):
            self.stage("status")

    def test_prompt_checkpoint_cannot_overwrite_approved_speech(self):
        with patch.object(astra, "write", side_effect=fixture):
            self.stage("write", limit=1)
            part = {"REEL-001-0001": {"content": "a garden", "voice": "new narration"}}
            save(self.root / "visuals" / f"{signature(part)}.json", part)
            with self.assertRaisesRegex(ValueError, "checkpoint"):
                self.stage("write")
        self.assertFalse((self.root / "written.json").exists())

    def test_exact_historical_repeat_flagged_even_with_new_description(self):
        self.draft()
        self.approve()
        old = read(self.root / "scripts/REEL-001.json")
        self.root = self.parent / "season2"
        self.config(prefix="NEXT")
        writer = self.stage("cloud")
        page = self.worker(writer)
        old.update(id="NEXT-001", title="New title", description="Different angle")
        old["scenes"][0]["voice"] = old["scenes"][0]["voice"].upper() + "!"
        save(page["answer"], {"items": [old]})
        self.worker(writer)
        self.assertEqual(self.worker(self.stage("cloud")), {"stage": "rewrite", "ids": ["NEXT-001"]})
        self.assertFalse((self.root / "scripted.json").exists())

    def approve(self):
        job = self.stage("cloud")
        self.assertEqual(job["agent"], "story_reviewer")
        screen = self.worker(job)
        self.assertEqual(screen["stage"], "screen")
        save(screen["answer"], [])
        self.assertEqual(self.worker(job)["stage"], "stage_complete")

    def test_summary_review_and_replacement_before_lock(self):
        self.config(count=2)
        writer = self.stage("cloud")
        page = self.worker(writer)
        data = {**read(page["guide"])["defaults"], **page["data"]}
        save(page["answer"], fixture(json.dumps(data)))
        self.worker(writer)
        job = self.stage("cloud")
        screen = self.worker(job)
        self.assertNotIn("voice", str(read(screen["source"])))
        self.assertFalse((self.root / "scripted.json").exists())
        self.assertTrue(self.stage("status")["review_pending"])
        self.assertEqual(self.stage("write-cloud")["agent"], "story_reviewer")
        original = (self.root / "scripts/REEL-001.json").read_bytes()
        save(screen["answer"], [["REEL-001", "REEL-002"]])
        pair = self.worker(job)
        self.assertEqual(pair["stage"], "compare")
        self.assertEqual(len(read(pair["source"])), 2)
        save(pair["answer"], "duplicate")
        self.assertEqual(self.worker(job)["ids"], ["REEL-002"])
        self.assertEqual(self.stage("cloud"), writer)
        page = self.worker(writer)
        self.assertEqual(page["data"]["ids"], ["REEL-002"])
        self.assertTrue(page["data"]["rejected_stories_to_replace"])
        data = {**read(page["guide"])["defaults"], **page["data"]}
        reply = fixture(json.dumps(data))
        save(page["answer"], reply)
        with self.assertRaisesRegex(ValueError, "rejected narration"):
            self.worker(writer)
        reply["items"][0]["title"] = "New story"
        reply["items"][0]["scenes"][0]["voice"] = "An entirely different morning"
        save(page["answer"], reply)
        self.worker(writer)
        self.approve()
        self.assertEqual(self.stage("cloud")["agent"], "prompt_writer")
        self.assertEqual((self.root / "scripts/REEL-001.json").read_bytes(), original)
        self.assertFalse(self.stage("status")["review_pending"])
        self.assertTrue((self.root / "scripted.json").exists())

    def draft(self):
        writer = self.stage("cloud")
        page = self.worker(writer)
        data = {**read(page["guide"])["defaults"], **page["data"]}
        save(page["answer"], fixture(json.dumps(data)))
        self.assertEqual(self.worker(writer)["stage"], "stage_complete")
        return self.stage("cloud")

    def test_history_is_channel_scoped_and_loaded_on_demand(self):
        self.write()  # Older locked studio catalog without a story index.
        legacy = self.root / "scripts/REEL-001.json"
        self.root = self.parent / "other"
        self.config(handle="Other")
        self.draft()
        self.approve()
        self.root = self.parent / "season2"
        self.config(handle="GARDEN", prefix="NEXT")
        self.draft()
        self.approve()
        self.root = self.parent / "season3"
        self.config(handle="garden", prefix="THIRD")
        reviewer = self.draft()
        with patch("reels.review.historical_script", side_effect=AssertionError("Premature read")):
            screen = self.worker(reviewer)
        index = read(screen["source"])
        self.assertEqual(len(index["earlier"]), 2)
        self.assertFalse(any("#" in text for text in index["earlier"].values()))
        old = next(key for key, text in index["earlier"].items() if "REEL-001" in text)
        save(screen["answer"], [[old, "THIRD-001"]])
        compare = self.worker(reviewer)
        self.assertEqual(read(compare["source"])[old], [s["voice"] for s in read(legacy)["scenes"]])
        self.assertEqual(self.worker(reviewer), compare)
        save(compare["answer"], "distinct")
        self.assertEqual(self.worker(reviewer)["stage"], "stage_complete")
        self.assertEqual(self.stage("cloud")["agent"], "prompt_writer")
        script = self.root / "scripts/THIRD-001.json"
        save(script, {**read(script), "title": "Changed"})
        with self.assertRaisesRegex(ValueError, "scripted.json"):
            self.worker(self.stage("cloud"))

    def test_review_rejects_invalid_pairs_and_edited_drafts(self):
        reviewer = self.draft()
        screen = self.worker(reviewer)
        save(screen["answer"], [["REEL-001", "REEL-001"]])
        with self.assertRaisesRegex(ValueError, "earlier"):
            self.worker(reviewer)
        save(screen["answer"], [])
        script = self.root / "scripts/REEL-001.json"
        save(script, {**read(script), "title": "Edited"})
        with self.assertRaisesRegex(ValueError, "changed during review"):
            self.worker(reviewer)
        self.assertFalse((self.root / "scripted.json").exists())

    def test_lazy_groups_and_prompt_isolation(self):
        self.config(count=23)
        job = self.stage("cloud")
        for size in (10, 10, 3):
            page = self.worker(job)
            self.assertEqual(len(page["data"]["ids"]), size)
            data = {**read(page["guide"])["defaults"], **page["data"]}
            save(page["answer"], fixture(json.dumps(data)))
        self.assertEqual(self.worker(job)["stage"], "stage_complete")
        self.approve()
        job = self.stage("cloud")
        for i in range(23):
            page = self.worker(job)
            episode, = page["data"]["episodes"]
            self.assertEqual(episode["title"], f"Episode REEL-{i+1:03d}")
            save(page["answer"], fixture(json.dumps(page["data"])))
        self.assertEqual(self.worker(job)["stage"], "stage_complete")

    def test_continuity_checks_prior_frame_and_resets_for_next_video(self):
        self.config(count=2)
        def linked(prompt, schema=None):
            result = fixture(prompt)
            if schema == astra.PROMPTS:
                result["items"][1]["reference"] = "previous"
            return result
        with patch.object(astra, "write", side_effect=linked):
            self.stage("write")
        job = self.stage("cloud")
        first = read(self.worker(job)["request"])
        self.assertEqual(len(first["requests"]), 1)
        path = self.parent / "test.png"
        path.write_bytes(png(1))
        with self.assertRaisesRegex(ValueError, "previous frame"):
            self.stage("accept-image", shot="REEL-001-0002", file=path)
        self.stage("accept-image", shot="REEL-001-0001", file=path)
        prior = self.root / "images/REEL-001/REEL-001-0001.png"
        second = read(self.worker(job)["request"])
        self.assertEqual(second["references"], first["references"] + [str(prior)])
        prior.write_bytes(png(3))
        with self.assertRaisesRegex(ValueError, "Changed previous"):
            self.worker(job)
        prior.write_bytes(png(1))
        path.write_bytes(png(2))
        self.stage("accept-image", shot="REEL-001-0002", file=path)
        third = read(self.worker(job)["request"])
        self.assertEqual(third["references"], first["references"])

    def test_wrong_job_and_premature_finish(self):
        job = self.stage("cloud")
        with self.assertRaisesRegex(ValueError, "cloud first"):
            self.stage("run")
        with self.assertRaisesRegex(ValueError, "Finish all Astra"):
            self.stage("finish")
        path = Path(job["job"])
        save(path, {**read(path), "model": "wrong"})
        with self.assertRaisesRegex(ValueError, "modified"):
            self.worker(job)
        with self.assertRaisesRegex(ValueError, "assigned"):
            self.stage("work-cloud", file=self.root / "brief.json")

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
        self.assertEqual(first["agent"], "script_writer")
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
        self.assertEqual(self.stage("write-cloud")["agent"], "story_reviewer")
        self.approve()
        for count in (0, 2):
            visual = self.stage("write-cloud")
            self.assertEqual(visual["agent"], "prompt_writer")
            self.assertEqual(visual["model"], "gpt-6.3-astra")
            self.assertEqual(visual["prompts"], count)
            self.assertTrue(visual["scripts_complete"])
            self.assertFalse(visual["writing_complete"])
            with self.assertRaisesRegex(ValueError, "Finish all Astra"):
                self.stage("images-cloud")
            packet = read(visual["request"])
            self.assertEqual(packet["schema"], astra.PROMPTS)
            save(visual["answer"], fixture(packet["prompt"]))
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
        self.assertEqual(self.stage("write-cloud")["agent"], "story_reviewer")
        self.approve()
        pending = self.stage("write-cloud")
        prompts = fixture(read(pending["request"])["prompt"])
        prompts["items"][0]["voice"] = "rewrite"
        save(pending["answer"], prompts)
        with self.assertRaisesRegex(ValueError, "repair"):
            self.stage("write-cloud")
        del prompts["items"][0]["voice"]
        save(pending["answer"], prompts)
        last = self.stage("write-cloud")
        save(last["answer"], fixture(read(last["request"])["prompt"]))
        self.assertTrue(self.stage("write-cloud")["writing_complete"])

    def test_cloud_rejects_changed_narration_or_misassigned_shots(self):
        pending = self.stage("write-cloud")
        save(pending["answer"], fixture(read(pending["request"])["prompt"]))
        self.assertEqual(self.stage("write-cloud")["agent"], "story_reviewer")
        self.approve()
        visual = self.stage("write-cloud")
        script = self.root / "scripts/REEL-001.json"
        original = read(script)
        self.assertEqual(set(original["scenes"][0]), {"voice"})
        save(script, {**original, "title": "Wrong story"})
        with self.assertRaisesRegex(ValueError, "scripted.json"):
            self.stage("write-cloud")
        save(script, original)
        reply = fixture(read(visual["request"])["prompt"])
        reply["items"].reverse()
        save(visual["answer"], reply)
        with self.assertRaisesRegex(ValueError, "shot IDs"):
            self.stage("write-cloud")
        self.assertFalse(self.stage("status")["writing_complete"])

    def test_image_agent_gets_exact_pending_shots_only(self):
        self.write()
        with self.assertRaisesRegex(ValueError, "four"):
            self.stage("images-cloud", limit=5)
        task = self.stage("images-cloud", limit=2)
        self.assertEqual(task["agent"], "image_generator")
        self.assertEqual(task, self.stage("images-cloud", limit=2))
        self.assertNotIn("requests", task)
        packet = read(task["request"])
        self.assertEqual(packet["batch"], str(self.root))
        self.assertEqual(packet["tool"], "GPT Image")
        self.assertEqual(packet["quality"], "high")
        self.assertEqual(packet["aspect"], "9:16")
        self.assertEqual(packet["requests"], read(self.root / "image-prompts.json"))
        self.assertEqual(packet["references"], self.stage("next-images")["references"])
        for i, shot in enumerate(task["shots"]):
            self.assertEqual(self.stage("images-cloud", limit=2)["shots"], task["shots"][i:])
            path = self.parent / "new.png"
            path.write_bytes(png(i))
            self.stage("accept-image", shot=shot, file=path)
        self.assertEqual(self.stage("images-cloud")["stage"], "images_complete")

    def test_resume_prior_combined_episode(self):
        self.config(count=2, writer_group=1)
        self.write()
        first = read(self.root / "writing/REEL-001.json")
        self.root = self.parent / "legacy"
        self.config(count=2, writer_group=1)
        (self.root / "writing").mkdir()
        save(self.root / "writing/REEL-001.json", first)
        with patch.object(astra, "write", side_effect=fixture) as writer:
            self.assertTrue(self.stage("write")["writing_complete"])
            self.assertEqual(writer.call_count, 2)
        self.assertEqual(read(self.root / "plan.json")[0], first)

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
            self.assertEqual(writer.call_count, 4)
        with patch.object(narration, "run") as speak:
            with self.assertRaisesRegex(ValueError, "Finish all images"):
                self.stage("voice")
            speak.assert_not_called()
        self.config(count=2, duration_seconds=9)
        with self.assertRaises(ValueError):
            self.stage("write")

    def test_invalid_item_resumes_without_regenerating_valid_siblings(self):
        self.config(count=2)
        def bad(prompt, schema=None):
            reply = fixture(prompt)
            if schema == astra.PROMPTS and reply["items"][0]["id"].startswith("REEL-002"):
                reply["items"][0]["content"] = " GARDEN PATH AT REEL-001-0002!"
            return reply
        with patch.object(astra, "write", side_effect=bad):
            with self.assertRaisesRegex(ValueError, "Duplicate image prompt"):
                self.stage("write")
        self.assertEqual(self.stage("status")["scripts"], 2)
        self.assertEqual(self.stage("status")["prompts"], 3)
        with patch.object(astra, "write", side_effect=fixture) as writer:
            self.stage("write")
            self.assertEqual(writer.call_count, 1)
            self.assertEqual([s["id"] for s in fixture(writer.call_args.args[0])["items"]], ["REEL-002-0001"])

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
        self.assertEqual(self.stage("estimate")["writer_calls"], 5)

        def section(prompt, schema):
            cfg = json.loads(prompt.splitlines()[-1])
            if schema == astra.PROMPTS:
                return fixture(prompt)
            if "sections" in schema["properties"]:
                return {"id": "VID-001", "title": "A long walk", "description": "Two gardens",
                        "performance_direction": "Calm", "narrator": "male", "piano_cue": "none",
                        "sections": ["Dawn", "Dusk"]}
            return {"scenes": [{"voice": "leaf " * (cfg["words"] // cfg["shots"])}
                               for i in range(cfg["shots"])]}

        with patch.object(astra, "write", side_effect=section) as writer:
            self.assertFalse(self.stage("write", limit=2)["writing_complete"])
            self.assertTrue(self.stage("write", limit=1)["scripts_complete"])
            self.assertEqual(self.stage("write", limit=1)["prompts"], 40)
            self.assertTrue(self.stage("write", limit=1)["writing_complete"])
            self.assertEqual(writer.call_count, 5)
        self.assertEqual(len(read(self.root / "image-prompts.json")), 80)
        original = self.root
        self.root = self.parent / "cloud"
        self.config(format="long", duration_seconds=1200, shot_seconds=15)
        for role in ["script_writer"] * 3 + ["story_reviewer"] + ["prompt_writer"] * 2:
            pending = self.stage("write-cloud")
            self.assertEqual(pending["agent"], role)
            if role == "story_reviewer":
                self.approve()
                continue
            packet = read(pending["request"])
            save(pending["answer"], section(packet["prompt"], packet["schema"]))
        self.assertTrue(self.stage("write-cloud")["writing_complete"])
        self.assertEqual(read(original / "image-prompts.json"), read(self.root / "image-prompts.json"))

    def test_duplicate_long_script_requests_a_new_outline(self):
        self.config(format="long", count=2, duration_seconds=1200, shot_seconds=15)
        writer = self.stage("cloud")
        for number in (1, 2):
            page = self.worker(writer) if number == 1 else next_page
            name = f"VID-{number:03d}"
            self.assertEqual(page["data"]["ids"], [name])
            save(page["answer"], {"id": name, "title": f"Title {name}", "description": f"Story {name}",
                                  "performance_direction": "Quiet", "narrator": "female",
                                  "piano_cue": "none", "sections": ["Dawn", "Sunset"]})
            for _ in range(2):
                page = self.worker(writer)
                data = page["data"]
                save(page["answer"], {"scenes": [{"voice": "garden " * (data["words"] // data["shots"])}
                                                 for _ in range(data["shots"])]})
            if number == 1:
                next_page = self.worker(writer)
            else:
                with self.assertRaisesRegex(ValueError, "Duplicate narration"):
                    self.worker(writer)
        retry = self.worker(writer)
        self.assertEqual(retry["data"]["ids"], ["VID-002"])
        self.assertIn("Story VID-002", retry["data"]["rejected_stories_to_replace"])
        self.assertTrue((self.root / "scripts/VID-001.json").is_file())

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
        self.assertEqual(self.stage("cloud")["stage"], "api_images")
        with self.assertRaisesRegex(ValueError, "image_source codex"):
            self.stage("images-cloud")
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

    def test_vocab_issue_in_final_episode_stops_before_first_request(self):
        self.config(count=2)
        self.write()
        items = read(self.root / "plan.json")
        items[0]["scenes"] = [{"voice": "The garden."}]
        items[1]["scenes"] = [{"voice": "Qxqxxvq."}]
        with patch("reels.gemini.synthesize") as speak:
            with self.assertRaisesRegex(ValueError, "qxqxxvq"):
                narration.run(self.root, items, planning.profile(self.root))
            speak.assert_not_called()

    def test_grouped_studio_takes_respect_word_budget_and_resume(self):
        self.config(count=3, take_size=3)
        self.write()
        cfg = planning.profile(self.root)
        items = read(self.root / "plan.json")
        for item, count in zip(items, [160, 140, 60]):
            item["scenes"] = [{"voice": "garden " * count}]
        with patch("reels.gemini.aligner", return_value=(None, [])), \
                patch("reels.gemini.synthesize", return_value=audio(33)) as speak, \
                patch("reels.gemini.align", side_effect=InterruptedError):
            for _ in range(2):
                with self.assertRaises(InterruptedError):
                    narration.run(self.root, items, cfg)
            speak.assert_called_once()
            self.assertEqual(speak.call_args.args[0][0].count("garden"), 300)
            self.assertEqual(read(next((self.root / "takes").glob("*/request.json")))["ids"],
                             ["REEL-001", "REEL-002"])

    def test_excess_duration_refuses_to_cut_speech(self):
        with self.assertRaisesRegex(ValueError, "closer pace"):
            timing.fit(self.root / "x", [], [0, 20], 8, 48000)

    def test_malformed_or_partial_voice_blocks_resume_before_spending(self):
        self.config(count=2)
        self.write()
        self.fill_images()
        items = read(self.root / "plan.json")
        voice = self.fake_voice(items[1])
        target = voice / "manifest.json"
        tracks = read(target)
        with patch("reels.gemini.synthesize") as speak:
            for change in ({"audio": "missing.wav"}, {"audio": "../script/script.json"},
                           {"words": [{"text": "Wrong", "start": 0, "end": 1}]}):
                save(target, [dict(tracks[0], **change), *tracks[1:]])
                with self.assertRaises(ValueError):
                    self.stage("voice")
            tracks[0]["words"][1]["start"] = .01
            save(target, tracks)
            with self.assertRaisesRegex(ValueError, "timing"):
                self.stage("cloud")
            target.unlink()
            with self.assertRaisesRegex(ValueError, "manifest"):
                self.stage("voice")
            speak.assert_not_called()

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
                job = self.stage("cloud")
                self.assertEqual(job["agent"], "gemini_narrator")
                self.assertEqual(self.worker(job)["stage"], "stage_complete")
                self.assertEqual(self.stage("cloud")["stage"], "ready_to_finish")
                self.assertEqual(self.stage("finish")["finished"], 1)
                self.assertEqual(self.stage("cloud")["stage"], "complete")
                next((self.root / "videos").glob("*.mp4")).unlink()
                self.assertEqual(self.stage("cloud")["stage"], "ready_to_finish")
                self.assertEqual(self.stage("run")["finished"], 1)
                self.assertEqual(synth.call_count, 1)
                self.assertEqual(self.stage("verify")["finished"], 1)
            stats = read(next((self.root / "jobs").glob("*/render/check.json")))
            self.assertEqual((stats["frames"], stats["width"], stats["height"]), (120, width, height))
            self.assertEqual(self.stage("finish")["stage"], "complete")
            video = next((self.root / "videos").glob("*.mp4"))
            info = video.stat()
            original = video.read_bytes()
            # Damage media bytes without touching stream metadata, size or mtime.
            video.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
            os.utime(video, ns=(info.st_atime_ns, info.st_mtime_ns))
            self.assertNotEqual(self.stage("cloud")["stage"], "complete")
            for stage in ("verify", "finish", "render"):
                with self.assertRaisesRegex(RuntimeError, "Changed output"):
                    self.stage(stage)
            video.write_bytes(original)
            voice = next((self.root / "jobs").glob("*/voice"))
            clip = next(voice.glob("*/*.wav"))
            raw = clip.read_bytes()
            clip.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
            with self.assertRaisesRegex(RuntimeError, "Narration changed"):
                self.stage("verify")
            # Even after replacing the recording, do not reuse its old MP4.
            (voice / "check.json").unlink()
            with self.assertRaisesRegex(RuntimeError, "render inputs"):
                self.stage("render")
