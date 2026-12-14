"""Offline workflow checks. Run with python3 -m unittest discover -s tests."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

from reels import gemini, render
from reels.common import save


class ReelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.job = Path(tmp.name)
        for subdir in ("script", "voice", "footage", "render"):
            (self.job / subdir).mkdir()

    def test_narrator(self):
        for choice, voice in (("male", "en-gb-storyteller-1"), ("female", "en-gb-commercial-9")):
            script = {"narrator": choice, "scenes": [{"voice": "Hello", "content": "A garden"}]}
            save(self.job / "script/script.json", script)
            with self.subTest(choice=choice), patch.dict(os.environ, clear=True), \
                    patch.object(gemini, "aligner", return_value=(None, [])), \
                    patch.object(gemini, "synthesize", side_effect=InterruptedError) as speech:
                with self.assertRaises(InterruptedError):
                    gemini.run(self.job, self.job / "voice")
                self.assertEqual(speech.call_args.args[1], voice)
                self.assertIn("British", speech.call_args.args[2])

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
