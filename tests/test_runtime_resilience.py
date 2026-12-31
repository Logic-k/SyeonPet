"""Offline regressions for config-shape and image-body resilience."""
from __future__ import annotations

import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage

import main as entry
from syeonpet.atelier.cloudflare import CloudflareImageClient
from syeonpet.atelier.models import AtelierError, GeneratedImage, HttpResponse
from syeonpet.pet.companion_care import AmbientChatClock

ACCOUNT = "0123456789abcdef0123456789abcdef"
TOKEN = "test-token_abcdefghijklmnopqrstuvwxyz-0123456789"


class MemorySettings:
    """A QSettings stand-in; no real user preference store is touched."""

    def __init__(self, values=None):
        self.values = dict(values or {})

    def value(self, key, default=None):
        return self.values.get(key, default)


def qt_image(image_format: str = "JPEG", width: int = 32, height: int = 24) -> bytes:
    """Encode a real image with Qt itself, never a hand-made byte fixture."""
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("#b9d7b0"))
    for y in range(height):
        for x in range(width):
            if (x // 4 + y // 4) % 2:
                image.setPixelColor(x, y, QColor("#405f4b"))
    buffer = QBuffer()
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
        raise AssertionError("QBuffer must open for the JPEG fixture")
    if not image.save(buffer, image_format, 92):
        raise AssertionError(f"Qt must encode the {image_format} fixture")
    data = bytes(buffer.data())
    buffer.close()
    return data


def qt_jpeg(width: int = 32, height: int = 24) -> bytes:
    return qt_image("JPEG", width, height)


def cloudflare_response(data: bytes) -> HttpResponse:
    body = {"success": True, "errors": [], "messages": [],
            "result": {"image": base64.b64encode(data).decode("ascii")}}
    return HttpResponse(200, {}, json.dumps(body).encode("utf-8"))


class ConfigResilienceTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory(prefix="syeon-config-")
        self.config_path = Path(self._temporary.name) / "config.json"

    def tearDown(self):
        self._temporary.cleanup()

    def load_text(self, text: str) -> dict:
        self.config_path.write_text(text, encoding="utf-8")
        with patch.object(entry, "CONFIG_PATH", self.config_path):
            return entry.load_config()

    def test_only_json_objects_are_returned(self):
        for text in ("[1, 2, 3]", "null", '"text"', "42", "true"):
            with self.subTest(text=text):
                self.assertEqual(self.load_text(text), {})

    def test_invalid_json_and_missing_files_stay_empty(self):
        self.assertEqual(self.load_text("{not json"), {})
        self.config_path.unlink()
        with patch.object(entry, "CONFIG_PATH", self.config_path):
            self.assertEqual(entry.load_config(), {})

    def test_valid_object_is_preserved(self):
        expected = {"calm_mode": True, "click_actions": {"double_click": "sleep"}}
        self.assertEqual(self.load_text(json.dumps(expected)), expected)

    def test_non_object_click_actions_use_the_safe_default(self):
        settings = MemorySettings()
        for actions in (None, [], "sleep", 7, ["sleep"]):
            with self.subTest(actions=actions):
                preferences = entry.load_pet_preferences(
                    settings, {"click_actions": actions})
                self.assertEqual(preferences["double_click"], "open_hub")

    def test_object_click_actions_still_apply(self):
        preferences = entry.load_pet_preferences(
            MemorySettings(), {"click_actions": {"double_click": "sleep"}})
        self.assertEqual(preferences["double_click"], "sleep")
        stored = entry.load_pet_preferences(
            MemorySettings({"double_click": "jump"}),
            {"click_actions": {"double_click": "sleep"}})
        self.assertEqual(stored["double_click"], "jump")

    def test_invalid_shipped_fields_fall_back_to_safe_defaults(self):
        cfg = self.load_text(json.dumps({
            "display_size": [150],
            "walk_speed": {"value": 120},
            "frame_blend_ms": None,
            "motion_amplitude": "0.8",
            "calm_mode": "true",
            "ambient_chatter": 1,
            "start_onboarding_on_launch": "yes",
        }))
        self.assertEqual(cfg["display_size"], 150)
        self.assertEqual(cfg["walk_speed"], 120.0)
        self.assertEqual(cfg["frame_blend_ms"], 0.0)
        self.assertEqual(cfg["motion_amplitude"], 0.8)
        self.assertIs(cfg["calm_mode"], False)
        self.assertIs(cfg["ambient_chatter"], True)
        self.assertIs(cfg["start_onboarding_on_launch"], False)

    def test_boolean_values_are_not_accepted_as_numbers(self):
        cfg = self.load_text(json.dumps({
            "display_size": True,
            "walk_speed": False,
            "frame_blend_ms": True,
            "motion_amplitude": False,
        }))
        self.assertEqual(cfg["display_size"], 150)
        self.assertEqual(cfg["walk_speed"], 120.0)
        self.assertEqual(cfg["frame_blend_ms"], 0.0)
        self.assertEqual(cfg["motion_amplitude"], 0.8)

    def test_non_finite_numbers_are_rejected_and_ranges_clamped(self):
        for raw in ("Infinity", "-Infinity", "NaN"):
            with self.subTest(raw=raw):
                cfg = self.load_text('{"motion_amplitude": ' + raw + '}')
                self.assertEqual(cfg["motion_amplitude"], 0.8)
        cfg = self.load_text(json.dumps({
            "display_size": 9999,
            "walk_speed": -5,
            "frame_blend_ms": 9999,
            "motion_amplitude": 9,
        }))
        self.assertEqual(cfg["display_size"], 512)
        self.assertEqual(cfg["walk_speed"], 20.0)
        self.assertEqual(cfg["frame_blend_ms"], 500.0)
        self.assertEqual(cfg["motion_amplitude"], 2.0)

    def test_ambient_interval_requires_two_finite_ordered_numbers(self):
        invalid = (
            None, "30,60", [], [30], [30, 60, 90], [30, "60"], ["30", 60],
            [True, 60], [30, False], [0, 60], [-5, 60], [60, 30],
            [float("nan"), 60], [30, float("inf")], [float("-inf"), 60],
            [10 ** 400, 10 ** 400], [30, 10 ** 400],
            [30, 24 * 60 + 1], [24 * 60 + 1, 24 * 60 + 2],
        )
        for value in invalid:
            with self.subTest(value=value):
                cfg = self.load_text(json.dumps({"ambient_interval_minutes": value}))
                self.assertEqual(cfg["ambient_interval_minutes"], [30, 60])

    def test_valid_ambient_intervals_are_preserved(self):
        for value in ([15, 45], [0.5, 1.5], [30, 30], [1, 24 * 60], (5, 10)):
            with self.subTest(value=value):
                cfg = self.load_text(json.dumps({"ambient_interval_minutes": value}))
                self.assertEqual(
                    cfg["ambient_interval_minutes"],
                    [float(value[0]), float(value[1])],
                )

    def test_missing_ambient_interval_stays_missing(self):
        self.assertNotIn("ambient_interval_minutes", self.load_text("{}"))

    def test_click_actions_drop_unknown_or_non_string_values(self):
        cfg = self.load_text(json.dumps({"click_actions": {
            "click": ["wave"],
            "single_click": "not_an_action",
            "double_click": "none",
            "extra": "wave",
        }}))
        self.assertEqual(cfg["click_actions"], {"double_click": "none"})
        self.assertEqual(entry._click_actions({"click_actions": {
            "click": "dance",
            "single_click": ["wave"],
            "double_click": "unknown",
        }}), {"click": "dance"})

    def test_ambient_lines_keep_only_non_empty_strings(self):
        cfg = self.load_text(json.dumps({
            "ambient_lines": ["hello", 3, None, "  ", "world"],
        }))
        self.assertEqual(cfg["ambient_lines"], ["hello", "world"])
        self.assertEqual(
            self.load_text(json.dumps({"ambient_lines": "hello"}))["ambient_lines"],
            [],
        )

    def test_onboarding_steps_require_title_text_and_anchor_strings(self):
        valid = {"title": "t", "text": "x", "anchor": "left"}
        extra = {"title": "t", "text": "x", "anchor": "center", "extra": 1}
        cfg = self.load_text(json.dumps({"onboarding_steps": [
            valid,
            {"title": 1, "text": "x", "anchor": "center"},
            {"title": "t", "text": "x"},
            extra,
            "bad",
        ]}))
        self.assertEqual(cfg["onboarding_steps"], [valid, extra])

    def test_valid_user_settings_are_preserved(self):
        expected = {
            "display_size": 200,
            "walk_speed": 240.5,
            "frame_blend_ms": 30,
            "motion_amplitude": 1.2,
            "calm_mode": True,
            "ambient_chatter": False,
            "start_onboarding_on_launch": True,
            "ambient_lines": ["하나", "둘"],
            "onboarding_steps": [{"title": "t", "text": "x", "anchor": "left"}],
            "click_actions": {
                "click": "dance", "single_click": "none", "double_click": "sleep"},
            "custom_sentinel": {"keep": [1, 2, 3]},
        }
        self.assertEqual(self.load_text(json.dumps(expected)), expected)

    def test_preferences_tolerate_malformed_cfg_values(self):
        settings = MemorySettings()
        preferences = entry.load_pet_preferences(settings, {
            "calm_mode": [],
            "ambient_chatter": "yes",
            "frame_blend_ms": None,
            "click_actions": {"double_click": ["sleep"]},
        })
        self.assertEqual(preferences["calm"], False)
        self.assertEqual(preferences["speech"], True)
        self.assertEqual(preferences["blend"], False)
        self.assertEqual(preferences["double_click"], "open_hub")

        preferences = entry.load_pet_preferences(settings, {
            "calm_mode": True,
            "ambient_chatter": False,
            "frame_blend_ms": 25,
            "click_actions": {"double_click": "none"},
        })
        self.assertEqual(preferences["calm"], True)
        self.assertEqual(preferences["speech"], False)
        self.assertEqual(preferences["blend"], True)
        self.assertEqual(preferences["double_click"], "none")

        preferences = entry.load_pet_preferences(
            settings, {"frame_blend_ms": float("inf")})
        self.assertEqual(preferences["blend"], False)


class CloudflareImageResilienceTests(unittest.TestCase):
    def setUp(self):
        self.jpeg = qt_jpeg()

    def generate(self, data: bytes):
        calls = []

        def transport(url, payload, **kwargs):
            calls.append((url, payload, kwargs))
            return cloudflare_response(data)

        client = CloudflareImageClient(ACCOUNT, TOKEN, transport=transport)
        return client.generate("a quiet paper boat", steps=4), calls

    def test_magic_only_jpeg_is_rejected_before_it_can_be_saved(self):
        for data in (b"\xff\xd8\xff" + b"x" * 64, b"\xff\xd8\xff"):
            with self.subTest(size=len(data)):
                with self.assertRaises(AtelierError) as caught:
                    self.generate(data)
                self.assertIn("이미지 응답을 읽지 못했", str(caught.exception))
                self.assertNotIn(TOKEN, str(caught.exception))

    def test_truncated_jpeg_is_rejected_before_it_can_be_saved(self):
        # Qt can still decode a JPEG that only lost its final EOI marker, so cut
        # into the compressed scan itself to prove an incomplete body is refused.
        for cut in (32, len(self.jpeg) // 3, len(self.jpeg) // 2,
                    len(self.jpeg) * 2 // 3):
            with self.subTest(cut=cut):
                with self.assertRaises(AtelierError) as caught:
                    self.generate(self.jpeg[:cut])
                self.assertIn("이미지 응답을 읽지 못했", str(caught.exception))
                self.assertNotIn(TOKEN, str(caught.exception))

    def test_truncated_jpeg_with_appended_eoi_is_rejected(self):
        # Qt still decodes a 2/3 JPEG after an EOI is appended, and the
        # container check sees a complete file.  Only the MCU count catches it.
        for numerator in (1, 2):
            cut = len(self.jpeg) * numerator // 3
            truncated = self.jpeg[:cut] + b"\xff\xd9"
            with self.subTest(cut=cut):
                if numerator == 2:
                    self.assertFalse(QImage.fromData(truncated).isNull())
                with self.assertRaises(AtelierError) as caught:
                    self.generate(truncated)
                self.assertIn("이미지 응답을 읽지 못했", str(caught.exception))
                self.assertNotIn(TOKEN, str(caught.exception))

    def test_real_qt_jpeg_succeeds(self):
        result, calls = self.generate(self.jpeg)
        self.assertIsInstance(result, GeneratedImage)
        self.assertEqual(result.data, self.jpeg)
        self.assertEqual(result.media_type, "image/jpeg")
        self.assertEqual(result.steps, 4)
        self.assertEqual(len(calls), 1)

    def test_real_qt_png_and_webp_succeed(self):
        for image_format, media_type in (("PNG", "image/png"), ("WEBP", "image/webp")):
            with self.subTest(image_format=image_format):
                data = qt_image(image_format)
                result, calls = self.generate(data)
                self.assertIsInstance(result, GeneratedImage)
                self.assertEqual(result.data, data)
                self.assertEqual(result.media_type, media_type)
                self.assertEqual(result.steps, 4)
                self.assertEqual(len(calls), 1)

    def test_container_end_markers_and_declared_lengths_are_required(self):
        # Qt decodes this 2/3 JPEG, but its EOI marker is missing.
        truncated = self.jpeg[:len(self.jpeg) * 2 // 3]
        self.assertFalse(QImage.fromData(truncated).isNull())
        with self.assertRaises(AtelierError):
            self.generate(truncated)

        png = qt_image("PNG")
        broken_png = png[:-12] + b"\x00\x00\x00\x00IEND\x00\x00\x00\x00"
        with self.assertRaises(AtelierError):
            self.generate(broken_png)

        webp = qt_image("WEBP")
        wrong_riff_size = (
            webp[:4] + (len(webp) - 7).to_bytes(4, "little") + webp[8:])
        with self.assertRaises(AtelierError):
            self.generate(wrong_riff_size)


class AmbientChatClockResilienceTests(unittest.TestCase):
    def test_overflowing_or_invalid_intervals_use_the_default(self):
        invalid = (
            [10 ** 400, 10 ** 400], [float("nan"), 60], [float("inf"), 60],
            [60, 30], [0, 10], [30, 24 * 60 + 1], None,
        )
        for value in invalid:
            with self.subTest(value=value):
                clock = AmbientChatClock(value, clock=lambda: 0.0)
                self.assertEqual(clock.interval_seconds, (1800.0, 3600.0))

    def test_valid_interval_is_used(self):
        clock = AmbientChatClock([5, 10], clock=lambda: 0.0)
        self.assertEqual(clock.interval_seconds, (300.0, 600.0))


if __name__ == "__main__":
    unittest.main()
