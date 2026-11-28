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
})

#: Font family list for QSS and QFont; sizes stay at the app's existing levels.
FONT_FAMILY = "맑은 고딕"
FONT_QSS = "'맑은 고딕', 'Malgun Gothic', sans-serif"
FONT_PX = {"small": 12, "body": 13, "title": 15}

#: Corner radii in px: small controls, cards and bubbles, pill bars.
RADIUS = {"s": 6, "m": 12, "pill": 18}

#: Spacing steps in px.
SPACE = {"xs": 4, "s": 8, "m": 12, "l": 16}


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
    """Add the app-wide menu and tooltip rules to *app*'s style sheet.

    Menus and tooltips are separate top-level windows, so only the
    application style sheet reaches every one of them. Safe to call twice.
    """
    marker = "/* syeon-theme */"
    current = app.styleSheet() or ""
    if marker in current:
        return
    app.setStyleSheet(current + marker + qss_menu() + qss_tooltip())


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


_ICONS = {
    "help": _sparkle,          # 도움받기
    "search": _search,         # 파일찾기
    "note": _note,             # 할일·메모
    "timer": _timer,           # 타이머 / 집중
    "hanger": _hanger,         # 옷장
    "music": _music,           # 재롱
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
