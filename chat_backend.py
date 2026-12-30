"""LLM 对话后端：OpenAI 兼容流式转发 + SQLite 会话 / 滚动摘要 / 长期记忆。

- 模型提供方配置来自系统设置（config.db 中的 config.chatProviders，支持 deepseek / gpt）：
    {"deepseek": {"baseUrl": "...", "apiKey": "...", "models": "m1,m2"},
     "gpt":      {"baseUrl": "...", "apiKey": "...", "models": "m1,m2"}}
  models 留空时自动请求 {baseUrl}/models 获取模型列表，API Key 只在本模块内使用，不返回给前端。
- 会话数据保存在 data/chat.db（与 config.db 分开）：
    chat_conversations / chat_messages / chat_memories / chat_settings
- 长对话：完整消息永远保留在 chat_messages；发给模型前若上下文超过预算阈值，把较早消息
  连同旧摘要合并成新的滚动摘要（summary + summary_message_id），原始消息不删除。
- 长期记忆：压缩历史时可选提炼跨会话仍有用的稳定事实写入 chat_memories，也可手动增删；
  每次对话把启用的记忆注入 system prompt。
"""

from __future__ import annotations

import asyncio
import base64
from functools import lru_cache
import r2_storage as r2
import hashlib
import io
import json
import logging
import math
import re
import sqlite3
import time
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Optional

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse

logger = logging.getLogger("media_tester.chat")

DATA_DIR = Path(__file__).resolve().parent / "data"
CHAT_DB_PATH = DATA_DIR / "chat.db"
CHAT_UPLOAD_DIR = DATA_DIR / "chat_uploads"

PROVIDER_DEFS: tuple[dict[str, Any], ...] = (
    {
        "id": "deepseek",
        "label": "DeepSeek",
        "default_base_url": "https://api.deepseek.com",
        "default_models": ("deepseek-chat", "deepseek-reasoner"),
    },
    {
        "id": "gpt",
        "label": "GPT",
        "default_base_url": "https://api.openai.com/v1",
        "default_models": ("gpt-4o", "gpt-4o-mini"),
    },
)
PROVIDER_BY_ID: dict[str, dict[str, Any]] = {item["id"]: item for item in PROVIDER_DEFS}

DEFAULT_CHAT_SETTINGS: dict[str, Any] = {
    "system_prompt": "你是嵌入在“媒体测试工具”中的 AI 助手，回答准确、简洁、友好，必要时使用 Markdown。",
    "auto_summary": True,
    "auto_memory": True,
    "summary_model": "",
    "context_tokens": 32000,
    # 图片消息：服务端压缩参数与历史图片回发上限
    "image_max_side": 1568,
    "image_quality": 85,
    "image_max_count": 4,
    "image_history_count": 6,
}
CONTEXT_TOKENS_MIN = 4000
CONTEXT_TOKENS_MAX = 200000
IMAGE_MAX_SIDE_MIN = 512
IMAGE_MAX_SIDE_MAX = 2048
IMAGE_QUALITY_MIN = 60
IMAGE_QUALITY_MAX = 95
IMAGE_MAX_COUNT_MAX = 8
IMAGE_HISTORY_COUNT_MAX = 20
SUMMARY_TRIGGER_RATIO = 0.72
SUMMARY_KEEP_RATIO = 0.42
MAX_MEMORY_ITEMS = 60
MAX_MESSAGE_CHARS = 20000

# 图片消息压缩 / 存储 / 历史回发限制
MAX_IMAGE_ORIGINAL_BYTES = 20 * 1024 * 1024
MAX_TOTAL_ORIGINAL_BYTES = 50 * 1024 * 1024
IMAGE_MAX_PIXELS = 50_000_000
IMAGE_TARGET_MAX_BYTES = 600 * 1024
IMAGE_KEEP_ORIGINAL_BYTES = 150 * 1024
MAX_HISTORY_IMAGE_BYTES = 4 * 1024 * 1024
_ATTACHMENT_ID_RE = re.compile(r"^[0-9a-f]{32}$")

# 从上游 /models 拉取模型时剔除明显不是聊天用途的模型
_NON_CHAT_MODEL_TOKENS = (
    "image",
    "embed",
    "tts",
    "whisper",
    "audio",
    "realtime",
    "dall",
    "moderation",
    "rerank",
    "transcribe",
    "speech",
    "codex-auto-review",
)

_MODELS_CACHE: dict[str, tuple[float, list[str]]] = {}
MODELS_CACHE_TTL_SECONDS = 300.0


class ChatUpstreamError(Exception):
    """上游模型接口调用失败（消息已转成对用户友好的中文说明，不包含密钥）。"""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------------------
# SQLite
# ---------------------------------------------------------------------------
_SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    summary_message_id INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_creations (
    id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, message_id INTEGER NOT NULL,
    kind TEXT NOT NULL, params TEXT NOT NULL, task_id TEXT UNIQUE, claimed_at REAL,
    slot INTEGER NOT NULL DEFAULT 1 CHECK(slot BETWEEN 1 AND 10), UNIQUE(message_id,slot)
);
CREATE INDEX IF NOT EXISTS creation_history ON chat_creations(conversation_id, message_id);
CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    reasoning TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    finish_reason TEXT,
    error TEXT,
    attachments TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_messages_conv ON chat_messages(conversation_id, id);
CREATE TABLE IF NOT EXISTS chat_attachments (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    message_id INTEGER,
    filename TEXT NOT NULL DEFAULT '',
    mime TEXT NOT NULL DEFAULT 'image/jpeg',
    width INTEGER,
    height INTEGER,
    size_bytes INTEGER,
    original_size INTEGER,
    original_mime TEXT NOT NULL DEFAULT '',
    est_tokens INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_attachments_conv ON chat_attachments(conversation_id);
CREATE TABLE IF NOT EXISTS chat_memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    source_conversation_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _db() -> sqlite3.Connection:
    CHAT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(CHAT_DB_PATH), timeout=20)
    conn.row_factory = sqlite3.Row
    return conn


def init_chat_db() -> None:
    CHAT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(_db()) as conn:
        with conn:
            conn.executescript(_SCHEMA)
            columns = {r['name'] for r in conn.execute('PRAGMA table_info(chat_attachments)')}
            for name in ('gallery_task_id', 'gallery_preview', 'gallery_key', 'gallery_url'):
                if name not in columns:
                    conn.execute(f'ALTER TABLE chat_attachments ADD COLUMN {name} TEXT')
            if 'slot' not in {r['name'] for r in conn.execute('PRAGMA table_info(chat_creations)')}:
                # Rebuild the original UNIQUE(message_id) table atomically, retaining card order.
                conn.execute('BEGIN IMMEDIATE')
                conn.execute('ALTER TABLE chat_creations RENAME TO single_creations')
                start = _SCHEMA.index('CREATE TABLE IF NOT EXISTS chat_creations')
                conn.execute(_SCHEMA[start:_SCHEMA.index(';', start)])
                conn.execute('''INSERT INTO chat_creations(rowid,id,conversation_id,message_id,kind,params,task_id,claimed_at)
                                SELECT rowid,id,conversation_id,message_id,kind,params,task_id,claimed_at FROM single_creations''')
                conn.execute('DROP TABLE single_creations')
                conn.execute('CREATE INDEX creation_history ON chat_creations(conversation_id,message_id)')
            # 兼容旧库：补充 chat_messages.attachments 列
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(chat_messages)").fetchall()}
            if "attachments" not in columns:
                conn.execute("ALTER TABLE chat_messages ADD COLUMN attachments TEXT NOT NULL DEFAULT ''")


def _row_dict(row: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
    return dict(row) if row is not None else None


def create_conversation(*, provider: str = "", model: str = "", title: str = "") -> dict[str, Any]:
    conv_id = uuid.uuid4().hex
    now = _now()
    with closing(_db()) as conn:
        with conn:
            conn.execute(
                "INSERT INTO chat_conversations (id, title, provider, model, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (conv_id, title or "新对话", provider or "", model or "", now, now),
            )
    return get_conversation(conv_id) or {}


def get_conversation(conv_id: str) -> Optional[dict[str, Any]]:
    with closing(_db()) as conn:
        row = conn.execute("SELECT * FROM chat_conversations WHERE id = ?", (conv_id,)).fetchone()
    return _row_dict(row)


def list_conversations(limit: int = 100) -> list[dict[str, Any]]:
    limit = max(1, min(500, int(limit or 100)))
    with closing(_db()) as conn:
        rows = conn.execute(
            """
            SELECT c.*, (SELECT COUNT(*) FROM chat_messages m WHERE m.conversation_id = c.id) AS message_count
            FROM chat_conversations c
            ORDER BY c.updated_at DESC, c.rowid DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


_ALLOWED_CONV_FIELDS = {"title", "provider", "model", "summary", "summary_message_id", "updated_at"}


def update_conversation(conv_id: str, **fields: Any) -> Optional[dict[str, Any]]:
    updates = {k: v for k, v in fields.items() if k in _ALLOWED_CONV_FIELDS}
    if not updates:
        return get_conversation(conv_id)
    if "updated_at" not in updates:
        updates["updated_at"] = _now()
    assignments = ", ".join(f"{key} = ?" for key in updates)
    values = list(updates.values()) + [conv_id]
    with closing(_db()) as conn:
        with conn:
            conn.execute(f"UPDATE chat_conversations SET {assignments} WHERE id = ?", values)
    return get_conversation(conv_id)


def delete_conversation(conv_id: str) -> bool:
    with closing(_db()) as conn:
        attachment_ids = [
            row["id"] for row in conn.execute("SELECT id FROM chat_attachments WHERE conversation_id = ?", (conv_id,)).fetchall()
        ]
        with conn:
            cur = conn.execute("DELETE FROM chat_conversations WHERE id = ?", (conv_id,))
            conn.execute("DELETE FROM chat_messages WHERE conversation_id = ?", (conv_id,))
            conn.execute("DELETE FROM chat_creations WHERE conversation_id = ?", (conv_id,))
            conn.execute("DELETE FROM chat_attachments WHERE conversation_id = ?", (conv_id,))
            deleted = bool(cur.rowcount)
    if deleted:
        for attachment_id in attachment_ids:
            try:
                attachment_file_path(attachment_id).unlink(missing_ok=True)
                attachment_file_path(attachment_id).with_suffix('.original').unlink(missing_ok=True)
            except OSError:
                logger.warning("failed to remove chat attachment file id=%s", attachment_id, exc_info=True)
    return deleted


def add_message(
    conv_id: str,
    role: str,
    content: str = "",
    *,
    reasoning: str = "",
    model: str = "",
    prompt_tokens: Optional[int] = None,
    completion_tokens: Optional[int] = None,
    finish_reason: Optional[str] = None,
    error: Optional[str] = None,
    attachments: Optional[list[str]] = None,
) -> dict[str, Any]:
    now = _now()
    attachment_ids = [str(item) for item in (attachments or []) if str(item or "").strip()]
    attachments_json = json.dumps(attachment_ids, ensure_ascii=False) if attachment_ids else ""
    with closing(_db()) as conn:
        with conn:
            cur = conn.execute(
                "INSERT INTO chat_messages (conversation_id, role, content, reasoning, model, "
                "prompt_tokens, completion_tokens, finish_reason, error, attachments, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    conv_id,
                    role,
                    content or "",
                    reasoning or "",
                    model or "",
                    prompt_tokens,
                    completion_tokens,
                    finish_reason,
                    error,
                    attachments_json,
                    now,
                ),
            )
            message_id = int(cur.lastrowid)
            conn.execute("UPDATE chat_conversations SET updated_at = ? WHERE id = ?", (now, conv_id))
            row = conn.execute("SELECT * FROM chat_messages WHERE id = ?", (message_id,)).fetchone()
    return dict(row) if row is not None else {}


def list_messages(conv_id: str, after_id: int = 0, limit: int = 2000) -> list[dict[str, Any]]:
    with closing(_db()) as conn:
        rows = conn.execute(
            "SELECT * FROM chat_messages WHERE conversation_id = ? AND id > ? ORDER BY id ASC LIMIT ?",
            (conv_id, int(after_id or 0), int(limit)),
        ).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# 对话图片附件（压缩 / 存储 / 查询）
# ---------------------------------------------------------------------------
def compress_chat_image(
    data: bytes,
    filename: str = "",
    *,
    max_side: int = 1568,
    quality: int = 85,
) -> dict[str, Any]:
    """把用户上传的图片压缩成适合发给大模型的 JPEG。

    - 校验真实图片格式（Pillow 解码，不信任扩展名 / 声明 MIME），拦截超大像素与超大文件；
    - EXIF 方向校正、动图只取第一帧、透明通道铺白底、转 RGB；
    - 等比缩放到长边 <= max_side（不放大）；已是小尺寸 JPEG 时保留原字节；
    - 超过 IMAGE_TARGET_MAX_BYTES 时逐步降质量 / 缩尺寸，直到满足或尝试结束。
    """
    from PIL import Image, ImageOps, UnidentifiedImageError

    del filename
    raw = bytes(data or b"")
    if not raw:
        raise ValueError("图片内容为空")
    if len(raw) > MAX_IMAGE_ORIGINAL_BYTES:
        raise ValueError("单张图片不能超过 20 MB")
    previous_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = IMAGE_MAX_PIXELS
    try:
        try:
            image = Image.open(io.BytesIO(raw))
            image.seek(0)
            image.load()
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ValueError("无效的图片文件（仅支持 JPG / PNG / WebP / GIF / BMP）") from exc
        pil_format = str(getattr(image, "format", "") or "").upper()
        format_mimes = {
            "JPEG": "image/jpeg",
            "PNG": "image/png",
            "WEBP": "image/webp",
            "GIF": "image/gif",
            "BMP": "image/bmp",
        }
        if pil_format not in format_mimes:
            raise ValueError("仅支持 JPG / PNG / WebP / GIF / BMP 图片")
        original_mime = format_mimes[pil_format]
        raw_orientation = 1
        try:
            raw_orientation = int(image.getexif().get(274, 1) or 1)
        except Exception:  # noqa: BLE001
            raw_orientation = 1
        try:
            image.seek(0)
        except (EOFError, AttributeError):
            pass
        try:
            image = ImageOps.exif_transpose(image)
        except Exception:  # noqa: BLE001
            pass
        width, height = image.size
        if width <= 0 or height <= 0:
            raise ValueError("无效的图片尺寸")
        side = max(IMAGE_MAX_SIDE_MIN, min(IMAGE_MAX_SIDE_MAX, int(max_side)))
        base_quality = max(IMAGE_QUALITY_MIN, min(IMAGE_QUALITY_MAX, int(quality)))

        if (
            pil_format == "JPEG"
            and raw_orientation in (0, 1)
            and max(width, height) <= side
            and len(raw) <= min(IMAGE_TARGET_MAX_BYTES, IMAGE_KEEP_ORIGINAL_BYTES)
        ):
            return {
                "bytes": raw,
                "mime": "image/jpeg",
                "width": width,
                "height": height,
                "size_bytes": len(raw),
                "original_size": len(raw),
                "original_mime": original_mime,
                "est_tokens": estimate_image_tokens(width, height),
            }

        def encode(target_side: int, target_quality: int) -> tuple[bytes, int, int]:
            frame = image
            w, h = frame.size
            if max(w, h) > target_side:
                scale = target_side / float(max(w, h))
                frame = frame.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
            if frame.mode in ("RGBA", "LA") or (frame.mode == "P" and "transparency" in frame.info):
                rgba = frame.convert("RGBA")
                background = Image.new("RGB", rgba.size, (255, 255, 255))
                background.paste(rgba, mask=rgba.split()[-1])
                frame = background
            elif frame.mode != "RGB":
                frame = frame.convert("RGB")
            buffer = io.BytesIO()
            frame.save(buffer, format="JPEG", quality=target_quality, optimize=True, progressive=True)
            return buffer.getvalue(), frame.size[0], frame.size[1]

        attempts: list[tuple[int, int]] = [
            (side, base_quality),
            (side, max(IMAGE_QUALITY_MIN, base_quality - 10)),
            (side, max(IMAGE_QUALITY_MIN, min(65, base_quality))),
        ]
        for factor in (0.85, 0.75, 0.65):
            smaller = max(256, int(side * factor))
            attempts.append((smaller, max(IMAGE_QUALITY_MIN, min(75, base_quality))))
            attempts.append((smaller, max(IMAGE_QUALITY_MIN, min(65, base_quality))))

        payload = b""
        out_width, out_height = width, height
        for target_side, target_quality in attempts:
            payload, out_width, out_height = encode(target_side, target_quality)
            if len(payload) <= IMAGE_TARGET_MAX_BYTES:
                break
        return {
            "bytes": payload,
            "mime": "image/jpeg",
            "width": out_width,
            "height": out_height,
            "size_bytes": len(payload),
            "original_size": len(raw),
            "original_mime": original_mime,
            "est_tokens": estimate_image_tokens(out_width, out_height),
        }
    finally:
        Image.MAX_IMAGE_PIXELS = previous_limit


def estimate_image_tokens(width: int, height: int) -> int:
    """按 768px 分块粗略估算单张图片占用的大模型 token。"""
    w = max(1, int(width or 0))
    h = max(1, int(height or 0))
    tiles = max(1, math.ceil(w / 768)) * max(1, math.ceil(h / 768))
    return 85 + 170 * tiles


def attachment_file_path(attachment_id: str) -> Path:
    safe_id = str(attachment_id or "").strip()
    if not _ATTACHMENT_ID_RE.match(safe_id):
        raise ValueError("invalid attachment id")
    return CHAT_UPLOAD_DIR / f"{safe_id}.jpg"


def _attachment_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "url": row.get('gallery_preview') or f"/api/chat/uploads/{row['id']}",
        "name": row.get("filename") or "image.jpg",
        "mime": row.get("mime") or "image/jpeg",
        "width": row.get("width"),
        "height": row.get("height"),
        "size_bytes": row.get("size_bytes"),
        "original_size": row.get("original_size"),
        "est_tokens": row.get("est_tokens"),
    }


def get_attachment(attachment_id: str) -> Optional[dict[str, Any]]:
    if not _ATTACHMENT_ID_RE.match(str(attachment_id or "").strip()):
        return None
    with closing(_db()) as conn:
        row = conn.execute("SELECT * FROM chat_attachments WHERE id = ?", (attachment_id,)).fetchone()
    return _row_dict(row)


def list_conversation_attachments(conv_id: str) -> dict[str, dict[str, Any]]:
    with closing(_db()) as conn:
        rows = conn.execute("SELECT * FROM chat_attachments WHERE conversation_id = ?", (conv_id,)).fetchall()
    return {row["id"]: dict(row) for row in rows}


def store_message_attachments(
    conv_id: str,
    items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """把已压缩的图片写入 data/chat_uploads/{id}.jpg 并记录 chat_attachments（message_id 先留空）。"""
    if not items:
        return []
    CHAT_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    written: list[Path] = []
    now = _now()
    try:
        with closing(_db()) as conn:
            with conn:
                for item in items:
                    compressed = item.get("compressed") or {}
                    payload = bytes(compressed.get("bytes") or b"")
                    attachment_id = uuid.uuid4().hex
                    path = CHAT_UPLOAD_DIR / f"{attachment_id}.jpg"
                    if not item.get('gallery_task_id'):
                        path.write_bytes(payload)
                        written.append(path)
                    if item.get('original'):
                        written.append(path.with_suffix('.original'))
                        written[-1].write_bytes(item['original'])
                    filename = str(item.get("filename") or "image.jpg").strip()[:200] or "image.jpg"
                    conn.execute(
                        "INSERT INTO chat_attachments (id, conversation_id, message_id, filename, mime, width, height, "
                        "size_bytes, original_size, original_mime, est_tokens, created_at, "
                        "gallery_task_id, gallery_preview, gallery_key, gallery_url) "
                        "VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            attachment_id,
                            conv_id,
                            filename,
                            str(compressed.get("mime") or "image/jpeg"),
                            int(compressed.get("width") or 0),
                            int(compressed.get("height") or 0),
                            int(compressed.get("size_bytes") or len(payload)),
                            int(compressed.get("original_size") or len(payload)),
                            str(compressed.get("original_mime") or ""),
                            int(compressed.get("est_tokens") or 0),
                            now,
                            item.get('gallery_task_id'), item.get('gallery_preview'),
                            item.get('gallery_key'), item.get('gallery_url'),
                        ),
                    )
                    row = conn.execute("SELECT * FROM chat_attachments WHERE id = ?", (attachment_id,)).fetchone()
                    if row is not None:
                        rows.append(dict(row))
    except Exception:
        for path in written:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    return rows


def link_attachments(attachment_ids: list[str], message_id: int) -> None:
    ids = [str(item) for item in (attachment_ids or []) if str(item or "").strip()]
    if not ids:
        return
    placeholders = ",".join("?" for _ in ids)
    with closing(_db()) as conn:
        with conn:
            conn.execute(
                f"UPDATE chat_attachments SET message_id = ? WHERE id IN ({placeholders})",
                [int(message_id)] + ids,
            )


def delete_attachments(attachment_ids: list[str]) -> None:
    ids = [str(item) for item in (attachment_ids or []) if str(item or "").strip()]
    if not ids:
        return
    placeholders = ",".join("?" for _ in ids)
    with closing(_db()) as conn:
        with conn:
            conn.execute(f"DELETE FROM chat_attachments WHERE id IN ({placeholders})", ids)
    for attachment_id in ids:
        try:
            attachment_file_path(attachment_id).unlink(missing_ok=True)
            attachment_file_path(attachment_id).with_suffix('.original').unlink(missing_ok=True)
        except (OSError, ValueError):
            pass


def _parse_attachment_ids(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(item) for item in raw if str(item or "").strip()]
    text = str(raw or "").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except ValueError:
        return []
    if not isinstance(data, list):
        return []
    return [str(item) for item in data if str(item or "").strip()]


def _message_attachment_rows(msg: dict[str, Any]) -> list[dict[str, Any]]:
    value = msg.get("attachments")
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    return []


def message_has_attachments(msg: dict[str, Any]) -> bool:
    value = msg.get("attachments")
    if isinstance(value, list):
        return len(value) > 0
    return bool(_parse_attachment_ids(value))


def hydrate_messages_with_attachments(conv_id: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把 chat_messages.attachments 里的附件 id 列表替换为完整的附件行（按原顺序）。"""
    attachment_map = list_conversation_attachments(conv_id)
    hydrated: list[dict[str, Any]] = []
    for msg in messages:
        item = dict(msg)
        ids = _parse_attachment_ids(item.get("attachments"))
        item["attachments"] = [attachment_map[att_id] for att_id in ids if att_id in attachment_map]
        hydrated.append(item)
    return hydrated


def list_memories(*, only_enabled: bool = False) -> list[dict[str, Any]]:
    query = "SELECT * FROM chat_memories"
    if only_enabled:
        query += " WHERE enabled = 1"
    query += " ORDER BY id DESC LIMIT ?"
    with closing(_db()) as conn:
        rows = conn.execute(query, (MAX_MEMORY_ITEMS * 2,)).fetchall()
    return [dict(row) for row in rows]


def add_memory(content: str, *, source_conversation_id: Optional[str] = None) -> dict[str, Any]:
    text = str(content or "").strip()[:500]
    if not text:
        raise ValueError("memory content is empty")
    now = _now()
    with closing(_db()) as conn:
        with conn:
            cur = conn.execute(
                "INSERT INTO chat_memories (content, enabled, source_conversation_id, created_at, updated_at) "
                "VALUES (?, 1, ?, ?, ?)",
                (text, source_conversation_id, now, now),
            )
            memory_id = int(cur.lastrowid)
            row = conn.execute("SELECT * FROM chat_memories WHERE id = ?", (memory_id,)).fetchone()
    return dict(row) if row is not None else {}


def update_memory(memory_id: int, *, enabled: bool) -> Optional[dict[str, Any]]:
    now = _now()
    with closing(_db()) as conn:
        with conn:
            conn.execute(
                "UPDATE chat_memories SET enabled = ?, updated_at = ? WHERE id = ?",
                (1 if enabled else 0, now, int(memory_id)),
            )
            row = conn.execute("SELECT * FROM chat_memories WHERE id = ?", (int(memory_id),)).fetchone()
    return _row_dict(row)


def delete_memory(memory_id: int) -> bool:
    with closing(_db()) as conn:
        with conn:
            cur = conn.execute("DELETE FROM chat_memories WHERE id = ?", (int(memory_id),))
            return bool(cur.rowcount)


def load_chat_settings() -> dict[str, Any]:
    settings = dict(DEFAULT_CHAT_SETTINGS)
    with closing(_db()) as conn:
        row = conn.execute("SELECT value FROM chat_settings WHERE name = 'chat'").fetchone()
    if row is not None:
        try:
            stored = json.loads(row["value"])
        except (TypeError, ValueError):
            stored = {}
        if isinstance(stored, dict):
            for key in DEFAULT_CHAT_SETTINGS:
                if key in stored:
                    settings[key] = stored[key]
    return _coerce_settings(settings)


def _coerce_settings(raw: dict[str, Any]) -> dict[str, Any]:
    def as_bool(value: Any, default: bool) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        text = str(value).strip().lower() if value is not None else ""
        if text in {"1", "true", "yes", "on"}:
            return True
        if text in {"0", "false", "no", "off"}:
            return False
        return default

    try:
        context_tokens = int(float(raw.get("context_tokens", DEFAULT_CHAT_SETTINGS["context_tokens"])))
    except (TypeError, ValueError):
        context_tokens = int(DEFAULT_CHAT_SETTINGS["context_tokens"])
    context_tokens = max(CONTEXT_TOKENS_MIN, min(CONTEXT_TOKENS_MAX, context_tokens))

    def as_int(value: Any, default: int, low: int, high: int) -> int:
        try:
            number = int(float(value))
        except (TypeError, ValueError):
            number = default
        return max(low, min(high, number))

    system_prompt = str(raw.get("system_prompt") or "").strip()[:8000]
    summary_model = str(raw.get("summary_model") or "").strip()
    if summary_model and "::" not in summary_model:
        summary_model = ""
    return {
        "system_prompt": system_prompt,
        "auto_summary": as_bool(raw.get("auto_summary"), True),
        "auto_memory": as_bool(raw.get("auto_memory"), True),
        "summary_model": summary_model,
        "context_tokens": context_tokens,
        "image_max_side": as_int(raw.get("image_max_side"), 1568, IMAGE_MAX_SIDE_MIN, IMAGE_MAX_SIDE_MAX),
        "image_quality": as_int(raw.get("image_quality"), 85, IMAGE_QUALITY_MIN, IMAGE_QUALITY_MAX),
        "image_max_count": as_int(raw.get("image_max_count"), 4, 1, IMAGE_MAX_COUNT_MAX),
        "image_history_count": as_int(
            raw.get("image_history_count"), 6, 0, IMAGE_HISTORY_COUNT_MAX
        ),
    }


def save_chat_settings(patch: dict[str, Any]) -> dict[str, Any]:
    merged = dict(load_chat_settings())
    if isinstance(patch, dict):
        for key in DEFAULT_CHAT_SETTINGS:
            if key in patch:
                merged[key] = patch[key]
    merged = _coerce_settings(merged)
    with closing(_db()) as conn:
        with conn:
            conn.execute(
                "INSERT INTO chat_settings (name, value) VALUES ('chat', ?) "
                "ON CONFLICT(name) DO UPDATE SET value = excluded.value",
                (json.dumps(merged, ensure_ascii=False),),
            )
    return merged


# ---------------------------------------------------------------------------
# 系统设置读取（config.db）
# ---------------------------------------------------------------------------
def _read_config(read_config: Callable[[], dict]) -> dict[str, Any]:
    try:
        root = read_config() or {}
    except Exception:  # noqa: BLE001
        logger.warning("failed to read media_tester config", exc_info=True)
        return {}
    cfg = root.get("config") if isinstance(root.get("config"), dict) else root
    return cfg if isinstance(cfg, dict) else {}


def _proxy_for(cfg: dict[str, Any]) -> Optional[str]:
    if cfg.get("enableProxy"):
        proxy_url = str(cfg.get("proxyUrl") or "").strip()
        if proxy_url:
            return proxy_url
    return None


def _provider_config(cfg: dict[str, Any], provider_id: str) -> dict[str, Any]:
    definition = PROVIDER_BY_ID.get(provider_id) or {"id": provider_id, "label": provider_id, "default_base_url": "", "default_models": ()}
    providers = cfg.get("chatProviders") if isinstance(cfg.get("chatProviders"), dict) else {}
    raw = providers.get(provider_id) if isinstance(providers.get(provider_id), dict) else {}
    base_url = str(raw.get("baseUrl") or "").strip() or str(definition.get("default_base_url") or "")
    api_key = str(raw.get("apiKey") or "").strip()
    models_raw = raw.get("models")
    if isinstance(models_raw, list):
        models = [str(item).strip() for item in models_raw if str(item).strip()]
    else:
        models = [part.strip() for part in re.split(r"[,，\n]+", str(models_raw or "")) if part.strip()]
    return {
        "id": provider_id,
        "label": definition.get("label") or provider_id,
        "baseUrl": base_url.rstrip("/"),
        "apiKey": api_key,
        "models": models,
    }


def _join_url(base_url: str, path: str) -> str:
    base = str(base_url or "").strip().rstrip("/")
    suffix = "/" + path.lstrip("/")
    if base.endswith("/chat/completions") and suffix == "/chat/completions":
        return base
    return base + suffix


def _chat_completions_url(base_url: str) -> str:
    return _join_url(base_url, "chat/completions")


def _models_url(base_url: str) -> str:
    base = str(base_url or "").strip().rstrip("/")
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    return base + "/models"


def _friendly_error(status_code: int, raw_body: str) -> str:
    detail = ""
    try:
        data = json.loads(raw_body or "")
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict):
                detail = str(err.get("message") or "").strip()
            elif isinstance(err, str):
                detail = err.strip()
            if not detail:
                detail = str(data.get("message") or data.get("detail") or "").strip()
    except (TypeError, ValueError):
        detail = str(raw_body or "").strip()
    detail = re.sub(r"\s+", " ", detail)[:200]
    status = int(status_code or 0)
    if status == 401:
        return "API Key 无效或已过期（HTTP 401），请在系统配置中检查"
    if status == 403:
        return "API Key 没有访问权限（HTTP 403），请检查模型权限或账户状态"
    if status == 404:
        return "模型不存在或接口地址错误（HTTP 404）：" + (detail or "请检查 Base URL 与模型名")
    if status == 429:
        return "上游请求过于频繁或额度不足（HTTP 429），请稍后重试"
    if status in (400, 422):
        lowered = detail.lower()
        if any(marker in lowered for marker in ("image_url", "image input", "vision", "multimodal", "modality", "image is not supported", "does not support image")):
            return "当前模型可能不支持图片输入（HTTP %d）：%s；请切换到支持视觉的模型或移除图片后重试" % (status, detail)
        return "上游拒绝了请求（HTTP %d）：%s" % (status, detail or "请检查模型与参数")
    if status >= 500:
        return "上游服务暂时不可用（HTTP %d），请稍后重试" % status
    return "上游请求失败（HTTP %d）%s" % (status, ("：" + detail) if detail else "")


def fetch_upstream_models(base_url: str, api_key: str, proxy: Optional[str]) -> list[str]:
    """GET {baseUrl}/models：返回可用于对话的模型 id 列表。"""
    url = _models_url(base_url)
    kwargs: dict[str, Any] = {"timeout": httpx.Timeout(12.0), "follow_redirects": True, "trust_env": False}
    if proxy:
        kwargs["proxy"] = proxy
    try:
        with httpx.Client(**kwargs) as client:
            resp = client.get(url, headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"})
    except httpx.TimeoutException as exc:
        raise ChatUpstreamError("获取模型列表超时，请检查接口地址或网络") from exc
    except httpx.HTTPError as exc:
        raise ChatUpstreamError(f"无法连接模型接口（{type(exc).__name__}），请检查 Base URL 或代理") from exc
    if resp.status_code >= 400:
        raise ChatUpstreamError(_friendly_error(resp.status_code, resp.text), status_code=resp.status_code)
    try:
        data = resp.json()
    except ValueError as exc:
        raise ChatUpstreamError("模型接口返回的不是 JSON，请检查 Base URL 是否正确") from exc
    items = data.get("data") if isinstance(data, dict) else data
    if isinstance(data, dict) and items is None:
        items = data.get("models")
    if not isinstance(items, list):
        raise ChatUpstreamError("模型接口返回格式不正确")
    ids: list[str] = []
    for item in items:
        mid = item.get("id") if isinstance(item, dict) else item
        if isinstance(mid, str) and mid.strip() and mid.strip() not in ids:
            ids.append(mid.strip())
    chat_ids = [mid for mid in ids if not any(token in mid.lower() for token in _NON_CHAT_MODEL_TOKENS)]
    return chat_ids or ids


def discover_models(read_config: Callable[[], dict]) -> dict[str, Any]:
    cfg = _read_config(read_config)
    proxy = _proxy_for(cfg)
    providers: list[dict[str, Any]] = []
    for definition in PROVIDER_DEFS:
        provider = _provider_config(cfg, definition["id"])
        configured = bool(provider["apiKey"])
        models: list[str] = []
        error: Optional[str] = None
        if configured:
            if provider["models"]:
                models = list(provider["models"])
            else:
                cache_key = hashlib.sha256(f"{provider['baseUrl']}|{provider['apiKey']}".encode("utf-8")).hexdigest()[:24]
                cached = _MODELS_CACHE.get(cache_key)
                if cached and time.time() - cached[0] < MODELS_CACHE_TTL_SECONDS:
                    models = list(cached[1])
                else:
                    try:
                        models = fetch_upstream_models(provider["baseUrl"], provider["apiKey"], proxy)
                        _MODELS_CACHE[cache_key] = (time.time(), list(models))
                    except ChatUpstreamError as exc:
                        error = str(exc)
                        models = list(definition.get("default_models") or ())
                    except Exception:  # noqa: BLE001
                        logger.warning("model discovery failed for %s", definition["id"], exc_info=True)
                        error = "获取模型列表失败，请检查接口地址或网络"
                        models = list(definition.get("default_models") or ())
        providers.append(
            {
                "id": definition["id"],
                "label": definition["label"],
                "baseUrl": provider["baseUrl"],
                "configured": configured,
                "models": models,
                "error": error,
            }
        )
    return {"providers": providers}


def resolve_model(cfg: dict[str, Any], provider_id: str, model_id: str) -> tuple[dict[str, Any], str]:
    pid = str(provider_id or "").strip().lower()
    if pid not in PROVIDER_BY_ID:
        raise HTTPException(status_code=400, detail="不支持的模型提供方（支持 deepseek / gpt）")
    provider = _provider_config(cfg, pid)
    if not provider["apiKey"]:
        raise HTTPException(
            status_code=400,
            detail=f"{provider['label']} 尚未配置 API Key，请点击右上角“系统配置”填写 Base URL 与 API Key",
        )
    if not provider["baseUrl"]:
        raise HTTPException(status_code=400, detail=f"{provider['label']} 尚未配置 Base URL")
    mid = str(model_id or "").strip()
    if not mid:
        raise HTTPException(status_code=400, detail="请选择模型")
    return provider, mid


# ---------------------------------------------------------------------------
# 上游 OpenAI 兼容调用
# ---------------------------------------------------------------------------
def _int_or_none(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _events_from_chunk(chunk: Any) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    if not isinstance(chunk, dict):
        return events
    usage = chunk.get("usage")
    if isinstance(usage, dict):
        events.append(
            {
                "type": "usage",
                "prompt_tokens": _int_or_none(usage.get("prompt_tokens") or usage.get("input_tokens")),
                "completion_tokens": _int_or_none(usage.get("completion_tokens") or usage.get("output_tokens")),
                "total_tokens": _int_or_none(usage.get("total_tokens")),
            }
        )
    choices = chunk.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return events
    choice = choices[0]
    part = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}
    if not part and isinstance(choice.get("message"), dict):
        part = choice["message"]
    reasoning = part.get("reasoning_content")
    if not isinstance(reasoning, str) or not reasoning:
        reasoning = part.get("reasoning")
    if isinstance(reasoning, str) and reasoning:
        events.append({"type": "reasoning", "text": reasoning})
    content = part.get("content")
    if isinstance(content, list):
        content = "".join(
            str(item.get("text") or "") for item in content if isinstance(item, dict)
        )
    if isinstance(content, str) and content:
        events.append({"type": "delta", "text": content})
    finish = choice.get("finish_reason")
    if finish:
        events.append({"type": "finish", "reason": str(finish)})
    return events


def _events_from_full_response(data: Any) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    if not isinstance(data, dict):
        return events
    usage = data.get("usage")
    if isinstance(usage, dict):
        events.append(
            {
                "type": "usage",
                "prompt_tokens": _int_or_none(usage.get("prompt_tokens") or usage.get("input_tokens")),
                "completion_tokens": _int_or_none(usage.get("completion_tokens") or usage.get("output_tokens")),
                "total_tokens": _int_or_none(usage.get("total_tokens")),
            }
        )
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return events
    choice = choices[0]
    message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
    reasoning = message.get("reasoning_content") or message.get("reasoning")
    if isinstance(reasoning, str) and reasoning:
        events.append({"type": "reasoning", "text": reasoning})
    content = message.get("content")
    if isinstance(content, list):
        content = "".join(str(item.get("text") or "") for item in content if isinstance(item, dict))
    if isinstance(content, str) and content:
        events.append({"type": "delta", "text": content})
    if choice.get("finish_reason"):
        events.append({"type": "finish", "reason": str(choice.get("finish_reason"))})
    return events


async def stream_upstream_chat(
    provider: dict[str, Any],
    model_id: str,
    messages: list[dict[str, Any]],
    *,
    proxy: Optional[str] = None,
    tools: Optional[list] = None,
    tool_choice: str = 'auto',
) -> AsyncIterator[dict[str, Any]]:
    """调用上游 /chat/completions 并逐事件产出（delta / reasoning / usage / finish）。"""
    url = _chat_completions_url(provider["baseUrl"])
    headers = {
        "Authorization": f"Bearer {provider['apiKey']}",
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    }
    body = {"model": model_id, "messages": messages, "stream": True}
    if tools:
        body.update(tools=tools, tool_choice=tool_choice)
    calls = {}
    timeout = httpx.Timeout(connect=15.0, read=600.0, write=30.0, pool=15.0)
    kwargs: dict[str, Any] = {"timeout": timeout, "trust_env": False}
    if proxy:
        kwargs["proxy"] = proxy
    try:
        async with httpx.AsyncClient(**kwargs) as client:
            async with client.stream("POST", url, headers=headers, json=body) as resp:
                if resp.status_code >= 400:
                    raw = (await resp.aread()).decode("utf-8", "replace")
                    raise ChatUpstreamError(_friendly_error(resp.status_code, raw), status_code=resp.status_code)
                content_type = (resp.headers.get("content-type") or "").lower()
                if "text/event-stream" not in content_type:
                    # 某些代理 / 模型不支持流式，按普通 JSON 响应对待
                    raw = (await resp.aread()).decode("utf-8", "replace")
                    try:
                        data = json.loads(raw)
                    except ValueError as exc:
                        raise ChatUpstreamError("上游返回了无法解析的响应") from exc
                    if isinstance(data, dict) and data.get("error") and not data.get("choices"):
                        err = data.get("error")
                        message = err.get("message") if isinstance(err, dict) else str(err)
                        raise ChatUpstreamError("上游拒绝了请求：" + str(message or "")[:200], status_code=400)
                    events = _events_from_full_response(data)
                    for choice in data.get('choices') or []:
                        for call in (choice.get('message') or {}).get('tool_calls') or []:
                            events.append({'type': 'tool', 'call': call})
                    if not events:
                        raise ChatUpstreamError("上游返回了空响应")
                    for event in events:
                        yield event
                    return
                async for line in resp.aiter_lines():
                    text = (line or "").strip()
                    if not text or not text.startswith("data:"):
                        continue
                    payload = text[5:].strip()
                    if not payload or payload == "[DONE]":
                        if payload == "[DONE]":
                            break
                        continue
                    try:
                        chunk = json.loads(payload)
                    except ValueError:
                        continue
                    if isinstance(chunk, dict) and chunk.get("error") and not chunk.get("choices"):
                        err = chunk.get("error")
                        message = err.get("message") if isinstance(err, dict) else str(err)
                        raise ChatUpstreamError("上游返回错误：" + str(message or "")[:200], status_code=400)
                    for choice in chunk.get('choices') or []:
                        for part in (choice.get('delta') or {}).get('tool_calls') or []:
                            call = calls.setdefault(part.get('index', 0), {'id': '', 'type': 'function',
                                'function': {'name': '', 'arguments': ''}})
                            if part.get('id'):
                                call['id'] = part['id']
                            for field in ('name', 'arguments'):
                                call['function'][field] += (part.get('function') or {}).get(field) or ''
                    for event in _events_from_chunk(chunk):
                        yield event
                for idx in sorted(calls):
                    yield {'type': 'tool', 'call': calls[idx]}
    except ChatUpstreamError:
        raise
    except httpx.TimeoutException as exc:
        raise ChatUpstreamError("上游响应超时，请稍后重试", status_code=504) from exc
    except httpx.HTTPError as exc:
        raise ChatUpstreamError(f"无法连接上游接口（{type(exc).__name__}），请检查 Base URL、代理或网络", status_code=502) from exc


async def complete_upstream_chat(
    provider: dict[str, Any],
    model_id: str,
    messages: list[dict[str, Any]],
    *,
    proxy: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
    timeout: float = 90.0,
) -> str:
    """非流式调用上游（用于滚动摘要 / 记忆提炼 / 标题等辅助任务），返回助手文本。"""
    url = _chat_completions_url(provider["baseUrl"])
    headers = {
        "Authorization": f"Bearer {provider['apiKey']}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    body: dict[str, Any] = {"model": model_id, "messages": messages, "stream": False}
    if temperature is not None:
        body["temperature"] = temperature
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    kwargs: dict[str, Any] = {"timeout": httpx.Timeout(timeout), "trust_env": False}
    if proxy:
        kwargs["proxy"] = proxy
    try:
        async with httpx.AsyncClient(**kwargs) as client:
            resp = await client.post(url, headers=headers, json=body)
    except httpx.TimeoutException as exc:
        raise ChatUpstreamError("上游响应超时", status_code=504) from exc
    except httpx.HTTPError as exc:
        raise ChatUpstreamError(f"无法连接上游接口（{type(exc).__name__}）", status_code=502) from exc
    if resp.status_code >= 400:
        raise ChatUpstreamError(_friendly_error(resp.status_code, resp.text), status_code=resp.status_code)
    try:
        data = resp.json()
    except ValueError as exc:
        raise ChatUpstreamError("上游返回了无法解析的响应") from exc
    events = _events_from_full_response(data)
    return "".join(str(ev.get("text") or "") for ev in events if ev.get("type") == "delta").strip()


# ---------------------------------------------------------------------------
# 上下文 / 摘要 / 记忆
# ---------------------------------------------------------------------------
def estimate_tokens(text: str) -> int:
    value = str(text or "")
    if not value:
        return 0
    cjk = len(re.findall(r"[\u2e80-\u9fff\u3040-\u30ff\uac00-\ud7af\uf900-\ufaff]", value))
    other = max(0, len(value) - cjk)
    return int(cjk * 0.75 + other / 3.5) + 1


def _content_text(content: Any) -> str:
    """从消息 content 提取文本（上游多模态消息的 content 是分段数组）。"""
    if isinstance(content, list):
        return " ".join(
            str(part.get("text") or "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        )
    return str(content or "")


def _estimate_row_tokens(msg: dict[str, Any]) -> int:
    """估算单条记录（含附件图片）占用的 token：文本估算 + 每张图片的估算值 + 消息开销。"""
    total = estimate_tokens(_content_text(msg.get("content"))) + 6
    for att in _message_attachment_rows(msg):
        total += int(att.get("est_tokens") or 0)
    return total


def estimate_messages_tokens(messages: list[dict[str, Any]]) -> int:
    return sum(_estimate_row_tokens(msg) for msg in messages)


def _compose_system_prompt(settings: dict[str, Any], summary: str, memories: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    base = str(settings.get("system_prompt") or "").strip()
    if base:
        parts.append(base)
    parts.append(
        "【可复制内容的排版规则】当提供可直接使用的图片/视频提示词、文案等成品文本时，"
        "请将每份独立成品放在单独的 Markdown fenced code block（使用 ```text 围栏）中，"
        "方便用户点击按钮只复制该内容块。块内只放成品正文，保留必要换行；"
        "标题、编号、解释、建议和参数说明放在块外（属于提示词本身的参数除外）。"
        "多个方案、不同语言版本、正向与负向提示词分别成块，并在块外注明名称。"
        "普通问答无需使用代码块；实际程序代码保留相应语言标记。"
        "如果用户明确要求其他输出格式，优先遵循用户的格式要求。"
    )
    if memories:
        lines = "\n".join(f"- {str(item.get('content') or '').strip()}" for item in memories if str(item.get("content") or "").strip())
        if lines:
            parts.append("以下是关于用户的长期记忆（跨会话保留，回答时自然参考，不要逐条复述）：\n" + lines)
    summary_text = str(summary or "").strip()
    if summary_text:
        parts.append("以下是当前会话较早内容的滚动摘要（请据此延续上下文）：\n" + summary_text)
    return "\n\n".join(parts)


def _format_transcript(messages: list[dict[str, Any]], *, limit_each: int = 1500, total_limit: int = 14000) -> str:
    blocks: list[str] = []
    for msg in messages:
        role = "用户" if msg.get("role") == "user" else "助手"
        text = _content_text(msg.get("content")).strip()
        image_rows = _message_attachment_rows(msg)
        if image_rows:
            # 文本摘要不发送图片，只用占位符保留“用户曾发过图片”的信息
            marker = f"[图片×{len(image_rows)}]" if len(image_rows) > 1 else "[图片]"
            text = f"{text}\n{marker}".strip() if text else marker
        if len(text) > limit_each:
            text = text[:limit_each] + "…（已截断）"
        blocks.append(f"{role}：{text}")
    joined = "\n\n".join(blocks)
    if len(joined) > total_limit:
        half = total_limit // 2
        joined = joined[:half] + "\n…（中间内容略）…\n" + joined[-half:]
    return joined


def _choose_cut_index(messages: list[dict[str, Any]], keep_tokens: int) -> int:
    """从最新消息往前累计，保留最近约 keep_tokens 的消息；返回需要压缩的前缀长度（至少保留最后 1 条）。"""
    acc = 0
    kept = 0
    cut = len(messages)
    for idx in range(len(messages) - 1, -1, -1):
        acc += _estimate_row_tokens(messages[idx])
        if acc > keep_tokens and kept >= 1:
            break
        cut = idx
        kept += 1
    return cut


def _resolve_summary_model(
    cfg: dict[str, Any],
    settings: dict[str, Any],
    current_provider: dict[str, Any],
    current_model: str,
) -> tuple[dict[str, Any], str]:
    """摘要 / 记忆提炼用模型：设置里的 summary_model 优先，否则用第一个已配置 provider 的第一个模型，最后回退当前模型。"""
    configured = str(settings.get("summary_model") or "").strip()
    if configured and "::" in configured:
        provider_id, model_id = configured.split("::", 1)
        provider = _provider_config(cfg, provider_id.strip().lower())
        if provider["apiKey"] and provider["baseUrl"] and model_id.strip():
            return provider, model_id.strip()
    for definition in PROVIDER_DEFS:
        if definition["id"] == current_provider.get("id"):
            continue
        provider = _provider_config(cfg, definition["id"])
        if not provider["apiKey"] or not provider["baseUrl"]:
            continue
        models = list(provider["models"])
        if not models:
            cached = _MODELS_CACHE.get(
                hashlib.sha256(f"{provider['baseUrl']}|{provider['apiKey']}".encode("utf-8")).hexdigest()[:24]
            )
            if cached and cached[1]:
                models = list(cached[1])
        if models:
            return provider, models[0]
    return current_provider, current_model


async def _summarize_messages(
    provider: dict[str, Any],
    model_id: str,
    old_summary: str,
    messages: list[dict[str, Any]],
    *,
    proxy: Optional[str],
) -> str:
    transcript = _format_transcript(messages)
    prompt = (
        "你负责维护多轮对话的滚动摘要。请把“已有摘要”和“新增对话”合并成一份新的摘要。\n"
        "要求：\n"
        "1. 保留用户的目标与意图、已确认的事实和结论、已达成的决定、待办事项、用户偏好和重要约束；\n"
        "2. 保留关键名称、数字、路径、代码要点等细节，删除寒暄和重复内容；\n"
        "3. 不要编造对话中没有的信息；\n"
        "4. 用与对话主要语言一致的语言，以简洁要点输出，不超过 800 字；\n"
        "5. 只输出摘要正文，不要任何前缀说明。"
    )
    user_content = (
        f"【已有摘要】\n{old_summary.strip() or '（无）'}\n\n"
        f"【新增对话】\n{transcript}\n\n"
        "【新的摘要】"
    )
    result = await complete_upstream_chat(
        provider,
        model_id,
        [{"role": "system", "content": prompt}, {"role": "user", "content": user_content}],
        proxy=proxy,
        temperature=0.2,
        max_tokens=1200,
        timeout=90.0,
    )
    return str(result or "").strip()[:6000]


def _parse_json_string_list(text: str) -> list[str]:
    raw = str(text or "").strip()
    if not raw:
        return []
    raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s*```$", "", raw)
    candidates = [raw]
    start = raw.find("[")
    end = raw.rfind("]")
    if start >= 0 and end > start:
        candidates.append(raw[start : end + 1])
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict):
            for key in ("memories", "items", "facts", "data"):
                if isinstance(data.get(key), list):
                    data = data[key]
                    break
        if isinstance(data, list):
            return [str(item.get("content") if isinstance(item, dict) else item).strip() for item in data if item]
    return []


async def _extract_memories(
    provider: dict[str, Any],
    model_id: str,
    conversation_id: str,
    messages: list[dict[str, Any]],
    *,
    proxy: Optional[str],
) -> int:
    transcript = _format_transcript(messages, limit_each=1200, total_limit=10000)
    prompt = (
        "从下面的对话片段中提取值得长期记住的、关于用户的稳定信息（例如身份与背景、长期偏好、工作习惯、"
        "常用工具与命名、正在做的项目与目标）。\n"
        "只提取跨会话仍然有用的稳定事实；不要提取一次性的任务细节、临时数字、寒暄或助手自己的回答；"
        "不要把对话中已经存在但只是被提及的通用知识当成用户信息。\n"
        "只输出 JSON 字符串数组（没有则输出 []），每个元素是一条独立、简洁的第三人称事实，"
        "例如 [\"用户偏好用中文交流\", \"用户在维护名为 media_tester 的媒体测试工具\"]。不要输出 JSON 以外的内容。"
    )
    result = await complete_upstream_chat(
        provider,
        model_id,
        [{"role": "system", "content": prompt}, {"role": "user", "content": f"【对话片段】\n{transcript}\n\n【JSON 数组】"}],
        proxy=proxy,
        temperature=0.1,
        max_tokens=600,
        timeout=60.0,
    )
    items = _parse_json_string_list(result)
    existing_rows = list_memories()
    existing = {str(row.get("content") or "").strip().casefold() for row in existing_rows}
    added = 0
    for item in items[:5]:
        text = re.sub(r"\s+", " ", str(item or "")).strip()[:300]
        if len(text) < 4:
            continue
        key = text.casefold()
        if key in existing:
            continue
        try:
            add_memory(text, source_conversation_id=conversation_id)
        except ValueError:
            continue
        existing.add(key)
        added += 1
    return added


@lru_cache(maxsize=96)
def gallery_preview_bytes(key: str, has_thumbnail: bool) -> bytes:
    # Generated thumbnail keys are immutable. Cache only bounded model inputs, never originals.
    with closing(r2.open_object(key)['Body']) as body:
        data = body.read(MAX_IMAGE_ORIGINAL_BYTES + 1)
    if not data or len(data) > MAX_IMAGE_ORIGINAL_BYTES:
        raise ValueError('画廊图片不可用或过大')
    if has_thumbnail and len(data) < 512 * 1024 and data.startswith(b'\xff\xd8'):
        return data
    return compress_chat_image(data, 'gallery.jpg', max_side=768, quality=85)['bytes']


def gallery_attachment(task):
    if not task or task.get('status') != 'completed' or task.get('type') != 'image' or not task.get('url'):
        raise HTTPException(400, '请引用画廊中已完成的图片')
    preview = task.get('thumbnailUrl') or task.get('thumbnail_url')
    key = (task.get('thumbnail_object_key') or r2.key_from_url(preview)) if preview else None
    if not key:
        preview = None
        key = task.get('object_key') or r2.key_from_url(r2.legacy_url(task['url']))
    if not key:
        raise HTTPException(400, '画廊图片没有可用的存储记录')
    w, h = task.get('thumbnailWidth') or 480, task.get('thumbnailHeight') or 480
    return dict(gallery_task_id=task['id'], gallery_url=task['url'], gallery_preview=preview, gallery_key=key,
                filename=task.get('filename') or 'gallery.jpg',
                compressed=dict(width=w, height=h, est_tokens=estimate_image_tokens(w, h)))


def _image_data_url(att: dict[str, Any]) -> Optional[str]:
    """读取已压缩落盘的图片并转成 data URL（不把本地文件地址暴露给上游）。"""
    if att.get('gallery_key'):
        try:
            preview = gallery_preview_bytes(att['gallery_key'], bool(att.get('gallery_preview')))
        except Exception as exc:
            raise ChatUpstreamError('画廊参考图读取失败，请稍后重试。') from exc
        return 'data:image/jpeg;base64,' + base64.b64encode(preview).decode('ascii')
    try:
        path = attachment_file_path(str(att.get("id") or ""))
        if not path.is_file():
            return None
        raw = path.read_bytes()
    except (OSError, ValueError):
        return None
    if not raw:
        return None
    mime = str(att.get("mime") or "image/jpeg")
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def build_upstream_history(
    rows: list[dict[str, Any]],
    *,
    max_images: int = 6,
    max_image_bytes_total: int = MAX_HISTORY_IMAGE_BYTES,
) -> list[dict[str, Any]]:
    """把 DB 消息记录（已 hydrate 附件行）转成发给上游的 messages。

    - 纯文本消息保持 {"role", "content": "..."}；
    - 带图消息组装为 OpenAI 多模态 content 数组（text + image_url data URL）；
    - 只有最近的 max_images 张图、且累计不超过 max_image_bytes_total 的图片会真正发送，
      更早 / 超限的图片降级为 "[图片]" 文字占位，避免每轮重复发送历史图片撑爆请求。
    """
    max_images = max(0, int(max_images))
    remaining_images = max_images
    remaining_bytes = max(0, int(max_image_bytes_total))
    selected: dict[int, dict[str, str]] = {}
    for index in range(len(rows) - 1, -1, -1):
        atts = _message_attachment_rows(rows[index])
        if not atts:
            continue
        chosen: dict[str, str] = {}
        for att in atts:
            if remaining_images <= 0 or remaining_bytes <= 0:
                break
            size = int(att.get("size_bytes") or 0)
            if size > remaining_bytes:
                continue
            data_url = _image_data_url(att)
            if not data_url:
                continue
            if att.get('gallery_key'):
                size = len(data_url.split(',', 1)[1]) * 3 // 4
                if size > remaining_bytes:
                    continue
            chosen[str(att.get("id"))] = data_url
            remaining_images -= 1
            remaining_bytes -= size
        selected[index] = chosen

    upstream: list[dict[str, Any]] = []
    for index, msg in enumerate(rows):
        role = str(msg.get("role") or "user")
        text = _content_text(msg.get("content")).strip()
        atts = _message_attachment_rows(msg)
        if not atts:
            upstream.append({"role": role, "content": text})
            continue
        chosen = selected.get(index) or {}
        parts: list[dict[str, Any]] = []
        if text:
            parts.append({"type": "text", "text": text})
        missing = 0
        for att in atts:
            data_url = chosen.get(str(att.get("id")))
            if data_url:
                parts.append({"type": "image_url", "image_url": {"url": data_url}})
            else:
                missing += 1
        if missing:
            label = f"[图片×{missing}]" if missing > 1 else "[图片]"
            parts.append({"type": "text", "text": f"{label}（图片内容未随本次请求发送）"})
        if all(part.get("type") == "text" for part in parts):
            # 没有任何图片真正发送时合并成普通文本消息（占位 + 原文）
            upstream.append({"role": role, "content": "\n".join(str(part.get("text") or "") for part in parts)})
        else:
            upstream.append({"role": role, "content": parts})
    return upstream


async def prepare_chat_context(
    *,
    cfg: dict[str, Any],
    proxy: Optional[str],
    conversation: dict[str, Any],
    history_messages: list[dict[str, Any]],
    settings: dict[str, Any],
    provider: dict[str, Any],
    model_id: str,
) -> tuple[list[dict[str, Any]], dict[str, Any], bool, int]:
    """拼装发给上游的 messages；超出预算时滚动压缩较早消息并提炼长期记忆。

    history_messages 需已通过 hydrate_messages_with_attachments() 填充附件行。
    返回 (upstream_messages, conversation, summary_updated, memories_added)。
    """
    conv = dict(conversation)
    summary_id = int(conv.get("summary_message_id") or 0)
    unsummarized = [
        msg
        for msg in history_messages
        if msg.get("role") in ("user", "assistant")
        and (str(msg.get("content") or "").strip() or message_has_attachments(msg))
        and int(msg.get("id") or 0) > summary_id
    ]
    memories = list_memories(only_enabled=True)
    budget = int(settings.get("context_tokens") or DEFAULT_CHAT_SETTINGS["context_tokens"])
    history_image_limit = int(settings.get("image_history_count", 6) or 0)
    system_prompt = _compose_system_prompt(settings, str(conv.get("summary") or ""), memories)
    conversation_messages = await asyncio.to_thread(build_upstream_history, unsummarized, max_images=history_image_limit)
    total_tokens = estimate_tokens(system_prompt) + estimate_messages_tokens(unsummarized)
    summary_updated = False
    memories_added = 0

    if settings.get("auto_summary", True) and total_tokens > int(budget * SUMMARY_TRIGGER_RATIO) and len(unsummarized) >= 2:
        keep_tokens = int(budget * SUMMARY_KEEP_RATIO)
        cut = _choose_cut_index(unsummarized, keep_tokens)
        to_summarize = unsummarized[:cut]
        if to_summarize:
            summary_provider, summary_model = _resolve_summary_model(cfg, settings, provider, model_id)
            new_summary: Optional[str] = None
            try:
                new_summary = await _summarize_messages(
                    summary_provider,
                    summary_model,
                    str(conv.get("summary") or ""),
                    to_summarize,
                    proxy=proxy,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("chat summary failed: %s", str(exc)[:200])
            last_summarized_id = int(to_summarize[-1].get("id") or 0)
            if new_summary:
                updated = update_conversation(
                    conv["id"], summary=new_summary, summary_message_id=last_summarized_id
                )
                if updated:
                    conv = updated
                summary_updated = True
                if settings.get("auto_memory", True):
                    try:
                        memories_added = await _extract_memories(
                            summary_provider,
                            summary_model,
                            conv["id"],
                            to_summarize,
                            proxy=proxy,
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("chat memory extraction failed: %s", str(exc)[:200])
                memories = list_memories(only_enabled=True)
            # 无论摘要是否成功，本轮只把保留的最近消息发给上游
            unsummarized = unsummarized[cut:]
            conversation_messages = await asyncio.to_thread(build_upstream_history, unsummarized, max_images=history_image_limit)
            system_prompt = _compose_system_prompt(settings, str(conv.get("summary") or ""), memories)

    upstream: list[dict[str, Any]] = []
    if system_prompt.strip():
        upstream.append({"role": "system", "content": system_prompt})
    upstream.extend(conversation_messages)
    return upstream, conv, summary_updated, memories_added


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------
def _sse(event: dict[str, Any]) -> str:
    return "data: " + json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n\n"


def _public_conversation(conv: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if not conv:
        return None
    return {
        "id": conv.get("id"),
        "title": conv.get("title") or "新对话",
        "provider": conv.get("provider") or "",
        "model": conv.get("model") or "",
        "has_summary": bool(str(conv.get("summary") or "").strip()),
        "summary_message_id": int(conv.get("summary_message_id") or 0),
        "created_at": conv.get("created_at"),
        "updated_at": conv.get("updated_at"),
        "message_count": conv.get("message_count"),
    }


def _make_title(content: str) -> str:
    text = re.sub(r"\s+", " ", str(content or "")).strip()
    if not text:
        return "新对话"
    return text[:28] + ("…" if len(text) > 28 else "")


async def _read_json_body(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}


def build_chat_router(read_config: Callable[[], dict], creations=None) -> APIRouter:
    router = APIRouter()

    @router.get("/api/chat/models")
    def chat_models():
        return discover_models(read_config)

    @router.get("/api/chat/conversations")
    def chat_list_conversations(limit: int = 100):
        return {"conversations": [_public_conversation(item) for item in list_conversations(limit)]}

    @router.post("/api/chat/conversations")
    async def chat_create_conversation(request: Request):
        body = await _read_json_body(request)
        provider_id = str(body.get("provider") or "").strip().lower()
        if provider_id and provider_id not in PROVIDER_BY_ID:
            raise HTTPException(status_code=400, detail="不支持的模型提供方")
        model_id = str(body.get("model") or "").strip()
        title = str(body.get("title") or "").strip() or "新对话"
        conv = create_conversation(provider=provider_id, model=model_id, title=title[:100])
        return {"conversation": _public_conversation(conv)}

    @router.get("/api/chat/conversations/{conversation_id}")
    def chat_get_conversation(conversation_id: str):
        conv = get_conversation(conversation_id)
        if not conv:
            raise HTTPException(status_code=404, detail="会话不存在")
        hydrated = hydrate_messages_with_attachments(conversation_id, list_messages(conversation_id))
        messages = [
            {
                "id": msg["id"],
                "role": msg["role"],
                "content": msg["content"],
                "reasoning": msg.get("reasoning") or "",
                "model": msg.get("model") or "",
                "finish_reason": msg.get("finish_reason"),
                "error": msg.get("error"),
                "prompt_tokens": msg.get("prompt_tokens"),
                "completion_tokens": msg.get("completion_tokens"),
                "attachments": [_attachment_public(att) for att in _message_attachment_rows(msg)],
                "created_at": msg.get("created_at"),
            }
            for msg in hydrated
        ]
        return {"conversation": _public_conversation(conv), "messages": messages}

    @router.get("/api/chat/uploads/{attachment_id}")
    def chat_get_upload(attachment_id: str):
        row = get_attachment(attachment_id)
        if not row:
            raise HTTPException(status_code=404, detail="图片不存在")
        if row.get('gallery_key'):
            from fastapi.responses import Response
            return Response(gallery_preview_bytes(row['gallery_key'], bool(row.get('gallery_preview'))),
                            media_type='image/jpeg', headers={'Cache-Control':'private, max-age=86400'})
        try:
            path = attachment_file_path(row["id"])
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="图片不存在") from exc
        if not path.is_file():
            raise HTTPException(status_code=404, detail="图片文件不存在")
        return FileResponse(
            path,
            media_type=str(row.get("mime") or "image/jpeg"),
            headers={"Cache-Control": "private, max-age=86400"},
        )

    @router.patch("/api/chat/conversations/{conversation_id}")
    async def chat_update_conversation(conversation_id: str, request: Request):
        conv = get_conversation(conversation_id)
        if not conv:
            raise HTTPException(status_code=404, detail="会话不存在")
        body = await _read_json_body(request)
        updates: dict[str, Any] = {}
        if "title" in body:
            title = re.sub(r"\s+", " ", str(body.get("title") or "")).strip()[:100]
            if title:
                updates["title"] = title
        if "provider" in body:
            provider_id = str(body.get("provider") or "").strip().lower()
            if provider_id not in PROVIDER_BY_ID:
                raise HTTPException(status_code=400, detail="不支持的模型提供方")
            updates["provider"] = provider_id
        if "model" in body:
            updates["model"] = str(body.get("model") or "").strip()
        updated = update_conversation(conversation_id, **updates) if updates else conv
        return {"conversation": _public_conversation(updated)}

    @router.delete("/api/chat/conversations/{conversation_id}")
    def chat_delete_conversation(conversation_id: str):
        if not delete_conversation(conversation_id):
            raise HTTPException(status_code=404, detail="会话不存在")
        return {"ok": True}

    @router.post("/api/chat/conversations/{conversation_id}/messages")
    async def chat_post_message(conversation_id: str, request: Request):
        # 支持两种请求体：JSON（纯文字，向后兼容）与 multipart/form-data（content + 多个 files 图片）
        content_type = (request.headers.get("content-type") or "").lower()
        content = ""
        provider_field = ""
        model_field = ""
        files_in: list[tuple[bytes, str]] = []
        if content_type.startswith("multipart/form-data") or content_type.startswith("application/x-www-form-urlencoded"):
            try:
                form = await request.form()
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(status_code=400, detail="无效的表单数据") from exc
            try:
                content = str(form.get("content") or "").strip()
                gallery_ids = form.getlist('gallery_task_ids')
                provider_field = str(form.get("provider") or "").strip()
                model_field = str(form.get("model") or "").strip()
                uploads = [item for item in form.getlist("files") if hasattr(item, "read")]
                total_bytes = 0
                for upload in uploads:
                    filename = str(getattr(upload, "filename", "") or "").strip()
                    if not filename:
                        continue
                    remaining = MAX_TOTAL_ORIGINAL_BYTES - total_bytes
                    data = await upload.read(min(MAX_IMAGE_ORIGINAL_BYTES, max(0, remaining)) + 1)
                    if len(data) > MAX_IMAGE_ORIGINAL_BYTES:
                        raise HTTPException(status_code=400, detail="单张图片不能超过 20 MB")
                    if len(data) > max(0, remaining):
                        raise HTTPException(status_code=400, detail="图片总大小超过 50 MB 限制")
                    total_bytes += len(data)
                    files_in.append((data, filename))
            finally:
                try:
                    await form.close()
                except Exception:  # noqa: BLE001
                    pass
        else:
            body = await _read_json_body(request)
            content = str(body.get("content") or "").strip()
            gallery_ids = body.get('gallery_task_ids', [])
            provider_field = str(body.get("provider") or "").strip()
            model_field = str(body.get("model") or "").strip()
        mode = request.headers.get('x-creation-mode', 'off')
        use_tools = creations is not None and mode in ('confirm', 'auto')
        if not isinstance(gallery_ids, list) or any(not isinstance(i, str) or not i or len(i)>128 for i in gallery_ids):
            raise HTTPException(400, '画廊图片编号无效')
        if not content and not files_in and not gallery_ids:
            raise HTTPException(status_code=400, detail="消息不能为空")
        if len(content) > MAX_MESSAGE_CHARS:
            raise HTTPException(status_code=400, detail=f"单条消息过长（最多 {MAX_MESSAGE_CHARS} 字符）")
        conv = get_conversation(conversation_id)
        if not conv:
            raise HTTPException(status_code=404, detail="会话不存在")
        cfg = _read_config(read_config)
        proxy = _proxy_for(cfg)
        provider_id = str(provider_field or conv.get("provider") or "").strip().lower()
        model_id = str(model_field or conv.get("model") or "").strip()
        provider, model_id = resolve_model(cfg, provider_id, model_id)

        settings = load_chat_settings()
        max_count = int(settings.get("image_max_count") or DEFAULT_CHAT_SETTINGS["image_max_count"])
        if len(files_in) + len(gallery_ids) > max_count:
            raise HTTPException(status_code=400, detail=f"每条消息最多支持 {max_count} 张图片")
        compressed_items: list[dict[str, Any]] = []
        for task_id in gallery_ids:
            task = creations.task(task_id, False) if creations else None
            compressed_items.append(gallery_attachment(task))
        for data, filename in files_in:
            try:
                compressed = await asyncio.to_thread(
                    compress_chat_image,
                    data,
                    filename,
                    max_side=int(settings.get("image_max_side") or DEFAULT_CHAT_SETTINGS["image_max_side"]),
                    quality=int(settings.get("image_quality") or DEFAULT_CHAT_SETTINGS["image_quality"]),
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            compressed_items.append({"compressed": compressed, "filename": filename, "original": data})

        attachment_rows = await asyncio.to_thread(store_message_attachments, conversation_id, compressed_items)
        attachment_ids = [row["id"] for row in attachment_rows]

        updates: dict[str, Any] = {"provider": provider_id, "model": model_id}
        current_title = str(conv.get("title") or "").strip()
        if not current_title or current_title == "新对话":
            updates["title"] = _make_title(content or "图片对话")
        updated_conv = update_conversation(conversation_id, **updates) or conv
        try:
            user_message = add_message(conversation_id, "user", content, model=model_id, attachments=attachment_ids)
            if attachment_ids:
                link_attachments(attachment_ids, int(user_message["id"]))
        except Exception:
            if attachment_ids:
                delete_attachments(attachment_ids)
            raise
        history_messages = hydrate_messages_with_attachments(conversation_id, list_messages(conversation_id))
        user_attachment_public: list[dict[str, Any]] = []
        user_message_id = int(user_message.get("id") or 0)
        for item in history_messages:
            if int(item.get("id") or 0) == user_message_id:
                user_attachment_public = [_attachment_public(att) for att in _message_attachment_rows(item)]
                break

        async def event_stream() -> AsyncIterator[str]:
            settings = load_chat_settings()
            state = {"conv": updated_conv, "summary_updated": False, "memories_added": 0}
            content_parts: list[str] = []
            reasoning_parts: list[str] = []
            usage: dict[str, Any] = {}
            finish_reason: Optional[str] = None
            error_text: Optional[str] = None
            cancelled = False
            saved_message: Optional[dict[str, Any]] = None

            yield _sse(
                {
                    "type": "meta",
                    "conversation": _public_conversation(updated_conv),
                    "user_message_id": user_message_id,
                    "provider": provider_id,
                    "model": model_id,
                    "attachments": user_attachment_public,
                }
            )
            try:
                budget = int(settings.get("context_tokens") or DEFAULT_CHAT_SETTINGS["context_tokens"])
                summary_id = int(updated_conv.get("summary_message_id") or 0)
                unsummarized = [
                    msg
                    for msg in history_messages
                    if msg.get("role") in ("user", "assistant")
                    and (str(msg.get("content") or "").strip() or message_has_attachments(msg))
                    and int(msg.get("id") or 0) > summary_id
                ]
                memories = list_memories(only_enabled=True)
                estimate = estimate_tokens(_compose_system_prompt(settings, str(updated_conv.get("summary") or ""), memories))
                estimate += estimate_messages_tokens(unsummarized)
                if settings.get("auto_summary", True) and estimate > int(budget * SUMMARY_TRIGGER_RATIO) and len(unsummarized) >= 2:
                    yield _sse({"type": "status", "message": "正在整理较早的对话上下文…"})
                upstream_messages, conv_after, summary_updated, memories_added = await prepare_chat_context(
                    cfg=cfg,
                    proxy=proxy,
                    conversation=updated_conv,
                    history_messages=history_messages,
                    settings=settings,
                    provider=provider,
                    model_id=model_id,
                )
                state["conv"] = conv_after
                state["summary_updated"] = summary_updated
                state["memories_added"] = memories_added
                if summary_updated or memories_added:
                    yield _sse(
                        {
                            "type": "meta",
                            "conversation": _public_conversation(conv_after),
                            "summary_updated": summary_updated,
                            "memories_added": memories_added,
                        }
                    )
                stream = stream_upstream_chat
                if use_tools:
                    stream = creations.stream(conversation_id, user_message_id, mode, content, stream_upstream_chat)
                async for event in stream(provider, model_id, upstream_messages, proxy=proxy):
                    kind = event.get("type")
                    if kind == 'creation':
                        yield _sse(event)
                    elif kind == "delta":
                        text = str(event.get("text") or "")
                        if text:
                            content_parts.append(text)
                            yield _sse({"type": "delta", "text": text})
                    elif kind == "reasoning":
                        text = str(event.get("text") or "")
                        if text:
                            reasoning_parts.append(text)
                            yield _sse({"type": "reasoning", "text": text})
                    elif kind == "usage":
                        usage = {key: value for key, value in event.items() if key != "type"}
                        yield _sse({"type": "usage", **usage})
                    elif kind == "finish":
                        finish_reason = str(event.get("reason") or "") or None
            except ChatUpstreamError as exc:
                error_text = exc.message
            except (asyncio.CancelledError, GeneratorExit):
                cancelled = True
                raise
            except Exception:  # noqa: BLE001
                logger.exception("chat stream failed conversation_id=%s", conversation_id)
                error_text = "对话生成失败，请稍后重试"
            finally:
                final_content = "".join(content_parts)
                final_reasoning = "".join(reasoning_parts)
                final_reason = finish_reason
                if cancelled:
                    final_reason = "interrupted"
                elif error_text and not final_content:
                    final_reason = "error"
                elif not final_reason:
                    final_reason = "stop"
                if final_content or final_reasoning or error_text:
                    try:
                        saved_message = add_message(
                            conversation_id,
                            "assistant",
                            final_content,
                            reasoning=final_reasoning,
                            model=model_id,
                            prompt_tokens=_int_or_none(usage.get("prompt_tokens")),
                            completion_tokens=_int_or_none(usage.get("completion_tokens")),
                            finish_reason=final_reason,
                            error=error_text,
                        )
                    except Exception:  # noqa: BLE001
                        logger.exception("failed to persist assistant message conversation_id=%s", conversation_id)
            if cancelled:
                return
            if error_text:
                yield _sse(
                    {
                        "type": "error",
                        "message": error_text,
                        "message_id": saved_message["id"] if saved_message else None,
                    }
                )
            else:
                latest_conv = get_conversation(conversation_id) or state["conv"]
                yield _sse(
                    {
                        "type": "done",
                        "message_id": saved_message["id"] if saved_message else None,
                        "conversation": _public_conversation(latest_conv),
                        "finish_reason": finish_reason or "stop",
                        "usage": usage,
                        "summary_updated": state["summary_updated"],
                        "memories_added": state["memories_added"],
                    }
                )

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream; charset=utf-8",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    @router.get("/api/chat/memories")
    def chat_list_memories():
        return {"memories": list_memories()}

    @router.post("/api/chat/memories")
    async def chat_add_memory(request: Request):
        body = await _read_json_body(request)
        content = re.sub(r"\s+", " ", str(body.get("content") or "")).strip()
        if not content:
            raise HTTPException(status_code=400, detail="记忆内容不能为空")
        if len(content) > 500:
            raise HTTPException(status_code=400, detail="记忆内容最多 500 字符")
        return {"memory": add_memory(content)}

    @router.patch("/api/chat/memories/{memory_id}")
    async def chat_update_memory(memory_id: int, request: Request):
        body = await _read_json_body(request)
        if "enabled" not in body:
            raise HTTPException(status_code=400, detail="缺少 enabled 字段")
        updated = update_memory(memory_id, enabled=bool(body.get("enabled")))
        if not updated:
            raise HTTPException(status_code=404, detail="记忆不存在")
        return {"memory": updated}

    @router.delete("/api/chat/memories/{memory_id}")
    def chat_delete_memory(memory_id: int):
        if not delete_memory(memory_id):
            raise HTTPException(status_code=404, detail="记忆不存在")
        return {"ok": True}

    @router.get("/api/chat/settings")
    def chat_get_settings():
        return {"settings": load_chat_settings()}

    @router.put("/api/chat/settings")
    async def chat_save_settings(request: Request):
        body = await _read_json_body(request)
        return {"settings": save_chat_settings(body)}

    return router


__all__ = [
    "CHAT_DB_PATH",
    "CHAT_UPLOAD_DIR",
    "PROVIDER_DEFS",
    "DEFAULT_CHAT_SETTINGS",
    "ChatUpstreamError",
    "init_chat_db",
    "build_chat_router",
    "discover_models",
    "create_conversation",
    "get_conversation",
    "list_conversations",
    "update_conversation",
    "delete_conversation",
    "add_message",
    "list_messages",
    "list_memories",
    "add_memory",
    "update_memory",
    "delete_memory",
    "load_chat_settings",
    "save_chat_settings",
    "estimate_tokens",
    "estimate_messages_tokens",
    "compress_chat_image",
    "estimate_image_tokens",
    "attachment_file_path",
    "get_attachment",
    "list_conversation_attachments",
    "store_message_attachments",
    "link_attachments",
    "delete_attachments",
    "hydrate_messages_with_attachments",
    "build_upstream_history",
    "fetch_upstream_models",
    "stream_upstream_chat",
    "complete_upstream_chat",
    "prepare_chat_context",
]
