"""Exercise real R2 storage, references, thumbnails and Range; clean up all test objects."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import requests
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import r2_storage as r2


def verify_public(asset, expected):
    with requests.get(asset["url"], timeout=(15, 120), stream=True) as response:
        response.raise_for_status()
        digest, size = hashlib.sha256(), 0
        for chunk in response.iter_content(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    assert size == len(expected) and digest.hexdigest() == hashlib.sha256(expected).hexdigest()


def main():
    original_prefix = r2.settings()["prefix"]
    prefix = f"{original_prefix}/_verification/{uuid.uuid4().hex}"
    os.environ["R2_PREFIX"] = prefix
    import app
    try:
        output = io.BytesIO()
        Image.new("RGB", (640, 360), "#38bdf8").save(output, "PNG")
        image = output.getvalue()
        asset = app.save_image_asset(image, "image/png", {"model": "verification"})
        verify_public(asset, image)
        assert r2.head(asset["thumbnail_object_key"])["ContentType"] == "image/jpeg"
        reference = app.store_reference_image([image], "verification.png")
        assert app.import_reference_image_url(reference["url"])["url"] == reference["url"]
        verify_public(reference, image)
        print(json.dumps({"check": "image_reference_thumbnail", "ok": True}), flush=True)
        body = os.urandom(9 * 1024 * 1024)
        multipart = r2.upload_chunks((body[i:i+1024*1024] for i in range(0, len(body), 1024*1024)),
                                    r2.object_key("test", "multipart.bin"), "application/octet-stream")
        verify_public(multipart, body)
        print(json.dumps({"check": "multipart_public_sha256", "ok": True, "bytes": len(body)}), flush=True)
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            video = subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=320x180:d=2",
                                    "-c:v", "mpeg4", "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1"],
                                   check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30).stdout
            source = r2.upload_bytes(video, r2.object_key("test", "source.mp4"), "video/mp4")
            saved = app.save_video_asset(source["url"], {"request_timeout": 120, "model": "verification"})
            verify_public(saved, video)
            assert saved["thumbnail_url"] and r2.head(saved["thumbnail_object_key"])
            with requests.get(saved["url"], headers={"Range": "bytes=0-31"}, timeout=30) as response:
                assert response.status_code == 206 and response.content == video[:32]
            print(json.dumps({"check": "video_stream_thumbnail_range", "ok": True, "bytes": len(video)}), flush=True)
        else:
            print(json.dumps({"check": "video_stream_thumbnail_range", "skipped": "ffmpeg unavailable"}), flush=True)
    finally:
        deleted = 0
        paginator = r2.client().get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=r2.settings()["bucket"], Prefix=prefix + "/"):
            for item in page.get("Contents", []):
                r2.delete(item["Key"])
                deleted += 1
        os.environ["R2_PREFIX"] = original_prefix
        print(json.dumps({"check": "cleanup", "deleted": deleted}), flush=True)


if __name__ == "__main__":
    main()
