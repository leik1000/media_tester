import argparse
import base64
import json
import mimetypes
import os
import io
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests


DEFAULT_BASE_URL = "https://api.pixellelabs.com"
DEFAULT_MODEL = "gemini-3-pro-image-preview"
DEFAULT_PROMPT = "A cinematic mountain sunrise with drifting clouds"
DEFAULT_ASPECT_RATIO = "16:9"
DEFAULT_IMAGE_SIZE = "2K"
DEFAULT_REQUEST_TIMEOUT = 500
DEFAULT_OUT_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_NAME = "gemini_image_test_result"
NANO_BANANA_2_1_MODEL = "gemini-nano-banana-2.1"
NANO_BANANA_2_1_MAX_REFERENCES = 14
NANO_BANANA_3_MODEL = "gemini-nano-banana-3"
NANO_BANANA_3_MAX_REFERENCES = 14
GPT_IMAGE_2_5_STANDARD_MODELS = ("gpt-image-2.5-flare", "gpt-image-2.5-sunburst")
GPT_IMAGE_2_5_MAX_MODELS = tuple(f"{model}-max" for model in GPT_IMAGE_2_5_STANDARD_MODELS)
GPT_IMAGE_2_6_STANDARD_MODELS = ("gpt-image-2.6-flare", "gpt-image-2.6-sunburst")
GPT_IMAGE_2_6_MAX_MODELS = tuple(f"{model}-max" for model in GPT_IMAGE_2_6_STANDARD_MODELS)
GPT_IMAGE_2_6_MODELS = {*GPT_IMAGE_2_6_STANDARD_MODELS, *GPT_IMAGE_2_6_MAX_MODELS}
GPT_IMAGE_VARIANT_MODELS = {*GPT_IMAGE_2_5_STANDARD_MODELS, *GPT_IMAGE_2_5_MAX_MODELS, *GPT_IMAGE_2_6_MODELS}
# Seedream shares the GPT Image 2 size resolver, but not all of its options.
SEEDREAM_MODEL = "seedream-5-pro"
SEEDREAM_RATIOS = frozenset({"9:21", "9:16", "2:3", "3:4", "1:1", "4:3", "3:2", "16:9", "21:9"})
SEEDREAM_SIZE_OPTIONS = ("1K", "2K")
# 1K, 2K, 4K respectively. Use exact ratios and dimensions accepted by Luma's
# GPT Image size resolver, so no nonstandard aspect_ratio field needs forwarding.
OPENAI_IMAGE_PIXEL_SIZES = {
    "3:1": ("1680x560", "2880x960", "3840x1280"),
    "21:9": ("1456x624", "2240x960", "3696x1584"),
    "16:9": ("1280x720", "2048x1152", "3840x2160"),
    "3:2": ("1200x800", "1920x1280", "3504x2336"),
    "4:3": ("1152x864", "2048x1536", "3264x2448"),
    "6:5": ("1056x880", "1920x1600", "3072x2560"),
    "1:1": ("1024x1024", "2048x2048", "2880x2880"),
    "4:5": ("896x1120", "1536x1920", "2560x3200"),
    "3:4": ("864x1152", "1536x2048", "2448x3264"),
    "2:3": ("800x1200", "1280x1920", "2336x3504"),
    "9:16": ("720x1280", "1152x2048", "2160x3840"),
    "1:3": ("560x1680", "960x2880", "1280x3840"),
    "9:21": ("624x1456", "960x2240"),  # Seedream only.
}
GPT_IMAGE_RATIOS = frozenset(OPENAI_IMAGE_PIXEL_SIZES) - {"9:21"}
GPT_IMAGE_2_6_MAX_REFERENCES = 16
MODEL_OPTIONS = [
    "gemini-3-pro-image-preview",
    "gemini-3.1-flash-image-preview",
    "gemini-3.1-flash-lite-image",
    NANO_BANANA_2_1_MODEL,
    NANO_BANANA_3_MODEL,
    "gpt-image-2",
    *GPT_IMAGE_2_5_STANDARD_MODELS,
    *GPT_IMAGE_2_5_MAX_MODELS,
    *GPT_IMAGE_2_6_STANDARD_MODELS,
    *GPT_IMAGE_2_6_MAX_MODELS,
    SEEDREAM_MODEL,
]
ASPECT_RATIO_OPTIONS = [
    "auto",
    "1:1",
    "4:3",
    "3:4",
    "5:4",
    "4:5",
    "3:2",
    "2:3",
    "16:9",
    "9:16",
    "21:9",
    "1:4",
    "4:1",
    "1:8",
    "8:1",
]
IMAGE_SIZE_OPTIONS = ["1K", "2K", "4K"]
OPENAI_MAX_QUALITY_MODELS = {
    *GPT_IMAGE_2_5_MAX_MODELS,
    *GPT_IMAGE_2_6_MAX_MODELS,
}
OPENAI_QUALITY_FALLBACK_HIGH_MODELS = {
    *GPT_IMAGE_2_5_STANDARD_MODELS,
    *GPT_IMAGE_2_6_STANDARD_MODELS,
}
OPENAI_QUALITY_MODELS = {"gpt-image-2", *GPT_IMAGE_VARIANT_MODELS}
OPENAI_IMAGE_MODELS = {*OPENAI_QUALITY_MODELS, SEEDREAM_MODEL}
OPENAI_QUALITY_OPTIONS = ["low", "medium", "high"]
OPENAI_MAX_QUALITY_OPTIONS = [*OPENAI_QUALITY_OPTIONS, "xhigh", "max"]
DEFAULT_OPENAI_QUALITY = "medium"


def pretty(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def response_json_or_error(response: requests.Response, url: str, method: str) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        snippet = response.text[:500]
        if response.status_code >= 400:
            raise RuntimeError(
                f"upstream {method} {url} failed with {response.status_code}: {snippet}"
            )
        raise RuntimeError(f"non-JSON response from {url}: {snippet}")
    if response.status_code >= 400:
        raise RuntimeError(
            f"upstream {method} {url} failed with {response.status_code}: {pretty(data)}"
        )
    if not isinstance(data, dict):
        raise RuntimeError("expected JSON object response")
    return data


def local_file_to_inline_part(file_path: str) -> dict[str, Any]:
    path = Path(file_path)
    if not path.is_file():
        raise RuntimeError(f"image file not found: {path}")
    raw = path.read_bytes()
    if not raw:
        raise RuntimeError(f"image file is empty: {path}")
    mime_type = mimetypes.guess_type(path.name)[0] or "image/png"
    return {
        "inlineData": {
            "mimeType": mime_type,
            "data": base64.b64encode(raw).decode("ascii"),
        }
    }


def guess_remote_mime(url: str) -> str | None:
    value = str(url or "").strip()
    if not value:
        return None
    if value.startswith("data:"):
        header = value.split(",", 1)[0]
        mime_type = header[5:].split(";", 1)[0].strip()
        return mime_type or None
    parsed = urlparse(value)
    suffix = Path(parsed.path or "").suffix.lower()
    if not suffix:
        return None
    return mimetypes.types_map.get(suffix)


def url_part(url: str) -> dict[str, Any]:
    file_data: dict[str, Any] = {"fileUri": url}
    mime_type = guess_remote_mime(url)
    if mime_type:
        file_data["mimeType"] = mime_type
    return {"fileData": file_data}


def build_headers(api_key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def is_openai_image_model(model: str) -> bool:
    return str(model or "").strip() in OPENAI_IMAGE_MODELS


def supports_openai_quality(model: str) -> bool:
    return str(model or "").strip() in OPENAI_QUALITY_MODELS


def normalize_openai_quality(model: str, quality: str) -> str | None:
    normalized_model = str(model or "").strip()
    normalized_quality = str(quality or "").strip().lower()
    if normalized_model in OPENAI_MAX_QUALITY_MODELS:
        return (
            normalized_quality
            if normalized_quality in OPENAI_MAX_QUALITY_OPTIONS
            else DEFAULT_OPENAI_QUALITY
        )
    if normalized_model in OPENAI_QUALITY_FALLBACK_HIGH_MODELS:
        if normalized_quality in OPENAI_QUALITY_OPTIONS:
            return normalized_quality
        return "high"
    if normalized_model in OPENAI_QUALITY_MODELS:
        return normalized_quality if normalized_quality in OPENAI_QUALITY_OPTIONS else None
    return None


def openai_image_size(image_size: str, aspect_ratio: str, *, model: str) -> str:
    size = str(image_size or DEFAULT_IMAGE_SIZE).strip().upper()
    ratio = str(aspect_ratio or DEFAULT_ASPECT_RATIO).strip()
    if "x" in size.lower():
        return size.lower()
    ratios = SEEDREAM_RATIOS if model == SEEDREAM_MODEL else GPT_IMAGE_RATIOS
    sizes = SEEDREAM_SIZE_OPTIONS if model == SEEDREAM_MODEL else IMAGE_SIZE_OPTIONS
    if ratio not in ratios or size not in sizes:
        raise ValueError(f"unsupported size or aspect ratio for {model}: {size} {ratio}")
    return OPENAI_IMAGE_PIXEL_SIZES[ratio][IMAGE_SIZE_OPTIONS.index(size)]


def build_payload(settings: dict[str, Any]) -> dict[str, Any]:
    model = str(settings.get("model") or "").strip()
    if is_openai_image_model(model):
        payload = {
            "model": settings["model"],
            "prompt": settings["prompt"],
            "n": 1,
            "size": openai_image_size(
                str(settings.get("image_size") or ""),
                str(settings.get("aspect_ratio") or ""),
                model=model,
            ),
        }
        quality = str(settings.get("quality") or DEFAULT_OPENAI_QUALITY).strip()
        normalized_quality = normalize_openai_quality(model, quality)
        if normalized_quality:
            payload["quality"] = normalized_quality
        if settings.get("image_url") or settings.get("image_file"):
            payload["image_url"] = list(settings.get("image_url") or [])
            payload["image_file"] = list(settings.get("image_file") or [])
        return payload

    parts: list[dict[str, Any]] = [{"text": settings["prompt"]}]
    for item in settings.get("image_url") or []:
        value = str(item).strip()
        if value:
            parts.append(url_part(value))
    for item in settings.get("image_file") or []:
        parts.append(local_file_to_inline_part(str(item)))

    return {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "responseModalities": ["IMAGE"],
            "imageConfig": {
                "aspectRatio": settings["aspect_ratio"],
                "imageSize": settings["image_size"],
            },
        },
    }


def create_image(settings: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    if is_openai_image_model(str(settings.get("model") or "")):
        return create_openai_image(settings, payload)

    base_url = str(settings["base_url"] or DEFAULT_BASE_URL).rstrip("/")
    url = f"{base_url}/v1beta/models/{settings['model']}:generateContent"
    with requests.post(
        url,
        headers=build_headers(str(settings.get("api_key") or "")),
        json=payload,
        timeout=int(settings["request_timeout"]),
        proxies=settings.get("proxies"),
    ) as response:
        print(f"[POST] {url} -> {response.status_code}")
        return response_json_or_error(response, url, "POST")


def create_openai_image(settings: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    base_url = str(settings["base_url"] or DEFAULT_BASE_URL).rstrip("/")
    api_key = str(settings.get("api_key") or "")
    timeout = int(settings["request_timeout"])
    proxies = settings.get("proxies")
    image_files = list(payload.get("image_file") or [])
    image_urls = [str(item).strip() for item in payload.get("image_url") or [] if str(item).strip()]

    if image_files or image_urls:
        return create_openai_image_edit(
            base_url, api_key, payload, image_files, image_urls, timeout, proxies
        )

    url = f"{base_url}/v1/images/generations"
    request_payload = {
        "model": payload["model"],
        "prompt": payload["prompt"],
        "size": payload["size"],
        "n": payload.get("n", 1),
    }
    if payload.get("quality"):
        request_payload["quality"] = payload["quality"]
    with requests.post(
        url,
        headers=build_headers(api_key),
        json=request_payload,
        timeout=timeout,
        proxies=proxies,
    ) as response:
        print(f"[POST] {url} -> {response.status_code}")
        return response_json_or_error(response, url, "POST")


def create_openai_image_edit(
    base_url: str,
    api_key: str,
    payload: dict[str, Any],
    image_files: list[str],
    image_urls: list[str],
    timeout: int,
    proxies: dict[str, str] | None = None,
) -> dict[str, Any]:
    url = f"{base_url}/v1/images/edits"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    data = {
        "model": payload["model"],
        "prompt": payload["prompt"],
        "size": payload["size"],
        "n": str(payload.get("n", 1)),
    }
    if payload.get("quality"):
        data["quality"] = payload["quality"]
    handles = []
    files = []

    try:
        for image_url in image_urls:
            with requests.get(image_url, timeout=timeout, proxies=proxies, stream=True) as response:
                response.raise_for_status()
                suffix = Path(urlparse(image_url).path or "").suffix or ".png"
                handle = io.BytesIO()
                handles.append(handle)
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if handle.tell() + len(chunk) > 20 * 1024 * 1024:
                        raise RuntimeError("reference image exceeds 20 MB")
                    handle.write(chunk)
                handle.seek(0)
                mime_type = response.headers.get("Content-Type", "").split(";", 1)[0]
                files.append(("image", (f"reference{suffix}", handle,
                                          mime_type or mimetypes.guess_type(f"image{suffix}")[0] or "image/png")))

        for file_path in image_files:
            path = Path(file_path)
            if not path.is_file():
                raise RuntimeError(f"image file not found: {path}")
            mime_type = mimetypes.guess_type(path.name)[0] or "image/png"
            handle = path.open("rb")
            handles.append(handle)
            files.append(("image", (path.name, handle, mime_type)))

        with requests.post(
            url,
            headers=headers,
            data=data,
            files=files,
            timeout=timeout,
            proxies=proxies,
        ) as response:
            print(f"[POST] {url} -> {response.status_code}")
            return response_json_or_error(response, url, "POST")
    finally:
        for handle in handles:
            handle.close()


def extract_inline_image(data: dict[str, Any], proxies: dict[str, str] | None = None) -> tuple[bytes, str]:
    image_data = data.get("data")
    if isinstance(image_data, list):
        for item in image_data:
            if not isinstance(item, dict):
                continue
            raw_b64 = str(item.get("b64_json") or "").strip()
            if raw_b64:
                return base64.b64decode(raw_b64), "image/png"
            image_url = str(item.get("url") or "").strip()
            if image_url:
                with requests.get(image_url, timeout=DEFAULT_REQUEST_TIMEOUT, proxies=proxies) as response:
                    response.raise_for_status()
                    mime_type = response.headers.get("Content-Type", "image/png").split(";", 1)[0]
                    return response.content, mime_type or "image/png"

    candidates = data.get("candidates") or []
    for candidate in candidates:
        content = candidate.get("content") or {}
        parts = content.get("parts") or []
        for part in parts:
            inline_data = part.get("inlineData") or {}
            mime_type = (
                str(inline_data.get("mimeType") or "image/png").strip() or "image/png"
            )
            raw_b64 = str(inline_data.get("data") or "").strip()
            if raw_b64:
                return base64.b64decode(raw_b64), mime_type
    raise RuntimeError("response does not contain inlineData image")


def choose_suffix(mime_type: str) -> str:
    lowered = str(mime_type or "").lower()
    if "png" in lowered:
        return ".png"
    if "jpeg" in lowered or "jpg" in lowered:
        return ".jpg"
    if "webp" in lowered:
        return ".webp"
    return ".bin"


def save_image_bytes(
    image_bytes: bytes, mime_type: str, out_dir: str, output_name: str
) -> dict:
    import r2_storage as r2
    del out_dir
    return r2.upload_bytes(image_bytes, r2.object_key("images", f"{output_name}{choose_suffix(mime_type)}"), mime_type)

