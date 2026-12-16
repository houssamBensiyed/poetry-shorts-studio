"""No real uploads or social posts."""
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reels import publish
from reels.common import save


class PublishTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.job = Path(temp.name)
        (self.job / "render").mkdir()
        (self.job / "script").mkdir()
        (self.job / "render/reel.mp4").write_bytes(b"offline test video")
        save(self.job / "script/script.json", {"social_caption": "Caption #test"})
        for mock in (patch.dict("os.environ", {"BUFFER_API_KEY": "offline"}),
                     patch.object(publish, "urlopen", side_effect=lambda *a, **kw: io.BytesIO(
                         b'{"id":"asset-id","status":"ready"}')),
                     patch.object(publish, "post")):
            mock.start()
            self.addCleanup(mock.stop)

    def submit(self, mode="draft"):
        return publish.run(self.job, "channel", "org", mode, True)

    def test_draft_is_idempotent_including_a_subsequent_queue_attempt(self):
        publish.post.return_value = {"data": {"createPost": {"post": {"id": "one"}}}}
        first = self.submit()
        self.assertEqual(self.submit("queue"), first)
        self.assertEqual(first["mode"], "draft")
        publish.urlopen.assert_called_once()
        publish.post.assert_called_once()
        payload = publish.post.call_args.args[1]["variables"]["input"]
        self.assertTrue(payload["saveToDraft"])
        self.assertEqual(payload["metadata"]["instagram"]["type"], "reel")
        self.assertEqual(payload["assets"], [{"video": {"id": "asset-id"}}])

    def test_unknown_outcome_cannot_create_another_post(self):
        publish.post.return_value = {"errors": [{"message": "timeout"}], "data": {"createPost": None}}
        with self.assertRaisesRegex(ValueError, "uncertain"):
            self.submit("queue")
        self.assertNotIn("saveToDraft", publish.post.call_args.args[1]["variables"]["input"])
        with self.assertRaisesRegex(ValueError, "unknown"):
            self.submit("queue")
        publish.post.assert_called_once()

    def test_bad_mode_or_corrupt_export_never_uploads(self):
        with self.assertRaisesRegex(ValueError, "mode"):
            self.submit("drafft")
        save(self.job / "render/check.json", {"sha256": "incorrect"})
        with self.assertRaisesRegex(ValueError, "changed video"):
            self.submit()
        publish.urlopen.assert_not_called()
        publish.post.assert_not_called()
