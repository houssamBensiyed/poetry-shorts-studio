from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from reels import batch
from reels.common import read, save


class BatchTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.item = {"id": "example-001", "title": "A garden", "description": "A quiet place. #garden",
                     "piano_cue": "august", "narrator": "male", "performance_direction": "A warm memory.",
                     "scenes": [{"voice": "The garden.", "content": "A garden.", "plate": "garden.png"}]}
        save(self.root / "plan.json", [self.item])

    def test_catalogue_and_resume(self):
        plates = self.root / "plates"
        plates.mkdir()
        (plates / "garden.png").write_bytes(b"example")
        with patch("reels.batch.footage.run") as generate:
            result = batch.run(self.root, "footage")
            self.assertEqual(result, dict(script=1, footage=1, voice=0, render=0))
            (plates / "garden.png").unlink()
            self.assertEqual(batch.run(self.root, "footage"), result)
            generate.assert_not_called()
        self.assertEqual(read(self.root / "reels.json"), [{k: self.item[k] for k in batch.FIELDS}])
        self.assertEqual(read(self.root / "settings.json")["handle"], "@Lyrune")
        with self.assertRaises(ValueError):
            batch.run(self.root, "plan", "@other")

    def test_stop_before_second_request(self):
        other = dict(self.item, id="example-002", title="The gate",
                     scenes=[dict(self.item["scenes"][0], voice="The garden gate.")])
        save(self.root / "plan.json", [self.item, other])
        error = HTTPError("https://example.org", 429, "Limited", {}, None)
        with patch("reels.batch.gemini.run", side_effect=error) as record:
            with self.assertRaisesRegex(RuntimeError, "example-001"):
                batch.run(self.root, "all")
            self.assertEqual(record.call_count, 1)
        self.assertFalse((self.root / "jobs/example-001/voice").exists())

    def test_catalogue_constraints(self):
        batch.validate([dict(self.item, description="Five #a #b #c #d #e")])
        for items in [[dict(self.item, description="#a #b #c #d #e #f")],
                      [dict(self.item, id="../bad")], [self.item, self.item]]:
            with self.assertRaises(ValueError):
                batch.validate(items)
