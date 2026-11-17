import hashlib
import unittest
from unittest.mock import MagicMock, patch

import r2_storage as r2


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.s3 = MagicMock()
        self.s3.create_multipart_upload.return_value = {"UploadId": "upload"}
        self.s3.upload_part.return_value = {"ETag": "part"}
        for patcher in (
            patch.object(r2, "client", return_value=self.s3),
            patch.object(r2, "settings", return_value={"bucket": "test", "prefix": "media-tester",
                                                     "public_base_url": "https://media.example.com"}),
            patch.object(r2, "PART_SIZE", 4),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_small_object_preserves_content_mime_and_digest(self):
        result = r2.upload_chunks([b"a", b"bc"], "media-tester/images/a.png", "image/png")
        kwargs = self.s3.put_object.call_args.kwargs
        self.assertEqual(kwargs["Body"], b"abc")
        self.assertEqual(kwargs["ContentType"], "image/png")
        self.assertEqual(kwargs["Metadata"]["sha256"], hashlib.sha256(b"abc").hexdigest())
        self.assertEqual(result["size"], 3)
        self.s3.create_multipart_upload.assert_not_called()

    def test_multipart_preserves_all_bytes_and_completes(self):
        result = r2.upload_chunks([b"abc", b"defgh", b"ij"], "video.mp4", "video/mp4")
        parts = [call.kwargs["Body"] for call in self.s3.upload_part.call_args_list]
        self.assertEqual(parts, [b"abcd", b"efgh", b"ij"])
        self.assertEqual(result["size"], 10)
        self.s3.complete_multipart_upload.assert_called_once()
        self.s3.abort_multipart_upload.assert_not_called()

    def test_source_failure_aborts_multipart_without_completing(self):
        def broken_source():
            yield b"abcd"
            raise OSError("upstream disconnected")
        with self.assertRaises(r2.R2Error):
            r2.upload_chunks(broken_source(), "video.mp4", "video/mp4")
        self.s3.abort_multipart_upload.assert_called_once()
        self.s3.complete_multipart_upload.assert_not_called()
        self.s3.put_object.assert_not_called()

    def test_incomplete_and_empty_downloads_are_rejected(self):
        for chunks, expected in (([], None), ([b"abcd"], 5)):
            with self.subTest(expected=expected), self.assertRaises(r2.R2Error):
                r2.upload_chunks(chunks, "video.mp4", "video/mp4", expected_size=expected)
        self.s3.complete_multipart_upload.assert_not_called()

    def test_owned_urls_and_legacy_paths_cannot_escape_prefix(self):
        self.assertEqual(r2.legacy_url("http://old.test/downloads/thumbs/a.jpg"),
                         "https://media.example.com/media-tester/legacy/thumbs/a.jpg")
        self.assertIsNone(r2.key_from_url("https://evil.test/media-tester/image.png"))
        self.assertIsNone(r2.key_from_url("https://media.example.com/media-tester/%2e%2e/a"))
        with self.assertRaises(r2.R2Error):
            r2.legacy_url("/downloads/%2e%2e/private")


if __name__ == "__main__":
    unittest.main()
