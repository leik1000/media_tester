import tempfile
import io
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

import app as media_app
from tests import run_video_availability_check as video_runner


def _sora_settings(**overrides):
    settings = {
        "model": "sora-v3-pro",
        "prompt": "test prompt",
        "aspect_ratio": "16:9",
        "size": None,
        "duration": 8,
        "seconds": None,
        "resolution": "720p",
        "start_frame": "legacy-start",
        "end_frame": "legacy-end",
        "video_reference": "https://example.com/legacy.mp4",
        "video_reference_field": "video_reference",
        "image_url": ["https://example.com/image.png"],
        "image_file": [],
        "video_url": [
            "https://example.com/video-1.mp4",
            "https://example.com/video-2.mp4",
            "https://example.com/video-3.mp4",
        ],
        "audio_url": [
            "https://example.com/audio-1.mp3",
            "https://example.com/audio-2.mp3",
            "https://example.com/audio-3.mp3",
        ],
        "generate_audio": True,
        "extra_field": [],
    }
    settings.update(overrides)
    return settings


class VideoPayloadTests(unittest.TestCase):
    def test_sd25_payload_modes(self):
        settings = _sora_settings(model="sd2.5-cc", resolution="4K", image_url=[], video_url=[], audio_url=[])
        payload = video_runner.build_payload(settings)
        self.assertEqual(payload, {"model": "sd2.5-cc", "prompt": "test prompt", "aspect_ratio": "16:9", "resolution": "4K", "seconds": 8, "video": {"version": 1, "mode": "text", "references": []}})
        settings.update(image_url=["https://example.com/i.png"], audio_url=["https://example.com/a.mp3"])
        self.assertEqual(video_runner.build_payload(settings)["video"], {"version": 1, "mode": "reference", "references": [{"role": "image", "url": settings["image_url"][0]}, {"role": "audio", "url": settings["audio_url"][0]}]})

    def test_sora_v3_uses_url_arrays_without_legacy_fields(self):
        payload = video_runner.build_payload(_sora_settings())

        self.assertEqual(payload["image_urls"], ["https://example.com/image.png"])
        self.assertEqual(len(payload["video_urls"]), 3)
        self.assertEqual(len(payload["audio_urls"]), 3)
        self.assertTrue(payload["generate_audio"])
        self.assertNotIn("start_frame", payload)
        self.assertNotIn("end_frame", payload)
        self.assertNotIn("video_reference", payload)
        self.assertFalse(
            any(
                str(url).startswith("data:")
                for key in ("image_urls", "video_urls", "audio_urls")
                for url in payload.get(key, [])
            )
        )

    def test_prompt_is_not_length_limited(self):
        prompt = "x" * 5000
        payload = video_runner.build_payload(_sora_settings(prompt=prompt))
        self.assertEqual(payload["prompt"], prompt)

    def test_non_sora_model_keeps_legacy_video_reference(self):
        payload = video_runner.build_payload(
            _sora_settings(
                model="gemini-omni-flash",
                video_url=[],
                audio_url=[],
            )
        )
        self.assertEqual(payload["video_reference"], "https://example.com/legacy.mp4")
        self.assertEqual(payload["start_frame"], "legacy-start")
        self.assertNotIn("video_urls", payload)
        self.assertNotIn("audio_urls", payload)


class SoraValidationTests(unittest.TestCase):
    def test_accepts_documented_reference_limits(self):
        media_app.validate_sora_v3_video_request(
            model="sora-v3-fast",
            aspect_ratio="21:9",
            resolution="720p",
            duration=15,
            image_count=6,
            video_count=3,
            audio_count=3,
        )

    def test_rejects_four_reference_videos(self):
        with self.assertRaisesRegex(HTTPException, "最多支持 3 个参考视频"):
            media_app.validate_sora_v3_video_request(
                model="sora-v3-pro",
                aspect_ratio="16:9",
                resolution="720p",
                duration=8,
                image_count=1,
                video_count=4,
                audio_count=0,
            )

    def test_rejects_four_reference_audios(self):
        with self.assertRaisesRegex(HTTPException, "最多支持 3 个参考音频"):
            media_app.validate_sora_v3_video_request(
                model="sora-v3-pro",
                aspect_ratio="16:9",
                resolution="720p",
                duration=8,
                image_count=1,
                video_count=0,
                audio_count=4,
            )

    def test_rejects_audio_without_image_or_video(self):
        with self.assertRaisesRegex(HTTPException, "必须搭配"):
            media_app.validate_sora_v3_video_request(
                model="sora-v3-pro",
                aspect_ratio="16:9",
                resolution="720p",
                duration=8,
                image_count=0,
                video_count=0,
                audio_count=1,
            )


class _Upload:
    def __init__(self, filename: str, content_type: str, content: bytes):
        self.filename = filename
        self.content_type = content_type
        self._content = content
        self.file = io.BytesIO(content)
        self._read = False

    async def read(self, _size: int):
        if self._read:
            return b""
        self._read = True
        return self._content

    async def close(self):
        self.file.close()


class _Form:
    def __init__(self, values):
        self.values = values

    def getlist(self, name):
        return list(self.values.get(name) or [])


class ReferenceUploadTests(unittest.IsolatedAsyncioTestCase):
    async def test_video_is_uploaded_to_r2_without_public_server_configuration(self):
        form = _Form(
            {
                "video_file": [
                    _Upload("reference.mp4", "video/mp4", b"video-bytes")
                ]
            }
        )
        def upload(chunks, key, content_type):
            self.assertEqual(b"".join(chunks), b"video-bytes")
            self.assertEqual(content_type, "video/mp4")
            return {"url": "https://r2.example.com/reference.mp4", "object_key": key}
        with patch.object(media_app.r2, "object_key", return_value="ref.mp4"), \
             patch.object(media_app.r2, "upload_chunks", side_effect=upload), \
             patch.object(media_app.Path, "open", side_effect=AssertionError("media touched disk")):
            keys, urls = await media_app.save_reference_uploads(form, "video_file", "video")
        self.assertEqual(keys, ["ref.mp4"])
        self.assertEqual(urls, ["https://r2.example.com/reference.mp4"])

    async def test_wrong_media_kind_is_rejected_before_upload(self):
        form = _Form({"audio_file": [_Upload("bad.png", "image/png", b"image")]})
        with patch.object(media_app.r2, "upload_chunks") as upload:
            with self.assertRaises(HTTPException):
                await media_app.save_reference_uploads(form, "audio_file", "audio")
        upload.assert_not_called()


class ExistingReferenceTests(unittest.TestCase):
    def test_legacy_reference_maps_to_r2_without_reading_local_media(self):
        with patch.object(media_app.r2, "settings", return_value={
            "prefix": "media-tester", "public_base_url": "https://r2.example.com",
        }), patch.object(media_app.Path, "is_file", side_effect=AssertionError("local reference lookup")):
            urls, local_files = media_app.split_reference_urls(["/downloads/image_original.png"])
        self.assertEqual(local_files, [])
        self.assertEqual(urls, ["https://r2.example.com/media-tester/legacy/image_original.png"])


if __name__ == "__main__":
    unittest.main()
