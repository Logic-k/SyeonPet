"""데스크톱 아이콘 자리 읽기와 논리 좌표 변환 (실제 바탕화면 없이 검사)."""
from __future__ import annotations

import unittest

from syeonpet.tidy import icons
from syeonpet.tidy.icons import IconSpot


class IconSpotTests(unittest.TestCase):
    def test_stand_point_sits_below_the_icon_cell(self):
        spot = IconSpot("보고서.docx", 100, 20, 200, 120)
        self.assertEqual((spot.width, spot.height), (100, 100))
        self.assertEqual((spot.stand_x, spot.stand_y), (150.0, 120 + 45.0))

    def test_degenerate_rectangle_never_divides_by_zero(self):
        spot = IconSpot("x", 10, 10, 10, 10)
        self.assertEqual((spot.width, spot.height), (1, 1))


class ToLogicalTests(unittest.TestCase):
    MONITORS = [("\\\\.\\DISPLAY1", 0, 0, 2880, 1800)]
    SCREENS = [("\\\\.\\DISPLAY1", 0, 0, 1440, 900)]

    def test_physical_pixels_are_scaled_onto_the_qt_screen(self):
        self.assertEqual(icons.to_logical(560, 298, self.MONITORS, self.SCREENS), (280, 149))
        self.assertEqual(icons.to_logical(0, 0, self.MONITORS, self.SCREENS), (0, 0))

    def test_each_monitor_uses_its_own_scale_and_origin(self):
        monitors = [("\\\\.\\DISPLAY1", 0, 0, 1920, 1080),
                    ("\\\\.\\DISPLAY2", 1920, 0, 3840, 2160)]
        screens = [("\\\\.\\DISPLAY1", 0, 0, 1920, 1080),
                   ("\\\\.\\DISPLAY2", 1920, 0, 960, 1080)]
        self.assertEqual(icons.to_logical(400, 300, monitors, screens), (400, 300))
        self.assertEqual(icons.to_logical(2880, 300, monitors, screens), (2400, 150))

    def test_device_name_variants_still_match(self):
        monitors = [("DISPLAY1", 0, 0, 2880, 1800)]
        screens = [("\\\\.\\DISPLAY1", 0, 0, 1440, 900)]
        self.assertEqual(icons.to_logical(100, 50, monitors, screens), (50, 25))

    def test_unknown_monitor_or_missing_data_falls_back(self):
        self.assertEqual(icons.to_logical(100.4, 50.6, [], self.SCREENS), (100, 51))
        self.assertEqual(icons.to_logical(100, 50, self.MONITORS, []), (100, 50))
        self.assertEqual(icons.to_logical(99990, 50, self.MONITORS, self.SCREENS), (49995, 25))
        monitors = [("\\\\.\\DISPLAY9", 0, 0, 2880, 1800)]
        self.assertEqual(icons.to_logical(100, 50, monitors, self.SCREENS), (50, 25))


class MatchIconTests(unittest.TestCase):
    POINTS = {"보고서": (10, 20), "사진.png": (30, 40), "션 정리함": (50, 60),
              "Hermes+OMH.bat": (70, 80)}

    def test_exact_name_wins(self):
        self.assertEqual(icons.match_icon(self.POINTS, "사진.png"), (30, 40))
        self.assertEqual(icons.match_icon(self.POINTS, "션 정리함"), (50, 60))

    def test_explorer_hiding_a_known_extension_still_matches(self):
        self.assertEqual(icons.match_icon(self.POINTS, "보고서.docx"), (10, 20))
        self.assertEqual(icons.match_icon(self.POINTS, "보고서.hwp"), (10, 20))

    def test_case_is_ignored(self):
        self.assertEqual(icons.match_icon(self.POINTS, "hermes+omh.bat"), (70, 80))
        self.assertEqual(icons.match_icon(self.POINTS, "사진.PNG"), (30, 40))

    def test_unknown_or_empty_names_return_none(self):
        self.assertIsNone(icons.match_icon(self.POINTS, "없는 파일.txt"))
        self.assertIsNone(icons.match_icon(self.POINTS, ""))
        self.assertIsNone(icons.match_icon({}, "보고서.docx"))


if __name__ == "__main__":
    unittest.main()
