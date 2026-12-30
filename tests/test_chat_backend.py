import json
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch

import httpx

import app as media_app
import chat_backend


def _sse_events(text: str) -> list[dict]:
    events = []
    for block in str(text or "").split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))
    return events


def _sse_text(events: list[dict]) -> str:
    return "".join("data: " + json.dumps(event, ensure_ascii=False) + "\n\n" for event in events)


class _FakeResponse:
    def __init__(self, status_code: int = 200, payload=None, text: str = ""):
        self.status_code = status_code
        self._payload = payload
        self.text = text if text else json.dumps(payload or {}, ensure_ascii=False)

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class _FakeClient:
    """httpx.Client stand-in for fetch_upstream_models tests."""

    calls: list[dict] = []
    response = _FakeResponse(200, {"data": [{"id": "gpt-4o"}, {"id": "gpt-image-2"}, {"id": "o3-mini"}]})
    error: Exception | None = None

    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url, headers=None):
        _FakeClient.calls.append({"url": url, "headers": headers, "kwargs": self.kwargs})
        if _FakeClient.error is not None:
            raise _FakeClient.error
        return _FakeClient.response


class ChatHelperTests(unittest.TestCase):
    def test_copy_block_instructions_preserve_custom_prompt_and_context(self):
        settings = {"system_prompt": "自定义助手规则"}
        prompt = chat_backend._compose_system_prompt(settings, "正在制作视频", [{"content": "喜欢中文提示词"}])
        self.assertTrue(prompt.startswith("自定义助手规则"))
        self.assertIn("```text", prompt)
        self.assertIn("块内只放成品正文", prompt)
        self.assertIn("优先遵循用户的格式要求", prompt)
        self.assertIn("正在制作视频", prompt)
        self.assertIn("喜欢中文提示词", prompt)
        self.assertEqual(settings["system_prompt"], "自定义助手规则")

    def test_estimate_tokens(self):
        self.assertEqual(chat_backend.estimate_tokens(""), 0)
        self.assertGreater(chat_backend.estimate_tokens("你好世界"), chat_backend.estimate_tokens("hi"))
        self.assertGreater(chat_backend.estimate_messages_tokens([{"content": "a"}, {"content": "b"}]), 0)

    def test_parse_json_string_list_accepts_code_fence(self):
        text = '```json\n["用户偏好中文交流", "用户在做媒体测试工具"]\n```'
        self.assertEqual(
            chat_backend._parse_json_string_list(text),
            ["用户偏好中文交流", "用户在做媒体测试工具"],
        )
        self.assertEqual(chat_backend._parse_json_string_list("[]"), [])
        self.assertEqual(chat_backend._parse_json_string_list("not json"), [])

    def test_events_from_chunk_parses_content_reasoning_usage_and_finish(self):
        chunk = {
            "choices": [
                {
                    "delta": {"content": "你好", "reasoning_content": "思考"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
        }
        events = chat_backend._events_from_chunk(chunk)
        kinds = [event["type"] for event in events]
        self.assertEqual(kinds, ["usage", "reasoning", "delta", "finish"])
        self.assertEqual(events[2]["text"], "你好")
        self.assertEqual(events[0]["prompt_tokens"], 12)

    def test_events_from_full_response(self):
        data = {
            "choices": [{"message": {"content": "完整回答"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 2},
        }
        events = chat_backend._events_from_full_response(data)
        self.assertIn({"type": "delta", "text": "完整回答"}, events)
        self.assertIn({"type": "finish", "reason": "stop"}, events)

    def test_friendly_error_messages(self):
        self.assertIn("API Key", chat_backend._friendly_error(401, "{}"))
        self.assertIn("429", chat_backend._friendly_error(429, '{"error":{"message":"rate"}}'))
        self.assertIn("模型不存在", chat_backend._friendly_error(404, '{"error":{"message":"no model"}}'))
        self.assertIn("detail", chat_backend._friendly_error(400, '{"error":{"message":"detail"}}'))

    def test_url_join(self):
        self.assertEqual(
            chat_backend._chat_completions_url("https://api.deepseek.com"),
            "https://api.deepseek.com/chat/completions",
        )
        self.assertEqual(
            chat_backend._chat_completions_url("https://api.openai.com/v1/"),
            "https://api.openai.com/v1/chat/completions",
        )
        self.assertEqual(chat_backend._models_url("https://api.openai.com/v1"), "https://api.openai.com/v1/models")
        self.assertEqual(
            chat_backend._models_url("https://example.com/v1/chat/completions"),
            "https://example.com/v1/models",
        )


class ChatModelDiscoveryTests(unittest.TestCase):
    def setUp(self):
        chat_backend._MODELS_CACHE.clear()
        _FakeClient.calls = []
        _FakeClient.error = None
        _FakeClient.response = _FakeResponse(200, {"data": [{"id": "gpt-4o"}, {"id": "gpt-image-2"}, {"id": "o3-mini"}]})

    def _read(self, cfg):
        return lambda: {"config": cfg}

    def test_unconfigured_providers_are_reported_without_models(self):
        data = chat_backend.discover_models(self._read({}))
        by_id = {item["id"]: item for item in data["providers"]}
        self.assertEqual(set(by_id), {"deepseek", "gpt"})
        self.assertFalse(by_id["deepseek"]["configured"])
        self.assertEqual(by_id["deepseek"]["baseUrl"], "https://api.deepseek.com")
        self.assertEqual(by_id["gpt"]["baseUrl"], "https://api.openai.com/v1")
        self.assertEqual(by_id["deepseek"]["models"], [])

    def test_manual_models_and_api_key_never_exposed(self):
        cfg = {
            "chatProviders": {
                "deepseek": {"baseUrl": "https://api.deepseek.com/", "apiKey": "sk-secret-key", "models": "deepseek-flash, deepseek-v4-pro"},
            }
        }
        data = chat_backend.discover_models(self._read(cfg))
        serialized = json.dumps(data, ensure_ascii=False)
        self.assertNotIn("sk-secret-key", serialized)
        ds = next(item for item in data["providers"] if item["id"] == "deepseek")
        self.assertTrue(ds["configured"])
        self.assertEqual(ds["models"], ["deepseek-flash", "deepseek-v4-pro"])
        self.assertEqual(ds["baseUrl"], "https://api.deepseek.com")
        self.assertIsNone(ds["error"])

    def test_auto_discovery_fetches_models_and_filters_non_chat_models(self):
        cfg = {"chatProviders": {"gpt": {"baseUrl": "https://api.openai.com/v1", "apiKey": "sk-gpt-key", "models": ""}}}
        with patch.object(chat_backend.httpx, "Client", _FakeClient):
            data = chat_backend.discover_models(self._read(cfg))
            second = chat_backend.discover_models(self._read(cfg))
        gpt = next(item for item in data["providers"] if item["id"] == "gpt")
        self.assertEqual(gpt["models"], ["gpt-4o", "o3-mini"])
        self.assertEqual(len(_FakeClient.calls), 1)  # 第二次命中缓存
        self.assertEqual(_FakeClient.calls[0]["url"], "https://api.openai.com/v1/models")
        self.assertEqual(_FakeClient.calls[0]["headers"]["Authorization"], "Bearer sk-gpt-key")
        self.assertEqual(second["providers"][1]["models"], ["gpt-4o", "o3-mini"])

    def test_auto_discovery_failure_falls_back_to_default_models_and_error(self):
        _FakeClient.response = _FakeResponse(401, {"error": {"message": "bad key"}})
        cfg = {"chatProviders": {"gpt": {"baseUrl": "https://api.openai.com/v1", "apiKey": "sk-bad", "models": ""}}}
        with patch.object(chat_backend.httpx, "Client", _FakeClient):
            data = chat_backend.discover_models(self._read(cfg))
        gpt = next(item for item in data["providers"] if item["id"] == "gpt")
        self.assertIn("API Key", gpt["error"])
        self.assertNotIn("sk-bad", gpt["error"])
        self.assertTrue(gpt["models"])  # 回退默认模型，界面仍可选择

    def test_proxy_from_general_config_is_passed(self):
        cfg = {
            "enableProxy": True,
            "proxyUrl": "http://127.0.0.1:10808",
            "chatProviders": {"gpt": {"baseUrl": "https://api.openai.com/v1", "apiKey": "sk-gpt", "models": ""}},
        }
        with patch.object(chat_backend.httpx, "Client", _FakeClient):
            chat_backend.discover_models(self._read(cfg))
        self.assertEqual(_FakeClient.calls[0]["kwargs"].get("proxy"), "http://127.0.0.1:10808")


class ChatStoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        patcher = patch.object(chat_backend, "CHAT_DB_PATH", Path(directory.name) / "chat.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        chat_backend.init_chat_db()

    def test_conversation_and_message_crud(self):
        conv = chat_backend.create_conversation(provider="deepseek", model="deepseek-flash", title="新对话")
        self.assertEqual(conv["title"], "新对话")
        updated = chat_backend.update_conversation(conv["id"], title="测试会话")
        self.assertEqual(updated["title"], "测试会话")

        user_msg = chat_backend.add_message(conv["id"], "user", "你好", model="deepseek-flash")
        assistant_msg = chat_backend.add_message(
            conv["id"], "assistant", "你好！", reasoning="思考中", model="deepseek-flash",
            prompt_tokens=10, completion_tokens=2, finish_reason="stop",
        )
        messages = chat_backend.list_messages(conv["id"])
        self.assertEqual([m["role"] for m in messages], ["user", "assistant"])
        self.assertEqual(messages[1]["content"], "你好！")
        self.assertEqual(messages[1]["reasoning"], "思考中")
        self.assertEqual(chat_backend.list_messages(conv["id"], after_id=user_msg["id"])[0]["id"], assistant_msg["id"])

        listed = chat_backend.list_conversations()
        self.assertEqual(listed[0]["id"], conv["id"])
        self.assertEqual(listed[0]["message_count"], 2)

        self.assertTrue(chat_backend.delete_conversation(conv["id"]))
        self.assertIsNone(chat_backend.get_conversation(conv["id"]))
        self.assertEqual(chat_backend.list_messages(conv["id"]), [])
        self.assertFalse(chat_backend.delete_conversation(conv["id"]))

    def test_memories_crud(self):
        first = chat_backend.add_memory("用户偏好中文交流")
        second = chat_backend.add_memory("用户在维护 media_tester", source_conversation_id="conv-1")
        self.assertEqual(len(chat_backend.list_memories()), 2)
        disabled = chat_backend.update_memory(first["id"], enabled=False)
        self.assertEqual(disabled["enabled"], 0)
        self.assertEqual([m["id"] for m in chat_backend.list_memories(only_enabled=True)], [second["id"]])
        self.assertTrue(chat_backend.delete_memory(second["id"]))
        self.assertEqual(len(chat_backend.list_memories()), 1)
        with self.assertRaises(ValueError):
            chat_backend.add_memory("   ")

    def test_settings_defaults_and_clamping(self):
        settings = chat_backend.load_chat_settings()
        self.assertTrue(settings["auto_summary"])
        self.assertTrue(settings["auto_memory"])
        self.assertEqual(settings["context_tokens"], 32000)
        saved = chat_backend.save_chat_settings(
            {"context_tokens": 100, "auto_memory": False, "system_prompt": "  你是测试助手  ", "summary_model": "invalid"}
        )
        self.assertEqual(saved["context_tokens"], chat_backend.CONTEXT_TOKENS_MIN)
        self.assertFalse(saved["auto_memory"])
        self.assertEqual(saved["system_prompt"], "你是测试助手")
        self.assertEqual(saved["summary_model"], "")
        saved = chat_backend.save_chat_settings({"context_tokens": 999999, "summary_model": "gpt::gpt-4o-mini"})
        self.assertEqual(saved["context_tokens"], chat_backend.CONTEXT_TOKENS_MAX)
        self.assertEqual(saved["summary_model"], "gpt::gpt-4o-mini")
        self.assertEqual(chat_backend.load_chat_settings()["summary_model"], "gpt::gpt-4o-mini")


class ChatApiTestBase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.config_patch = patch.object(media_app, "CONFIG_DB_PATH", Path(self.directory.name) / "config.db")
        self.chat_patch = patch.object(chat_backend, "CHAT_DB_PATH", Path(self.directory.name) / "chat.db")
        self.uploads_patch = patch.object(chat_backend, "CHAT_UPLOAD_DIR", Path(self.directory.name) / "chat_uploads")
        self.config_patch.start()
        self.chat_patch.start()
        self.uploads_patch.start()
        self.addCleanup(self.config_patch.stop)
        self.addCleanup(self.chat_patch.stop)
        self.addCleanup(self.uploads_patch.stop)
        self.upload_dir = Path(self.directory.name) / "chat_uploads"
        media_app.init_config_db()
        chat_backend.init_chat_db()
        chat_backend._MODELS_CACHE.clear()
        self.write_config(
            {
                "chatProviders": {
                    "deepseek": {"baseUrl": "https://api.deepseek.com", "apiKey": "sk-deepseek-test", "models": "deepseek-flash"},
                    "gpt": {"baseUrl": "https://api.openai.com/v1", "apiKey": "", "models": ""},
                }
            }
        )
        media_app.ensure_auth_config()
        self.cookie = {media_app.SESSION_COOKIE: media_app.create_session_token("admin")}
        self.transport = httpx.ASGITransport(app=media_app.app)
        self.client = httpx.AsyncClient(transport=self.transport, base_url="http://testserver", cookies=self.cookie)

    async def asyncTearDown(self):
        await self.client.aclose()

    def write_config(self, config: dict):
        media_app.write_saved_config({"config": config})

    def fake_stream(self, chunks=None, usage=None, raise_error=None):
        calls = []
        stream_chunks = chunks if chunks is not None else ["你好", "，世界"]
        stream_usage = usage if usage is not None else {"prompt_tokens": 30, "completion_tokens": 5, "total_tokens": 35}

        async def _stream(provider, model_id, messages, *, proxy=None):
            calls.append({"provider": provider, "model": model_id, "messages": messages, "proxy": proxy})
            if raise_error is not None:
                raise raise_error
            for text in stream_chunks:
                yield {"type": "delta", "text": text}
            yield {"type": "usage", **stream_usage}
            yield {"type": "finish", "reason": "stop"}

        return _stream, calls


class ChatApiTests(ChatApiTestBase):
    async def test_login_required(self):
        anonymous = httpx.AsyncClient(transport=self.transport, base_url="http://testserver")
        try:
            response = await anonymous.get("/api/chat/models")
            self.assertEqual(response.status_code, 401)
            response = await anonymous.get("/api/chat/conversations")
            self.assertEqual(response.status_code, 401)
        finally:
            await anonymous.aclose()
        response = await self.client.get("/api/chat/models")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["providers"][0]["models"], ["deepseek-flash"])
        self.assertNotIn("sk-deepseek-test", response.text)

    async def test_conversation_crud_and_title(self):
        response = await self.client.post(
            "/api/chat/conversations", json={"provider": "deepseek", "model": "deepseek-flash"}
        )
        self.assertEqual(response.status_code, 200)
        conv = response.json()["conversation"]
        self.assertEqual(conv["title"], "新对话")
        self.assertEqual(conv["provider"], "deepseek")

        response = await self.client.patch(f"/api/chat/conversations/{conv['id']}", json={"title": "新标题"})
        self.assertEqual(response.json()["conversation"]["title"], "新标题")

        listed = (await self.client.get("/api/chat/conversations")).json()["conversations"]
        self.assertEqual(listed[0]["id"], conv["id"])

        detail = (await self.client.get(f"/api/chat/conversations/{conv['id']}")).json()
        self.assertEqual(detail["conversation"]["title"], "新标题")
        self.assertEqual(detail["messages"], [])

        deleted = await self.client.delete(f"/api/chat/conversations/{conv['id']}")
        self.assertEqual(deleted.status_code, 200)
        missing = await self.client.get(f"/api/chat/conversations/{conv['id']}")
        self.assertEqual(missing.status_code, 404)

        bad = await self.client.post("/api/chat/conversations", json={"provider": "other", "model": "x"})
        self.assertEqual(bad.status_code, 400)

    async def test_send_message_streams_sse_and_persists(self):
        conv = (
            await self.client.post("/api/chat/conversations", json={"provider": "deepseek", "model": "deepseek-flash"})
        ).json()["conversation"]
        fake, calls = self.fake_stream()
        with patch.object(chat_backend, "stream_upstream_chat", fake):
            response = await self.client.post(
                f"/api/chat/conversations/{conv['id']}/messages", json={"content": "你好，请介绍一下自己"}
            )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        self.assertIn("no-cache", response.headers.get("cache-control", ""))
        events = _sse_events(response.text)
        types = [event["type"] for event in events]
        self.assertEqual(types[0], "meta")
        self.assertEqual(types.count("delta"), 2)
        self.assertEqual(types[-1], "done")
        joined = "".join(event.get("text", "") for event in events if event["type"] == "delta")
        self.assertEqual(joined, "你好，世界")
        done = next(event for event in events if event["type"] == "done")
        self.assertEqual(done["usage"]["prompt_tokens"], 30)
        self.assertEqual(done["finish_reason"], "stop")
        self.assertEqual(done["conversation"]["title"], "你好，请介绍一下自己")

        # 上游请求体：system prompt + 用户消息
        self.assertEqual(len(calls), 1)
        upstream = calls[0]["messages"]
        self.assertEqual(upstream[0]["role"], "system")
        self.assertIn("AI 助手", upstream[0]["content"])
        self.assertEqual(upstream[-1], {"role": "user", "content": "你好，请介绍一下自己"})
        self.assertEqual(calls[0]["model"], "deepseek-flash")
        self.assertEqual(calls[0]["provider"]["apiKey"], "sk-deepseek-test")

        # 数据库持久化
        stored = chat_backend.list_messages(conv["id"])
        self.assertEqual([m["role"] for m in stored], ["user", "assistant"])
        self.assertEqual(stored[1]["content"], "你好，世界")
        self.assertEqual(stored[1]["prompt_tokens"], 30)
        self.assertEqual(stored[1]["completion_tokens"], 5)
        self.assertEqual(stored[1]["finish_reason"], "stop")
        self.assertIsNone(stored[1]["error"])
        self.assertEqual(stored[1]["model"], "deepseek-flash")

        # 第二轮：历史消息传入上游
        fake2, calls2 = self.fake_stream(chunks=["第二轮"])
        with patch.object(chat_backend, "stream_upstream_chat", fake2):
            response2 = await self.client.post(
                f"/api/chat/conversations/{conv['id']}/messages", json={"content": "第二轮问题"}
            )
        self.assertEqual(response2.status_code, 200)
        upstream2 = calls2[0]["messages"]
        self.assertEqual(
            [(m["role"], m["content"]) for m in upstream2[1:]],
            [("user", "你好，请介绍一下自己"), ("assistant", "你好，世界"), ("user", "第二轮问题")],
        )

    async def test_send_message_with_explicit_model_overrides_conversation(self):
        conv = (
            await self.client.post("/api/chat/conversations", json={"provider": "deepseek", "model": "deepseek-flash"})
        ).json()["conversation"]
        self.write_config(
            {
                "chatProviders": {
                    "deepseek": {"baseUrl": "https://api.deepseek.com", "apiKey": "sk-deepseek-test", "models": "deepseek-flash"},
                    "gpt": {"baseUrl": "https://api.openai.com/v1", "apiKey": "sk-gpt-test", "models": "gpt-4o-mini"},
                }
            }
        )
        fake, calls = self.fake_stream(chunks=["ok"])
        with patch.object(chat_backend, "stream_upstream_chat", fake):
            response = await self.client.post(
                f"/api/chat/conversations/{conv['id']}/messages",
                json={"content": "hello", "provider": "gpt", "model": "gpt-4o-mini"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(calls[0]["model"], "gpt-4o-mini")
        self.assertEqual(calls[0]["provider"]["baseUrl"], "https://api.openai.com/v1")
        detail = (await self.client.get(f"/api/chat/conversations/{conv['id']}")).json()
        self.assertEqual(detail["conversation"]["provider"], "gpt")
        self.assertEqual(detail["conversation"]["model"], "gpt-4o-mini")

    async def test_unconfigured_provider_returns_400(self):
        conv = (
            await self.client.post("/api/chat/conversations", json={"provider": "gpt", "model": "gpt-4o"})
        ).json()["conversation"]
        response = await self.client.post(f"/api/chat/conversations/{conv['id']}/messages", json={"content": "hi"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("API Key", response.json()["detail"])
        self.assertEqual(chat_backend.list_messages(conv["id"]), [])

    async def test_upstream_error_is_streamed_as_safe_error_event(self):
        conv = (
            await self.client.post("/api/chat/conversations", json={"provider": "deepseek", "model": "deepseek-flash"})
        ).json()["conversation"]
        fake, _calls = self.fake_stream(
            raise_error=chat_backend.ChatUpstreamError("上游请求过于频繁或额度不足（HTTP 429），请稍后重试", 429)
        )
        with patch.object(chat_backend, "stream_upstream_chat", fake):
            response = await self.client.post(f"/api/chat/conversations/{conv['id']}/messages", json={"content": "hi"})
        self.assertEqual(response.status_code, 200)
        events = _sse_events(response.text)
        error_event = next(event for event in events if event["type"] == "error")
        self.assertIn("429", error_event["message"])
        self.assertNotIn("sk-deepseek-test", response.text)
        stored = chat_backend.list_messages(conv["id"])
        self.assertEqual([m["role"] for m in stored], ["user", "assistant"])
        self.assertEqual(stored[1]["content"], "")
        self.assertEqual(stored[1]["finish_reason"], "error")
        self.assertIn("429", stored[1]["error"])

    async def test_validation_errors(self):
        conv = (
            await self.client.post("/api/chat/conversations", json={"provider": "deepseek", "model": "deepseek-flash"})
        ).json()["conversation"]
        empty = await self.client.post(f"/api/chat/conversations/{conv['id']}/messages", json={"content": "   "})
        self.assertEqual(empty.status_code, 400)
        missing = await self.client.post("/api/chat/conversations/not-exist/messages", json={"content": "hi"})
        self.assertEqual(missing.status_code, 404)
        too_long = await self.client.post(
            f"/api/chat/conversations/{conv['id']}/messages", json={"content": "x" * 20001}
        )
        self.assertEqual(too_long.status_code, 400)

    async def test_memories_and_settings_endpoints(self):
        created = (await self.client.post("/api/chat/memories", json={"content": "用户喜欢简洁回答"})).json()["memory"]
        self.assertEqual(created["enabled"], 1)
        listed = (await self.client.get("/api/chat/memories")).json()["memories"]
        self.assertEqual(len(listed), 1)
        toggled = (await self.client.patch(f"/api/chat/memories/{created['id']}", json={"enabled": False})).json()
        self.assertEqual(toggled["memory"]["enabled"], 0)
        self.assertEqual((await self.client.delete(f"/api/chat/memories/{created['id']}")).status_code, 200)
        self.assertEqual((await self.client.delete(f"/api/chat/memories/{created['id']}")).status_code, 404)
        self.assertEqual((await self.client.post("/api/chat/memories", json={"content": " "})).status_code, 400)

        settings = (await self.client.get("/api/chat/settings")).json()["settings"]
        self.assertEqual(settings["context_tokens"], 32000)
        self.assertTrue(settings["auto_summary"])
        saved = (
            await self.client.put(
                "/api/chat/settings",
                json={"system_prompt": "自定义系统提示词", "auto_memory": False, "context_tokens": 12000},
            )
        ).json()["settings"]
        self.assertEqual(saved["system_prompt"], "自定义系统提示词")
        self.assertFalse(saved["auto_memory"])
        self.assertEqual(saved["context_tokens"], 12000)

        # 系统提示词与长期记忆会注入上游 system message
        await self.client.post("/api/chat/memories", json={"content": "用户偏好中文回答"})
        conv = (
            await self.client.post("/api/chat/conversations", json={"provider": "deepseek", "model": "deepseek-flash"})
        ).json()["conversation"]
        fake, calls = self.fake_stream(chunks=["ok"])
        with patch.object(chat_backend, "stream_upstream_chat", fake):
            await self.client.post(f"/api/chat/conversations/{conv['id']}/messages", json={"content": "hi"})
        system_prompt = calls[0]["messages"][0]["content"]
        self.assertIn("自定义系统提示词", system_prompt)
        self.assertIn("用户偏好中文回答", system_prompt)


class ChatSummaryMemoryTests(ChatApiTestBase):
    async def _long_conversation(self, length: int = 1200):
        self.write_config(
            {
                "chatProviders": {
                    "deepseek": {"baseUrl": "https://api.deepseek.com", "apiKey": "sk-deepseek-test", "models": "deepseek-flash"},
                    "gpt": {"baseUrl": "https://api.openai.com/v1", "apiKey": "sk-gpt-test", "models": "gpt-4o-mini"},
                }
            }
        )
        await self.client.put(
            "/api/chat/settings",
            json={"context_tokens": 4000, "auto_summary": True, "auto_memory": True},
        )
        conv = (
            await self.client.post("/api/chat/conversations", json={"provider": "deepseek", "model": "deepseek-flash"})
        ).json()["conversation"]
        old_messages = []
        for index in range(4):
            role = "user" if index % 2 == 0 else "assistant"
            text = f"第{index + 1}段：" + ("历史内容" * (length // 4))
            old_messages.append(chat_backend.add_message(conv["id"], role, text, model="deepseek-flash"))
        return conv, old_messages

    async def test_long_conversation_is_summarized_and_memories_extracted(self):
        conv, old_messages = await self._long_conversation()
        complete_calls = []
        responses = iter(
            [
                "【摘要】用户在前面的对话中讨论了媒体测试工具的长对话方案。",
                '```json\n["用户偏好中文交流", "用户在维护 media_tester"]\n```',
            ]
        )

        async def fake_complete(provider, model_id, messages, **kwargs):
            complete_calls.append({"provider": provider, "model": model_id, "messages": messages, "kwargs": kwargs})
            return next(responses)

        fake, calls = self.fake_stream(chunks=["好的，我来总结。"])
        with patch.object(chat_backend, "complete_upstream_chat", fake_complete), patch.object(
            chat_backend, "stream_upstream_chat", fake
        ):
            response = await self.client.post(
                f"/api/chat/conversations/{conv['id']}/messages", json={"content": "请总结一下我们之前的讨论"}
            )
        self.assertEqual(response.status_code, 200)
        events = _sse_events(response.text)
        meta_events = [event for event in events if event["type"] == "meta"]
        self.assertTrue(any(event.get("summary_updated") for event in meta_events))
        done = next(event for event in events if event["type"] == "done")
        self.assertTrue(done["summary_updated"])
        self.assertEqual(done["memories_added"], 2)

        # 摘要 / 记忆提炼：使用了另一个已配置的 provider（gpt / gpt-4o-mini），并把旧摘要 + 新增对话发给模型
        self.assertEqual(len(complete_calls), 2)
        for call in complete_calls:
            self.assertEqual(call["provider"]["id"], "gpt")
            self.assertEqual(call["model"], "gpt-4o-mini")
        self.assertIn("滚动摘要", complete_calls[0]["messages"][0]["content"])
        self.assertIn("历史内容", complete_calls[0]["messages"][1]["content"])

        # 会话摘要与记忆已持久化
        stored_conv = chat_backend.get_conversation(conv["id"])
        self.assertEqual(stored_conv["summary"], "【摘要】用户在前面的对话中讨论了媒体测试工具的长对话方案。")
        self.assertEqual(stored_conv["summary_message_id"], old_messages[2]["id"])
        memories = chat_backend.list_memories()
        self.assertEqual({m["content"] for m in memories}, {"用户偏好中文交流", "用户在维护 media_tester"})

        # 上游只收到 system + 摘要后保留的最近消息 + 本轮用户消息；记忆与摘要注入 system
        upstream = calls[0]["messages"]
        self.assertEqual(upstream[0]["role"], "system")
        self.assertIn("【摘要】用户在前面的对话中讨论了媒体测试工具的长对话方案。", upstream[0]["content"])
        self.assertIn("用户偏好中文交流", upstream[0]["content"])
        self.assertEqual(upstream[-1], {"role": "user", "content": "请总结一下我们之前的讨论"})
        self.assertLess(len(upstream), 6)

        # 原始消息全部保留，加上本轮 user + assistant
        all_messages = chat_backend.list_messages(conv["id"])
        self.assertEqual(len(all_messages), 6)
        self.assertEqual([m["role"] for m in all_messages[-2:]], ["user", "assistant"])

        # 第二轮：已摘要的旧消息不再重复发给上游，新消息在摘要之后继续累积
        complete_calls.clear()
        fake2, calls2 = self.fake_stream(chunks=["继续"])
        with patch.object(chat_backend, "complete_upstream_chat", fake_complete), patch.object(
            chat_backend, "stream_upstream_chat", fake2
        ):
            response2 = await self.client.post(
                f"/api/chat/conversations/{conv['id']}/messages", json={"content": "继续"}
            )
        self.assertEqual(response2.status_code, 200)
        self.assertEqual(complete_calls, [])
        upstream2 = calls2[0]["messages"]
        self.assertIn("【摘要】用户在前面的对话中讨论了媒体测试工具的长对话方案。", upstream2[0]["content"])
        self.assertEqual(
            [m["content"] for m in upstream2[1:]],
            [old_messages[3]["content"], "请总结一下我们之前的讨论", "好的，我来总结。", "继续"],
        )

    async def test_auto_summary_disabled_skips_compression(self):
        self.write_config(
            {
                "chatProviders": {
                    "deepseek": {"baseUrl": "https://api.deepseek.com", "apiKey": "sk-deepseek-test", "models": "deepseek-flash"},
                }
            }
        )
        await self.client.put("/api/chat/settings", json={"context_tokens": 4000, "auto_summary": False})
        conv = (
            await self.client.post("/api/chat/conversations", json={"provider": "deepseek", "model": "deepseek-flash"})
        ).json()["conversation"]
        for index in range(4):
            chat_backend.add_message(conv["id"], "user" if index % 2 == 0 else "assistant", "历史内容" * 300, model="deepseek-flash")
        complete_called = []

        async def fake_complete(*args, **kwargs):
            complete_called.append(True)
            return "不应被调用"

        fake, calls = self.fake_stream(chunks=["ok"])
        with patch.object(chat_backend, "complete_upstream_chat", fake_complete), patch.object(
            chat_backend, "stream_upstream_chat", fake
        ):
            response = await self.client.post(f"/api/chat/conversations/{conv['id']}/messages", json={"content": "继续"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(complete_called, [])
        self.assertEqual(len(calls[0]["messages"]), 1 + 4 + 1)
        self.assertEqual(chat_backend.get_conversation(conv["id"])["summary"], "")

    async def test_summary_failure_falls_back_to_recent_messages(self):
        conv, old_messages = await self._long_conversation()

        async def broken_complete(*args, **kwargs):
            raise chat_backend.ChatUpstreamError("上游响应超时", 504)

        fake, calls = self.fake_stream(chunks=["依然可以回答"])
        with patch.object(chat_backend, "complete_upstream_chat", broken_complete), patch.object(
            chat_backend, "stream_upstream_chat", fake
        ):
            response = await self.client.post(f"/api/chat/conversations/{conv['id']}/messages", json={"content": "问题"})
        self.assertEqual(response.status_code, 200)
        events = _sse_events(response.text)
        self.assertTrue(any(event["type"] == "delta" and event["text"] == "依然可以回答" for event in events))
        # 摘要失败：不写 summary，只发送最近保留的消息
        self.assertEqual(chat_backend.get_conversation(conv["id"])["summary"], "")
        upstream = calls[0]["messages"]
        self.assertEqual(upstream[-1], {"role": "user", "content": "问题"})
        self.assertLess(len(upstream), 6)
        self.assertEqual(len(chat_backend.list_messages(conv["id"])), 6)

    async def test_summary_model_defaults_to_configured_other_provider(self):
        self.write_config(
            {
                "chatProviders": {
                    "deepseek": {"baseUrl": "https://api.deepseek.com", "apiKey": "sk-deepseek-test", "models": "deepseek-flash"},
                }
            }
        )
        cfg = {"chatProviders": {"deepseek": {"baseUrl": "https://api.deepseek.com", "apiKey": "sk-deepseek-test", "models": "deepseek-flash"}}}
        provider = chat_backend._provider_config(cfg, "deepseek")
        settings = chat_backend.load_chat_settings()
        resolved_provider, resolved_model = chat_backend._resolve_summary_model(cfg, settings, provider, "deepseek-flash")
        self.assertEqual((resolved_provider["id"], resolved_model), ("deepseek", "deepseek-flash"))
        chat_backend.save_chat_settings({"summary_model": "gpt::gpt-4o-mini"})
        cfg["chatProviders"]["gpt"] = {"baseUrl": "https://api.openai.com/v1", "apiKey": "sk-gpt-test", "models": "gpt-4o-mini"}
        resolved_provider, resolved_model = chat_backend._resolve_summary_model(
            cfg, chat_backend.load_chat_settings(), provider, "deepseek-flash"
        )
        self.assertEqual((resolved_provider["id"], resolved_model), ("gpt", "gpt-4o-mini"))


if __name__ == "__main__":
    unittest.main()
