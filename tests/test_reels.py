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

    def test_touching_lines_share_the_same_sample_boundary(self):
        raw = self.job / "take.wav"
        with wave.open(str(raw), "wb") as audio:
            audio.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            audio.writeframes(bytes(48000))
        out = self.job / "voice"
        # The two words touch at a time that rounds up to sample 8000.
        gemini.split_recording(raw.read_bytes(), ["One", "Two"],
                               [(0, 0.333333), (0.333333, 0.8)], out)
        first, second = json.loads((out / "manifest.json").read_text())
        with wave.open(str(out / first["audio"])) as clip:
            self.assertEqual(clip.getnframes(), 8000)
            self.assertEqual(first["words"][0]["end"], clip.getnframes() / clip.getframerate())
        self.assertEqual(second["words"][0]["start"], 0)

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

    def test_poetic_punctuation_uses_one_clock_from_dictionary_to_captions(self):
        line = "… Late—again — a soft-spoken word…"
        _, tokens = gemini.aligner([line])
        self.assertEqual(tokens, ["late—again", "a", "soft-spoken", "word"])
        raw = self.job / "input.wav"
        with wave.open(str(raw), "wb") as out:
            out.setparams((1, 2, 24000, 0, "NONE", ""))
            out.writeframes(bytes(48000))
        times = [(i * .2, i * .2 + .1) for i in range(len(tokens))]
        destination = self.job / "voice"
        gemini.split_recording(raw.read_bytes(), [line], times, destination)
        track, = json.loads((destination / "manifest.json").read_text())
        self.assertEqual(" ".join(w["text"] for w in track["words"]), line)
        for invalid in (times[:-1], [(0, .4), *times[1:]], [*times[:-1], (.9, 1.4)]):
            with self.assertRaises(ValueError):
                gemini.split_recording(raw.read_bytes(), [line], invalid, destination)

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
        with patch("reels.script.astra.write", return_value=job) as generate:
            script.run("A first flat", self.job / "script", ["august"])
            self.assertNotIn("august", generate.call_args.args[0])
            with self.assertRaises(ValueError):
                script.run("A first flat", self.job / "script", ["lamplight"])

    def test_library_has_distinct_demo_scores(self):
        demos = piano.ROOT.parent / "prompts"
        choices = [piano.soundtrack(json.loads(path.read_text())) for path in demos.glob("*.json")]
        self.assertEqual(len(set(choices)), 6)
        for key in piano.library():
            self.assertTrue(piano.soundtrack({"piano_cue": key}).is_file())

    def test_breath_timing_preserves_spoken_samples(self):
        source = self.job / "take.wav"
        with wave.open(str(source), "wb") as out:
            out.setparams((1, 2, 24000, 0, "NONE", ""))
            for i, gap in enumerate([1.4, .6, .85, .1]):
                out.writeframes(bytes([i + 1, 32]) * 6000 + bytes(2 * round(24000 * gap)))
        timings = [(0., .25), (1.65, 1.90), (2.50, 2.75), (3.60, 3.85)]
        audio, times = gemini.pace_recording(source.read_bytes(), ["One", "Two", "Three", "Four"], timings)
        for index, expected in enumerate([.9, 1.32, 2.15]):
            self.assertAlmostEqual(times[index+1][0] - times[index][1], expected)
        out = self.job / "edited.wav"
        out.write_bytes(audio)
        with wave.open(str(out)) as sound:
            for i, (start, stop) in enumerate(times):
                sound.setpos(round(24000 * start))
                self.assertEqual(sound.readframes(round(24000 * (stop - start))), bytes([i + 1, 32]) * 6000)

    def test_piano_follows_the_final_breath(self):
        from examples.audio.compose import SCORES
        for cue in piano.library():
            for duration, gap in [(16., (10., 12.)), (27., (20., 22.7))]:
                with self.subTest(cue=cue, duration=duration):
                    score = piano.arrange(SCORES[cue], [gap], duration)
                    times = [start for start, _ in score["chords"]]
                    self.assertEqual(times, sorted(set(times)))
                    self.assertTrue(any(gap[0] < t < gap[1] for t in times))
                    self.assertAlmostEqual(times[-1], duration - 1.85)
                    self.assertEqual([k for _, k in score["melody"]], [k for _, k in SCORES[cue]["melody"]])

    def test_old_caption_ends_before_first_frame_of_next_shot(self):
        tracks = [{"words": [{"text": label, "start": .18, "end": .6}]}
                  for label in ("before", "after")]
        ass = self.job / "captions.ass"
        render.write_captions(tracks, [0, 8.58, 10], ass, "reference", "@Lyrune")
        # At 30 fps the cut occurs on frame 257, at 8.5667 seconds.
        self.assertIn("0:00:00.18,0:00:08.56,Word", ass.read_text())
        self.assertIn("@Lyrune", ass.read_text())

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
        # Each boundary is a single direct cut with no intermediate brightness.
        self.assertEqual([i for i in range(1, len(values)) if abs(values[i] - values[i-1]) > 20],
                         [35, 70])
        for start, stop in ((0, 35), (35, 70), (70, 106)):
            self.assertLess(max(values[start:stop]) - min(values[start:stop]), 6)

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
