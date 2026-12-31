"""Shared calm theme: palette, type, radii, spacing, QSS pieces and line icons.

Every surface around Syeon (speech bubble, quick bar, menus, tooltips) and the
app's windows take their colours from here, so the look stays one palette:
paper background, ink text, a muted secondary ink, hairline borders, a single
leaf-green accent and a cheek-pink alert.

Typical use::

    from syeonpet.ui import theme
    widget.setStyleSheet(theme.qss_button() + theme.qss_tooltip())
    button.setIcon(theme.line_icon("search"))
    painter.setPen(theme.qcolor("ink"))
"""
from __future__ import annotations

from types import MappingProxyType

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QIconEngine, QPainter, QPainterPath, QPen, QPixmap

# --- Tokens -----------------------------------------------------------------

#: Colour tokens as (r, g, b, alpha 0..1). Read with qcolor() / css().
PALETTE = MappingProxyType({
    "paper": (251, 250, 247, 1.0),       # #fbfaf7 backgrounds
    "ink": (42, 39, 35, 1.0),            # #2a2723 body text, icons
    "muted": (125, 119, 109, 1.0),       # #7d776d secondary text
    "line": (42, 39, 35, 0.11),          # hairline borders
    "line_strong": (42, 39, 35, 0.18),   # borders that sit on busy backgrounds
    "hover": (42, 39, 35, 0.06),         # hover wash on paper
    "pressed": (42, 39, 35, 0.10),
    "shadow": (42, 39, 35, 0.16),
    "accent": (95, 143, 107, 1.0),       # #5f8f6b leaf green, the one accent
    "accent_ink": (71, 115, 90, 1.0),    # same green, deep enough for small text
    "accent_soft": (95, 143, 107, 0.14), # accent wash behind active controls
    "on_accent": (255, 255, 255, 1.0),   # text on an accent fill
    "alert": (232, 165, 160, 1.0),       # #e8a5a0 cheek pink
    "alert_ink": (154, 74, 66, 1.0),     # #9a4a42 alert text
    "alert_soft": (232, 165, 160, 0.22),
    # Quiet Atelier additions: warm canvas, a deeper leaf for small green
    # type, and a faint linen wash. Existing surfaces keep their old roles.
    "canvas": (243, 240, 232, 1.0),      # #f3f0e8 behind the image stage
    "canvas_warm": (247, 241, 231, 1.0), # #f7f1e7 blush-cream wash
    "accent_deep": (58, 102, 76, 1.0),   # #3a664c small accent type / primary
    "accent_soft_strong": (95, 143, 107, 0.24),
    # Quiet Atelier accessibility tokens, separate from the approved legacy
    # palette: readable secondary text and a disabled solid-button fill that
    # keep white text at WCAG AA (>= 4.5:1) on the Atelier surfaces.
    "muted_readable": (111, 106, 97, 1.0),  # #6f6a61 secondary text
    "accent_disabled": (94, 124, 106, 1.0), # #5e7c6a disabled solid fill
})

#: Font family list for QSS and QFont; sizes stay at the app's existing levels.
FONT_FAMILY = "맑은 고딕"
FONT_QSS = "'맑은 고딕', 'Malgun Gothic', sans-serif"
FONT_PX = {"small": 12, "body": 13, "title": 15, "heading": 18, "display": 26}

#: Corner radii in px: small controls, cards and bubbles, pill bars.
RADIUS = {"s": 6, "m": 12, "l": 16, "xl": 22, "pill": 18}

#: Spacing steps in px.
SPACE = {"xs": 4, "s": 8, "m": 12, "l": 16, "xl": 24, "xxl": 32}


def qcolor(name: str, alpha: float | None = None) -> QColor:
    """QColor for a PALETTE token; *alpha* (0..1) overrides the token's alpha."""
    r, g, b, a = PALETTE[name]
    color = QColor(r, g, b)
    color.setAlphaF(a if alpha is None else alpha)
    return color


def css(name: str, alpha: float | None = None) -> str:
    """QSS colour string (``#rrggbb`` or ``rgba(...)``) for a PALETTE token."""
    r, g, b, a = PALETTE[name]
    a = a if alpha is None else alpha
    if a >= 1.0:
        return f"#{r:02x}{g:02x}{b:02x}"
    return f"rgba({r}, {g}, {b}, {round(a * 255)})"


# --- QSS pieces ---------------------------------------------------------------

def qss_tooltip() -> str:
    """QToolTip rule: ink chip with paper text."""
    return (
        f"QToolTip {{ background-color: {css('ink')}; color: {css('paper')};"
        f" border: 1px solid {css('ink')}; border-radius: 4px; padding: 4px 8px;"
        f" font-family: {FONT_QSS}; font-size: {FONT_PX['small']}px; }}"
    )


def qss_button(selector: str = "QPushButton") -> str:
    """Quiet secondary button: paper fill, hairline border, ink text.

    Give a button ``setProperty("variant", "primary")`` for the leaf-green
    filled version, or ``"ghost"`` for a borderless one.
    """
    s = selector
    return (
        f"{s} {{ color: {css('ink')}; background-color: {css('paper')};"
        f" border: 1px solid {css('line_strong')}; border-radius: {RADIUS['s']}px;"
        f" padding: 4px 12px; font-family: {FONT_QSS}; font-size: {FONT_PX['small']}px; }}"
        f"{s}:hover {{ background-color: {css('hover')}; }}"
        f"{s}:pressed {{ background-color: {css('pressed')}; }}"
        f"{s}:disabled {{ color: {css('muted')}; }}"
        f"{s}[variant=\"primary\"] {{ color: {css('on_accent')}; background-color: {css('accent')};"
        f" border-color: {css('accent')}; font-weight: bold; }}"
        f"{s}[variant=\"primary\"]:hover {{ background-color: {css('accent_ink')};"
        f" border-color: {css('accent_ink')}; }}"
        f"{s}[variant=\"ghost\"] {{ background-color: transparent; border-color: transparent;"
        f" color: {css('muted')}; }}"
        f"{s}[variant=\"ghost\"]:hover {{ background-color: {css('hover')}; color: {css('ink')}; }}"
    )


def qss_pill_bar(container: str = "#BarContainer") -> str:
    """Floating pill toolbar: paper pill with hairline, flat icon+text buttons.

    A button with ``setProperty("active", True)`` takes the accent wash.
    """
    return (
        f"QWidget{container} {{ background-color: {css('paper', 0.98)};"
        f" border: 1px solid {css('line_strong')}; border-radius: {RADIUS['pill']}px; }}"
        f"QWidget{container} QPushButton {{ background-color: transparent;"
        f" border: 1px solid transparent; border-radius: 14px; padding: 6px 11px;"
        f" font-family: {FONT_QSS}; font-size: 10pt; color: {css('ink')}; }}"
        f"QWidget{container} QPushButton:hover {{ background-color: {css('hover')}; }}"
        f"QWidget{container} QPushButton:pressed {{ background-color: {css('pressed')}; }}"
        f"QWidget{container} QPushButton[active=\"true\"] {{ background-color: {css('accent_soft')};"
        f" color: {css('accent_ink')}; font-weight: bold; }}"
    )


def qss_menu() -> str:
    """QMenu rules for the pet's right-click menu and the tray menu."""
    return (
        f"QMenu {{ background-color: {css('paper')}; color: {css('ink')};"
        f" border: 1px solid {css('line_strong')}; padding: 6px 4px;"
        f" font-family: {FONT_QSS}; }}"
        f"QMenu::item {{ background-color: transparent; padding: 6px 24px 6px 10px;"
        f" margin: 0 2px; border-radius: {RADIUS['s']}px; }}"
        f"QMenu::item:selected {{ background-color: {css('accent_soft')}; color: {css('ink')}; }}"
        f"QMenu::item:disabled {{ color: {css('muted')}; }}"
        f"QMenu::icon {{ padding-left: 8px; }}"
        f"QMenu::separator {{ height: 1px; background-color: {css('line')}; margin: 5px 10px; }}"
        f"QMenu QLabel {{ color: {css('muted')}; background: transparent; }}"
    )


def apply_app_theme(app) -> None:
    """Add the app-wide menu, tooltip and message box rules to *app*'s style sheet.

    Menus and tooltips are separate top-level windows, so only the
    application style sheet reaches every one of them. Safe to call twice.
    """
    marker = "/* syeon-theme */"
    current = app.styleSheet() or ""
    if marker in current:
        return
    app.setStyleSheet(current + marker + qss_menu() + qss_tooltip() + qss_message_box())


# --- Line icons ---------------------------------------------------------------
# Drawn on a 24x24 grid with round caps; stroke scales with the icon size.

def _sparkle(p: QPainter) -> None:
    path = QPainterPath(QPointF(12, 3))
    path.quadTo(13, 11, 21, 12)
    path.quadTo(13, 13, 12, 21)
    path.quadTo(11, 13, 3, 12)
    path.quadTo(11, 11, 12, 3)
    p.drawPath(path)
    p.drawLine(QPointF(19, 3.5), QPointF(19, 6.5))
    p.drawLine(QPointF(17.5, 5), QPointF(20.5, 5))


def _search(p: QPainter) -> None:
    p.drawEllipse(QPointF(10.5, 10.5), 6, 6)
    p.drawLine(QPointF(15, 15), QPointF(20, 20))


def _note(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(5, 3.5, 14, 17), 2.5, 2.5)
    for y in (8.5, 12, 15.5):
        p.drawLine(QPointF(8.5, y), QPointF(15.5 if y < 15 else 13, y))


def _timer(p: QPainter) -> None:
    p.drawEllipse(QPointF(12, 13.5), 7, 7)
    p.drawLine(QPointF(12, 13.5), QPointF(12, 10))
    p.drawLine(QPointF(10, 3), QPointF(14, 3))
    p.drawLine(QPointF(12, 3), QPointF(12, 6.5))
    p.drawLine(QPointF(18, 6.5), QPointF(19.3, 5.2))


def _hanger(p: QPainter) -> None:
    path = QPainterPath(QPointF(9.6, 6))
    path.arcTo(QRectF(9.6, 3.6, 4.8, 4.8), 180, -270)
    path.lineTo(12, 10)
    path.lineTo(3.5, 16.5)
    path.quadTo(3, 18, 4.5, 18)
    path.lineTo(19.5, 18)
    path.quadTo(21, 18, 20.5, 16.5)
    path.lineTo(12, 10)
    p.drawPath(path)


def _music(p: QPainter) -> None:
    p.drawEllipse(QPointF(8, 17.5), 2.6, 2.2)
    p.drawLine(QPointF(10.6, 17.5), QPointF(10.6, 4.5))
    path = QPainterPath(QPointF(10.6, 4.5))
    path.cubicTo(13, 6.5, 17, 6.5, 16.5, 10.5)
    p.drawPath(path)


def _settings(p: QPainter) -> None:
    for y, knob in ((6.5, 9), (12, 15), (17.5, 7.5)):
        p.drawLine(QPointF(4, y), QPointF(knob - 2.2, y))
        p.drawLine(QPointF(knob + 2.2, y), QPointF(20, y))
        p.drawEllipse(QPointF(knob, y), 2.2, 2.2)


def _play(p: QPainter) -> None:
    path = QPainterPath(QPointF(8, 5))
    path.lineTo(18.5, 12)
    path.lineTo(8, 19)
    path.closeSubpath()
    p.drawPath(path)


def _cup(p: QPainter) -> None:
    path = QPainterPath(QPointF(5, 9.5))
    path.lineTo(16, 9.5)
    path.lineTo(16, 15)
    path.quadTo(16, 19.5, 11.5, 19.5)
    path.lineTo(9.5, 19.5)
    path.quadTo(5, 19.5, 5, 15)
    path.closeSubpath()
    p.drawPath(path)
    handle = QPainterPath(QPointF(16, 11))
    handle.cubicTo(20.5, 11, 20.5, 16, 16, 16)
    p.drawPath(handle)
    p.drawLine(QPointF(8.5, 3.5), QPointF(8.5, 6.5))
    p.drawLine(QPointF(12.5, 3.5), QPointF(12.5, 6.5))


def _power(p: QPainter) -> None:
    p.drawArc(QRectF(4.5, 5, 15, 15), 60 * 16, -300 * 16)
    p.drawLine(QPointF(12, 3.5), QPointF(12, 11.5))


def _chevron_left(p: QPainter) -> None:
    p.drawPolyline([QPointF(14.5, 6), QPointF(8.5, 12), QPointF(14.5, 18)])


def _chevron_right(p: QPainter) -> None:
    p.drawPolyline([QPointF(9.5, 6), QPointF(15.5, 12), QPointF(9.5, 18)])


def _close(p: QPainter) -> None:
    p.drawLine(QPointF(6.5, 6.5), QPointF(17.5, 17.5))
    p.drawLine(QPointF(17.5, 6.5), QPointF(6.5, 17.5))


def _folder(p: QPainter) -> None:
    path = QPainterPath(QPointF(3.5, 18.5))
    path.lineTo(3.5, 6.5)
    path.lineTo(9.5, 6.5)
    path.lineTo(11.5, 9)
    path.lineTo(20.5, 9)
    path.lineTo(20.5, 18.5)
    path.closeSubpath()
    p.drawPath(path)


def _image(p: QPainter) -> None:
    """A small framed picture: sun and two paper hills."""
    p.drawRoundedRect(QRectF(3.5, 5.5, 17, 14), 2.6, 2.6)
    p.drawEllipse(QPointF(8.2, 9.7), 1.6, 1.6)
    p.drawPolyline([QPointF(5, 17), QPointF(9.8, 12.8), QPointF(13, 15.6),
                    QPointF(15.6, 13.2), QPointF(19.3, 17)])


_ICONS = {
    "help": _sparkle,          # 도움받기
    "search": _search,         # 파일찾기
    "note": _note,             # 할일·메모
    "timer": _timer,           # 타이머 / 집중
    "hanger": _hanger,         # 옷장
    "music": _music,           # 재롱
    "folder": _folder,         # 바탕화면 정리
    "image": _image,           # 아틀리에
    "sparkles": _sparkle,      # 프롬프트 다듬기
    "settings": _settings,     # 설정
    "play": _play,             # 움직임 켜기
    "cup": _cup,               # 휴식
    "power": _power,           # 종료
    "chevron_left": _chevron_left,
    "chevron_right": _chevron_right,
    "close": _close,
}

#: Names accepted by line_icon() and paint_line_icon().
ICON_NAMES = tuple(_ICONS)


def paint_line_icon(painter: QPainter, rect: QRect | QRectF, name: str,
                    color: QColor | None = None) -> None:
    """Draw the line icon *name* into *rect* (kept square, centred)."""
    draw = _ICONS[name]
    rect = QRectF(rect)
    side = min(rect.width(), rect.height())
    if side <= 0:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(rect.center().x() - side / 2, rect.center().y() - side / 2)
    painter.scale(side / 24.0, side / 24.0)
    # 1.6px at 18px, scaled with the icon, never thinner than one pixel.
    width = max(1.0, side * 1.6 / 18) * 24.0 / side
    pen = QPen(color if color is not None else qcolor("ink"), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    draw(painter)
    painter.restore()


class _LineIconEngine(QIconEngine):
    def __init__(self, name: str, color: QColor, disabled: QColor):
        super().__init__()
        self._name, self._color, self._disabled = name, QColor(color), QColor(disabled)

    def paint(self, painter, rect, mode, state):
        color = self._disabled if mode == QIcon.Mode.Disabled else self._color
        paint_line_icon(painter, rect, self._name, color)

    def pixmap(self, size, mode, state):
        return self.scaledPixmap(size, mode, state, 1.0)

    def scaledPixmap(self, size, mode, state, scale):
        pm = QPixmap(QSize(max(1, round(size.width() * scale)), max(1, round(size.height() * scale))))
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        self.paint(painter, QRect(0, 0, pm.width(), pm.height()), mode, state)
        painter.end()
        pm.setDevicePixelRatio(scale)
        return pm

    def clone(self):
        return _LineIconEngine(self._name, self._color, self._disabled)


def line_icon(name: str, color: QColor | str | None = None) -> QIcon:
    """QIcon of the line icon *name*, crisp at any size or screen scale.

    *color* is a QColor or a PALETTE token name (default ``"ink"``); disabled
    icons use ``"muted"``. Set the drawn size with the widget's setIconSize().
    """
    if name not in _ICONS:
        raise KeyError(f"unknown line icon: {name}")
    if isinstance(color, str):
        color = qcolor(color)
    return QIcon(_LineIconEngine(name, color or qcolor("ink"), qcolor("muted", 0.6)))


# --- Help hub and guided flow pieces --------------------------------------------
# Added for the help window (prompt conversation, direct work, guided flow).
# These rules carry no font size, so the window's 보통/크게/아주 크게 setting
# keeps working; qss_button() above pins 12px and suits fixed-size surfaces.

#: Input fields sit a shade lighter than the paper window behind them.
PALETTE = MappingProxyType({**PALETTE, "field": (255, 255, 255, 1.0)})


def css_solid(name: str, on: str = "paper") -> str:
    """``#rrggbb`` of token *name* blended over token *on*, for rich text that
    has no alpha (QTextBrowser HTML)."""
    r, g, b, a = PALETTE[name]
    br, bg, bb, _ = PALETTE[on]
    mix = [round(c * a + base * (1 - a)) for c, base in ((r, br), (g, bg), (b, bb))]
    return "#{:02x}{:02x}{:02x}".format(*mix)


def _scoped(scopes, element: str, state: str = "") -> str:
    return ", ".join(f"{s} {element}{state}".strip() for s in (scopes or ("",)))


def qss_actions(*scopes: str) -> str:
    """Three-tier buttons inside *scopes* (e.g. ``"QWidget#flowDialog"``).

    Default is the secondary (outlined) button; ``setProperty("variant", ...)``
    picks ``"primary"`` (one leaf-green action per window or page),
    ``"ghost"`` (text button) or ``"chip"`` (small pill). QToolButtons are
    text buttons. Checked buttons take the accent wash.
    """
    def rule(element, state, body):
        return f"{_scoped(scopes, element, state)} {{ {body} }}"
    pb, tb = "QPushButton", "QToolButton"
    return "".join((
        rule(pb, "", f"color: {css('ink')}; background-color: {css('field')};"
             f" border: 1px solid {css('line_strong')}; border-radius: {RADIUS['s']}px;"
             f" padding: 4px 10px; min-height: 22px;"),
        rule(pb, ":hover", f"background-color: {css('hover')};"),
        rule(pb, ":pressed", f"background-color: {css('pressed')};"),
        rule(pb, ":focus", f"border-color: {css('accent')};"),
        rule(pb, ":checked", f"background-color: {css('accent_soft')}; color: {css('accent_ink')};"
             f" border-color: {css('accent')};"),
        rule(pb, ":disabled", f"color: {css('muted')}; background-color: {css('paper')};"
             f" border-color: {css('line')};"),
        rule(pb, "[variant=\"primary\"]", f"color: {css('on_accent')}; background-color: {css('accent')};"
             f" border-color: {css('accent')}; font-weight: bold; padding: 4px 14px;"),
        rule(pb, "[variant=\"primary\"]:hover", f"background-color: {css('accent_ink')};"
             f" border-color: {css('accent_ink')};"),
        rule(pb, "[variant=\"primary\"]:focus", f"border-color: {css('ink')};"),
        rule(pb, "[variant=\"primary\"]:disabled", f"color: {css('on_accent')};"
             f" background-color: {css('accent', 0.45)}; border-color: transparent;"),
        rule(pb, "[variant=\"ghost\"]", f"color: {css('muted')}; background-color: transparent;"
             f" border-color: transparent;"),
        rule(pb, "[variant=\"ghost\"]:hover", f"color: {css('ink')}; background-color: {css('hover')};"),
        rule(pb, "[variant=\"ghost\"]:focus", f"color: {css('ink')}; border-color: {css('accent')};"),
        rule(pb, "[variant=\"chip\"]", f"color: {css('ink')}; background-color: {css('field')};"
             f" border: 1px solid {css('line_strong')}; border-radius: 11px;"
             f" padding: 2px 10px; min-height: 18px;"),
        rule(pb, "[variant=\"chip\"]:hover", f"background-color: {css('hover')};"),
        rule(pb, "[variant=\"chip\"]:checked", f"background-color: {css('accent_soft')};"
             f" color: {css('accent_ink')}; border-color: {css('accent')};"),
        rule(tb, "", f"color: {css('muted')}; background-color: transparent;"
             f" border: 1px solid transparent; border-radius: {RADIUS['s']}px; padding: 3px 6px;"),
        rule(tb, ":hover", f"color: {css('ink')}; background-color: {css('hover')};"),
        rule(tb, ":focus", f"border-color: {css('accent')};"),
        rule(tb, ":checked", f"color: {css('accent_ink')}; background-color: {css('accent_soft')};"),
    ))


def qss_fields(*scopes: str) -> str:
    """Text boxes and combo boxes inside *scopes*: white field, hairline, green focus."""
    elements = ("QTextEdit", "QPlainTextEdit", "QLineEdit", "QTextBrowser", "QComboBox")

    def sel(state=""):
        return ", ".join(_scoped(scopes, e, state) for e in elements)
    return (
        f"{sel()} {{ background-color: {css('field')}; color: {css('ink')};"
        f" border: 1px solid {css('line_strong')}; border-radius: {RADIUS['s']}px; padding: 4px;"
        f" selection-background-color: {css('accent')}; selection-color: {css('on_accent')}; }}"
        f"{sel(':focus')} {{ border-color: {css('accent')}; }}"
        f"{sel(':disabled')} {{ background-color: {css('paper')}; color: {css('muted')}; }}"
        f"{_scoped(scopes, 'QComboBox QAbstractItemView')} {{ background-color: {css('field')};"
        f" color: {css('ink')}; selection-background-color: {css('accent_soft')};"
        f" selection-color: {css('ink')}; }}"
    )


def qss_scrollbar(*scopes: str) -> str:
    """Thin vertical scrollbar: no track colour, soft ink handle."""
    def sel(part):
        return _scoped(scopes, "QScrollBar" + part)
    return (
        f"{sel(':vertical')} {{ background: transparent; width: 10px; margin: 0; }}"
        f"{sel('::handle:vertical')} {{ background: {css('ink', 0.22)};"
        f" min-height: 24px; border-radius: 3px; margin: 1px 2px; }}"
        f"{sel('::handle:vertical:hover')} {{ background: {css('ink', 0.35)}; }}"
        f"{sel('::add-line:vertical')}, {sel('::sub-line:vertical')} {{ height: 0; }}"
        f"{sel('::add-page:vertical')}, {sel('::sub-page:vertical')} {{ background: transparent; }}"
    )


def qss_notice(selector: str, tone: str = "alert") -> str:
    """Boxed notice label. *tone*: ``alert`` (cheek pink, warnings),
    ``accent`` (leaf green, done) or ``quiet`` (hairline, plain info)."""
    bg, fg, border = {
        "alert": ("alert_soft", "alert_ink", "alert"),
        "accent": ("accent_soft", "accent_ink", "accent_soft"),
        "quiet": ("hover", "ink", "line"),
    }[tone]
    return (
        f"{selector} {{ background-color: {css(bg)}; color: {css(fg)};"
        f" border: 1px solid {css(border)}; border-radius: {RADIUS['s']}px; padding: 5px 8px; }}"
    )


def qss_slider(*scopes: str) -> str:
    """Horizontal slider: hairline groove, green filled part, paper knob."""
    def sel(part):
        return _scoped(scopes, "QSlider" + part)
    return (
        f"{sel('::groove:horizontal')} {{ height: 4px; background: {css('line_strong')};"
        f" border-radius: 2px; }}"
        f"{sel('::sub-page:horizontal')} {{ background: {css('accent')}; border-radius: 2px; }}"
        f"{sel('::handle:horizontal')} {{ width: 12px; margin: -5px 0; border-radius: 6px;"
        f" background: {css('field')}; border: 1px solid {css('accent')}; }}"
        f"{sel('::handle:horizontal:hover')} {{ background: {css('accent_soft')}; }}"
    )


def _document(p: QPainter) -> None:
    path = QPainterPath(QPointF(6, 3.5))
    path.lineTo(13.5, 3.5)
    path.lineTo(18.5, 8.5)
    path.lineTo(18.5, 20.5)
    path.lineTo(6, 20.5)
    path.closeSubpath()
    p.drawPath(path)
    p.drawPolyline([QPointF(13.5, 3.5), QPointF(13.5, 8.5), QPointF(18.5, 8.5)])
    p.drawLine(QPointF(9, 13), QPointF(15.5, 13))
    p.drawLine(QPointF(9, 16.5), QPointF(13.5, 16.5))


def _pin(p: QPainter) -> None:
    path = QPainterPath(QPointF(9, 3.5))
    path.lineTo(15, 3.5)
    path.lineTo(14.2, 9.5)
    path.lineTo(17.5, 13.5)
    path.lineTo(6.5, 13.5)
    path.lineTo(9.8, 9.5)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(12, 13.5), QPointF(12, 20.5))


_ICONS["document"] = _document   # 문서 도구
_ICONS["pin"] = _pin             # 항상 위
ICON_NAMES = tuple(_ICONS)


# --- Tool windows ---------------------------------------------------------------
# Added for the wardrobe, file finder, bag, document tools, AI settings,
# template picker and update notices. Builds on qss_actions/qss_fields above.

def _folder(p: QPainter) -> None:
    path = QPainterPath(QPointF(3.5, 7))
    path.lineTo(3.5, 18.5)
    path.lineTo(20.5, 18.5)
    path.lineTo(20.5, 8.5)
    path.lineTo(11.5, 8.5)
    path.lineTo(9.5, 5.5)
    path.lineTo(3.5, 5.5)
    path.closeSubpath()
    p.drawPath(path)


def _refresh(p: QPainter) -> None:
    p.drawArc(QRectF(5, 5, 14, 14), 30 * 16, 300 * 16)
    p.drawPolyline([QPointF(19.5, 4.5), QPointF(19.1, 8.6), QPointF(15, 8.2)])


def _plus(p: QPainter) -> None:
    p.drawLine(QPointF(12, 5), QPointF(12, 19))
    p.drawLine(QPointF(5, 12), QPointF(19, 12))


def _trash(p: QPainter) -> None:
    p.drawLine(QPointF(4.5, 6.5), QPointF(19.5, 6.5))
    p.drawPolyline([QPointF(9.5, 6.5), QPointF(9.5, 4), QPointF(14.5, 4), QPointF(14.5, 6.5)])
    path = QPainterPath(QPointF(6.5, 6.5))
    path.lineTo(7.5, 20)
    path.lineTo(16.5, 20)
    path.lineTo(17.5, 6.5)
    p.drawPath(path)
    p.drawLine(QPointF(10.5, 10), QPointF(10.5, 16.5))
    p.drawLine(QPointF(13.5, 10), QPointF(13.5, 16.5))


def _stop(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(6, 6, 12, 12), 2, 2)


def _alert(p: QPainter) -> None:
    path = QPainterPath(QPointF(12, 3.5))
    path.lineTo(21, 19.5)
    path.lineTo(3, 19.5)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(12, 9.5), QPointF(12, 13.5))
    p.drawLine(QPointF(12, 16.5), QPointF(12, 16.6))


def _check(p: QPainter) -> None:
    p.drawPolyline([QPointF(5, 12.5), QPointF(10, 17.5), QPointF(19, 7)])


_ICONS["folder"] = _folder     # 폴더 위치 / 폴더 추가
_ICONS["refresh"] = _refresh   # 새로고침
_ICONS["plus"] = _plus         # 추가
_ICONS["trash"] = _trash       # 삭제
_ICONS["stop"] = _stop         # 중지
_ICONS["alert"] = _alert       # 차단·경고
_ICONS["check"] = _check       # 체크 상자 표시
ICON_NAMES = tuple(_ICONS)

_CHECK_IMAGE: str | None = None


def _check_image() -> str:
    """Path of a white check mark PNG (plus @2x) for checked QCheckBox indicators.

    Style sheets only take images from files, so the line icon is written once
    into the temp folder.
    """
    global _CHECK_IMAGE
    if _CHECK_IMAGE is None:
        import tempfile
        from pathlib import Path
        from PySide6.QtGui import QImage
        folder = Path(tempfile.gettempdir()) / "syeonpet-theme"
        folder.mkdir(parents=True, exist_ok=True)
        for side, suffix in ((14, ""), (28, "@2x")):
            image = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            paint_line_icon(painter, QRectF(0, 0, side, side), "check", qcolor("on_accent"))
            painter.end()
            image.save(str(folder / f"check{suffix}.png"))
        _CHECK_IMAGE = (folder / "check.png").as_posix()
    return _CHECK_IMAGE


def qss_controls(*scopes: str) -> str:
    """Check boxes, radio buttons, sliders, lists, cards and label roles.

    Labels take ``setProperty("role", ...)``: ``"title"`` (bold ink),
    ``"muted"`` (secondary text), ``"status"`` (leaf-green note) or
    ``"alert"`` (cheek-pink text). A QFrame with ``role="card"`` is a
    hairline card on a white field.
    """
    def rule(element, body):
        return f"{_scoped(scopes, element)} {{ {body} }}"
    box = "QCheckBox::indicator"
    dot = "QRadioButton::indicator"
    return "".join((
        rule("QCheckBox, QRadioButton", f"color: {css('ink')}; spacing: 6px; background: transparent;"),
        rule(f"{box}, {dot}", f"width: 14px; height: 14px; background-color: {css('field')};"
             f" border: 1px solid {css('muted')};"),
        rule(box, "border-radius: 4px;"),
        rule(dot, "border-radius: 8px;"),
        rule(f"{box}:hover, {dot}:hover", f"border-color: {css('accent')};"),
        rule(f"{box}:checked", f"background-color: {css('accent')}; border-color: {css('accent')};"
             f" image: url({_check_image()});"),
        rule(f"{dot}:checked", f"border-color: {css('accent')}; background-color: qradialgradient("
             f"cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5, stop:0 {css('accent')},"
             f" stop:0.5 {css('accent')}, stop:0.62 {css('field')}, stop:1 {css('field')});"),
        rule(f"{box}:disabled, {dot}:disabled", f"border-color: {css('line_strong')};"),
        rule("QSlider::groove:horizontal", f"height: 4px; background: {css('line_strong')};"
             f" border-radius: 2px;"),
        rule("QSlider::sub-page:horizontal", f"background: {css('accent')}; border-radius: 2px;"),
        rule("QSlider::handle:horizontal", f"width: 16px; height: 16px; margin: -6px 0;"
             f" background: {css('field')}; border: 1px solid {css('accent')}; border-radius: 8px;"),
        rule("QSlider::handle:horizontal:hover", f"background: {css('accent_soft')};"),
        rule("QSlider:focus", "outline: none;"),
        rule("QSlider::handle:horizontal:focus", f"border: 2px solid {css('accent')};"),
        rule("QListWidget", f"background-color: {css('field')}; color: {css('ink')};"
             f" border: 1px solid {css('line_strong')}; border-radius: {RADIUS['s']}px; padding: 4px;"),
        rule("QListWidget:focus", f"border-color: {css('accent')};"),
        rule("QListWidget::item", "padding: 4px;"),
        rule("QListWidget::item:selected", f"background-color: {css('accent_soft')}; color: {css('ink')};"),
        rule("QFrame[role=\"card\"]", f"background-color: {css('field')}; border: 1px solid {css('line')};"
             f" border-radius: {RADIUS['m'] - 4}px;"),
        rule("QLabel", "background: transparent;"),
        rule("QLabel[role=\"title\"]", f"color: {css('ink')}; font-weight: bold;"),
        rule("QLabel[role=\"muted\"]", f"color: {css('muted')};"),
        rule("QLabel[role=\"status\"]", f"color: {css('accent_ink')};"),
        rule("QLabel[role=\"alert\"]", f"color: {css('alert_ink')};"),
    ))


def qss_wardrobe() -> str:
    """Style the wardrobe studio: calm cards, a large stage and chip filters.

    The card tiles themselves are painted by ``wardrobe.OutfitCard`` so the
    selected outline and thumbnail framing stay crisp at any display scale.
    """
    return (
        "QLabel#wardrobeTitle { font-size: 19pt; font-weight: bold; color: "
        + css("ink") + "; }"
        "QLabel#wardrobeSubtitle { color: " + css("muted") + "; }"
        "QLabel#wardrobeBadge { background-color: " + css("accent_soft")
        + "; color: " + css("accent_ink") + "; border: 1px solid " + css("accent_soft")
        + "; border-radius: 11px; padding: 3px 10px; font-weight: bold; }"
        "QFrame#wardrobeHero, QFrame#wardrobeMotion, QFrame#wardrobePack {"
        " background-color: " + css("field") + "; border: 1px solid " + css("line")
        + "; border-radius: 16px; }"
        "QLabel#wardrobePreview { background-color: " + css_solid("canvas_warm", "field")
        + "; border: 1px solid " + css("accent_soft_strong") + "; border-radius: 18px; padding: 8px; }"
        "QLabel#wardrobeLookName { font-size: 16pt; font-weight: bold; color: "
        + css("ink") + "; }"
        "QLabel#wardrobeLookDescription { color: " + css("muted") + "; }"
        "QLabel#wardrobeEyebrow { color: " + css("accent_ink")
        + "; font-size: 9pt; font-weight: bold; }"
        "QLabel#wardrobeSectionTitle { font-size: 13pt; font-weight: bold; color: "
        + css("ink") + "; }"
        "QLabel#wardrobeHint, QLabel#wardrobeCount { color: " + css("muted")
        + "; font-size: 9pt; }"
        "QPushButton#wardrobeChip { color: " + css("ink") + "; background-color: "
        + css("field") + "; border: 1px solid " + css("line_strong")
        + "; border-radius: 13px; padding: 3px 12px; min-height: 20px; }"
        "QPushButton#wardrobeChip:hover { background-color: " + css("hover") + "; }"
        "QPushButton#wardrobeChip:focus { border-color: " + css("accent") + "; }"
        "QPushButton#wardrobeChip:checked { background-color: " + css("accent_soft")
        + "; color: " + css("accent_ink") + "; border-color: " + css("accent") + "; }"
    )


def qss_window(selector: str, font: str | None = None) -> str:
    """Whole style sheet for one tool window or hub section.

    *selector* names the root (``"QWidget#finder"``) so the paper ground
    stays on it; *font* keeps the window's existing size (``"10pt"``).
    """
    size = f" font-size: {font};" if font else ""
    return (
        f"QWidget {{ font-family: {FONT_QSS};{size} }}"
        f"{selector} {{ background-color: {css('paper')}; color: {css('ink')}; }}"
        f"QLabel {{ color: {css('ink')}; }}"
        f"QScrollArea {{ background: transparent; border: none; }}"
        + qss_fields() + qss_actions() + qss_scrollbar() + qss_controls()
    )


def qss_message_box() -> str:
    """App-wide QMessageBox rules (update notices and other prompts)."""
    return (
        f"QMessageBox {{ background-color: {css('paper')}; }}"
        f"QMessageBox QLabel {{ color: {css('ink')}; font-family: {FONT_QSS}; }}"
        + qss_actions("QMessageBox")
        + f"QMessageBox QPushButton {{ min-width: 64px; }}"
        f"QMessageBox QPushButton:default {{ border-color: {css('accent')}; color: {css('accent_ink')}; }}"
    )


def qss_atelier() -> str:
    """Quiet Atelier: generous paper surfaces around one large image stage.

    The style cards and gallery thumbnails paint themselves so their swatches,
    rounded crops and focus rings stay crisp at every display scale.
    """
    ink, muted = css("ink"), css("muted_readable")
    accent, deep = css("accent"), css("accent_deep")
    paper, field, canvas = css("paper"), css("field"), css("canvas")
    line, strong = css("line_strong"), css("line_strong")
    return f"""
        QWidget#atelierRoot {{
            background-color: {paper};
            color: {ink};
            font-family: {FONT_QSS};
            font-size: 13px;
        }}
        QLabel {{ color: {ink}; background: transparent; }}
        QLabel#brandTitle {{ font-size: 25px; font-weight: bold; color: {ink}; }}
        QLabel#brandSubtitle {{ font-size: 13px; color: {muted}; }}
        QLabel#eyebrow {{ font-size: 12px; font-weight: bold; color: {deep}; }}
        QLabel#styleHint, QLabel#counterLabel, QLabel#privacyNote,
        QLabel#galleryHint, QLabel#stageMeta, QLabel#dialogHint {{
            font-size: 12px; color: {muted};
        }}
        QLabel#promptNote {{ font-size: 12px; color: {deep}; }}
        QLabel#promptNote[tone="error"] {{ color: {css('alert_ink')}; }}
        QLabel#stageTitle {{ font-size: 19px; font-weight: bold; color: {ink}; }}
        QLabel#stageBody {{ font-size: 13px; color: {muted}; }}
        QLabel#sectionTitle {{ font-size: 16px; font-weight: bold; color: {ink}; }}
        QPlainTextEdit#ideaInput {{
            background-color: {field};
            color: {ink};
            border: 1px solid {css('line_strong')};
            border-radius: 14px;
            padding: 12px;
            font-size: 14px;
            selection-background-color: {css('accent_soft_strong')};
            selection-color: {ink};
        }}
        QPlainTextEdit#ideaInput[refined="true"] {{
            background-color: {css('accent_soft')};
            border: 1px solid {css('accent_soft_strong')};
        }}
        QPlainTextEdit#ideaInput:focus {{
            border: 2px solid {deep};
            padding: 11px;
        }}
        QPlainTextEdit#ideaInput[refined="true"]:focus {{
            border: 2px solid {deep};
            padding: 11px;
        }}
        QFrame#canvasFrame {{
            background-color: {canvas};
            border: 1px solid {css('line')};
            border-radius: 22px;
        }}
        QFrame#softCard {{
            background-color: {field};
            border: 1px solid {css('line')};
            border-radius: 16px;
        }}
        QFrame#hairline {{ background-color: {css('line')}; border: none; max-height: 1px; }}
        QPushButton#connectionButton {{
            background-color: {field};
            color: {ink};
            border: 1px solid {strong};
            border-radius: 17px;
            padding: 7px 14px;
            font-size: 12px;
        }}
        QPushButton#connectionButton:hover {{ background-color: {css('hover')}; }}
        QPushButton#connectionButton[connected="true"] {{
            color: {deep};
            background-color: {css('accent_soft')};
            border-color: {css('accent_soft_strong')};
        }}
        QPushButton#connectionButton:focus {{
            border: 2px solid {deep};
            padding: 6px 13px;
        }}
        QPushButton#generateButton {{
            background-color: {deep};
            color: #ffffff;
            border: none;
            border-radius: 15px;
            padding: 13px 18px;
            font-size: 15px;
            font-weight: bold;
        }}
        QPushButton#generateButton:hover {{ background-color: {css('accent_ink')}; }}
        QPushButton#generateButton:pressed {{ background-color: {css('accent_deep')}; }}
        QPushButton#generateButton:focus {{
            border: 2px solid #ffffff;
            padding: 11px 16px;
        }}
        QPushButton#generateButton:disabled {{
            background-color: {css('accent_disabled')}; color: #ffffff;
        }}
        QPushButton#refineButton {{
            background-color: {css('accent_soft')};
            color: {deep};
            border: 1px solid {css('accent_soft_strong')};
            border-radius: 11px;
            padding: 8px 12px;
            font-size: 12px;
            font-weight: bold;
        }}
        QPushButton#refineButton:hover {{ background-color: {css('accent_soft_strong')}; }}
        QPushButton#refineButton:focus {{
            border: 2px solid {deep};
            padding: 7px 11px;
        }}
        QPushButton#refineButton:disabled {{ color: {muted}; background-color: {css('hover')}; border-color: none; }}
        QPushButton#linkButton {{
            background-color: transparent; border: 1px solid transparent; border-radius: 6px;
            color: {css('accent_ink')}; font-size: 12px; padding: 2px 4px; text-align: left;
        }}
        QPushButton#linkButton:hover {{ color: {deep}; }}
        QPushButton#linkButton:focus {{
            background-color: {css('accent_soft')}; border: 1px solid {deep}; color: {deep};
        }}
        QPushButton#primaryAction {{
            background-color: {field}; color: {ink}; border: 1px solid {strong};
            border-radius: 12px; padding: 8px 14px; font-weight: bold;
        }}
        QPushButton#primaryAction:hover {{ border-color: {accent}; color: {deep}; }}
        QPushButton#primaryAction:focus {{
            border: 2px solid {deep};
            padding: 7px 13px;
        }}
        QPushButton#ghostAction {{
            background-color: transparent; color: {ink}; border: none;
            border-radius: 10px; padding: 8px 10px;
        }}
        QPushButton#ghostAction:hover {{ background-color: {css('hover')}; }}
        QPushButton#ghostAction:focus {{
            background-color: {css('accent_soft')}; border: 1px solid {deep}; padding: 7px 9px;
        }}
        QPushButton#dangerAction {{
            background-color: transparent; color: {css('alert_ink')}; border: none;
            border-radius: 10px; padding: 8px 10px;
        }}
        QPushButton#dangerAction:hover {{ background-color: {css('alert_soft')}; }}
        QPushButton#dangerAction:focus {{
            background-color: {css('alert_soft')}; border: 1px solid {css('alert_ink')}; padding: 7px 9px;
        }}
        QPushButton#galleryDanger {{
            background-color: transparent; color: {css('alert_ink')}; border: 1px solid transparent;
            border-radius: 9px; padding: 4px 9px; font-size: 12px;
        }}
        QPushButton#galleryDanger:hover {{ background-color: {css('alert_soft')}; }}
        QPushButton#galleryDanger:pressed {{
            background-color: {css('alert_soft')}; border-color: {css('alert_ink')};
        }}
        QPushButton#galleryDanger:focus {{
            background-color: {css('alert_soft')}; border: 1px solid {css('alert_ink')};
        }}
        QPushButton#galleryDanger:disabled {{
            background-color: transparent; color: {css('muted_readable')}; border-color: transparent;
        }}
        QPushButton#dialogSave {{
            background-color: {deep}; color: #ffffff; border: none;
            border-radius: 11px; padding: 10px 18px; font-weight: bold;
        }}
        QPushButton#dialogSave:focus {{
            border: 2px solid #ffffff;
            padding: 8px 16px;
        }}
        QPushButton#dialogSave:disabled {{ background-color: {css('accent_disabled')}; }}
        QPushButton#dialogCancel {{
            background-color: transparent; color: {ink}; border: 1px solid {strong};
            border-radius: 11px; padding: 10px 18px;
        }}
        QPushButton#dialogCancel:focus {{
            background-color: {css('accent_soft')}; border: 2px solid {deep}; padding: 9px 17px;
        }}
        QPushButton#dialogRemove {{
            background-color: transparent; color: {css('alert_ink')}; border: 1px solid transparent;
            border-radius: 11px; padding: 10px 12px;
        }}
        QPushButton#dialogRemove:hover {{ background-color: {css('alert_soft')}; }}
        QPushButton#dialogRemove:focus {{
            background-color: {css('alert_soft')}; border: 1px solid {css('alert_ink')};
        }}
        QDialog#connectDialog {{ background-color: {paper}; }}
        QLineEdit#cloudField {{
            background-color: {field}; color: {ink}; border: 1px solid {strong};
            border-radius: 11px; padding: 10px 12px; font-size: 13px;
        }}
        QLineEdit#cloudField:focus {{
            border: 2px solid {deep};
            padding: 9px 11px;
        }}
        QLineEdit#cloudField[invalid="true"] {{
            border: 2px solid {css('alert_ink')};
            padding: 9px 11px;
        }}
        QLabel#dialogTitle {{ font-size: 21px; font-weight: bold; color: {ink}; }}
        QLabel#dialogBody {{ font-size: 13px; color: {ink}; }}
        QLabel#dialogInfo {{ font-size: 13px; color: {ink}; background-color: {css('accent_soft')};
            border: 1px solid {css('accent_soft_strong')}; border-radius: 13px; padding: 12px; }}
        QLabel#dialogError {{ font-size: 12px; color: {css('alert_ink')}; }}
        QCheckBox#freeAck {{ font-size: 12px; color: {ink}; spacing: 8px; }}
        QProgressBar#atelierProgress {{
            border: none; border-radius: 2px; background-color: {css('accent_soft')};
            max-height: 4px; min-height: 4px;
        }}
        QProgressBar#atelierProgress::chunk {{ background-color: {accent}; border-radius: 2px; }}
        QScrollArea#galleryScroll {{ background: transparent; border: none; }}
        QScrollBar:horizontal {{ height: 6px; background: transparent; margin: 2px 0 0 0; }}
        QScrollBar::handle:horizontal {{ background: {css('line_strong')}; border-radius: 3px; min-width: 24px; }}
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0px; }}
    """
