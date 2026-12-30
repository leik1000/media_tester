import uuid
import asyncio
import os
import hashlib
import hmac
import json
import io
import logging
import mimetypes
import secrets
import sqlite3
import subprocess
import time
from contextlib import contextmanager, asynccontextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import Dict, Any
from urllib.parse import quote, urlparse, unquote

from fastapi import FastAPI, Request, BackgroundTasks, HTTPException, Query
from fastapi.responses import JSONResponse, FileResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.background import BackgroundTask
import requests
import r2_storage as r2
import chat_backend

from tests import run_gemini_image_check as image_runner
from tests import run_video_availability_check as video_runner

@asynccontextmanager
async def lifespan(_app):
    # This deployment runs one Uvicorn worker. Reconcile before accepting new tasks.
    await asyncio.to_thread(reconcile_interrupted_tasks)
    monitor = asyncio.create_task(monitor_task_deadlines())
    try:
        yield
    finally:
        monitor.cancel()
        with suppress(asyncio.CancelledError):
            await monitor


app = FastAPI(lifespan=lifespan)

# Mount static files for the web UI
app.mount("/static", StaticFiles(directory="web"), name="static")

# Only pending/running tasks live here; terminal results are stored in SQLite.
tasks_store: Dict[str, Dict[str, Any]] = {}
DATA_DIR = Path(__file__).resolve().parent / "data"
CONFIG_DB_PATH = DATA_DIR / "config.db"
SESSION_COOKIE = "media_tester_session"
SESSION_TTL_SECONDS = 60 * 60 * 24 * 30
THUMBNAIL_SIZE = (480, 270)
REFERENCE_IMAGE_MAX_BYTES = 20 * 1024 * 1024
ACTIVE_TASK_STATUSES = {"pending", "running"}
TASK_TIMEOUT_SECONDS = {
    "image": max(60, int(os.environ.get("IMAGE_TASK_TIMEOUT_SECONDS", "1200"))),
    "video": max(60, int(os.environ.get("VIDEO_TASK_TIMEOUT_SECONDS", "3600"))),
}
DATA_DIR.mkdir(parents=True, exist_ok=True)


@app.get("/downloads/{relative_path:path}")
def legacy_download(relative_path: str):
    """Old bookmarks resolve to R2; this route never reads a local media file."""
    try:
        return RedirectResponse(r2.legacy_url(f"/downloads/{relative_path}"), status_code=307)
    except r2.R2Error as exc:
        raise HTTPException(400, str(exc)) from exc


@app.exception_handler(r2.R2Error)
async def storage_error(_request, exc):
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@contextmanager
def config_connection():
    conn = sqlite3.connect(CONFIG_DB_PATH)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def summarize_task_data(value: Any) -> Any:
    """Keep diagnostics, not embedded media, without modifying API payloads."""
    if isinstance(value, dict):
        return {
            key: f"[omitted base64: {len(item)} characters]"
            if isinstance(item, str) and (
                key == "b64_json" or (key == "data" and ("mimeType" in value or "mime_type" in value))
            ) else summarize_task_data(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [summarize_task_data(item) for item in value]
    if isinstance(value, str):
        if value.startswith("data:") and ";base64," in value[:256]:
            return f"[omitted data URL: {len(value)} characters]"
        if len(value) > 16384:
            return value[:1024] + f" [truncated: {len(value)} characters total]"
    return value


def init_config_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with config_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS configs (
                name TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS media_tasks (
                id TEXT PRIMARY KEY,
                remote_task_id TEXT,
                type TEXT NOT NULL,
                status TEXT NOT NULL,
                model TEXT NOT NULL,
                prompt TEXT NOT NULL,
                meta TEXT,
                request_payload TEXT,
                logs TEXT NOT NULL DEFAULT '[]',
                error TEXT,
                raw TEXT,
                local_url TEXT,
                remote_url TEXT,
                filename TEXT,
                thumbnail_url TEXT,
                thumbnail_filename TEXT,
                created_at TEXT NOT NULL,
                started_at TEXT,
                finished_at TEXT,
                duration_seconds INTEGER
            )
            """
        )
        columns = {row[1] for row in conn.execute("PRAGMA table_info(media_tasks)").fetchall()}
        if "thumbnail_url" not in columns:
            conn.execute("ALTER TABLE media_tasks ADD COLUMN thumbnail_url TEXT")
        if "thumbnail_filename" not in columns:
            conn.execute("ALTER TABLE media_tasks ADD COLUMN thumbnail_filename TEXT")
        for column, kind in (("object_key", "TEXT"), ("thumbnail_object_key", "TEXT"),
                             ("content_type", "TEXT"), ("size", "INTEGER"), ("sha256", "TEXT"),
                             ("deadline_at", "REAL")):
            if column not in columns:
                conn.execute(f"ALTER TABLE media_tasks ADD COLUMN {column} {kind}")
        # Apply to existing databases as well as fresh installations.
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_media_tasks_created_at "
            "ON media_tasks(created_at DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_media_tasks_type_created_at "
            "ON media_tasks(type, created_at DESC)"
        )


def read_saved_config() -> dict[str, Any]:
    with config_connection() as conn:
        row = conn.execute("SELECT value FROM configs WHERE name = ?", ("default",)).fetchone()
    if not row:
        return {}
    try:
        data = json.loads(row[0])
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def write_saved_config(data: dict[str, Any]) -> None:
    payload = json.dumps(data, ensure_ascii=False)
    with config_connection() as conn:
        conn.execute(
            """
            INSERT INTO configs (name, value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(name) DO UPDATE SET
                value = excluded.value,
                updated_at = CURRENT_TIMESTAMP
            """,
            ("default", payload),
        )


def read_named_config(name: str) -> dict[str, Any]:
    with config_connection() as conn:
        row = conn.execute("SELECT value FROM configs WHERE name = ?", (name,)).fetchone()
    if not row:
        return {}
    try:
        data = json.loads(row[0])
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def write_named_config(name: str, data: dict[str, Any]) -> None:
    payload = json.dumps(data, ensure_ascii=False)
    with config_connection() as conn:
        conn.execute(
            """
            INSERT INTO configs (name, value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(name) DO UPDATE SET
                value = excluded.value,
                updated_at = CURRENT_TIMESTAMP
            """,
            (name, payload),
        )


def hash_password(password: str, salt: str) -> str:
    raw = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return raw.hex()


def ensure_auth_config() -> dict[str, Any]:
    auth = read_named_config("auth")
    if auth.get("username") and auth.get("password_hash") and auth.get("salt"):
        return auth
    salt = secrets.token_hex(16)
    auth = {
        "username": "admin",
        "salt": salt,
        "password_hash": hash_password("admin", salt),
    }
    write_named_config("auth", auth)
    return auth


def verify_credentials(username: str, password: str) -> bool:
    auth = ensure_auth_config()
    expected_username = str(auth.get("username") or "")
    salt = str(auth.get("salt") or "")
    expected_hash = str(auth.get("password_hash") or "")
    if not expected_username or not salt or not expected_hash:
        return False
    candidate_hash = hash_password(password, salt)
    return hmac.compare_digest(username, expected_username) and hmac.compare_digest(candidate_hash, expected_hash)


def session_secret() -> str:
    auth = ensure_auth_config()
    secret = str(auth.get("session_secret") or "")
    if secret:
        return secret
    auth["session_secret"] = secrets.token_hex(32)
    write_named_config("auth", auth)
    return str(auth["session_secret"])


def create_session_token(username: str) -> str:
    expires_at = int(time.time()) + SESSION_TTL_SECONDS
    payload = f"{username}:{expires_at}"
    signature = hmac.new(session_secret().encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}:{signature}"


def valid_session_token(token: str) -> bool:
    try:
        username, expires_at_raw, signature = str(token or "").rsplit(":", 2)
        expires_at = int(expires_at_raw)
    except (ValueError, TypeError):
        return False
    if expires_at < int(time.time()):
        return False
    payload = f"{username}:{expires_at}"
    expected = hmac.new(session_secret().encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return False
    return username == str(ensure_auth_config().get("username") or "")


def is_authenticated(request: Request) -> bool:
    return valid_session_token(request.cookies.get(SESSION_COOKIE, ""))


init_config_db()
ensure_auth_config()


@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path
    public_paths = {"/", "/login", "/api/auth/status", "/api/auth/login"}
    if (
        path in public_paths
        or path.startswith("/static/")
        or path.startswith("/downloads/")
    ):
        return await call_next(request)
    if not is_authenticated(request):
        return JSONResponse(status_code=401, content={"message": "请先登录"})
    return await call_next(request)


def form_value(form, name: str, default: str = "") -> str:
    value = form.get(name)
    if value is None:
        return default
    return str(value)


def form_urls(form) -> list[str]:
    return form_media_urls(form, "image_url")


def form_media_urls(form, *field_names: str) -> list[str]:
    urls: list[str] = []
    for field_name in field_names:
        for value in form.getlist(field_name):
            for line in str(value or "").splitlines():
                line = line.strip()
                if line and line not in urls:
                    urls.append(line)
    return urls


def form_bool(form, name: str, default: bool = False) -> bool:
    value = form.get(name)
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def split_reference_urls(urls: list[str]) -> tuple[list[str], list[str]]:
    # Retain the tuple API, but references are always URLs, never local paths.
    return [r2.legacy_url(str(url).strip()) for url in urls if str(url).strip()], []


def build_proxies(proxy_url: str) -> dict[str, str] | None:
    value = str(proxy_url or "").strip()
    if not value:
        return None
    return {"http": value, "https": value}


async def save_uploaded_images(form) -> list[str]:
    urls: list[str] = []
    for upload in form.getlist("image_file"):
        filename = str(getattr(upload, "filename", "") or "").strip()
        if not filename:
            continue
        try:
            asset = await run_in_threadpool(store_reference_image,
                iter(lambda: upload.file.read(64 * 1024), b""), filename)
            urls.append(asset["url"])
        finally:
            await upload.close()
    return urls


async def save_reference_uploads(
    form,
    field_name: str,
    media_kind: str,
    public_base_url: str = "",
) -> tuple[list[str], list[str]]:
    uploads = [
        upload
        for upload in form.getlist(field_name)
        if str(getattr(upload, "filename", "") or "").strip()
    ]
    if not uploads:
        return [], []
    del public_base_url  # Public addresses come exclusively from backend R2 config.
    keys: list[str] = []
    urls: list[str] = []
    try:
        for upload in uploads:
            filename = str(getattr(upload, "filename", "") or "").strip()
            content_type = str(getattr(upload, "content_type", "") or "").lower()
            if content_type and not content_type.startswith(f"{media_kind}/"):
                raise HTTPException(
                    status_code=400,
                    detail=f"{filename} 不是有效的{media_kind}文件",
                )
            suffix = Path(filename).suffix.lower()
            if not suffix:
                suffix = mimetypes.guess_extension(content_type) or ""
            if media_kind == "image":
                asset = await run_in_threadpool(store_reference_image,
                    iter(lambda: upload.file.read(64 * 1024), b""), filename)
                keys.extend(asset["_object_keys"])
            else:
                key = r2.object_key(f"references/{media_kind}", f"{uuid.uuid4().hex}{suffix}")
                asset = await run_in_threadpool(r2.upload_chunks,
                    iter(lambda: upload.file.read(1024 * 1024), b""), key,
                    content_type or f"{media_kind}/octet-stream")
                keys.append(key)
            urls.append(asset["url"])
    except Exception:
        await run_in_threadpool(cleanup_objects, keys)
        raise
    finally:
        for upload in uploads:
            await upload.close()
    return keys, urls


def cleanup_objects(keys: list[str]) -> None:
    for key in keys:
        try:
            r2.delete(key)
        except Exception:
            logging.exception("Unable to clean up R2 object %s", key)


def prepare_reference_urls(urls: list[str], media_kind: str, proxy_url: str = "") -> list[str]:
    result = []
    for value in urls:
        value = r2.legacy_url(value)
        validate_http_reference_urls([value], "参考素材")
        if r2.key_from_url(value):
            result.append(value)
        elif media_kind == "image":
            result.append(import_reference_image_url(value, proxy_url)["url"])
        else:
            with requests.get(value, stream=True, timeout=(15, 120),
                              proxies=build_proxies(proxy_url)) as response:
                response.raise_for_status()
                content_type = response.headers.get("content-type", "").split(";", 1)[0]
                suffix = Path(urlparse(value).path).suffix or mimetypes.guess_extension(content_type) or ".bin"
                key = r2.object_key(f"references/{media_kind}", f"{uuid.uuid4().hex}{suffix}")
                asset = r2.upload_chunks(response.iter_content(1024 * 1024), key,
                                         content_type or "application/octet-stream")
                result.append(asset["url"])
    return result


def validate_http_reference_urls(urls: list[str], label: str) -> None:
    for value in urls:
        parsed = urlparse(str(value or "").strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise HTTPException(status_code=400, detail=f"{label}必须是完整的 HTTP(S) URL")


def now_label() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def json_loads(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


def task_meta(task_type: str, settings: dict[str, Any]) -> str:
    if task_type == "image":
        meta = f"{settings.get('image_size')} · {settings.get('aspect_ratio')}"
        if image_runner.supports_openai_quality(str(settings.get("model") or "")):
            meta = f"{meta} · {settings.get('quality') or image_runner.DEFAULT_OPENAI_QUALITY}"
        return meta
    parts = []
    if settings.get("variant"):
        parts.append(str(settings["variant"]))
    if settings.get("duration") is not None:
        parts.append(f"{settings['duration']}s")
    if settings.get("aspect_ratio"):
        parts.append(str(settings["aspect_ratio"]))
    if settings.get("resolution"):
        parts.append(str(settings["resolution"]))
    if settings.get("count") and int(settings.get("count") or 1) > 1:
        parts.append(f"x{settings['count']}")
    return " · ".join(parts) or "自动参数"


def db_create_task(task_id: str, task_type: str, settings: dict[str, Any]) -> None:
    now = now_label()
    with config_connection() as conn:
        conn.execute(
            """
            INSERT INTO media_tasks (
                id, type, status, model, prompt, meta, logs, created_at, deadline_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                task_id,
                task_type,
                "pending",
                str(settings.get("model") or ""),
                str(settings.get("prompt") or ""),
                task_meta(task_type, settings),
                "[]",
                now,
                time.time() + TASK_TIMEOUT_SECONDS[task_type],
            ),
        )


def db_update_task(task_id: str, *, only_active: bool = False, **fields: Any) -> bool:
    allowed = {
        "remote_task_id", "status", "request_payload", "logs", "error", "raw",
        "local_url", "remote_url", "filename", "thumbnail_url",
        "thumbnail_filename", "started_at", "finished_at", "duration_seconds",
        "object_key", "thumbnail_object_key", "content_type", "size", "sha256",
    }
    updates = []
    values = []
    for key, value in fields.items():
        if key not in allowed:
            continue
        if key in {"request_payload", "raw"}:
            value = summarize_task_data(value)
        if key in {"request_payload", "logs", "raw"}:
            value = json_dumps(value)
        updates.append(f"{key} = ?")
        values.append(value)
    if not updates:
        return False
    values.append(task_id)
    with config_connection() as conn:
        guard = " AND status IN ('pending', 'running')" if only_active else ""
        return conn.execute(f"UPDATE media_tasks SET {', '.join(updates)} WHERE id = ?{guard}", values).rowcount == 1


class TaskTrackingEnded(Exception):
    """The persisted task is already terminal; late callbacks must not change it."""


def update_active_task(task_id: str, **fields: Any) -> None:
    if not db_update_task(task_id, only_active=True, **fields):
        raise TaskTrackingEnded(task_id)


def check_task_active(task_id: str) -> None:
    with config_connection() as conn:
        row = conn.execute("SELECT status FROM media_tasks WHERE id = ?", (task_id,)).fetchone()
    if not row or row[0] not in ACTIVE_TASK_STATUSES:
        raise TaskTrackingEnded(task_id)


def db_mark_started(task_id: str, store: dict[str, Any]) -> None:
    started_at = now_label()
    store["started_at"] = started_at
    store["started_ts"] = time.time()
    update_active_task(task_id, status="running", started_at=started_at, logs=store.get("logs") or [])


def db_mark_finished(task_id: str, store: dict[str, Any], status: str, **asset_fields: Any) -> None:
    finished_at = now_label()
    duration = None
    started_ts = store.get("started_ts")
    if started_ts:
        duration = max(0, int(round(time.time() - float(started_ts))))
    store["finished_at"] = finished_at
    store["duration_seconds"] = duration
    db_update_task(
        task_id,
        only_active=True,
        status=status,
        finished_at=finished_at,
        duration_seconds=duration,
        logs=store.get("logs") or [],
        error=store.get("error"),
        raw=store.get("raw"),
        **asset_fields,
    )
    # Evict only after the terminal state has been committed successfully.
    tasks_store.pop(task_id, None)


def end_task_tracking(task_id: str, reason: str) -> bool:
    """Commit a terminal state atomically; preserve logs, assets and remote task IDs."""
    with config_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT status, logs FROM media_tasks WHERE id = ?", (task_id,)
        ).fetchone()
        if not row:
            raise HTTPException(404, "任务不存在")
        if row[0] not in ACTIVE_TASK_STATUSES:
            return False
        logs = json_loads(row[1], [])
        logs.append(f"[系统] {reason}")
        conn.execute(
            "UPDATE media_tasks SET status = 'error', error = ?, logs = ?, finished_at = ? "
            "WHERE id = ? AND status IN ('pending', 'running')",
            (reason, json_dumps(logs), now_label(), task_id),
        )
    tasks_store.pop(task_id, None)
    return True


def reconcile_interrupted_tasks() -> None:
    """Recover legacy saved assets; close tasks whose single-process executor was lost."""
    with config_connection() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT id, local_url, object_key, logs FROM media_tasks WHERE status IN ('pending', 'running')"
        ).fetchall()
    for row in rows:
        try:
            info = None
            url = row["local_url"]
            key = row["object_key"]
            if url:
                try:
                    if url.startswith('/downloads/'):
                        url = r2.legacy_url(url)
                    key = key or r2.key_from_url(url)
                    if key:
                        info = r2.head(key)
                except Exception:
                    logging.exception("Could not verify interrupted task asset: %s", row["id"])
            if info and int(info.get("ContentLength", 0)) > 0:
                logs = json_loads(row["logs"], [])
                logs.append("[系统] 启动恢复：已核实 R2 资产存在，恢复为完成。历史实际完成时间和耗时未知。")
                db_update_task(
                    row["id"], only_active=True, status="completed", error=None, logs=logs,
                    local_url=url, object_key=key, content_type=info.get("ContentType"),
                    size=info.get("ContentLength"), finished_at=now_label(), duration_seconds=None,
                )
            else:
                reason = "服务重启后，原任务执行已中断，已结束本地跟踪。"
                if row["local_url"]:
                    reason += "已有资产地址已保留，但本次未能验证，请检查日志和资产。"
                end_task_tracking(row["id"], reason)
        except Exception:
            logging.exception("Failed to reconcile interrupted task: %s", row["id"])


def expire_overdue_tasks() -> None:
    with config_connection() as conn:
        ids = [row[0] for row in conn.execute(
            "SELECT id FROM media_tasks WHERE status IN ('pending', 'running') AND deadline_at <= ?",
            (time.time(),),
        ).fetchall()]
    for task_id in ids:
        end_task_tracking(task_id, "任务超过总时限，已结束本地跟踪；上游任务未必已取消。")


async def monitor_task_deadlines() -> None:
    while True:
        try:
            # Do not share Starlette's thread limiter with long-running generation calls.
            await asyncio.to_thread(expire_overdue_tasks)
        except Exception:
            logging.exception("Task deadline monitor failed; will retry")
        await asyncio.sleep(15)


def db_task_to_client(row: sqlite3.Row, include_detail: bool = True) -> dict[str, Any]:
    status = str(row["status"] or "")
    local_url = row["local_url"]
    thumbnail_url = row["thumbnail_url"]
    task = {
        "id": row["id"],
        "taskId": row["id"],
        "internal_task_id": row["id"],
        "api_task_id": row["remote_task_id"],
        "apiTaskId": row["remote_task_id"],
        "type": row["type"],
        "status": status,
        "model": row["model"],
        "prompt": row["prompt"],
        "meta": row["meta"],
        "url": local_url,
        "local_url": local_url,
        "thumbnail_url": thumbnail_url,
        "thumbnailUrl": thumbnail_url,
        "image_url": local_url if row["type"] == "image" else None,
        "media_url": local_url if row["type"] == "video" else None,
        "asset": {
            "url": local_url,
            "filename": row["filename"],
            "remote_url": row["remote_url"],
            "thumbnail_url": thumbnail_url,
            "thumbnailUrl": thumbnail_url,
            "thumbnail_filename": row["thumbnail_filename"],
            "object_key": row["object_key"],
            "thumbnail_object_key": row["thumbnail_object_key"],
            "content_type": row["content_type"],
            "size": row["size"],
            "createdAt": row["created_at"],
        } if local_url else None,
        "remote_url": row["remote_url"],
        "filename": row["filename"],
        "object_key": row["object_key"],
        "thumbnail_object_key": row["thumbnail_object_key"],
        "content_type": row["content_type"],
        "size": row["size"],
        "thumbnail_filename": row["thumbnail_filename"],
        "logs": json_loads(row["logs"], []) if include_detail else [],
        "error": row["error"],
        "createdAt": row["created_at"],
        "startedAt": row["started_at"],
        "finishedAt": row["finished_at"],
        "durationSeconds": row["duration_seconds"],
    }
    if include_detail:
        request_payload = json_loads(row["request_payload"], None)
        task["raw"] = json_loads(row["raw"], None)
        task["request_payload"] = request_payload
        task["requestPayload"] = request_payload
    return task


def db_get_task(task_id: str, include_detail: bool = True) -> dict[str, Any] | None:
    columns = "*" if include_detail else (
        "id, remote_task_id, type, status, model, prompt, meta, "
        "local_url, remote_url, filename, thumbnail_url, thumbnail_filename, "
        "error, created_at, started_at, finished_at, duration_seconds, logs, "
        "object_key, thumbnail_object_key, content_type, size, sha256"
    )
    with config_connection() as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(f"SELECT {columns} FROM media_tasks WHERE id = ?", (task_id,)).fetchone()
    if not row:
        return None
    task = db_task_to_client(row, include_detail=include_detail)
    task["logs"] = json_loads(row["logs"], [])
    if include_detail:
        for key in ("raw", "request_payload", "requestPayload"):
            task[key] = summarize_task_data(task[key])
    return task


def db_list_tasks(page: int = 1, page_size: int = 25, task_type: str = "all", gallery_filter: str = "all") -> dict[str, Any]:
    page = max(1, int(page or 1))
    page_size = min(100, max(1, int(page_size or 25)))
    task_type = str(task_type or "all").strip().lower()
    gallery_filter = str(gallery_filter or "all").strip().lower()
    if gallery_filter not in {"all", "assets", "image", "video", "errors"}:
        gallery_filter = "all"
    conditions = []
    params: list[Any] = []
    if task_type in {"image", "video"}:
        conditions.append("type = ?")
        params.append(task_type)
    if gallery_filter in {"assets", "image", "video"}:
        conditions.extend(["status = 'completed'", "TRIM(COALESCE(local_url, '')) <> ''", "type IN ('image', 'video')"])
        if gallery_filter in {"image", "video"}:
            conditions.append("type = ?")
            params.append(gallery_filter)
    elif gallery_filter == "errors":
        conditions.append("status IN ('failed', 'error')")
    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    with config_connection() as conn:
        conn.row_factory = sqlite3.Row
        total = int(conn.execute(f"SELECT COUNT(*) FROM media_tasks {where}", params).fetchone()[0])
        total_pages = max(1, (total + page_size - 1) // page_size)
        page = min(page, total_pages)
        offset = (page - 1) * page_size
        active_tasks = [dict(row) for row in conn.execute(
            "SELECT id, type, status, model, prompt, meta, created_at AS createdAt "
            "FROM media_tasks WHERE status IN ('pending', 'running') ORDER BY created_at DESC"
        ).fetchall()]
        # raw can contain megabytes of base64 image data. Exclude detail fields
        # in SQL, rather than reading them and discarding them during serialization.
        rows = conn.execute(
            "SELECT id, remote_task_id, type, status, model, prompt, meta, "
            "local_url, remote_url, filename, thumbnail_url, thumbnail_filename, "
            "object_key, thumbnail_object_key, content_type, size, sha256, "
            "error, created_at, started_at, finished_at, duration_seconds "
            f"FROM media_tasks {where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (*params, page_size, offset),
        ).fetchall()
    total_pages = max(1, (total + page_size - 1) // page_size)
    return {
        "tasks": [db_task_to_client(row, include_detail=False) for row in rows],
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": total_pages,
        "type": task_type if task_type in {"image", "video"} else "all",
        "filter": gallery_filter,
        "active_tasks": active_tasks,
    }


def choose_image_suffix(mime_type: str) -> str:
    suffix = mimetypes.guess_extension(str(mime_type or "").split(";", 1)[0].strip())
    if suffix == ".jpe":
        return ".jpg"
    return suffix or ".png"


def save_image_thumbnail(image_bytes: bytes, asset_id: str) -> dict[str, str] | None:
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(image_bytes)) as image:
            with image.convert("RGB") as rgb:
                with ImageOps.fit(rgb, THUMBNAIL_SIZE, method=Image.Resampling.LANCZOS) as fitted:
                    output = io.BytesIO()
                    fitted.save(output, "JPEG", quality=82, optimize=True)
    except Exception:
        return None
    name = f"thumb_{asset_id}.jpg"
    asset = r2.upload_bytes(output.getvalue(), r2.object_key("thumbnails", name), "image/jpeg")
    return {"thumbnail_url": asset["url"], "thumbnail_filename": name,
            "thumbnail_object_key": asset["object_key"]}


def save_video_thumbnail(source_url: str, asset_id: str) -> dict[str, str] | None:
    filters = "scale=480:270:force_original_aspect_ratio=increase,crop=480:270"
    for seek in ("1", "0"):
        try:
            result = subprocess.run(
                [
                    "ffmpeg", "-nostdin", "-ss", seek, "-i", source_url,
                    "-vf", filters, "-frames:v", "1", "-q:v", "4",
                    "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode == 0 and result.stdout:
            name = f"thumb_{asset_id}.jpg"
            asset = r2.upload_bytes(result.stdout, r2.object_key("thumbnails", name), "image/jpeg")
            return {"thumbnail_url": asset["url"], "thumbnail_filename": name,
                    "thumbnail_object_key": asset["object_key"]}
    return None


def store_reference_image(chunks, name: str) -> dict[str, str]:
    from PIL import Image

    asset_id = uuid.uuid4().hex
    uploaded_keys = []
    try:
        output = io.BytesIO()
        for chunk in chunks:
            if output.tell() + len(chunk) > REFERENCE_IMAGE_MAX_BYTES:
                raise HTTPException(400, "参考图片不能超过 20 MB")
            output.write(chunk)
        data = output.getvalue()
        with Image.open(io.BytesIO(data)) as image:
            image_format = image.format
            image.verify()
        suffix = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "GIF": ".gif"}.get(image_format)
        if not suffix:
            raise HTTPException(400, "仅支持 JPEG、PNG、WebP、GIF 图片")
        thumbnail = save_image_thumbnail(data, asset_id)
        if not thumbnail:
            raise HTTPException(400, "图片无法解码或生成预览")
        uploaded_keys.append(thumbnail["thumbnail_object_key"])
        filename = f"reference_{asset_id}{suffix}"
        asset = r2.upload_bytes(data, r2.object_key("references/image", filename),
                                Image.MIME[image_format])
        uploaded_keys.append(asset["object_key"])
        return {"id": asset_id, "name": name or filename, "url": asset["url"],
                "thumbnailUrl": thumbnail["thumbnail_url"], "_object_keys": uploaded_keys}
    except Exception as exc:
        cleanup_objects(uploaded_keys)
        if isinstance(exc, r2.R2Error):
            raise
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(400, "参考图片无效或保存失败") from exc


def import_reference_image_url(url: str, proxy_url: str = "") -> dict[str, str]:
    url = r2.legacy_url(url)
    key = r2.key_from_url(url)
    if key:
        metadata = r2.head(key)
        if not metadata:
            raise HTTPException(404, "R2 参考图片不存在")
        if not metadata.get("ContentType", "").startswith("image/"):
            raise HTTPException(400, "该素材不是有效图片")
        with config_connection() as conn:
            row = conn.execute("SELECT thumbnail_url FROM media_tasks WHERE local_url = ? LIMIT 1", (url,)).fetchone()
        return {"id": uuid.uuid4().hex, "name": Path(key).name, "url": url,
                "thumbnailUrl": (row[0] if row else None) or url}
    if urlparse(url).scheme not in {"http", "https"} or not urlparse(url).netloc:
        raise HTTPException(400, "请输入完整的 HTTP(S) 图片地址")
    try:
        with requests.get(url, stream=True, timeout=(10, 30),
                          proxies=build_proxies(proxy_url)) as response:
            response.raise_for_status()
            started = time.monotonic()

            def chunks():
                for chunk in response.iter_content(64 * 1024):
                    if time.monotonic() - started > 60:
                        raise HTTPException(400, "图片下载超时，请重试")
                    yield chunk

            return store_reference_image(chunks(), Path(unquote(urlparse(url).path)).name)
    except requests.RequestException as exc:
        raise HTTPException(400, "图片下载失败，请检查地址或代理设置") from exc


@app.post("/api/reference-images")
async def import_reference_image(request: Request):
    form = await request.form()
    upload = form.get("image_file")
    if upload is not None and getattr(upload, "filename", None):
        try:
            return await run_in_threadpool(
                store_reference_image,
                iter(lambda: upload.file.read(64 * 1024), b""),
                upload.filename,
            )
        finally:
            await upload.close()
    return await run_in_threadpool(
        import_reference_image_url, form_value(form, "url").strip(),
        form_value(form, "proxy_url").strip(),
    )


def save_image_asset(image_bytes: bytes, mime_type: str, settings: dict[str, Any]) -> dict[str, Any]:
    asset_id = uuid.uuid4().hex
    suffix = choose_image_suffix(mime_type)
    filename = f"image_{asset_id}{suffix}"
    stored = r2.upload_bytes(image_bytes, r2.object_key("images", filename), mime_type)
    try:
        thumbnail = save_image_thumbnail(image_bytes, asset_id) or {}
    except Exception:
        cleanup_objects([stored["object_key"]])
        raise
    model = str(settings.get("model") or "")
    meta = f"{settings.get('image_size')} · {settings.get('aspect_ratio')}"
    if image_runner.supports_openai_quality(model):
        meta = f"{meta} · {settings.get('quality') or image_runner.DEFAULT_OPENAI_QUALITY}"
    return {
        "id": asset_id,
        "type": "image",
        "status": "completed",
        **stored,
        "thumbnail_url": thumbnail.get("thumbnail_url"),
        "thumbnail_filename": thumbnail.get("thumbnail_filename"),
        "thumbnail_object_key": thumbnail.get("thumbnail_object_key"),
        "model": model,
        "prompt": str(settings.get("prompt") or ""),
        "meta": meta,
        "createdAt": now_label(),
    }


def save_video_asset(media_url: str, settings: dict[str, Any]) -> dict[str, Any]:
    asset_id = uuid.uuid4().hex
    with requests.get(
        media_url,
        allow_redirects=True,
        timeout=int(settings["request_timeout"]),
        proxies=settings.get("proxies"),
        stream=True,
    ) as response:
        response.raise_for_status()
        suffix = video_runner.choose_suffix(str(response.headers.get("content-type") or ""), media_url)
        filename = f"video_{asset_id}{suffix}"
        content_type = str(response.headers.get("content-type") or "").split(";", 1)[0]
        content_type = content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
        stored = r2.upload_chunks(response.iter_content(1024 * 1024),
                                  r2.object_key("videos", filename), content_type,
                                  expected_size=(int(response.headers["Content-Length"])
                                      if response.headers.get("Content-Length") and not response.headers.get("Content-Encoding")
                                      else None))
    try:
        thumbnail = save_video_thumbnail(stored["url"], asset_id) or {}
    except Exception:
        cleanup_objects([stored["object_key"]])
        raise
    return {
        "id": asset_id,
        "type": "video",
        "status": "completed",
        **stored,
        "remote_url": media_url,
        "thumbnail_url": thumbnail.get("thumbnail_url"),
        "thumbnail_filename": thumbnail.get("thumbnail_filename"),
        "thumbnail_object_key": thumbnail.get("thumbnail_object_key"),
        "model": str(settings.get("model") or ""),
        "prompt": str(settings.get("prompt") or ""),
        "meta": f"{settings.get('duration')}s · {settings.get('aspect_ratio')}",
        "createdAt": now_label(),
    }

@app.get("/")
def read_root(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/login")
    return FileResponse("web/index.html")


@app.get("/login")
def read_login(request: Request):
    if is_authenticated(request):
        return RedirectResponse(url="/")
    return FileResponse("web/login.html")


@app.get("/api/auth/status")
def auth_status(request: Request):
    auth = ensure_auth_config()
    return {
        "authenticated": is_authenticated(request),
        "username": str(auth.get("username") or "admin"),
    }


@app.post("/api/auth/login")
async def login(request: Request):
    data = await request.json()
    username = str(data.get("username") or "").strip()
    password = str(data.get("password") or "")
    if not verify_credentials(username, password):
        return JSONResponse(status_code=401, content={"message": "用户名或密码错误"})
    response = JSONResponse(content={"status": "ok", "username": username})
    response.set_cookie(
        SESSION_COOKIE,
        create_session_token(username),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
    )
    return response


@app.post("/api/auth/logout")
def logout():
    response = JSONResponse(content={"status": "ok"})
    response.delete_cookie(SESSION_COOKIE)
    return response


@app.post("/api/auth/update")
async def update_auth(request: Request):
    data = await request.json()
    new_username = str(data.get("username") or "").strip()
    new_password = str(data.get("password") or "")
    auth = ensure_auth_config()
    if not new_username:
        return JSONResponse(status_code=400, content={"message": "用户名不能为空"})
    auth["username"] = new_username
    if new_password:
        auth["salt"] = secrets.token_hex(16)
        auth["password_hash"] = hash_password(new_password, str(auth["salt"]))
    auth["session_secret"] = secrets.token_hex(32)
    write_named_config("auth", auth)
    response = JSONResponse(content={"status": "ok", "username": new_username})
    response.set_cookie(
        SESSION_COOKIE,
        create_session_token(new_username),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
    )
    return response


@app.get("/api/config")
def get_config():
    return {"config": read_saved_config()}


@app.post("/api/config")
async def save_config(request: Request):
    data = await request.json()
    if not isinstance(data, dict):
        return JSONResponse(status_code=400, content={"message": "配置必须是 JSON 对象"})
    write_saved_config(data)
    return {"status": "ok"}


@app.get("/api/tasks")
def list_tasks(
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    type: str = Query("all"),
    filter: str = Query("all"),
):
    return db_list_tasks(page, page_size, type, filter)


@app.get("/api/task/{task_id}/download")
def download_task_asset(task_id: str):
    task = db_get_task(task_id, include_detail=False)
    if not task or task["status"] != "completed" or not task["url"]:
        raise HTTPException(404, "素材不存在")
    key = task.get("object_key") or r2.key_from_url(r2.legacy_url(task["url"]))
    if not key:
        raise HTTPException(404, "素材尚未迁移到 R2")
    response = r2.open_object(key)
    body = response["Body"]
    filename = task.get("filename") or Path(key).name
    return StreamingResponse(
        body.iter_chunks(chunk_size=1024 * 1024),
        media_type=response.get("ContentType", "application/octet-stream"),
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}",
                 "Content-Length": str(response["ContentLength"])},
        background=BackgroundTask(body.close),
    )


def run_image_task(internal_task_id: str, settings: dict):
    store = tasks_store.get(internal_task_id)
    if store is None:
        return
    store["status"] = "running"
    store["logs"].append("图片请求已开始。")
    try:
        db_mark_started(internal_task_id, store)
        payload = image_runner.build_payload(settings)
        store["request_payload"] = summarize_task_data(payload)
        update_active_task(internal_task_id, request_payload=store["request_payload"])
        store["logs"].append("图片请求参数已构建。")
        update_active_task(internal_task_id, logs=store["logs"])
        data = image_runner.create_image(settings, payload)
        del payload
        store["logs"].append("已收到图片响应。")
        update_active_task(internal_task_id, logs=store["logs"])
        image_bytes, mime_type = image_runner.extract_inline_image(data, proxies=settings.get("proxies"))
        check_task_active(internal_task_id)
        asset = save_image_asset(image_bytes, mime_type, settings)
        del image_bytes
        store["logs"].append(f"已保存到 R2：{asset['filename']}。")

        store["image_url"] = asset["url"]
        store["asset"] = asset
        store["thumbnail_url"] = asset.get("thumbnail_url")
        store["raw"] = summarize_task_data(data)
        del data
        db_mark_finished(
            internal_task_id, store, "completed",
            local_url=asset["url"],
            filename=asset["filename"],
            thumbnail_url=asset.get("thumbnail_url"),
            thumbnail_filename=asset.get("thumbnail_filename"),
            **{key: asset.get(key) for key in ("object_key", "thumbnail_object_key", "content_type", "size", "sha256")},
        )
    except TaskTrackingEnded:
        tasks_store.pop(internal_task_id, None)
    except Exception as e:
        store["error"] = str(e)
        store["logs"].append(f"错误：{str(e)}")
        db_mark_finished(internal_task_id, store, "error")


@app.post("/api/image")
async def generate_image(request: Request, background_tasks: BackgroundTasks):
    form = await request.form()
    reference_urls = form_urls(form)
    settings = {
        "base_url": form_value(form, "base_url", image_runner.DEFAULT_BASE_URL),
        "proxy_url": form_value(form, "proxy_url"),
        "api_key": form_value(form, "api_key"),
        "model": form_value(form, "model", image_runner.DEFAULT_MODEL),
        "prompt": form_value(form, "prompt", image_runner.DEFAULT_PROMPT),
        "aspect_ratio": form_value(form, "aspect_ratio", image_runner.DEFAULT_ASPECT_RATIO),
        "image_size": form_value(form, "image_size", image_runner.DEFAULT_IMAGE_SIZE),
        "quality": form_value(form, "quality", image_runner.DEFAULT_OPENAI_QUALITY),
    }
    model = settings["model"]
    nano_banana_models = {
        image_runner.NANO_BANANA_2_1_MODEL: ("Nano Banana 2.1", image_runner.NANO_BANANA_2_1_MAX_REFERENCES),
        image_runner.NANO_BANANA_3_MODEL: ("Nano Banana 3", image_runner.NANO_BANANA_3_MAX_REFERENCES),
    }
    if model in nano_banana_models or model in image_runner.GPT_IMAGE_2_6_MODELS:
        uploads = [item for item in form.getlist("image_file") if str(getattr(item, "filename", "") or "").strip()]
        if model in nano_banana_models:
            label, limit = nano_banana_models[model]
            ratios = image_runner.ASPECT_RATIO_OPTIONS
        else:
            label = "GPT Image 2.6"
            ratios = image_runner.GPT_IMAGE_RATIOS
            limit = image_runner.GPT_IMAGE_2_6_MAX_REFERENCES
        error = None
        if settings["aspect_ratio"] not in ratios:
            error = f"{label} 不支持该图片比例"
        elif settings["image_size"] not in image_runner.IMAGE_SIZE_OPTIONS:
            error = f"{label} 仅支持 1K、2K、4K 尺寸"
        elif len(reference_urls) + len(uploads) > limit:
            error = f"{label} 最多支持 {limit} 张参考图"
        if error:
            for upload in uploads:
                await upload.close()
            raise HTTPException(status_code=400, detail=error)

    uploaded_urls = await save_uploaded_images(form)
    remote_urls, _ = split_reference_urls(reference_urls)
    remote_urls = await run_in_threadpool(prepare_reference_urls, remote_urls, "image", settings["proxy_url"])
    settings["image_url"] = remote_urls + uploaded_urls
    settings["image_file"] = []
    settings["request_timeout"] = 600
    settings["proxies"] = build_proxies(settings.get("proxy_url", ""))

    internal_task_id = str(uuid.uuid4())
    tasks_store[internal_task_id] = {
        "type": "image",
        "status": "pending",
        "logs": [],
        "image_url": None,
        "raw": None,
        "error": None,
        "request_payload": None,
    }
    db_create_task(internal_task_id, "image", settings)

    background_tasks.add_task(run_image_task, internal_task_id, settings)
    return {"internal_task_id": internal_task_id}

def run_video_task(internal_task_id: str, settings: dict):
    store = tasks_store.get(internal_task_id)
    if store is None:
        return
    store["status"] = "running"
    store["logs"].append("视频请求已开始。")
    try:
        db_mark_started(internal_task_id, store)
        payload = video_runner.build_payload(settings)
        store["request_payload"] = summarize_task_data(payload)
        store["logs"].append("视频请求参数已构建。")
        update_active_task(internal_task_id, request_payload=store["request_payload"], logs=store["logs"])
        create_data = video_runner.create_task(settings, payload)
        del payload
        api_task_id = video_runner.extract_task_id(create_data)
        store["api_task_id"] = api_task_id
        store["logs"].append(f"远程任务 ID：{api_task_id}")
        # Keep a late upstream ID for diagnostics even when tracking has just ended.
        db_update_task(internal_task_id, remote_task_id=api_task_id)
        update_active_task(internal_task_id, logs=store["logs"])
        
        poll_settings = {**settings, "check_active": lambda: check_task_active(internal_task_id)}
        result = video_runner.poll_task(poll_settings, api_task_id)
        check_task_active(internal_task_id)
        status = str(result.get("status") or "").strip().lower()
        
        if status != "completed":
            message = video_runner.extract_error_message(result) or "视频任务失败。"
            store["error"] = message
            store["raw"] = summarize_task_data(result)
            store["logs"].append(f"错误：{message}")
            db_mark_finished(internal_task_id, store, "failed")
            return
             
        media_url = video_runner.resolve_media_url(result)
        store["logs"].append("正在流式转存视频到 R2。")
        update_active_task(internal_task_id, logs=store["logs"])
        asset = save_video_asset(media_url, settings)
        store["logs"].append(f"已保存到 R2：{asset['filename']}。")
        store["media_url"] = asset["url"]
        store["remote_url"] = media_url
        store["asset"] = asset
        store["thumbnail_url"] = asset.get("thumbnail_url")
        store["raw"] = summarize_task_data(result)
        db_mark_finished(
            internal_task_id, store, "completed",
            local_url=asset["url"],
            remote_url=media_url,
            filename=asset["filename"],
            thumbnail_url=asset.get("thumbnail_url"),
            thumbnail_filename=asset.get("thumbnail_filename"),
            **{key: asset.get(key) for key in ("object_key", "thumbnail_object_key", "content_type", "size", "sha256")},
        )
    except TaskTrackingEnded:
        tasks_store.pop(internal_task_id, None)
    except Exception as e:
        store["error"] = str(e)
        store["logs"].append(f"错误：{str(e)}")
        db_mark_finished(internal_task_id, store, "error")

@app.post("/api/video")
async def generate_video(request: Request, background_tasks: BackgroundTasks):
    """视频生成（fish2api /v1/videos 契约）：参考素材统一转存 media_tester 自己的 R2 后传公网 URL。"""
    form = await request.form()
    model = form_value(form, "model", video_runner.DEFAULT_MODEL).strip()
    duration_raw = form_value(form, "duration").strip()
    duration = None
    if duration_raw:
        try:
            duration = int(float(duration_raw))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="视频时长必须是整数") from exc
    aspect_ratio = form_value(form, "aspect_ratio").strip()
    resolution = form_value(form, "resolution").strip()
    variant = form_value(form, "variant").strip()
    count_raw = form_value(form, "count").strip()
    try:
        count = int(count_raw) if count_raw else 1
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="生成数量必须是整数") from exc
    if count < 1:
        raise HTTPException(status_code=400, detail="生成数量必须大于 0")
    proxy_url = form_value(form, "proxy_url")

    image_urls: list[str] = []
    video_urls: list[str] = []
    audio_urls: list[str] = []
    start_frame = ""
    end_frame = ""
    source_video = ""
    uploaded_keys: list[str] = []
    try:
        for field_name, media_kind, bucket in (
            ("image_file", "image", image_urls),
            ("video_file", "video", video_urls),
            ("audio_file", "audio", audio_urls),
        ):
            keys, urls = await save_reference_uploads(form, field_name, media_kind)
            uploaded_keys.extend(keys)
            bucket.extend(urls)
        for field_name, media_kind in (
            ("start_frame_file", "image"),
            ("end_frame_file", "image"),
            ("source_video_file", "video"),
        ):
            keys, urls = await save_reference_uploads(form, field_name, media_kind)
            uploaded_keys.extend(keys)
            if urls:
                if field_name == "start_frame_file":
                    start_frame = urls[0]
                elif field_name == "end_frame_file":
                    end_frame = urls[0]
                else:
                    source_video = urls[0]

        async def _remote_urls(field_names: tuple[str, ...], media_kind: str, single: bool = False):
            values = form_media_urls(form, *field_names)
            if not values:
                return "" if single else []
            prepared = await run_in_threadpool(
                prepare_reference_urls,
                values[:1] if single else values,
                media_kind,
                proxy_url,
            )
            if single:
                return prepared[0] if prepared else ""
            return prepared

        image_urls.extend(await _remote_urls(("image_url", "image_urls", "reference_images"), "image"))
        video_urls.extend(await _remote_urls(("video_url", "video_urls", "reference_videos", "reference_video"), "video"))
        audio_urls.extend(await _remote_urls(("audio_url", "audio_urls", "reference_audios", "reference_audio"), "audio"))
        if not start_frame:
            start_frame = await _remote_urls(("start_frame",), "image", single=True)
        if not end_frame:
            end_frame = await _remote_urls(("end_frame",), "image", single=True)
        if not source_video:
            source_video = await _remote_urls(("source_video", "source_videos"), "video", single=True)

        validate_http_reference_urls(image_urls, "参考图片")
        validate_http_reference_urls(video_urls, "参考视频")
        validate_http_reference_urls(audio_urls, "参考音频")
        if start_frame:
            validate_http_reference_urls([start_frame], "首帧图片")
        if end_frame:
            validate_http_reference_urls([end_frame], "尾帧图片")
        if source_video:
            validate_http_reference_urls([source_video], "源视频")
    except Exception:
        cleanup_objects(uploaded_keys)
        raise

    generate_audio = None
    if form.get("generate_audio") is not None:
        generate_audio = form_bool(form, "generate_audio", False)

    settings = {
        "base_url": form_value(form, "base_url", video_runner.DEFAULT_BASE_URL),
        "proxy_url": proxy_url,
        "api_key": form_value(form, "api_key"),
        "create_path": video_runner.DEFAULT_CREATE_PATH,
        "status_path": video_runner.DEFAULT_STATUS_PATH,
        "model": model,
        "variant": variant,
        "prompt": form_value(form, "prompt", video_runner.DEFAULT_PROMPT),
        "aspect_ratio": aspect_ratio,
        "size": form_value(form, "size"),
        "duration": duration,
        "resolution": resolution,
        "count": count,
        "generate_audio": generate_audio,
        "negative_prompt": form_value(form, "negative_prompt").strip(),
        "prompt_enhance": form_bool(form, "prompt_enhance", False),
        "start_frame": start_frame,
        "end_frame": end_frame,
        "source_video": source_video,
        "image_url": image_urls,
        "image_file": [],
        "video_url": video_urls,
        "audio_url": audio_urls,
    }
    settings["request_timeout"] = 600
    settings["proxies"] = build_proxies(settings.get("proxy_url", ""))
    settings["poll_interval"] = 10.0
    settings["timeout"] = video_runner.DEFAULT_TIMEOUT_SECONDS
    settings["reference_format"] = "array"
    settings["reference_field"] = "image_urls"
    settings["extra_field"] = []

    internal_task_id = str(uuid.uuid4())
    tasks_store[internal_task_id] = {
        "type": "video",
        "status": "pending",
        "logs": [],
        "media_url": None,
        "raw": None,
        "error": None,
        "api_task_id": None,
        "request_payload": None,
    }
    db_create_task(internal_task_id, "video", settings)

    background_tasks.add_task(run_video_task, internal_task_id, settings)
    return {"internal_task_id": internal_task_id}


@app.post("/api/task/{internal_task_id}/end-tracking")
def end_tracking(internal_task_id: str):
    changed = end_task_tracking(
        internal_task_id, "用户手动结束跟踪；仅结束本地跟踪，不代表上游任务已取消或停止计费。"
    )
    return {"changed": changed, "task": db_get_task(internal_task_id, include_detail=False)}


@app.get("/api/task/{internal_task_id}")
def get_task_status(internal_task_id: str, detail: bool = False):
    store = tasks_store.get(internal_task_id)
    if store is not None:
        return {
            key: value for key, value in store.copy().items()
            if detail or key not in {"raw", "request_payload"}
        }
    task = db_get_task(internal_task_id, include_detail=detail)
    if task:
        return task
    return JSONResponse(status_code=404, content={"message": "Task not found"})


# ---------------------------------------------------------------------------
# LLM 对话（右侧聊天栏：OpenAI 兼容流式转发 + 会话/摘要/长期记忆）
# 模型配置来自系统设置 config.chatProviders（deepseek / gpt），不读取其它配置文件。
# ---------------------------------------------------------------------------
chat_backend.init_chat_db()
app.include_router(chat_backend.build_chat_router(read_saved_config))
