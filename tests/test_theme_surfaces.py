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


def srgb_channel_luminance(value: int) -> float:
    channel = value / 255.0
    return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4


def relative_luminance(rgb) -> float:
    red, green, blue = (srgb_channel_luminance(channel) for channel in rgb[:3])
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast_ratio(foreground, background) -> float:
    first, second = relative_luminance(foreground), relative_luminance(background)
    lighter, darker = max(first, second), min(first, second)
    return (lighter + 0.05) / (darker + 0.05)


def blend_over(rgba, background):
    """Composite a palette RGBA wash over an opaque palette surface."""
    red, green, blue, alpha = rgba
    backing = background[:3]
    return tuple(alpha * channel + (1.0 - alpha) * behind
                 for channel, behind in zip((red, green, blue), backing))


def qss_rule(sheet: str, selector: str) -> str:
    """Return one top-level QSS rule body with whitespace normalized."""
    match = re.search(r"(?m)^\s*" + re.escape(selector) + r"\s*\{([^}]*)\}", sheet)
    if match is None:
        raise AssertionError(f"missing QSS rule: {selector}")
    return " ".join(match.group(1).split())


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

    def test_readable_secondary_token_meets_wcag_aa_on_atelier_surfaces(self):
        foreground = theme.PALETTE["muted_readable"]
        self.assertEqual(tuple(foreground[:3]), (111, 106, 97))
        self.assertEqual(theme.css("muted_readable"), "#6f6a61")
        measured = {surface: contrast_ratio(foreground, theme.PALETTE[surface])
                    for surface in ("paper", "field", "canvas", "canvas_warm")}
        for surface, ratio in measured.items():
            with self.subTest(surface=surface):
                self.assertGreaterEqual(ratio, 4.5, f"{surface}: {ratio:.2f}:1")
        self.assertAlmostEqual(measured["paper"], 5.15, places=2)
        self.assertAlmostEqual(measured["field"], 5.37, places=2)
        self.assertAlmostEqual(measured["canvas"], 4.72, places=2)

    def test_disabled_solid_button_and_primary_white_text_meet_wcag_aa(self):
        white = theme.PALETTE["on_accent"]
        self.assertEqual(tuple(theme.PALETTE["accent_disabled"][:3]), (94, 124, 106))
        self.assertEqual(theme.css("accent_disabled"), "#5e7c6a")
        disabled_ratio = contrast_ratio(white, theme.PALETTE["accent_disabled"])
        primary_ratio = contrast_ratio(white, theme.PALETTE["accent_deep"])
        self.assertGreaterEqual(disabled_ratio, 4.5, f"disabled fill: {disabled_ratio:.2f}:1")
        self.assertGreaterEqual(primary_ratio, 4.5, f"accent_deep: {primary_ratio:.2f}:1")

    def test_legacy_muted_is_unchanged_and_atelier_sheet_uses_readable_tokens(self):
        # The approved legacy palette stays intact for every older surface.
        self.assertEqual(theme.PALETTE["muted"], (125, 119, 109, 1.0))
        self.assertEqual(theme.css("muted"), "#7d776d")
        self.assertEqual(theme.css("paper"), "#fbfaf7")
        self.assertEqual(theme.css("ink"), "#2a2723")
        self.assertEqual(theme.css("accent"), "#5f8f6b")
        self.assertEqual(theme.css("alert"), "#e8a5a0")
        self.assertEqual(theme.css("alert_ink"), "#9a4a42")
        sheet = theme.qss_atelier()
        readable, disabled = theme.css("muted_readable"), theme.css("accent_disabled")
        self.assertEqual(readable, "#6f6a61")
        self.assertEqual(disabled, "#5e7c6a")
        self.assertIn(f"QLabel#brandSubtitle {{ font-size: 13px; color: {readable}; }}", sheet)
        self.assertRegex(sheet, r"QLabel#styleHint,\s*QLabel#counterLabel,\s*QLabel#privacyNote,\s*"
                                r"QLabel#galleryHint,\s*QLabel#stageMeta,\s*QLabel#dialogHint\s*\{\s*"
                                r"font-size:\s*12px;\s*color:\s*#6f6a61;\s*\}")
        self.assertIn(f"QLabel#stageBody {{ font-size: 13px; color: {readable}; }}", sheet)
        self.assertIn(f"QPushButton#refineButton:disabled {{ color: {readable};", sheet)
        self.assertRegex(sheet, r"QPushButton#generateButton:disabled\s*\{\s*"
                                r"background-color:\s*#5e7c6a;\s*color:\s*#ffffff;\s*\}")
        self.assertRegex(sheet, r"QPushButton#dialogSave:disabled\s*\{\s*background-color:\s*#5e7c6a;\s*\}")
        self.assertNotIn("#a9c1ae", sheet)
        self.assertNotIn("#7d776d", sheet)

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

    def test_atelier_keyboard_focus_rules_are_strong_scoped_and_tinted(self):
        sheet = theme.qss_atelier()
        deep, soft = theme.css("accent_deep"), theme.css("accent_soft")
        alert_soft, alert_ink = theme.css("alert_soft"), theme.css("alert_ink")
        expected = {
            # Solid deep-fill buttons get a white 2px ring instead of a low-contrast green one.
            "QPushButton#generateButton:focus": "border: 2px solid #ffffff; padding: 11px 16px;",
            "QPushButton#dialogSave:focus": "border: 2px solid #ffffff; padding: 8px 16px;",
            # Light buttons/inputs get the deep accent 2px stroke; padding keeps the box size stable.
            "QPushButton#refineButton:focus": f"border: 2px solid {deep}; padding: 7px 11px;",
            "QPushButton#connectionButton:focus": f"border: 2px solid {deep}; padding: 6px 13px;",
            "QPushButton#primaryAction:focus": f"border: 2px solid {deep}; padding: 7px 13px;",
            "QPlainTextEdit#ideaInput:focus": f"border: 2px solid {deep}; padding: 11px;",
            'QPlainTextEdit#ideaInput[refined="true"]:focus': f"border: 2px solid {deep}; padding: 11px;",
            "QLineEdit#cloudField:focus": f"border: 2px solid {deep}; padding: 9px 11px;",
            # Flat actions gain a tinted fill plus a real border, never only the faint hover wash.
            "QPushButton#ghostAction:focus":
                f"background-color: {soft}; border: 1px solid {deep}; padding: 7px 9px;",
            "QPushButton#dangerAction:focus":
                f"background-color: {alert_soft}; border: 1px solid {alert_ink}; padding: 7px 9px;",
            "QPushButton#galleryDanger:focus":
                f"background-color: {alert_soft}; border: 1px solid {alert_ink};",
            # Text links: tinted fill + deep border/text with stable transparent-border padding.
            "QPushButton#linkButton:focus":
                f"background-color: {soft}; border: 1px solid {deep}; color: {deep};",
            "QPushButton#dialogCancel:focus":
                f"background-color: {soft}; border: 2px solid {deep}; padding: 9px 17px;",
            "QPushButton#dialogRemove:focus":
                f"background-color: {alert_soft}; border: 1px solid {alert_ink};",
        }
        for selector, body in expected.items():
            with self.subTest(selector=selector):
                self.assertEqual(qss_rule(sheet, selector), body)
        # Disabled solid buttons keep their AA-safe fills and readable white labels.
        self.assertEqual(qss_rule(sheet, "QPushButton#generateButton:disabled"),
                         f"background-color: {theme.css('accent_disabled')}; color: #ffffff;")
        self.assertEqual(qss_rule(sheet, "QPushButton#dialogSave:disabled"),
                         f"background-color: {theme.css('accent_disabled')};")
        self.assertEqual(qss_rule(sheet, "QPushButton#refineButton:disabled"),
                         f"color: {theme.css('muted_readable')}; "
                         f"background-color: {theme.css('hover')}; border-color: none;")
        # Hover behaviour is still present beside the stronger focus cues.
        self.assertEqual(qss_rule(sheet, "QPushButton#generateButton:hover"),
                         f"background-color: {theme.css('accent_ink')};")
        self.assertEqual(qss_rule(sheet, "QPushButton#ghostAction:hover"),
                         f"background-color: {theme.css('hover')};")
        self.assertEqual(qss_rule(sheet, "QPushButton#dangerAction:hover"),
                         f"background-color: {alert_soft};")
        # Focus rings and focused labels never fall back to hard-coded colours except existing white.
        for selector in expected:
            body = qss_rule(sheet, selector)
            literals = set(re.findall(r"#[0-9a-fA-F]{6}", body))
            if selector in ("QPushButton#generateButton:focus", "QPushButton#dialogSave:focus"):
                self.assertEqual(literals, {"#ffffff"}, selector)
            elif selector in ("QPushButton#dangerAction:focus", "QPushButton#galleryDanger:focus",
                              "QPushButton#dialogRemove:focus"):
                self.assertEqual(literals, {alert_ink}, selector)
            else:
                # The only hex literal allowed here is the existing accent_deep token;
                # every other colour is an expanded theme token or existing white.
                self.assertEqual(literals, {deep}, selector)

    def test_atelier_focus_cues_keep_aa_text_and_non_text_contrast(self):
        palette = theme.PALETTE
        white, deep, accent = palette["on_accent"], palette["accent_deep"], palette["accent"]
        paper, field, canvas = palette["paper"], palette["field"], palette["canvas"]
        soft_on_paper = blend_over(palette["accent_soft"], paper)
        soft_on_field = blend_over(palette["accent_soft"], field)
        alert_on_paper = blend_over(palette["alert_soft"], paper)
        alert_on_field = blend_over(palette["alert_soft"], field)
        # Solid primary/save fills: white focus ring and label stay >= 4.5:1, disabled included.
        self.assertGreaterEqual(contrast_ratio(white, deep), 4.5)
        self.assertGreaterEqual(contrast_ratio(white, palette["accent_disabled"]), 4.5)
        # Deep accent borders/labels on every light surface and tint a focus cue may sit on.
        for surface_name, surface in (("paper", paper), ("field", field), ("canvas", canvas),
                                      ("accent_soft/paper", soft_on_paper),
                                      ("accent_soft/field", soft_on_field),
                                      ("alert_soft/paper", alert_on_paper),
                                      ("alert_soft/field", alert_on_field)):
            with self.subTest(surface=surface_name):
                self.assertGreaterEqual(contrast_ratio(deep, surface), 4.5,
                                        f"accent_deep on {surface_name}: {contrast_ratio(deep, surface):.2f}:1")
        # Link/danger/ghost focus labels keep AA text contrast on their new tinted fills.
        self.assertGreaterEqual(contrast_ratio(deep, soft_on_paper), 4.5)
        self.assertGreaterEqual(contrast_ratio(palette["alert_ink"], alert_on_paper), 4.5)
        self.assertGreaterEqual(contrast_ratio(palette["alert_ink"], alert_on_field), 4.5)
        self.assertGreaterEqual(contrast_ratio(palette["ink"], soft_on_paper), 4.5)
        # The lighter accent used for checked-unfocused StyleCard borders stays a 3:1 non-text cue.
        for surface in (paper, field):
            self.assertGreaterEqual(contrast_ratio(accent, surface), 3.0)
        # No new palette tokens were added for v0.3.7: the existing AA-safe tokens carry the cues.
        self.assertEqual(theme.css("ink"), "#2a2723")
        self.assertEqual(theme.css("accent"), "#5f8f6b")
        self.assertEqual(theme.css("accent_soft"), "rgba(95, 143, 107, 36)")
        self.assertEqual(theme.css("accent_deep"), "#3a664c")
        self.assertEqual(theme.css("alert_soft"), "rgba(232, 165, 160, 56)")
        self.assertEqual(theme.css("alert_ink"), "#9a4a42")
        self.assertEqual(theme.css("on_accent"), "#ffffff")

    def test_atelier_invalid_cloud_field_is_scoped_to_alert_ink_after_focus_rules(self):
        sheet = theme.qss_atelier()
        alert_ink, deep = theme.css("alert_ink"), theme.css("accent_deep")
        field = theme.css("field")
        selector = 'QLineEdit#cloudField[invalid="true"]'
        body = qss_rule(sheet, selector)
        self.assertEqual(body, f"border: 2px solid {alert_ink}; padding: 9px 11px;")
        # The cue follows both normal and focus rules, so the red 2px border
        # stays visible on the invalid field even while that field has focus.
        normal_at = sheet.index("QLineEdit#cloudField {")
        focus_at = sheet.index("QLineEdit#cloudField:focus {")
        invalid_at = sheet.index(selector)
        self.assertLess(normal_at, focus_at)
        self.assertLess(focus_at, invalid_at)
        # Only the invalid cloud field is targeted; each token expands to the
        # existing AA-safe alert_ink or the existing field surface.
        self.assertEqual(sheet.count('[invalid="true"]'), 1)
        self.assertEqual(set(re.findall(r"#[0-9a-fA-F]{6}", body)), {alert_ink})
        self.assertNotIn("#e8a5a0", body)
        self.assertEqual(qss_rule(sheet, "QLineEdit#cloudField:focus"),
                         f"border: 2px solid {deep}; padding: 9px 11px;")
        self.assertEqual(
            qss_rule(sheet, "QLineEdit#cloudField"),
            f"background-color: {field}; color: {theme.css('ink')}; border: 1px solid {theme.css('line_strong')}; "
            f"border-radius: 11px; padding: 10px 12px; font-size: 13px;")
        # alert_ink is a non-text border here and also keeps AA text contrast on
        # the white field; it is distinct from the green focus token.
        self.assertGreaterEqual(contrast_ratio(theme.PALETTE["alert_ink"], theme.PALETTE["field"]), 3.0)
        self.assertGreaterEqual(contrast_ratio(theme.PALETTE["alert_ink"], theme.PALETTE["field"]), 4.5)
        self.assertNotEqual(alert_ink, deep)
        self.assertEqual(qss_rule(sheet, "QLabel#dialogError"), f"font-size: 12px; color: {alert_ink};")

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
            buttons = (bar.btn_atelier, bar.btn_timer, bar.btn_wardrobe)
            self.assertEqual([b.text() for b in buttons], ["아틀리에", "25분 집중", "옷장"])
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
        # The slim Quiet Atelier menu has fewer items but every remaining icon
        # is a drawn line icon, never an emoji.
        self.assertGreaterEqual(sum("line_icon(" in e for e in entries), 6)
        self.assertEqual([e for e in entries if EMOJI.search(e)], [])
        self.assertIn("apply_app_theme(app)", source)


if __name__ == "__main__":
    unittest.main()
