import unittest
from unittest.mock import mock_open, patch

from tests import run_gemini_image_check as image_runner


def _image_settings(**overrides):
    settings = {
        "base_url": "https://api.example.test",
        "api_key": "test-key",
        "model": "gemini-3-pro-image-preview",
        "prompt": "test prompt",
        "aspect_ratio": "16:9",
        "image_size": "2K",
        "quality": "medium",
        "image_url": [],
        "image_file": [],
        "request_timeout": 30,
        "proxies": None,
    }
    settings.update(overrides)
    return settings


class _Response:
    status_code = 200
    text = "{}"
    closed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def json(self):
        return {"data": []}


class ImagePayloadTests(unittest.TestCase):
    def test_seedream_uses_pixel_size_without_aspect_ratio_or_quality(self):
        payload = image_runner.build_payload(
            _image_settings(
                model="seedream-5-pro",
                aspect_ratio="9:21",
                image_size="2K",
                quality="high",
            )
        )

        self.assertTrue(image_runner.is_openai_image_model("seedream-5-pro"))
        self.assertFalse(image_runner.supports_openai_quality("seedream-5-pro"))
        self.assertEqual(payload["model"], "seedream-5-pro")
        self.assertEqual(payload["size"], "960x2240")
        self.assertNotIn("aspect_ratio", payload)
        self.assertNotIn("quality", payload)

    def test_gpt_image_2_uses_shared_luma_pixel_size_mapping_and_quality(self):
        payload = image_runner.build_payload(
            _image_settings(
                model="gpt-image-2",
                aspect_ratio="1:1",
                image_size="4K",
                quality="high",
            )
        )

        self.assertEqual(payload["size"], "2880x2880")
        self.assertEqual(payload["quality"], "high")
        self.assertNotIn("aspect_ratio", payload)

    def test_gpt_image_2_5_models_use_openai_generation_and_quality(self):
        for model in ("gpt-image-2.5-flare", "gpt-image-2.5-sunburst"):
            with self.subTest(model=model):
                payload = image_runner.build_payload(
                    _image_settings(
                        model=model,
                        aspect_ratio="16:9",
                        image_size="2K",
                        quality="high",
                    )
                )

                self.assertTrue(image_runner.is_openai_image_model(model))
                self.assertTrue(image_runner.supports_openai_quality(model))
                self.assertEqual(payload["model"], model)
                self.assertEqual(payload["size"], "2048x1152")
                self.assertEqual(payload["quality"], "high")
                self.assertNotIn("aspect_ratio", payload)

    def test_gpt_image_2_5_unknown_quality_defaults_to_high(self):
        for model in ("gpt-image-2.5-flare", "gpt-image-2.5-sunburst"):
            for quality in ("xhigh", "max", "unsupported"):
                with self.subTest(model=model, quality=quality):
                    payload = image_runner.build_payload(
                        _image_settings(model=model, quality=quality)
                    )
                    self.assertEqual(payload["quality"], "high")

    def test_gpt_image_2_unknown_quality_keeps_existing_behavior(self):
        payload = image_runner.build_payload(
            _image_settings(model="gpt-image-2", quality="xhigh")
        )

        self.assertNotIn("quality", payload)

    def test_gpt_image_variants_generation_sends_pixel_size_and_quality(self):
        for model in sorted(image_runner.GPT_IMAGE_VARIANT_MODELS):
            with self.subTest(model=model):
                self.assertIn(model, image_runner.MODEL_OPTIONS)
                settings = _image_settings(model=model, aspect_ratio="9:16", image_size="2K", quality=" XHIGH ")
                payload = image_runner.build_payload(settings)
                with patch.object(image_runner.requests, "post", return_value=_Response()) as post:
                    image_runner.create_image(settings, payload)
                args, kwargs = post.call_args
                self.assertEqual(args[0], "https://api.example.test/v1/images/generations")
                self.assertEqual(kwargs["json"], {
                    "model": model, "prompt": "test prompt", "size": "1152x2048",
                    "n": 1, "quality": "xhigh" if model.endswith("-max") else "high",
                })

    def test_gpt_image_max_variants_edit_sends_pixel_size_and_max_quality(self):
        for model in sorted(image_runner.OPENAI_MAX_QUALITY_MODELS):
            with self.subTest(model=model):
                settings = _image_settings(model=model, aspect_ratio="1:3", image_size="1K",
                                           quality="max", image_file=["reference.png"])
                opened = mock_open(read_data=b"image bytes")
                with (
                    patch.object(image_runner.Path, "is_file", return_value=True),
                    patch.object(image_runner.Path, "open", opened),
                    patch.object(image_runner.requests, "post", return_value=_Response()) as post,
                ):
                    image_runner.create_image(settings, image_runner.build_payload(settings))
                args, kwargs = post.call_args
                self.assertEqual(args[0], "https://api.example.test/v1/images/edits")
                self.assertEqual(kwargs["data"], {
                    "model": model, "prompt": "test prompt", "size": "560x1680",
                    "n": "1", "quality": "max",
                })
                self.assertEqual(kwargs["files"][0][0], "image")

    def test_gpt_image_variant_pixel_sizes_preserve_all_ratios_and_resolution_tiers(self):
        for ratio in sorted(image_runner.GPT_IMAGE_RATIOS):
            numerator, denominator = map(int, ratio.split(":"))
            for resolution, min_pixels, max_pixels in (
                ("1K", 655360, 1075200), ("2K", 1075201, 4194304), ("4K", 4194305, 8294400),
            ):
                with self.subTest(ratio=ratio, resolution=resolution):
                    size = image_runner.openai_image_size(resolution, ratio, model="gpt-image-2.5-sunburst")
                    width, height = map(int, size.split("x"))
                    self.assertEqual(width * denominator, height * numerator)
                    self.assertEqual((width % 16, height % 16), (0, 0))
                    self.assertLessEqual(max(width, height), 3840)
                    self.assertTrue(min_pixels <= width * height <= max_pixels)

    def test_max_models_send_all_quality_levels_in_generation_requests(self):
        for model in ("gpt-image-2.5-flare-max", "gpt-image-2.5-sunburst-max"):
            self.assertIn(model, image_runner.MODEL_OPTIONS)
            self.assertTrue(image_runner.supports_openai_quality(model))
            for quality in ("low", "medium", "high", "xhigh", "max"):
                with self.subTest(model=model, quality=quality):
                    settings = _image_settings(model=model, quality=quality)
                    payload = image_runner.build_payload(settings)
                    with patch.object(image_runner.requests, "post", return_value=_Response()) as post:
                        image_runner.create_image(settings, payload)
                    args, kwargs = post.call_args
                    self.assertEqual(args[0], "https://api.example.test/v1/images/generations")
                    self.assertEqual(kwargs["json"], {
                        "model": model,
                        "prompt": "test prompt",
                        "size": "2048x1152",
                        "n": 1,
                        "quality": quality,
                    })
                    self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-key")

    def test_max_models_normalize_quality_like_luma(self):
        cases = ((None, "medium"), ("", "medium"), ("auto", "medium"),
                 ("unsupported", "medium"), (" XHIGH ", "xhigh"), (" MAX ", "max"))
        for model in ("gpt-image-2.5-flare-max", "gpt-image-2.5-sunburst-max"):
            for quality, expected in cases:
                with self.subTest(model=model, quality=quality):
                    payload = image_runner.build_payload(_image_settings(model=model, quality=quality))
                    self.assertEqual(payload["quality"], expected)

    def test_max_models_preserve_extended_quality_in_multipart_edits(self):
        for model in ("gpt-image-2.5-flare-max", "gpt-image-2.5-sunburst-max"):
            for quality in ("xhigh", "max"):
                with self.subTest(model=model, quality=quality):
                    settings = _image_settings(model=model, quality=quality, image_file=["reference.png"])
                    payload = image_runner.build_payload(settings)
                    opened = mock_open(read_data=b"image bytes")
                    with (
                        patch.object(image_runner.Path, "is_file", return_value=True),
                        patch.object(image_runner.Path, "open", opened),
                        patch.object(image_runner.requests, "post", return_value=_Response()) as post,
                    ):
                        image_runner.create_image(settings, payload)
                    args, kwargs = post.call_args
                    self.assertEqual(args[0], "https://api.example.test/v1/images/edits")
                    self.assertEqual(kwargs["data"], {
                        "model": model,
                        "prompt": "test prompt",
                        "size": "2048x1152",
                        "n": "1",
                        "quality": quality,
                    })
                    self.assertNotIn("json", kwargs)
                    self.assertEqual(kwargs["files"][0][0], "image")
                    self.assertEqual(kwargs["files"][0][1][0], "reference.png")
                    opened().close.assert_called_once()

    def test_gemini_lite_uses_generate_content_image_config(self):
        payload = image_runner.build_payload(
            _image_settings(
                model="gemini-3.1-flash-lite-image",
                aspect_ratio="8:1",
                image_size="1K",
            )
        )

        self.assertFalse(image_runner.is_openai_image_model("gemini-3.1-flash-lite-image"))
        image_config = payload["generationConfig"]["imageConfig"]
        self.assertEqual(payload["contents"][0]["parts"][0], {"text": "test prompt"})
        self.assertEqual(image_config["aspectRatio"], "8:1")
        self.assertEqual(image_config["imageSize"], "1K")

    def test_nano_banana_2_1_posts_gemini_image_config_and_references(self):
        model = "gemini-nano-banana-2.1"
        ref = "https://media.example.test/reference.png"
        self.assertIn(model, image_runner.MODEL_OPTIONS)
        self.assertFalse(image_runner.is_openai_image_model(model))
        for ratio, size in (("8:1", "1K"), ("1:8", "4K"), ("auto", "2K")):
            with self.subTest(ratio=ratio, size=size):
                settings = _image_settings(model=model, aspect_ratio=ratio, image_size=size, image_url=[ref])
                payload = image_runner.build_payload(settings)
                with patch.object(image_runner.requests, "post", return_value=_Response()) as post:
                    image_runner.create_image(settings, payload)
                args, kwargs = post.call_args
                self.assertEqual(args[0], f"https://api.example.test/v1beta/models/{model}:generateContent")
                self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-key")
                self.assertEqual(kwargs["json"], {
                    "contents": [{"role": "user", "parts": [
                        {"text": "test prompt"}, {"fileData": {"fileUri": ref, "mimeType": "image/png"}},
                    ]}],
                    "generationConfig": {
                        "responseModalities": ["IMAGE"],
                        "imageConfig": {"aspectRatio": ratio, "imageSize": size},
                    },
                })

    def test_nano_banana_3_posts_gemini_image_config_and_references(self):
        model = "gemini-nano-banana-3"
        ref = "https://media.example.test/reference.png"
        self.assertIn(model, image_runner.MODEL_OPTIONS)
        self.assertFalse(image_runner.is_openai_image_model(model))
        self.assertFalse(image_runner.supports_openai_quality(model))
        for ratio, size in (("8:1", "1K"), ("auto", "1K"), ("1:8", "4K"), ("16:9", "2K")):
            with self.subTest(ratio=ratio, size=size):
                settings = _image_settings(model=model, aspect_ratio=ratio, image_size=size, image_url=[ref])
                payload = image_runner.build_payload(settings)
                with patch.object(image_runner.requests, "post", return_value=_Response()) as post:
                    image_runner.create_image(settings, payload)
                args, kwargs = post.call_args
                self.assertEqual(args[0], f"https://api.example.test/v1beta/models/{model}:generateContent")
                self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-key")
                self.assertEqual(kwargs["json"], {
                    "contents": [{"role": "user", "parts": [
                        {"text": "test prompt"}, {"fileData": {"fileUri": ref, "mimeType": "image/png"}},
                    ]}],
                    "generationConfig": {
                        "responseModalities": ["IMAGE"],
                        "imageConfig": {"aspectRatio": ratio, "imageSize": size},
                    },
                })

    def test_seedream_generation_sends_pixel_size(self):
        payload = image_runner.build_payload(
            _image_settings(
                model="seedream-5-pro",
                aspect_ratio="16:9",
                image_size="1K",
                quality="high",
            )
        )

        response = _Response()
        with patch.object(image_runner.requests, "post", return_value=response) as post:
            image_runner.create_openai_image(_image_settings(model="seedream-5-pro"), payload)
        self.assertTrue(response.closed)

        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://api.example.test/v1/images/generations")
        self.assertEqual(kwargs["json"]["size"], "1280x720")
        self.assertNotIn("aspect_ratio", kwargs["json"])
        self.assertNotIn("quality", kwargs["json"])

    def test_seedream_edit_sends_pixel_size(self):
        settings = _image_settings(model="seedream-5-pro", aspect_ratio="9:21", image_size="1K",
                                   image_file=["reference.png"])
        with (
            patch.object(image_runner.Path, "is_file", return_value=True),
            patch.object(image_runner.Path, "open", mock_open(read_data=b"image bytes")),
            patch.object(image_runner.requests, "post", return_value=_Response()) as post,
        ):
            image_runner.create_image(settings, image_runner.build_payload(settings))
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://api.example.test/v1/images/edits")
        self.assertEqual(kwargs["data"], {
            "model": "seedream-5-pro", "prompt": "test prompt", "size": "624x1456", "n": "1",
        })

    def test_seedream_does_not_use_gpt_only_size_options(self):
        for size, ratio in (("4K", "9:16"), ("2K", "6:5")):
            with self.subTest(size=size, ratio=ratio), self.assertRaises(ValueError):
                image_runner.openai_image_size(size, ratio, model="seedream-5-pro")

    def test_r2_reference_edit_uses_memory_file_and_closes_it(self):
        from unittest.mock import MagicMock
        remote = MagicMock()
        remote.__enter__.return_value = remote
        remote.headers = {"Content-Type": "image/png"}
        remote.iter_content.return_value = [b"image ", b"bytes"]
        settings = _image_settings(model="gpt-image-2", image_url=["https://r2.example.com/ref.png"])
        payload = image_runner.build_payload(settings)
        captured = []
        def post(*args, **kwargs):
            handle = kwargs["files"][0][1][1]
            self.assertEqual(handle.read(), b"image bytes")
            captured.append(handle)
            return _Response()
        with patch.object(image_runner.requests, "get", return_value=remote), \
             patch.object(image_runner.requests, "post", side_effect=post), \
             patch.object(image_runner.Path, "open", side_effect=AssertionError("reference touched disk")):
            image_runner.create_image(settings, payload)
        self.assertTrue(captured[0].closed)


if __name__ == "__main__":
    unittest.main()
