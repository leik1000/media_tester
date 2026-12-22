import base64
import io
import json
import os
from pathlib import Path
from unittest.mock import patch

import httpx
from PIL import Image

import chat_backend
from tests.test_chat_backend import ChatApiTestBase, _sse_events


def _jpeg_bytes(width, height, color=(120, 160, 200), quality=90):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


def _png_bytes(width, height, *, rgba=None, noise=False):
    buffer = io.BytesIO()
    if rgba is not None:
        Image.new("RGBA", (width, height), rgba).save(buffer, format="PNG")
    elif noise:
        Image.frombytes("RGB", (width, height), os.urandom(width * height * 3)).save(buffer, format="PNG")
    else:
        Image.new("RGB", (width, height), (30, 120, 220)).save(buffer, format="PNG")
    return buffer.getvalue()


class ChatImageCompressionTests(ChatApiTestBase):
    async def test_large_image_is_resized_and_reencoded_as_jpeg(self):
        original = _jpeg_bytes(3000, 2000)
        result = chat_backend.compress_chat_image(original, "big.jpg", max_side=1568, quality=85)
        self.assertEqual(result["mime"], "image/jpeg")
        self.assertEqual(result["original_mime"], "image/jpeg")
        self.assertEqual(max(result["width"], result["height"]), 1568)
        self.assertEqual((result["width"], result["height"]), (1568, 1045))
        self.assertEqual(result["original_size"], len(original))
        self.assertEqual(result["size_bytes"], len(result["bytes"]))
        self.assertLessEqual(result["size_bytes"], chat_backend.IMAGE_TARGET_MAX_BYTES)
        self.assertLess(result["size_bytes"], len(original))
        with Image.open(io.BytesIO(result["bytes"])) as decoded:
            self.assertEqual(decoded.format, "JPEG")
            self.assertEqual(decoded.size, (1568, 1045))
        self.assertEqual(result["bytes"][:3], b"\xff\xd8\xff")
        self.assertGreaterEqual(result["est_tokens"], 85)

    async def test_transparent_png_is_flattened_on_white_background(self):
        original = _png_bytes(800, 600, rgba=(255, 0, 0, 0))
        result = chat_backend.compress_chat_image(original, "alpha.png")
        self.assertEqual(result["original_mime"], "image/png")
        with Image.open(io.BytesIO(result["bytes"])) as decoded:
            self.assertEqual(decoded.mode, "RGB")
            self.assertEqual(decoded.size, (800, 600))
            pixel = decoded.getpixel((10, 10))
            self.assertTrue(all(channel >= 245 for channel in pixel), pixel)

    async def test_gif_and_bmp_are_accepted(self):
        gif = io.BytesIO()
        Image.new("P", (64, 48)).save(gif, format="GIF")
        result = chat_backend.compress_chat_image(gif.getvalue(), "a.gif")
        self.assertEqual(result["mime"], "image/jpeg")
        self.assertEqual((result["width"], result["height"]), (64, 48))
        bmp = io.BytesIO()
        Image.new("RGB", (40, 30), (1, 2, 3)).save(bmp, format="BMP")
        result = chat_backend.compress_chat_image(bmp.getvalue(), "a.bmp")
        self.assertEqual(result["mime"], "image/jpeg")
        self.assertEqual((result["width"], result["height"]), (40, 30))

    async def test_exif_orientation_is_applied(self):
        buffer = io.BytesIO()
        image = Image.new("RGB", (400, 200), (10, 20, 30))
        exif = Image.Exif()
        exif[274] = 6  # 顺时针旋转 90°
        image.save(buffer, format="JPEG", quality=85, exif=exif)
        raw = buffer.getvalue()
        result = chat_backend.compress_chat_image(raw, "rotated.jpg")
        # 带 EXIF 旋转的图片不能原样保留（否则尺寸与像素方向不一致），需要按校正后的方向重新编码
        self.assertNotEqual(result["bytes"], raw)
        self.assertEqual((result["width"], result["height"]), (200, 400))
        with Image.open(io.BytesIO(result["bytes"])) as decoded:
            self.assertEqual(decoded.size, (200, 400))

    async def test_small_jpeg_is_kept_unchanged(self):
        original = _jpeg_bytes(200, 120, quality=80)
        self.assertLess(len(original), 150 * 1024)
        result = chat_backend.compress_chat_image(original, "small.jpg", max_side=1568, quality=85)
        self.assertEqual(result["bytes"], original)
        self.assertEqual(result["original_size"], len(original))
        self.assertEqual((result["width"], result["height"]), (200, 120))

    async def test_noisy_image_is_shrunk_under_target_bytes(self):
        original = _png_bytes(1600, 1600, noise=True)
        self.assertGreater(len(original), chat_backend.IMAGE_TARGET_MAX_BYTES)
        result = chat_backend.compress_chat_image(original, "noise.png", max_side=1568, quality=85)
        self.assertLessEqual(result["size_bytes"], chat_backend.IMAGE_TARGET_MAX_BYTES)
        self.assertLessEqual(max(result["width"], result["height"]), 1568)
        self.assertEqual(result["mime"], "image/jpeg")

    async def test_invalid_inputs_are_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            chat_backend.compress_chat_image(b"not an image at all", "fake.png")
        self.assertIn("无效的图片文件", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            chat_backend.compress_chat_image(b"", "empty.png")
        self.assertIn("为空", str(ctx.exception))
        with patch.object(chat_backend, "MAX_IMAGE_ORIGINAL_BYTES", 100):
            with self.assertRaises(ValueError) as ctx:
                chat_backend.compress_chat_image(_jpeg_bytes(50, 50), "too-big.jpg")
            self.assertIn("20 MB", str(ctx.exception))

    async def test_image_token_estimate_grows_with_size(self):
        self.assertEqual(chat_backend.estimate_image_tokens(512, 512), 255)
        self.assertEqual(chat_backend.estimate_image_tokens(1536, 768), 425)
        self.assertGreater(
            chat_backend.estimate_image_tokens(1568, 1568),
            chat_backend.estimate_image_tokens(400, 400),
        )

    async def test_settings_clamp_image_options(self):
        saved = chat_backend.save_chat_settings(
            {"image_max_side": 100, "image_quality": 5, "image_max_count": 99, "image_history_count": -3}
        )
        self.assertEqual(saved["image_max_side"], 512)
        self.assertEqual(saved["image_quality"], 60)
        self.assertEqual(saved["image_max_count"], 8)
        self.assertEqual(saved["image_history_count"], 0)
        saved = chat_backend.save_chat_settings(
            {"image_max_side": 99999, "image_quality": 200, "image_max_count": 0, "image_history_count": 99}
        )
        self.assertEqual(saved["image_max_side"], 2048)
        self.assertEqual(saved["image_quality"], 95)
        self.assertEqual(saved["image_max_count"], 1)
        self.assertEqual(saved["image_history_count"], 20)


class ChatImageApiTests(ChatApiTestBase):
    async def _new_conversation(self):
        return (
            await self.client.post("/api/chat/conversations", json={"provider": "deepseek", "model": "deepseek-flash"})
        ).json()["conversation"]

    async def test_multipart_message_compresses_stores_and_sends_image_to_upstream(self):
        conv = await self._new_conversation()
        large_png = _png_bytes(2400, 1800)
        small_png = _png_bytes(120, 80)
        fake, calls = self.fake_stream(chunks=["我看到了图片"])
        with patch.object(chat_backend, "stream_upstream_chat", fake):
            response = await self.client.post(
                f"/api/chat/conversations/{conv['id']}/messages",
                data={"content": "帮我看看这两张图", "provider": "deepseek", "model": "deepseek-flash"},
                files=[("files", ("big.png", large_png, "image/png")), ("files", ("small.png", small_png, "image/png"))],
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        events = _sse_events(response.text)
        meta = next(event for event in events if event["type"] == "meta")
        attachments = meta["attachments"]
        self.assertEqual(len(attachments), 2)
        for att, original in zip(attachments, (large_png, small_png)):
            self.assertTrue(att["url"].startswith("/api/chat/uploads/"))
            self.assertEqual(att["mime"], "image/jpeg")
            self.assertEqual(att["original_size"], len(original))
            self.assertLessEqual(att["size_bytes"], chat_backend.IMAGE_TARGET_MAX_BYTES)
            path = self.upload_dir / f"{att['id']}.jpg"
            self.assertTrue(path.is_file(), path)
            self.assertEqual(path.stat().st_size, att["size_bytes"])
        self.assertEqual(attachments[0]["width"], 1568)
        self.assertEqual(attachments[1]["name"], "small.png")
        self.assertTrue(any(event["type"] == "done" for event in events))

        # 上游拿到的最后一条用户消息是 OpenAI 多模态格式：text + 两个 image_url data URL（内容为压缩后的 JPEG）
        upstream = calls[0]["messages"]
        last = upstream[-1]
        self.assertEqual(last["role"], "user")
        self.assertIsInstance(last["content"], list)
        self.assertEqual(last["content"][0], {"type": "text", "text": "帮我看看这两张图"})
        image_parts = [part for part in last["content"] if part.get("type") == "image_url"]
        self.assertEqual(len(image_parts), 2)
        for part, att in zip(image_parts, attachments):
            url = part["image_url"]["url"]
            self.assertTrue(url.startswith("data:image/jpeg;base64,"), url[:40])
            decoded = base64.b64decode(url.split(",", 1)[1])
            self.assertEqual(decoded, (self.upload_dir / f"{att['id']}.jpg").read_bytes())
            self.assertEqual(decoded[:3], b"\xff\xd8\xff")
            self.assertLess(len(decoded), len(large_png))

        # 会话详情返回附件列表；消息记录保留
        detail = (await self.client.get(f"/api/chat/conversations/{conv['id']}")).json()
        user_msg, assistant_msg = detail["messages"]
        self.assertEqual(user_msg["content"], "帮我看看这两张图")
        self.assertEqual([att["id"] for att in user_msg["attachments"]], [att["id"] for att in attachments])
        self.assertEqual(assistant_msg["attachments"], [])
        self.assertEqual(assistant_msg["content"], "我看到了图片")
        self.assertEqual(detail["conversation"]["title"], "帮我看看这两张图")

        # 图片访问接口：登录后 200 返回压缩后的 JPEG；匿名 401；非法 id 404
        upload = await self.client.get(attachments[0]["url"])
        self.assertEqual(upload.status_code, 200)
        self.assertEqual(upload.headers["content-type"], "image/jpeg")
        self.assertEqual(upload.content, (self.upload_dir / f"{attachments[0]['id']}.jpg").read_bytes())
        anonymous = httpx.AsyncClient(transport=self.transport, base_url="http://testserver")
        try:
            self.assertEqual((await anonymous.get(attachments[0]["url"])).status_code, 401)
        finally:
            await anonymous.aclose()
        self.assertEqual((await self.client.get("/api/chat/uploads/not-a-valid-id")).status_code, 404)
        self.assertEqual((await self.client.get("/api/chat/uploads/" + "0" * 32)).status_code, 404)

    async def test_image_only_message_is_allowed_and_titled(self):
        conv = await self._new_conversation()
        fake, calls = self.fake_stream(chunks=["这是一只猫"])
        with patch.object(chat_backend, "stream_upstream_chat", fake):
            response = await self.client.post(
                f"/api/chat/conversations/{conv['id']}/messages",
                data={"content": ""},
                files=[("files", ("cat.png", _png_bytes(64, 64), "image/png"))],
            )
        self.assertEqual(response.status_code, 200, response.text)
        events = _sse_events(response.text)
        self.assertTrue(any(event["type"] == "done" for event in events))
        last = calls[0]["messages"][-1]
        self.assertIsInstance(last["content"], list)
        self.assertTrue(all(part["type"] == "image_url" for part in last["content"]))
        detail = (await self.client.get(f"/api/chat/conversations/{conv['id']}")).json()
        self.assertEqual(detail["conversation"]["title"], "图片对话")
        self.assertEqual(detail["messages"][0]["content"], "")
        self.assertEqual(len(detail["messages"][0]["attachments"]), 1)

    async def test_multipart_validation_errors(self):
        conv = await self._new_conversation()
        url = f"/api/chat/conversations/{conv['id']}/messages"
        empty = await self.client.post(url, data={"content": "   "})
        self.assertEqual(empty.status_code, 400)
        invalid = await self.client.post(
            url, data={"content": "hi"}, files=[("files", ("bad.png", b"not an image", "image/png"))]
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("无效的图片文件", invalid.json()["detail"])
        too_many = await self.client.post(
            url,
            data={"content": "hi"},
            files=[("files", (f"{i}.png", _png_bytes(32, 32), "image/png")) for i in range(5)],
        )
        self.assertEqual(too_many.status_code, 400)
        self.assertIn("最多支持 4 张图片", too_many.json()["detail"])
        # 失败请求不产生附件记录 / 文件
        self.assertEqual(chat_backend.list_conversation_attachments(conv["id"]), {})
        self.assertEqual(chat_backend.list_messages(conv["id"]), [])
        self.assertFalse(self.upload_dir.exists() and any(self.upload_dir.iterdir()))
        # 修改设置后按新上限校验
        await self.client.put("/api/chat/settings", json={"image_max_count": 1})
        too_many = await self.client.post(
            url,
            data={"content": "hi"},
            files=[("files", (f"{i}.png", _png_bytes(32, 32), "image/png")) for i in range(2)],
        )
        self.assertEqual(too_many.status_code, 400)
        self.assertIn("最多支持 1 张图片", too_many.json()["detail"])

    async def test_history_images_only_recent_ones_are_resent(self):
        conv = await self._new_conversation()
        url = f"/api/chat/conversations/{conv['id']}/messages"
        fake, first_calls = self.fake_stream(chunks=["第一轮回答"])
        with patch.object(chat_backend, "stream_upstream_chat", fake):
            first = await self.client.post(
                url, data={"content": "第一张图"},
                files=[("files", ("first.png", _png_bytes(100, 100), "image/png"))],
            )
        self.assertEqual(first.status_code, 200, first.text)
        # 第二轮只允许回发 1 张历史图片，因此第一轮的图片降级为占位文本，第二轮的图片正常发送
        await self.client.put("/api/chat/settings", json={"image_history_count": 1})
        fake2, second_calls = self.fake_stream(chunks=["第二轮回答"])
        with patch.object(chat_backend, "stream_upstream_chat", fake2):
            second = await self.client.post(
                url, data={"content": "第二张图"},
                files=[("files", ("second.png", _png_bytes(100, 100), "image/png"))],
            )
        self.assertEqual(second.status_code, 200, second.text)
        upstream = second_calls[0]["messages"]
        user_messages = [msg for msg in upstream if msg["role"] == "user"]
        self.assertEqual(len(user_messages), 2)
        # 第一轮消息：没有图片真正发送时合并为普通文本（原文 + 占位说明）
        self.assertIsInstance(user_messages[0]["content"], str)
        self.assertIn("第一张图", user_messages[0]["content"])
        self.assertIn("[图片]（图片内容未随本次请求发送）", user_messages[0]["content"])
        self.assertNotIn("data:image", user_messages[0]["content"])
        # 第二轮消息：文本 + 1 张图片
        self.assertEqual(user_messages[1]["content"][0], {"type": "text", "text": "第二张图"})
        self.assertEqual(sum(1 for part in user_messages[1]["content"] if part["type"] == "image_url"), 1)
        # 第一轮历史图片文件仍然保留，可以正常回放
        detail = (await self.client.get(f"/api/chat/conversations/{conv['id']}")).json()
        first_att = detail["messages"][0]["attachments"][0]
        self.assertTrue((self.upload_dir / f"{first_att['id']}.jpg").is_file())
        self.assertEqual((await self.client.get(first_att["url"])).status_code, 200)

    async def test_image_history_count_zero_sends_placeholder_only(self):
        conv = await self._new_conversation()
        await self.client.put("/api/chat/settings", json={"image_history_count": 0})
        fake, calls = self.fake_stream(chunks=["ok"])
        with patch.object(chat_backend, "stream_upstream_chat", fake):
            response = await self.client.post(
                f"/api/chat/conversations/{conv['id']}/messages",
                data={"content": "图"},
                files=[("files", ("a.png", _png_bytes(64, 64), "image/png"))],
            )
        self.assertEqual(response.status_code, 200, response.text)
        last = calls[0]["messages"][-1]
        self.assertIsInstance(last["content"], str)
        self.assertIn("[图片]", last["content"])

    async def test_delete_conversation_removes_attachment_rows_and_files(self):
        conv = await self._new_conversation()
        fake, _calls = self.fake_stream(chunks=["ok"])
        with patch.object(chat_backend, "stream_upstream_chat", fake):
            await self.client.post(
                f"/api/chat/conversations/{conv['id']}/messages",
                data={"content": "hi"},
                files=[("files", ("a.png", _png_bytes(64, 64), "image/png"))],
            )
        attachments = list(chat_backend.list_conversation_attachments(conv["id"]).values())
        self.assertEqual(len(attachments), 1)
        path = self.upload_dir / f"{attachments[0]['id']}.jpg"
        self.assertTrue(path.is_file())
        deleted = await self.client.delete(f"/api/chat/conversations/{conv['id']}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(chat_backend.list_conversation_attachments(conv["id"]), {})
        self.assertFalse(path.exists())
        self.assertEqual((await self.client.get(f"/api/chat/uploads/{attachments[0]['id']}")).status_code, 404)

    async def test_transcript_and_token_estimate_use_image_placeholder(self):
        conv = await self._new_conversation()
        fake, _calls = self.fake_stream(chunks=["ok"])
        with patch.object(chat_backend, "stream_upstream_chat", fake):
            await self.client.post(
                f"/api/chat/conversations/{conv['id']}/messages",
                data={"content": "看图一"},
                files=[("files", ("a.png", _png_bytes(64, 64), "image/png"))],
            )
        rows = chat_backend.hydrate_messages_with_attachments(conv["id"], chat_backend.list_messages(conv["id"]))
        user_row = rows[0]
        self.assertEqual(len(user_row["attachments"]), 1)
        transcript = chat_backend._format_transcript([user_row])
        self.assertIn("看图一", transcript)
        self.assertIn("[图片]", transcript)
        self.assertNotIn("base64", transcript)
        text_only_tokens = chat_backend.estimate_tokens("看图一") + 6
        self.assertGreater(chat_backend.estimate_messages_tokens([user_row]), text_only_tokens + 85)

    async def test_summary_triggers_with_image_tokens(self):
        # 图片 token 计入预算：低预算 + 一张图即可触发滚动摘要；摘要 transcript 只含 [图片] 占位
        conv = await self._new_conversation()
        await self.client.put("/api/chat/settings", json={"context_tokens": 4000, "auto_summary": True, "auto_memory": False})
        chat_backend.add_message(conv["id"], "user", "历史文本" * 600, model="deepseek-flash")
        chat_backend.add_message(conv["id"], "assistant", "历史回答" * 600, model="deepseek-flash")
        complete_calls = []

        async def fake_complete(provider, model_id, messages, **kwargs):
            complete_calls.append(messages)
            return "【摘要】包含图片上下文"

        fake, calls = self.fake_stream(chunks=["好的"])
        with patch.object(chat_backend, "complete_upstream_chat", fake_complete), patch.object(
            chat_backend, "stream_upstream_chat", fake
        ):
            response = await self.client.post(
                f"/api/chat/conversations/{conv['id']}/messages",
                data={"content": "这是新问题"},
                files=[("files", ("a.png", _png_bytes(120, 120), "image/png"))],
            )
        self.assertEqual(response.status_code, 200, response.text)
        events = _sse_events(response.text)
        done = next(event for event in events if event["type"] == "done")
        self.assertTrue(done["summary_updated"])
        self.assertEqual(len(complete_calls), 1)
        self.assertNotIn("base64", complete_calls[0][1]["content"])
        self.assertIn("【摘要】包含图片上下文", calls[0]["messages"][0]["content"])
        # 摘要后保留最近消息仍带图片
        last = calls[0]["messages"][-1]
        self.assertIsInstance(last["content"], list)
        self.assertTrue(any(part["type"] == "image_url" for part in last["content"]))


if __name__ == "__main__":
    import unittest

    unittest.main()
