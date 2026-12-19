"""Calm theme module and the pet surfaces drawn with it (bubble, quick bar, menus)."""
from __future__ import annotations

import os
from pathlib import Path
import re
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QRegion
from PySide6.QtWidgets import QApplication, QMenu

from bubble import SpeechBubble
from focus_timer import FocusTimer
from pet import ASSETS, PetWidget, SpriteBank
from syeonpet.pet.quick_bar import QuickActionBar
from syeonpet.ui import theme
from syeonpet.ui.pet_menu import build_timer_menu

ROOT = Path(__file__).resolve().parents[1]
EMOJI = re.compile("[%s-%s%s-%s%s%s]" % tuple(map(chr, (0x1F300, 0x1FAFF, 0x2600, 0x27BF, 0x2B50, 0xFE0F))))


class ThemeModuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_palette_matches_the_approved_calm_tokens(self):
        self.assertEqual(theme.css("paper"), "#fbfaf7")
        self.assertEqual(theme.css("ink"), "#2a2723")
        self.assertEqual(theme.css("muted"), "#7d776d")
        self.assertEqual(theme.css("accent"), "#5f8f6b")
        self.assertEqual(theme.css("alert"), "#e8a5a0")
        self.assertEqual(theme.css("alert_ink"), "#9a4a42")
        self.assertEqual(theme.css("line"), "rgba(42, 39, 35, 28)")
        self.assertEqual(theme.qcolor("ink", 0.5).alpha(), 128)

    def test_every_line_icon_draws_in_the_requested_colour(self):
        for name in theme.ICON_NAMES:
            with self.subTest(icon=name):
                image = theme.line_icon(name, "accent").pixmap(QSize(24, 24)).toImage()
                drawn = [image.pixelColor(x, y) for x in range(24) for y in range(24)
                         if image.pixelColor(x, y).alpha() > 200]
                self.assertGreater(len(drawn), 10)
                self.assertTrue(any(c.rgb() == theme.qcolor("accent").rgb() for c in drawn))
        with self.assertRaises(KeyError):
            theme.line_icon("no-such-icon")

    def test_app_theme_adds_menu_and_tooltip_rules_once(self):
        before = self.app.styleSheet()
        try:
            theme.apply_app_theme(self.app)
            theme.apply_app_theme(self.app)
            sheet = self.app.styleSheet()
            self.assertEqual(sheet.count("QMenu {"), 1)
            self.assertEqual(sheet.count("QToolTip {"), 1)
        finally:
            self.app.setStyleSheet(before)

    def test_wardrobe_sheet_uses_theme_tokens_after_palette_extension(self):
        sheet = theme.qss_wardrobe()
        self.assertIn("QLabel#wardrobeTitle", sheet)
        self.assertIn("QPushButton#wardrobeChip:checked", sheet)
        self.assertIn(theme.css("accent_soft"), sheet)
        self.assertIn(theme.css("field"), sheet)
        self.assertIn(theme.css("line_strong"), sheet)

    def test_surfaces_hold_no_hardcoded_colours(self):
        colour = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|QColor\(\s*\d|Qt\.GlobalColor\.(?!transparent)")
        for path in ("bubble.py", "syeonpet/pet/quick_bar.py", "syeonpet/ui/pet_menu.py"):
            with self.subTest(path=path):
                self.assertEqual(colour.findall((ROOT / path).read_text(encoding="utf-8")), [])


class BubbleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.sprites = SpriteBank(ASSETS)

    def setUp(self):
        self.pet = PetWidget(self.sprites)
        self.pet.tick.stop()
        self.bubble = SpeechBubble(self.pet)
        self.pet.bubble_widget = self.bubble

    def tearDown(self):
        self.pet.close()
        self.pet.deleteLater()
        self.app.processEvents()

    def test_bubble_is_paper_with_a_hairline_not_a_dark_border(self):
        self.bubble.show_step("물 한 잔 마실 시간이에요.", 0, 1, False)
        image = self.bubble.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32)
        # Left edge of the body, beside the text: shadow, outline, then paper.
        mid_y = image.height() // 3
        row = [image.pixelColor(x, mid_y) for x in range(14)]
        opaque = [c for c in row if c.alpha() > 200]
        self.assertTrue(opaque)
        darkest = min(c.lightness() for c in opaque)
        self.assertGreater(darkest, 180, "no dark outline across the bubble body")
        centre = image.pixelColor(image.width() // 2, 6)
        self.assertGreaterEqual(centre.lightness(), 240)

    def test_tour_buttons_keep_their_signals_and_labels(self):
        got = []
        self.bubble.prev_clicked.connect(lambda: got.append("prev"))
        self.bubble.next_clicked.connect(lambda: got.append("next"))
        self.bubble.skip_clicked.connect(lambda: got.append("skip"))
        self.bubble.show_step("안내", 1, 3, True)
        self.assertEqual(self.bubble.btn_next.text(), "다음")
        self.assertFalse(self.bubble.btn_next.icon().isNull())
        self.assertFalse(self.bubble.btn_prev.isHidden())
        for button in (self.bubble.btn_prev, self.bubble.btn_next, self.bubble.btn_skip):
            button.click()
        self.assertEqual(got, ["prev", "next", "skip"])
        self.bubble.show_step("끝", 2, 3, True)
        self.assertEqual(self.bubble.btn_next.text(), "완료")
        self.assertTrue(self.bubble.btn_next.icon().isNull())

    def test_bubble_width_follows_its_text(self):
        self.bubble.show_step("네!", 0, 1, False)
        short = self.bubble.width()
        self.bubble.show_step("물 한 잔 마실 시간이에요.", 0, 1, False)
        medium = self.bubble.width()
        self.bubble.show_step("아주 긴 안내 문장이 이어집니다. " * 4, 0, 1, False)
        self.assertEqual(short, 120)
        self.assertLess(short, medium)
        self.assertLess(medium, 280)
        self.assertEqual(self.bubble.width(), 280)
        self.bubble.show_step("짧아요", 0, 3, True)
        self.assertGreaterEqual(self.bubble.width(), self.bubble.layout().sizeHint().width())

    def test_bubble_sits_just_above_syeon_without_overlapping_her(self):
        self.pet.show()
        self.bubble.show_temporary("물 한 잔 마실 시간이에요.", 60000)
        self.app.processEvents()
        sprite = self.pet.mask().subtracted(QRegion(self.bubble.geometry())).boundingRect()
        gap = sprite.top() - self.bubble.geometry().bottom()
        self.assertGreaterEqual(gap, 0)
        self.assertLessEqual(gap, 8)

    def test_visible_bubble_stays_inside_the_pet_click_mask(self):
        self.pet.show()
        self.bubble.show_temporary("안녕하세요", 60000)
        self.app.processEvents()
        geometry = self.bubble.geometry()
        self.assertTrue(self.pet.rect().contains(geometry))
        mask = self.pet.mask()
        for point in (geometry.topLeft(), geometry.center(), geometry.bottomRight()):
            self.assertTrue(mask.contains(point), point)


class QuickBarAndMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_quick_bar_uses_line_icons_with_short_text(self):
        bar = QuickActionBar()
        try:
            buttons = (bar.btn_work, bar.btn_finder, bar.btn_bag, bar.btn_timer, bar.btn_wardrobe)
            self.assertEqual([b.text() for b in buttons], ["도움받기", "파일찾기", "할일·메모", "25분 집중", "옷장"])
            for button in buttons:
                self.assertFalse(button.icon().isNull())
                self.assertIsNone(EMOJI.search(button.text()))
                self.assertTrue(button.toolTip())
        finally:
            bar.close()

    def test_active_timer_takes_the_accent_and_returns(self):
        bar = QuickActionBar()
        try:
            bar.set_timer_active(True)
            self.assertTrue(bar.btn_timer.property("active"))
            self.assertEqual(bar.btn_timer.text(), "타이머 중지")
            self.assertEqual(bar.btn_timer.palette().buttonText().color().name(), theme.css("accent_ink"))
            bar.set_timer_active(False)
            self.assertFalse(bar.btn_timer.property("active"))
            self.assertEqual(bar.btn_timer.palette().buttonText().color().name(), theme.css("ink"))
        finally:
            bar.close()

    def test_timer_menu_labels_have_no_emoji(self):
        menu = QMenu()
        build_timer_menu(menu, FocusTimer(self.app))
        texts = [a.text() for a in menu.actions() if a.text()]
        self.assertIn("사이클 시작 (집중25 + 휴식5)", texts)
        self.assertEqual([t for t in texts if EMOJI.search(t)], [])

    def test_top_menu_entries_use_line_icons_not_emoji(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        entries = re.findall(r"menu\.add(?:Action|Menu)\((.*)\)", source)
        self.assertGreaterEqual(sum("line_icon(" in e for e in entries), 8)
        self.assertEqual([e for e in entries if EMOJI.search(e)], [])
        self.assertIn("apply_app_theme(app)", source)


if __name__ == "__main__":
    unittest.main()
