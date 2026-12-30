import io
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from PIL import Image

import app as media_app


class ReferenceImageTests(unittest.TestCase):
    def setUp(self):
        self.objects = {}
        self.config = patch.object(media_app.r2, "settings", return_value={
            "prefix": "media-tester", "public_base_url": "https://media.example.com",
        })
        self.config.start()
        self.addCleanup(self.config.stop)

        def upload(data, key, content_type):
            self.objects[key] = (data, content_type)
            return {"url": media_app.r2.public_url(key), "object_key": key,
                    "filename": key.rsplit("/", 1)[-1], "size": len(data)}

        patcher = patch.object(media_app.r2, "upload_bytes", side_effect=upload)
        self.upload = patcher.start()
        self.addCleanup(patcher.stop)
        output = io.BytesIO()
        Image.new("RGB", (900, 600), "blue").save(output, "PNG")
        self.image = output.getvalue()

    def test_upload_preserves_original_and_generates_r2_thumbnail_without_disk(self):
        with patch.object(media_app.Path, "open", side_effect=AssertionError("media touched disk")):
            result = media_app.store_reference_image([self.image], "test.png")
        original_key = media_app.r2.key_from_url(result["url"])
        thumb_key = media_app.r2.key_from_url(result["thumbnailUrl"])
        self.assertEqual(self.objects[original_key][0], self.image)
        with Image.open(io.BytesIO(self.objects[thumb_key][0])) as image:
            self.assertEqual(image.size, (480, 320))
            self.assertEqual(image.format, 'WEBP')
        self.assertEqual(result["name"], "test.png")

    def test_thumbnail_dimensions_match_encoded_portrait_square_and_small_images(self):
        for size, expected in [((900, 1600), (270, 480)), ((720, 720), (480, 480)), ((120, 60), (120, 60))]:
            with self.subTest(size=size):
                data = io.BytesIO()
                Image.new('RGB', size).save(data, 'PNG')
                thumb = media_app.save_image_thumbnail(data.getvalue(), 'test')
                self.assertEqual((thumb['thumbnail_width'], thumb['thumbnail_height']), expected)
                encoded, mime = self.objects[thumb['thumbnail_object_key']]
                self.assertEqual(mime, 'image/webp')
                with Image.open(io.BytesIO(encoded)) as image:
                    self.assertEqual(image.size, expected)

    def test_invalid_and_oversized_files_upload_nothing(self):
        for chunks, limit in (([b"not an image"], 100), ([self.image], 10)):
            with patch.object(media_app, "REFERENCE_IMAGE_MAX_BYTES", limit):
                with self.assertRaises(HTTPException):
                    media_app.store_reference_image(chunks, "bad.png")
            self.assertEqual(self.objects, {})

    def test_url_download_is_streamed_and_stored_in_r2(self):
        response = MagicMock()
        response.__enter__.return_value = response
        response.iter_content.return_value = [self.image[:20], self.image[20:]]
        with patch.object(media_app.requests, "get", return_value=response) as get:
            result = media_app.import_reference_image_url("https://example.test/image.png")
        self.assertTrue(get.call_args.kwargs["stream"])
        self.assertIn("/media-tester/references/image/", result["url"])
        self.assertEqual(self.objects[media_app.r2.key_from_url(result["url"])][0], self.image)

    def test_r2_gallery_reference_reuses_url_without_downloading(self):
        url = "https://media.example.com/media-tester/images/gallery.png"
        with patch.object(media_app.requests, "get") as get, \
             patch.object(media_app.r2, "head", return_value={"ContentType": "image/png"}):
            result = media_app.import_reference_image_url(url)
        get.assert_not_called()
        self.upload.assert_not_called()
        self.assertEqual(result["url"], url)

    def test_missing_gallery_and_invalid_urls_are_rejected(self):
        with patch.object(media_app.r2, "head", return_value=None):
            for url in ("/downloads/missing.png", "file:///etc/passwd", "invalid"):
                with self.subTest(url=url), self.assertRaises(HTTPException):
                    media_app.import_reference_image_url(url)

    def test_original_upload_failure_removes_thumbnail_and_propagates_storage_error(self):
        self.upload.side_effect = [
            {"url": "https://media.example.com/thumb.jpg", "object_key": "thumb.jpg"},
            media_app.r2.R2Error("unavailable"),
        ]
        with patch.object(media_app.r2, "delete") as delete:
            with self.assertRaises(media_app.r2.R2Error):
                media_app.store_reference_image([self.image], "test.png")
        delete.assert_called_once_with("thumb.jpg")


if __name__ == "__main__":
    unittest.main()
