"""Offline workflow checks. Run with python3 -m unittest discover -s tests."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

from reels import gemini, piano, render, script
from reels.common import save


class ReelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.job = Path(tmp.name)
        for subdir in ("script", "voice", "footage", "render"):
            (self.job / subdir).mkdir()

    def test_narrator(self):
        for choice, voice in (("male", "en-gb-concierge-1"), ("female", "en-gb-tutor-12")):
            script = {"narrator": choice, "scenes": [{"voice": "Hello", "content": "A garden"}]}
            save(self.job / "script/script.json", script)
            with self.subTest(choice=choice), patch.dict(os.environ, clear=True), \
                    patch.object(gemini, "aligner", return_value=(None, [])), \
                    patch.object(gemini, "synthesize", side_effect=InterruptedError) as speech:
                with self.assertRaises(InterruptedError):
                    gemini.run(self.job, self.job / "voice")
                self.assertEqual(speech.call_args.args[1], voice)
                self.assertIn("spoken poetry", speech.call_args.args[2])

    def test_speech_pauses_stay_out_of_captions(self):
        scene = {"voice": "The books, the records, even the mugs.",
                 "speech_pauses": {"the records,": "linger", "books,": "short"}}
        lines = [gemini.reading_line(scene), "Only the garden."]
        self.assertEqual(gemini.transcript_for(lines),
                         "The books, <short pause> the records, ... even the mugs.\n<short pause> Only the garden.")
        self.assertEqual(scene["voice"], "The books, the records, even the mugs.")
        for marks in ({"missing": "short"}, {"the": "short"}, {"mugs.": "short"},
                      {"books,": "whisper"}, {"The books,": "short", "books,": "linger"}):
            with self.subTest(marks=marks), self.assertRaises(ValueError):
                gemini.reading_line(dict(scene, speech_pauses=marks))

    def test_voice_balance_preserves_timing(self):
        raw = self.job / "raw.wav"
        with wave.open(str(raw), "wb") as source:
            source.setparams((1, 2, 24000, 0, "NONE", ""))
            source.writeframes(bytes(2 * 12345))
        out = self.job / "balanced.wav"
        out.write_bytes(gemini.balance_poetry_voice(raw.read_bytes()))
        with wave.open(str(out)) as voice:
            self.assertEqual((voice.getframerate(), voice.getnframes()), (24000, 12345))

    def test_piano_and_performance(self):
        job = {"narrator": "female", "social_caption": "The window", "piano_cue": "lamplight",
               "performance_direction": "Pause before admitting your relief.",
               "scenes": [{"content": "Window", "voice": "Home."}]}
        with patch.dict(os.environ, {"GEMINI_API_KEY": "offline-test"}, clear=True):
            voice, direction = gemini.performance(job)
            self.assertIn(job["performance_direction"], direction)
            with patch("reels.gemini.post", side_effect=InterruptedError) as request:
                with self.assertRaises(InterruptedError):
                    gemini.synthesize(["Home."], voice, direction)
                text = request.call_args.args[1]["input"][0]["content"][0]
                self.assertEqual(text["text"], "Home.")
                self.assertEqual(text["annotations"][0]["style"], direction)
        self.assertEqual(piano.soundtrack(job).stem, "lamplight")
        self.assertEqual(piano.soundtrack(job, "august").stem, "august")
        self.assertIsNone(piano.soundtrack(job, "none"))
        self.assertIsNone(piano.soundtrack({}))
        with self.assertRaises(ValueError):
            piano.soundtrack({"piano_cue": "/tmp/some-file"})
        with patch("reels.script.openai", return_value={
            "choices": [{"message": {"content": json.dumps(job)}}]
        }) as generate:
            script.run("A first flat", self.job / "script", ["august"])
            self.assertNotIn("august", generate.call_args.args[1]["messages"][0]["content"])
            with self.assertRaises(ValueError):
                script.run("A first flat", self.job / "script", ["lamplight"])

    def test_library_has_distinct_demo_scores(self):
        demos = piano.ROOT.parent / "prompts"
        choices = [piano.soundtrack(json.loads(path.read_text())) for path in demos.glob("*.json")]
        self.assertEqual(len(set(choices)), 6)
        for key in piano.library():
            self.assertTrue(piano.soundtrack({"piano_cue": key}).is_file())

    def test_continuous_render(self):
        # The clip lengths deliberately fall between video frames and between
        # loudnorm blocks. Per-scene rounding used to cause gaps here.
        shots, tracks, scenes = [], [], []
        for i, light in enumerate((40, 210, 40)):
            name = f"{i}.pgm"
            (self.job / "footage" / name).write_bytes(b"P5\n9 16\n255\n" + bytes([light]) * 144)
            with wave.open(str(self.job / "voice" / f"{i}.wav"), "wb") as audio:
                audio.setparams((1, 2, 48000, 0, "NONE", ""))
                audio.writeframes((b"\x00\x04" * 60 + b"\x00\xfc" * 60) * 468)
            scenes.append({"voice": "Hello", "content": name})
            shots.append({"image": name, "content": name})
            tracks.append({"audio": f"{i}.wav", "words": [{"text": "Hello", "start": 0.1, "end": 0.7}]})
        save(self.job / "script/script.json", {"scenes": scenes})
        save(self.job / "footage/manifest.json", shots)
        save(self.job / "voice/manifest.json", tracks)
        out = self.job / "render"
        render.run(self.job, out, music=self.job / "voice/0.wav", handle="@poetryshorts")
        movie = out / "reel.mp4"
        data = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-show_entries", "packet=stream_index,pts_time:stream=duration",
            "-of", "json", movie]))
        self.assertAlmostEqual(float(data["streams"][1]["duration"]), 3.51, places=3)
        for index, step in enumerate((1 / 30, 1024 / 48000)):
            times = sorted(float(p["pts_time"]) for p in data["packets"] if p["stream_index"] == index)
            self.assertGreater(len(times), 100)
            for a, b in zip(times, times[1:]):
                self.assertAlmostEqual(b - a, step, places=5)
        values = subprocess.check_output(["ffmpeg", "-v", "error", "-i", movie,
                                          "-vf", "scale=1:1,format=gray", "-f", "rawvideo", "-"])
        self.assertEqual(len(values), 106)
        for centre, sign in ((35, 1), (70, -1)):
            for i in range(centre - 3, centre + 3):
                self.assertGreater(sign * (values[i+1] - values[i]), 12)

        # Measure motion after compression and downscaling. This corner is
        # a flat, caption-free still for the entire first second.
        samples = subprocess.check_output([
            "ffmpeg", "-v", "error", "-i", movie, "-frames:v", "15",
            "-vf", "fps=15,scale=360:640:flags=lanczos,crop=120:120:10:10,format=gray",
            "-f", "rawvideo", "-"])
        pixels = 120 * 120
        self.assertEqual(len(samples), pixels * 15)
        for offset in range(pixels, len(samples), pixels):
            previous = samples[offset - pixels:offset]
            current = samples[offset:offset + pixels]
            motion = sum(abs(a - b) for a, b in zip(previous, current)) / pixels
            self.assertGreater(motion, 4.0)
