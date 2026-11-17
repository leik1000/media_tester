"""R2-only media storage. Media bodies are never staged on the filesystem."""

import hashlib
import mimetypes
import os
from functools import lru_cache
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urlparse

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

PART_SIZE = 8 * 1024 * 1024


class R2Error(RuntimeError):
    pass


def settings() -> dict[str, str]:
    names = ("ACCESS_KEY_ID", "SECRET_ACCESS_KEY", "ENDPOINT", "BUCKET", "PUBLIC_BASE_URL")
    values = {name.lower(): os.environ.get(f"R2_{name}", "").strip() for name in names}
    if not all(values.values()):
        raise R2Error("请在后端环境变量中完整配置 R2 存储")
    base = values["public_base_url"].rstrip("/")
    if "://" not in base:
        base = "https://" + base
    parsed = urlparse(base)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.query or parsed.fragment:
        raise R2Error("R2_PUBLIC_BASE_URL 必须是有效的 HTTP(S) 地址")
    values["public_base_url"] = base
    values["prefix"] = os.environ.get("R2_PREFIX", "media-tester").strip("/ ") or "media-tester"
    return values


@lru_cache(maxsize=2)
def _client(endpoint: str, access_key: str, secret_key: str):
    return boto3.client(
        "s3", endpoint_url=endpoint, aws_access_key_id=access_key,
        aws_secret_access_key=secret_key, region_name="auto",
        config=Config(signature_version="s3v4", connect_timeout=15, read_timeout=120,
                      retries={"mode": "standard", "max_attempts": 3}),
    )


def client():
    config = settings()
    return _client(config["endpoint"], config["access_key_id"], config["secret_access_key"])


def object_key(category: str, filename: str) -> str:
    return f"{settings()['prefix']}/{category.strip('/')}/{PurePosixPath(filename).name}"


def public_url(key: str) -> str:
    return f"{settings()['public_base_url']}/{quote(key, safe='/')}"


def key_from_url(url: str) -> str | None:
    config = settings()
    parsed, base = urlparse(url), urlparse(config["public_base_url"])
    prefix = base.path.rstrip("/") + "/" + config["prefix"] + "/"
    if parsed.scheme != base.scheme or parsed.netloc != base.netloc or not parsed.path.startswith(prefix):
        return None
    key = unquote(parsed.path[len(base.path.rstrip('/')) + 1:])
    if any(part in {".", ".."} for part in key.split("/")):
        return None
    return key


def legacy_url(value: str) -> str:
    path = urlparse(value).path
    if not path.startswith("/downloads/"):
        return value
    relative = unquote(path.removeprefix("/downloads/"))
    if not relative or "\\" in relative or any(part in {"", ".", ".."} for part in relative.split("/")):
        raise R2Error("无效的历史素材路径")
    return public_url(f"{settings()['prefix']}/legacy/{relative}")


def head(key: str) -> dict | None:
    try:
        return client().head_object(Bucket=settings()["bucket"], Key=key)
    except ClientError as exc:
        if str(exc.response.get("Error", {}).get("Code")) in {"404", "NoSuchKey", "NotFound"}:
            return None
        raise R2Error("无法查询 R2 素材") from exc


def delete(key: str) -> None:
    client().delete_object(Bucket=settings()["bucket"], Key=key)


def _asset(key: str, size: int, content_type: str, digest: str) -> dict:
    return {"url": public_url(key), "object_key": key, "filename": PurePosixPath(key).name,
            "size": size, "content_type": content_type, "sha256": digest}


def upload_bytes(data: bytes, key: str, content_type: str) -> dict:
    if not data:
        raise R2Error("不能上传空的媒体文件")
    digest = hashlib.sha256(data).hexdigest()
    try:
        client().put_object(Bucket=settings()["bucket"], Key=key, Body=data,
                            ContentType=content_type, Metadata={"sha256": digest},
                            CacheControl="public, max-age=31536000, immutable")
    except Exception as exc:
        raise R2Error("媒体上传 R2 失败") from exc
    return _asset(key, len(data), content_type, digest)


def upload_chunks(chunks, key: str, content_type: str, *, expected_size: int | None = None,
                  sha256: str | None = None) -> dict:
    """Bounded-memory, sequential multipart upload with abort on every failure."""
    s3, bucket = client(), settings()["bucket"]
    buffer = bytearray()
    digest, size, upload_id, parts = hashlib.sha256(), 0, None, []
    extra = {"ContentType": content_type, "CacheControl": "public, max-age=31536000, immutable"}
    if sha256:
        extra["Metadata"] = {"sha256": sha256}
    try:
        def send_part(body):
            number = len(parts) + 1
            result = s3.upload_part(Bucket=bucket, Key=key, UploadId=upload_id,
                                    PartNumber=number, Body=body)
            parts.append({"PartNumber": number, "ETag": result["ETag"]})

        for chunk in chunks:
            if not chunk:
                continue
            digest.update(chunk)
            size += len(chunk)
            buffer.extend(chunk)
            while len(buffer) >= PART_SIZE:
                if upload_id is None:
                    upload_id = s3.create_multipart_upload(Bucket=bucket, Key=key, **extra)["UploadId"]
                send_part(bytes(buffer[:PART_SIZE]))
                del buffer[:PART_SIZE]
        actual_digest = digest.hexdigest()
        if size == 0 or (expected_size is not None and size != expected_size):
            raise R2Error("媒体为空或下载长度不完整")
        if sha256 is not None and actual_digest != sha256:
            raise R2Error("媒体 SHA-256 校验失败")
        if upload_id is None:
            extra["Metadata"] = {"sha256": actual_digest}
            s3.put_object(Bucket=bucket, Key=key, Body=bytes(buffer), **extra)
        else:
            if buffer:
                send_part(bytes(buffer))
            s3.complete_multipart_upload(Bucket=bucket, Key=key, UploadId=upload_id,
                                         MultipartUpload={"Parts": parts})
        return _asset(key, size, content_type, actual_digest)
    except Exception as exc:
        if upload_id is not None:
            try:
                s3.abort_multipart_upload(Bucket=bucket, Key=key, UploadId=upload_id)
            except Exception:
                pass
        if isinstance(exc, R2Error):
            raise
        raise R2Error("媒体流式上传 R2 失败") from exc


def upload_file(path: Path, key: str, *, sha256: str) -> dict:
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    with path.open("rb") as source:
        return upload_chunks(iter(lambda: source.read(1024 * 1024), b""), key, content_type,
                             expected_size=path.stat().st_size, sha256=sha256)


def open_object(key: str):
    return client().get_object(Bucket=settings()["bucket"], Key=key)
