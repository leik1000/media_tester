"""Resumable, verified media migration. Run finalize with the web process stopped."""

import argparse
import hashlib
import json
import re
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import r2_storage as r2

LEGACY_PATTERN = re.compile(r'(?:https?://[^/\s"<>]+)?/downloads/[^\s"<>?#]+')
STORAGE_COLUMNS = {"object_key": "TEXT", "thumbnail_object_key": "TEXT",
                   "content_type": "TEXT", "size": "INTEGER", "sha256": "TEXT"}


def emit(event, **fields):
    print(json.dumps({"event": event, **fields}, ensure_ascii=False), flush=True)


def write_manifest(path: Path, manifest: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_entry(entry: dict, *, public: bool):
    metadata = r2.head(entry["object_key"])
    if not metadata or metadata["ContentLength"] != entry["size"]:
        raise RuntimeError(f"R2 object missing or size mismatch: {entry['object_key']}")
    if metadata.get("Metadata", {}).get("sha256") != entry["sha256"]:
        raise RuntimeError(f"R2 SHA-256 metadata mismatch: {entry['object_key']}")
    if public:
        digest, size = hashlib.sha256(), 0
        with requests.get(entry["url"], stream=True, timeout=(15, 120)) as response:
            response.raise_for_status()
            for chunk in response.iter_content(1024 * 1024):
                digest.update(chunk)
                size += len(chunk)
        if size != entry["size"] or digest.hexdigest() != entry["sha256"]:
            raise RuntimeError(f"Public URL content verification failed: {entry['object_key']}")


def migrate_file(path: Path, root: Path, previous: dict | None, verify_public: bool) -> tuple[dict, bool]:
    stat = path.stat()
    if stat.st_size <= 0 or path.is_symlink():
        raise RuntimeError(f"Empty file or symlink cannot be migrated: {path.name}")
    relative = path.relative_to(root).as_posix()
    key = f"{r2.settings()['prefix']}/legacy/{relative}"
    if (previous and previous["size"] == stat.st_size and previous.get("mtime_ns") == stat.st_mtime_ns
            and previous["object_key"] == key and previous["url"] == r2.public_url(key)):
        verify_entry(previous, public=verify_public and not previous.get("public_verified"))
        previous["public_verified"] = previous.get("public_verified", False) or verify_public
        return previous, False
    digest = file_digest(path)
    metadata = r2.head(key)
    uploaded = not (metadata and metadata["ContentLength"] == stat.st_size
                    and metadata.get("Metadata", {}).get("sha256") == digest)
    if uploaded:
        r2.upload_file(path, key, sha256=digest)
    entry = {"object_key": key, "url": r2.public_url(key), "size": stat.st_size,
             "sha256": digest, "mtime_ns": stat.st_mtime_ns}
    verify_entry(entry, public=verify_public)
    entry["public_verified"] = verify_public
    return entry, uploaded


def upload_all(root: Path, manifest: dict, manifest_path: Path, workers: int, verify_public: bool):
    if not root.is_dir():
        raise RuntimeError(f"Source directory does not exist: {root}")
    paths = [path for path in root.rglob("*") if path.is_file()]
    entries, errors, uploaded = manifest.setdefault("files", {}), [], 0
    emit("inventory", files=len(paths), bytes=sum(p.stat().st_size for p in paths))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(migrate_file, path, root, entries.get(path.relative_to(root).as_posix()),
                                   verify_public): path for path in paths}
        for done, future in enumerate(as_completed(futures), 1):
            path = futures[future]
            relative = path.relative_to(root).as_posix()
            try:
                entry, changed = future.result()
                entries[relative] = entry
                uploaded += int(changed)
            except Exception as exc:
                errors.append({"path": relative, "error": str(exc)})
                emit("file_error", **errors[-1])
            if done % 25 == 0 or done == len(paths):
                manifest["errors"] = errors
                write_manifest(manifest_path, manifest)
                emit("progress", done=done, total=len(paths), uploaded=uploaded, errors=len(errors))
    if errors:
        raise RuntimeError(f"{len(errors)} files failed; database has not been updated")
    manifest["upload_complete_at"] = datetime.now(timezone.utc).isoformat()
    write_manifest(manifest_path, manifest)


def relative_from_url(value: str) -> str | None:
    path = urlparse(value).path
    if path.startswith("/downloads/"):
        return unquote(path.removeprefix("/downloads/"))
    return None


def rewrite_references(value, entries: dict):
    if isinstance(value, dict):
        return {key: rewrite_references(item, entries) for key, item in value.items()}
    if isinstance(value, list):
        return [rewrite_references(item, entries) for item in value]
    if isinstance(value, str):
        def replace(match):
            original = match.group(0)
            entry = entries.get(relative_from_url(original))
            return entry["url"] if entry else original
        return LEGACY_PATTERN.sub(replace, value)
    return value


def compact_diagnostics(value):
    if isinstance(value, dict):
        return {key: f"[omitted base64: {len(item)} characters]"
                if isinstance(item, str) and (key == "b64_json" or
                    (key == "data" and ("mimeType" in value or "mime_type" in value)))
                else compact_diagnostics(item) for key, item in value.items()}
    if isinstance(value, list):
        return [compact_diagnostics(item) for item in value]
    if isinstance(value, str):
        if value.startswith("data:") and ";base64," in value[:256]:
            return f"[omitted data URL: {len(value)} characters]"
        if len(value) > 16384:
            return value[:1024] + f" [truncated: {len(value)} characters total]"
    return value


def update_database(db: Path, manifest: dict, manifest_path: Path):
    entries = manifest["files"]
    conn = sqlite3.connect(db, timeout=60)
    conn.row_factory = sqlite3.Row
    try:
        # Validate all active references before making a single database change.
        missing = []
        for row in conn.execute("SELECT id,local_url,thumbnail_url FROM media_tasks"):
            for field in ("local_url", "thumbnail_url"):
                relative = relative_from_url(row[field] or "")
                if relative and relative not in entries:
                    missing.append({"task_id": row["id"], "field": field, "path": relative})
        if missing:
            emit("missing_references", references=missing)
            raise RuntimeError("Local task assets are missing; refusing to update database")
        if not manifest.get("database_backup"):
            backup = db.with_name(f"config.pre-r2-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db")
            emit("backup_started", path=str(backup))
            destination = sqlite3.connect(backup)
            try:
                conn.backup(destination, pages=8192)
            finally:
                destination.close()
            manifest["database_backup"] = str(backup)
            write_manifest(manifest_path, manifest)
            emit("backup_complete", bytes=backup.stat().st_size)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(media_tasks)")}
        with conn:
            for name, kind in STORAGE_COLUMNS.items():
                if name not in columns:
                    conn.execute(f"ALTER TABLE media_tasks ADD COLUMN {name} {kind}")
            for row in conn.execute("SELECT name,value FROM configs").fetchall():
                value = json.loads(row["value"])
                value = rewrite_references(value, entries)
                if isinstance(value, dict) and isinstance(value.get("config"), dict):
                    value["config"].pop("publicMediaBaseUrl", None)
                conn.execute("UPDATE configs SET value=? WHERE name=?",
                             (json.dumps(value, ensure_ascii=False), row["name"]))
            task_ids = [row[0] for row in conn.execute("SELECT id FROM media_tasks")]
            updated, removed_bytes = 0, 0
            for task_id in task_ids:
                row = conn.execute("SELECT * FROM media_tasks WHERE id=?", (task_id,)).fetchone()
                changes = {}
                for field in ("local_url", "thumbnail_url", "remote_url"):
                    if row[field]:
                        changes[field] = rewrite_references(row[field], entries)
                for field in ("request_payload", "raw", "logs"):
                    if row[field]:
                        original = row[field]
                        try:
                            data = compact_diagnostics(json.loads(original)) if field != "logs" else json.loads(original)
                            changes[field] = json.dumps(rewrite_references(data, entries), ensure_ascii=False)
                            removed_bytes += max(0, len(original) - len(changes[field]))
                        except (ValueError, TypeError):
                            continue
                source = entries.get(relative_from_url(row["local_url"] or ""))
                thumb = entries.get(relative_from_url(row["thumbnail_url"] or ""))
                if source:
                    import mimetypes
                    changes.update(object_key=source["object_key"], size=source["size"], sha256=source["sha256"],
                                   content_type=mimetypes.guess_type(source["object_key"])[0] or "application/octet-stream")
                if thumb:
                    changes["thumbnail_object_key"] = thumb["object_key"]
                if changes:
                    sql = ", ".join(f"{field}=?" for field in changes)
                    conn.execute(f"UPDATE media_tasks SET {sql} WHERE id=?", (*changes.values(), task_id))
                    updated += 1
                if updated % 100 == 0:
                    emit("database_progress", updated=updated, total=len(task_ids))
        manifest["database_updated_at"] = datetime.now(timezone.utc).isoformat()
        manifest["database_rows_updated"] = updated
        manifest["diagnostic_bytes_removed"] = removed_bytes
        write_manifest(manifest_path, manifest)
        emit("database_updated", rows=updated, diagnostic_bytes_removed=removed_bytes)
        # Embedded media was only duplicated diagnostic data; originals are in R2.
        emit("vacuum_started")
        conn.execute("VACUUM")
        emit("vacuum_complete", database_bytes=db.stat().st_size)
        if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("Database quick_check failed")
    finally:
        conn.close()


def verify_database(db: Path) -> dict:
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute("SELECT local_url,thumbnail_url FROM media_tasks").fetchall()
        urls = [value for row in rows for value in row if value]
        old = [value for value in urls if relative_from_url(value)]
        foreign = [value for value in urls if not r2.key_from_url(value)]
        configs = conn.execute("SELECT value FROM configs").fetchall()
        config_legacy = sum(len(LEGACY_PATTERN.findall(row[0])) for row in configs)
        result = {"task_rows": len(rows), "asset_urls": len(urls), "legacy_urls": len(old),
                  "non_r2_asset_urls": len(foreign), "legacy_config_references": config_legacy,
                  "quick_check": conn.execute("PRAGMA quick_check").fetchone()[0]}
        if old or foreign or config_legacy or result["quick_check"] != "ok":
            raise RuntimeError(f"Database verification failed: {result}")
        return result
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("upload", "finalize", "verify"), required=True)
    parser.add_argument("--source", type=Path, default=Path("downloads"))
    parser.add_argument("--database", type=Path, default=Path("data/config.db"))
    parser.add_argument("--manifest", type=Path, default=Path("data/r2-migration.json"))
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--verify-public", action="store_true", help="Read complete public objects and compare SHA-256")
    args = parser.parse_args()
    started = time.monotonic()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8")) if args.manifest.exists() else {"files": {}}
    if args.phase in {"upload", "finalize"}:
        upload_all(args.source, manifest, args.manifest, args.workers, args.verify_public)
    if args.phase == "finalize":
        update_database(args.database, manifest, args.manifest)
    if args.phase == "verify":
        with ThreadPoolExecutor(max_workers=args.workers) as executor:
            futures = [executor.submit(verify_entry, entry, public=args.verify_public)
                       for entry in manifest["files"].values()]
            for future in as_completed(futures):
                future.result()
        emit("objects_verified", files=len(manifest["files"]),
             bytes=sum(entry["size"] for entry in manifest["files"].values()))
    if args.phase in {"finalize", "verify"}:
        emit("database_verified", **verify_database(args.database))
    emit("complete", phase=args.phase, seconds=round(time.monotonic() - started, 1))


if __name__ == "__main__":
    main()
