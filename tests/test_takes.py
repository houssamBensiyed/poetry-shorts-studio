import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import wave

import numpy as np

from reels import batch, gemini, takes
from reels.common import read, save


class TakeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.items = [
            {"id": name, "title": name.title(), "description": "A short test. #test",
             "performance_direction": "Quiet.", "piano_cue": "august", "narrator": "female",
             "scenes": [{"content": "A flower", "voice": name.title() + "."}]}
            for name in ("one", "two")
        ]
        save(self.root / "plan.json", self.items)
        audio = io.BytesIO()
        with wave.open(audio, "wb") as out:
            out.setparams((1, 2, 16000, 0, "NONE", ""))
            samples = np.zeros(32000, dtype="<i2")
            samples[1600:8000] = 1000
            samples[24000:30400] = -1000
            out.writeframes(samples.tobytes())
        self.raw = audio.getvalue()

    def test_cache_recovery_and_split(self):
        with patch.object(gemini, "aligner", return_value=(None, ["one", "two"])), \
                patch.object(gemini, "synthesize", return_value=self.raw) as speak, \
                patch.object(gemini, "align", side_effect=[InterruptedError, [(.1, .5), (.5, 1.9)]]):
            with self.assertRaises(InterruptedError):
                batch.run(self.root, "voice", take_size=2)
            self.assertEqual(batch.run(self.root, "voice", take_size=2)["voice"], 2)
            self.assertEqual(batch.run(self.root, "voice", take_size=2)["voice"], 2)
            self.assertEqual(speak.call_count, 1)
            self.assertEqual(speak.call_args.args[0], ["One.\n<long pause>\nTwo."])
        for name, value in (("one", 1000), ("two", -1000)):
            folder = self.root / "jobs" / name / "voice"
            with wave.open(str(folder / "0.wav")) as clip:
                samples = np.frombuffer(clip.readframes(clip.getnframes()), dtype="<i2")
            self.assertEqual(set(np.unique(samples)), {0, value})
            self.assertEqual(read(folder / "performance.json")["transcript"], name.title() + ".")
            self.assertEqual(read(folder / "manifest.json")[0]["words"][0]["text"], name.title() + ".")

    def test_group_separates_narrators_and_selected_ids(self):
        self.items[1]["narrator"] = "male"
        save(self.root / "plan.json", self.items)
        with patch.object(takes, "record") as record:
            batch.run(self.root, "voice", take_size=20)
            self.assertEqual([c.args[1] for c in record.call_args_list], [[s] for s in self.items])
            record.reset_mock()
            batch.run(self.root, "voice", ids=["two"], take_size=20)
            record.assert_called_once_with(self.root, self.items[1:], {})

    def test_no_guessing_a_cut_without_a_pause(self):
        with self.assertRaisesRegex(ValueError, "two"):
            takes.repair_boundary(np.full(32000, 2000), 16000, [(.1, .8), (.8, 1.9)], 1, "two")

    def test_reviewed_pause_is_applied_without_recording_again(self):
        folder = takes.take_path(self.root, takes.request_for(self.items))
        with patch.object(gemini, "aligner", return_value=(None, [])), \
                patch.object(gemini, "synthesize", return_value=self.raw) as speak, \
                patch.object(gemini, "align", return_value=[(.1, .49), (.5, .6)]):
            with self.assertRaisesRegex(ValueError, "two"):
                batch.run(self.root, "voice", take_size=2)
            save(folder / "boundaries.json", {"two": [1.5, .5]})
            with self.assertRaisesRegex(ValueError, "Invalid pause"):
                batch.run(self.root, "voice", take_size=2)
            save(folder / "boundaries.json", {"two": [.5, 1.5]})
            self.assertEqual(batch.run(self.root, "voice", take_size=2)["voice"], 2)
            self.assertEqual(read(folder / "checked.json"), [[.1, .5], [1.5, 2.0]])
            self.assertEqual(speak.call_count, 1)

    def test_grouped_quota_stop_and_invalid_arguments(self):
        with patch.object(gemini, "aligner", return_value=(None, [])), \
                patch.object(gemini, "synthesize", side_effect=HTTPError("", 429, "", {}, None)) as speak:
            with self.assertRaisesRegex(RuntimeError, "one"):
                batch.run(self.root, "voice", take_size=2)
            for stage, size in (("voice", 0), ("voice", 21), ("render", 2)):
                with self.assertRaises(ValueError):
                    batch.run(self.root, stage, take_size=size)
            self.assertEqual(speak.call_count, 1)
            self.assertFalse(list((self.root / "takes").glob("*/take.wav")))
