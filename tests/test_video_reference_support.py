import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import BackgroundTasks, HTTPException

import app as media_app
from tests import run_video_availability_check as video_runner


def _video_settings(**overrides):
    settings = {
        "model": "seedance-2.0",
        "variant": "i2v_start_end",
        "prompt": "test prompt",
        "aspect_ratio": "16:9",
        "size": None,
        "duration": 5,
        "seconds": None,
        "resolution": "720p",
        "count": 2,
        "generate_audio": False,
        "negative_prompt": "blur, lowres",
        "prompt_enhance": True,
        "start_frame": "https://media.example.com/media-tester/references/image/start.png",
        "end_frame": "https://media.example.com/media-tester/references/image/end.png",
        "source_video": "https://media.example.com/media-tester/references/video/source.mp4",
        "image_url": ["https://media.example.com/media-tester/images/ref.png"],
        "image_file": [],
        "video_url": ["https://media.example.com/media-tester/references/video/v1.mp4"],
        "audio_url": ["https://media.example.com/media-tester/references/audio/a1.mp3"],
        "extra_field": [],
    }
    settings.update(overrides)
    return settings


class VideoPayloadTests(unittest.TestCase):
    def test_t2v_payload_minimal(self):
        payload = video_runner.build_payload(
            _video_settings(
                model="kling-4-5", variant="t2v", prompt="一只橘猫", aspect_ratio="16:9",
                duration=5, resolution="480p", count=1, generate_audio=None,
                negative_prompt="", prompt_enhance=False, start_frame="", end_frame="",
                source_video="", image_url=[], video_url=[], audio_url=[],
            )
        )
        self.assertEqual(
            payload,
            {
                "model": "kling-4-5",
                "prompt": "一只橘猫",
                "variant": "t2v",
                "aspect_ratio": "16:9",
                "duration": 5,
                "resolution": "480p",
                "count": 1,
            },
        )

    def test_reference_payload_uses_url_arrays_and_all_params(self):
        payload = video_runner.build_payload(_video_settings())
        self.assertEqual(payload["model"], "seedance-2.0")
        self.assertEqual(payload["variant"], "i2v_start_end")
        self.assertEqual(payload["count"], 2)
        self.assertIs(payload["generate_audio"], False)
        self.assertEqual(payload["negative_prompt"], "blur, lowres")
        self.assertIs(payload["prompt_enhance"], True)
        self.assertEqual(payload["start_frame"], "https://media.example.com/media-tester/references/image/start.png")
        self.assertEqual(payload["end_frame"], "https://media.example.com/media-tester/references/image/end.png")
        self.assertEqual(payload["source_video"], "https://media.example.com/media-tester/references/video/source.mp4")
        self.assertEqual(payload["image_urls"], ["https://media.example.com/media-tester/images/ref.png"])
        self.assertEqual(payload["video_urls"], ["https://media.example.com/media-tester/references/video/v1.mp4"])
        self.assertEqual(payload["audio_urls"], ["https://media.example.com/media-tester/references/audio/a1.mp3"])
        self.assertNotIn("video_reference", payload)
        self.assertNotIn("size", payload)

    def test_optional_fields_are_omitted(self):
        payload = video_runner.build_payload(
            _video_settings(
                variant="", count=None, generate_audio=None, negative_prompt="",
                prompt_enhance=False, start_frame="", end_frame="", source_video="",
                image_url=[], video_url=[], audio_url=[], duration=None, resolution="", aspect_ratio="",
            )
        )
        self.assertEqual(payload, {"model": "seedance-2.0", "prompt": "test prompt"})

    def test_prompt_is_not_length_limited(self):
        prompt = "x" * 5000
        payload = video_runner.build_payload(_video_settings(prompt=prompt))
        self.assertEqual(payload["prompt"], prompt)

    def test_empty_prompt_is_preserved(self):
        payload = video_runner.build_payload(_video_settings(model="kling-3-pro", prompt=""))
        self.assertEqual(payload["prompt"], "")

    def test_extra_fields_override_payload(self):
        payload = video_runner.build_payload(_video_settings(extra_field=['locale="zh"']))
        self.assertEqual(payload["locale"], "zh")

    def test_extract_error_message(self):
        self.assertEqual(video_runner.extract_error_message({"error": {"message": "bad"}}), "bad")
        self.assertEqual(video_runner.extract_error_message({"error_message": "cap"}), "cap")
        self.assertEqual(video_runner.extract_error_message({"error": "boom"}), "boom")
        self.assertEqual(video_runner.extract_error_message({}), "")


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


class _Form(dict):
    def __init__(self, values):
        super().__init__(values)

    def getlist(self, name):
        value = self.get(name, [])
        return value if isinstance(value, list) else [value]


class ReferenceUploadTests(unittest.IsolatedAsyncioTestCase):
    async def test_video_is_uploaded_to_r2_without_public_server_configuration(self):
        form = _Form({"video_file": [_Upload("reference.mp4", "video/mp4", b"video-bytes")]})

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


class VideoEndpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for patcher in (
            patch.object(media_app, "CONFIG_DB_PATH", Path(directory.name) / "config.db"),
            patch.object(media_app, "tasks_store", {}),
            patch.object(media_app.r2, "settings", return_value={
                "prefix": "media-tester", "public_base_url": "https://media.example.com",
            }),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        media_app.init_config_db()

    async def test_generate_video_uploads_media_and_builds_fish2api_settings(self):
        upload_video = _Upload("ref.mp4", "video/mp4", b"video-bytes")
        upload_audio = _Upload("voice.wav", "audio/wav", b"audio-bytes")
        upload_frame = _Upload("start.png", "image/png", b"png-bytes")
        image_url = "https://media.example.com/media-tester/images/ref.png"
        form = _Form({
            "model": "seedance-2.0",
            "variant": "i2v_start_ref",
            "prompt": "两只猫",
            "duration": "6",
            "resolution": "720p",
            "aspect_ratio": "16:9",
            "count": "2",
            "generate_audio": "false",
            "prompt_enhance": "true",
            "image_url": [image_url],
            "video_file": [upload_video],
            "audio_file": [upload_audio],
            "start_frame_file": [upload_frame],
            "base_url": "https://api.example.com",
            "api_key": "test-key",
            "proxy_url": "",
        })
        request = SimpleNamespace(form=AsyncMock(return_value=form))
        background = BackgroundTasks()
        uploaded = []

        def upload_chunks(chunks, key, content_type):
            uploaded.append((key, content_type, b"".join(chunks)))
            return {"url": f"https://media.example.com/media-tester/{key}"}

        with patch.object(media_app.r2, "upload_chunks", side_effect=upload_chunks), \
             patch.object(media_app.r2, "object_key", side_effect=lambda prefix, name: f"{prefix}/{name}"), \
             patch.object(media_app, "store_reference_image", return_value={
                 "url": "https://media.example.com/media-tester/references/image/frame.png",
                 "_object_keys": ["references/image/frame.png"],
             }), \
             patch.object(media_app.requests, "get", side_effect=AssertionError("R2 reference was downloaded again")):
            await media_app.generate_video(request, background)

        self.assertEqual(len(background.tasks), 1)
        settings = background.tasks[0].args[1]
        self.assertEqual(settings["model"], "seedance-2.0")
        self.assertEqual(settings["variant"], "i2v_start_ref")
        self.assertEqual(settings["duration"], 6)
        self.assertEqual(settings["count"], 2)
        self.assertIs(settings["generate_audio"], False)
        self.assertIs(settings["prompt_enhance"], True)
        self.assertEqual(settings["image_url"], [image_url])
        self.assertEqual(len(settings["video_url"]), 1)
        self.assertTrue(settings["video_url"][0].startswith("https://media.example.com/media-tester/references/video/"))
        self.assertEqual(len(settings["audio_url"]), 1)
        self.assertEqual(settings["start_frame"], "https://media.example.com/media-tester/references/image/frame.png")
        self.assertEqual(settings["end_frame"], "")
        self.assertEqual(settings["source_video"], "")
        kinds = sorted(item[1] for item in uploaded)
        self.assertEqual(kinds, ["audio/wav", "video/mp4"])

        payload = video_runner.build_payload(settings)
        self.assertEqual(payload["model"], "seedance-2.0")
        self.assertEqual(payload["variant"], "i2v_start_ref")
        self.assertEqual(payload["prompt"], "两只猫")
        self.assertEqual(payload["duration"], 6)
        self.assertEqual(payload["resolution"], "720p")
        self.assertEqual(payload["aspect_ratio"], "16:9")
        self.assertEqual(payload["count"], 2)
        self.assertIs(payload["generate_audio"], False)
        self.assertIs(payload["prompt_enhance"], True)
        self.assertEqual(payload["start_frame"], "https://media.example.com/media-tester/references/image/frame.png")
        self.assertEqual(payload["image_urls"], [image_url])
        self.assertEqual(payload["video_urls"], settings["video_url"])
        self.assertEqual(payload["audio_urls"], settings["audio_url"])

    async def test_generate_video_rejects_non_integer_duration(self):
        form = _Form({"model": "kling-4-5", "duration": "abc"})
        request = SimpleNamespace(form=AsyncMock(return_value=form))
        with self.assertRaises(HTTPException) as error:
            await media_app.generate_video(request, BackgroundTasks())
        self.assertEqual(error.exception.status_code, 400)
        self.assertIn("整数", error.exception.detail)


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
