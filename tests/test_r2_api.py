import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import BackgroundTasks, HTTPException

import app


class Form(dict):
    def getlist(self, name):
        value = self.get(name, [])
        return value if isinstance(value, list) else [value]


class R2ApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for patcher in (
            patch.object(app, "CONFIG_DB_PATH", Path(directory.name) / "config.db"),
            patch.object(app, "tasks_store", {}),
            patch.object(app.r2, "settings", return_value={
                "prefix": "media-tester", "public_base_url": "https://media.example.com",
            }),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        app.init_config_db()
        self.url = "https://media.example.com/media-tester/images/reference.png"

    async def test_image_task_sends_r2_url_not_local_file_or_base64(self):
        form = Form(image_url=[self.url], model="gemini-3-pro-image-preview")
        request = SimpleNamespace(form=AsyncMock(return_value=form))
        background = BackgroundTasks()
        with patch.object(app.requests, "get", side_effect=AssertionError("R2 reference was downloaded again")):
            await app.generate_image(request, background)
        settings = background.tasks[0].args[1]
        self.assertEqual(settings["image_file"], [])
        self.assertEqual(settings["image_url"], [self.url])
        payload = app.image_runner.build_payload(settings)
        self.assertEqual(payload["contents"][0]["parts"][1]["fileData"]["fileUri"], self.url)

    async def test_nano_banana_2_1_accepts_fourteen_references_and_defaults_to_2k(self):
        refs = [f"{self.url}?ref={index}" for index in range(14)]
        request = SimpleNamespace(form=AsyncMock(return_value=Form(
            model="gemini-nano-banana-2.1", image_url=refs, aspect_ratio="auto",
        )))
        background = BackgroundTasks()
        with patch.object(app.requests, "get", side_effect=AssertionError("R2 reference was downloaded again")):
            await app.generate_image(request, background)
        settings = background.tasks[0].args[1]
        self.assertEqual(settings["image_size"], "2K")
        self.assertEqual(settings["image_url"], refs)
        self.assertEqual(settings["aspect_ratio"], "auto")

    async def test_nano_banana_2_1_rejects_invalid_settings_before_storing_references(self):
        for changes, message in (({"image_size": "512"}, "1K"), ({"aspect_ratio": "9:21"}, "比例"), ({}, "14 张")):
            with self.subTest(changes=changes):
                upload = SimpleNamespace(filename="ref.png", close=AsyncMock())
                form = Form(model="gemini-nano-banana-2.1", image_file=[upload],
                            image_url=[f"{self.url}?ref={index}" for index in range(14)], **changes)
                request = SimpleNamespace(form=AsyncMock(return_value=form))
                background = BackgroundTasks()
                with patch.object(app, "save_uploaded_images", new_callable=AsyncMock) as save, \
                     patch.object(app, "prepare_reference_urls") as prepare, \
                     self.assertRaises(HTTPException) as error:
                    await app.generate_image(request, background)
                self.assertEqual(error.exception.status_code, 400)
                self.assertIn(message, error.exception.detail)
                save.assert_not_awaited()
                prepare.assert_not_called()
                upload.close.assert_awaited_once()
                self.assertFalse(background.tasks)

    async def test_nano_banana_3_accepts_fourteen_references_and_all_sizes(self):
        refs = [f"{self.url}?ref={index}" for index in range(14)]
        for size in ("1K", "2K", "4K"):
            with self.subTest(size=size):
                request = SimpleNamespace(form=AsyncMock(return_value=Form(
                    model="gemini-nano-banana-3", image_url=refs, aspect_ratio="auto", image_size=size,
                )))
                background = BackgroundTasks()
                with patch.object(app.requests, "get", side_effect=AssertionError("R2 reference was downloaded again")):
                    await app.generate_image(request, background)
                settings = background.tasks[0].args[1]
                self.assertEqual(settings["image_size"], size)
                self.assertEqual(settings["image_url"], refs)
                self.assertEqual(settings["aspect_ratio"], "auto")
                payload = app.image_runner.build_payload(settings)
                self.assertEqual(payload["generationConfig"]["imageConfig"],
                                 {"aspectRatio": "auto", "imageSize": size})
                self.assertEqual(payload["contents"][0]["parts"][1]["fileData"]["fileUri"], refs[0])

    async def test_nano_banana_3_rejects_invalid_settings_before_storing_references(self):
        for changes, message in (({"image_size": "512"}, "1K"), ({"aspect_ratio": "9:21"}, "比例"), ({}, "14 张")):
            with self.subTest(changes=changes):
                upload = SimpleNamespace(filename="ref.png", close=AsyncMock())
                form = Form(model="gemini-nano-banana-3", image_file=[upload],
                            image_url=[f"{self.url}?ref={index}" for index in range(14)], **changes)
                request = SimpleNamespace(form=AsyncMock(return_value=form))
                background = BackgroundTasks()
                with patch.object(app, "save_uploaded_images", new_callable=AsyncMock) as save, \
                     patch.object(app, "prepare_reference_urls") as prepare, \
                     self.assertRaises(HTTPException) as error:
                    await app.generate_image(request, background)
                self.assertEqual(error.exception.status_code, 400)
                self.assertIn(message, error.exception.detail)
                save.assert_not_awaited()
                prepare.assert_not_called()
                upload.close.assert_awaited_once()
                self.assertFalse(background.tasks)

    async def test_video_upload_works_without_app_public_base_url(self):
        upload = SimpleNamespace(filename="reference.mp4", content_type="video/mp4",
                                 file=io.BytesIO(b"video"), close=AsyncMock())
        form = Form(model="seedance-2.0", prompt="两只猫", variant="i2v_start_ref",
                    duration="6", resolution="720p", aspect_ratio="16:9", count="2",
                    image_url=[self.url], video_file=[upload])
        request = SimpleNamespace(form=AsyncMock(return_value=form))
        background = BackgroundTasks()
        with patch.object(app.r2, "upload_chunks", return_value={
            "url": "https://media.example.com/media-tester/references/video/ref.mp4",
        }), patch.object(app.r2, "object_key", return_value="references/video/ref.mp4"):
            await app.generate_video(request, background)
        settings = background.tasks[0].args[1]
        self.assertEqual(settings["image_file"], [])
        self.assertEqual(settings["image_url"], [self.url])
        self.assertEqual(settings["variant"], "i2v_start_ref")
        self.assertEqual(settings["count"], 2)
        self.assertTrue(settings["video_url"][0].startswith("https://media.example.com/"))
        payload = app.video_runner.build_payload(settings)
        self.assertEqual(payload["image_urls"], [self.url])
        self.assertEqual(payload["video_urls"], ["https://media.example.com/media-tester/references/video/ref.mp4"])
        self.assertEqual(payload["variant"], "i2v_start_ref")
        self.assertEqual(payload["count"], 2)

    async def test_video_frames_dragged_from_gallery_keep_r2_urls(self):
        """首帧 / 尾帧拖入画廊图片（R2 URL）时不被重新下载 / 转存；本地文件尾帧仍走上传。"""
        start_frame = "https://media.example.com/media-tester/references/image/start.png"
        end_frame = "https://media.example.com/media-tester/references/image/end.png"
        stored_uploads = []

        def store_reference(chunks, name):
            stored_uploads.append((name, b"".join(chunks)))
            return {
                "url": "https://media.example.com/media-tester/references/image/tail.png",
                "thumbnailUrl": "https://media.example.com/media-tester/thumbs/tail.jpg",
                "_object_keys": ["references/image/tail.png", "thumbs/tail.jpg"],
            }

        frame_upload = SimpleNamespace(filename="tail.png", content_type="image/png",
                                       file=io.BytesIO(b"png-bytes"), close=AsyncMock())
        form = Form(model="kling-4-5", prompt="猫在草地上跑", variant="i2v", duration="5", resolution="480p",
                    start_frame=start_frame, end_frame=end_frame, end_frame_file=[frame_upload])
        request = SimpleNamespace(form=AsyncMock(return_value=form))
        background = BackgroundTasks()
        with patch.object(app, "store_reference_image", side_effect=store_reference), \
             patch.object(app.requests, "get", side_effect=AssertionError("R2 frame URL was downloaded again")):
            await app.generate_video(request, background)
        settings = background.tasks[0].args[1]
        # 首帧（画廊 R2 URL）原样保留；尾帧同时给了 R2 URL 和本地文件时文件优先
        self.assertEqual(settings["start_frame"], start_frame)
        self.assertEqual(settings["end_frame"], "https://media.example.com/media-tester/references/image/tail.png")
        self.assertEqual(stored_uploads, [("tail.png", b"png-bytes")])
        payload = app.video_runner.build_payload(settings)
        self.assertEqual(payload["start_frame"], start_frame)
        self.assertEqual(payload["end_frame"], "https://media.example.com/media-tester/references/image/tail.png")

    async def test_video_gallery_start_and_end_frames_are_kept_without_redownload(self):
        start_frame = "https://media.example.com/media-tester/generated/start.png"
        end_frame = "https://media.example.com/media-tester/generated/end.png"
        form = Form(model="kling-4-5", prompt="猫在草地上跑", duration="5", resolution="480p",
                    start_frame=start_frame, end_frame=end_frame)
        request = SimpleNamespace(form=AsyncMock(return_value=form))
        background = BackgroundTasks()
        with patch.object(app.r2, "upload_chunks", side_effect=AssertionError("R2 frame was re-uploaded")), \
             patch.object(app.requests, "get", side_effect=AssertionError("R2 frame URL was downloaded again")):
            await app.generate_video(request, background)
        settings = background.tasks[0].args[1]
        self.assertEqual((settings["start_frame"], settings["end_frame"]), (start_frame, end_frame))

    async def test_download_streams_r2_object_and_closes_body(self):
        app.db_create_task("task", "image", {"model": "test"})
        app.db_update_task("task", status="completed", local_url=self.url,
                           object_key="media-tester/images/reference.png", filename="reference.png")
        body = MagicMock()
        body.iter_chunks.return_value = iter([b"abc", b"def"])
        with patch.object(app.r2, "open_object", return_value={
            "Body": body, "ContentLength": 6, "ContentType": "image/png",
        }):
            response = app.download_task_asset("task")
            content = b"".join([chunk async for chunk in response.body_iterator])
            await response.background()
        self.assertEqual(content, b"abcdef")
        self.assertIn("attachment;", response.headers["content-disposition"])
        body.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
