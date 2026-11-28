"""Floating Quick Action Pill Bar and Pet Timer Badge.

Solves the primary novice discovery challenge by presenting accessible quick actions
directly above Syeon upon a single click, and renders a live Pomodoro badge.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QPainter, QPen
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QHBoxLayout, QPushButton, QWidget

from syeonpet.ui import theme

# Transparent room around the pill for its shadow (left, top, right, bottom).
_SHADOW_MARGINS = (10, 6, 10, 12)


class QuickActionBar(QWidget):
    """Frameless, translucent pill toolbar floating near Syeon on single-click."""

    open_work = Signal()
    open_finder = Signal()
    open_bag = Signal()
    toggle_timer = Signal()
    open_wardrobe = Signal()

    AUTO_HIDE_MS: int = 6000

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        self._timer_active = False

        self._auto_hide_timer = QTimer(self)
        self._auto_hide_timer.setSingleShot(True)
        self._auto_hide_timer.setInterval(self.AUTO_HIDE_MS)
        self._auto_hide_timer.timeout.connect(self.hide)

        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setStyleSheet(theme.qss_pill_bar() + theme.qss_tooltip())

        container = QWidget(self)
        container.setObjectName("BarContainer")
        shadow = QGraphicsDropShadowEffect(container)
        shadow.setBlurRadius(18)
        shadow.setOffset(0, 3)
        shadow.setColor(theme.qcolor("shadow"))
        container.setGraphicsEffect(shadow)

        layout = QHBoxLayout(container)
        layout.setContentsMargins(7, 4, 7, 4)
        layout.setSpacing(2)

        def add_button(icon: str, text: str, tip: str, slot) -> QPushButton:
            button = QPushButton(text, container)
            button.setIcon(theme.line_icon(icon))
            button.setIconSize(QSize(16, 16))
            button.setToolTip(tip)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(slot)
            layout.addWidget(button)
            return button

        self.btn_work = add_button("help", "도움받기", "업무 도움받기 창 열기", self._on_work_clicked)
        self.btn_finder = add_button("search", "파일찾기", "초고속 파일 찾기 열기", self._on_finder_clicked)
        self.btn_bag = add_button("note", "할일·메모", "션 가방(할 일·메모) 열기", self._on_bag_clicked)
        self.btn_timer = add_button("timer", "25분 집중", "25분 집중 타이머 시작 / 중지", self._on_timer_clicked)
        self.btn_wardrobe = add_button("hanger", "옷장", "옷장 열기", self._on_wardrobe_clicked)

        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(*_SHADOW_MARGINS)
        root_layout.addWidget(container)

        self.adjustSize()

    def set_timer_active(self, is_active: bool) -> None:
        """Update timer pill button label and styling based on active state."""
        self._timer_active = bool(is_active)
        self.btn_timer.setText("타이머 중지" if self._timer_active else "25분 집중")
        self.btn_timer.setIcon(theme.line_icon("timer", "accent_ink" if self._timer_active else "ink"))
        self.btn_timer.setProperty("active", self._timer_active)
        self.btn_timer.style().unpolish(self.btn_timer)
        self.btn_timer.style().polish(self.btn_timer)
        self.adjustSize()

    def fit_near_pet(self, pet_geometry: QRect, screen_available_geometry: QRect) -> None:
        """Position toolbar near pet while keeping it fully on screen."""
        self.adjustSize()
        bar_w = self.width()
        bar_h = self.height()

        # Center horizontally over pet
        target_x = pet_geometry.center().x() - (bar_w // 2)

        # Prefer placing the visible pill 8px above pet; flip below if clipping top edge
        _left, top_pad, _right, bottom_pad = _SHADOW_MARGINS
        target_y = pet_geometry.top() - 8 - bar_h + bottom_pad
        if target_y < screen_available_geometry.top():
            target_y = pet_geometry.bottom() + 8 - top_pad

        # Clamp within screen bounds
        min_x = screen_available_geometry.left() + 4
        max_x = max(min_x, screen_available_geometry.right() - bar_w - 4)
        clamped_x = max(min_x, min(target_x, max_x))

        min_y = screen_available_geometry.top() + 4
        max_y = max(min_y, screen_available_geometry.bottom() - bar_h - 4)
        clamped_y = max(min_y, min(target_y, max_y))

        self.setGeometry(clamped_x, clamped_y, bar_w, bar_h)

    def show_near_pet(self, pet_geometry: QRect, screen_available_geometry: QRect) -> None:
        """Reposition, reveal the bar, and arm the auto-hide timer."""
        self.fit_near_pet(pet_geometry, screen_available_geometry)
        self.show()
        self._auto_hide_timer.start()

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self._auto_hide_timer.stop()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._auto_hide_timer.start()

    def _on_work_clicked(self) -> None:
        self.hide()
        self.open_work.emit()

    def _on_finder_clicked(self) -> None:
        self.hide()
        self.open_finder.emit()

    def _on_bag_clicked(self) -> None:
        self.hide()
        self.open_bag.emit()

    def _on_timer_clicked(self) -> None:
        self._auto_hide_timer.start()
        self.toggle_timer.emit()

    def _on_wardrobe_clicked(self) -> None:
        self.hide()
        self.open_wardrobe.emit()


def format_badge_text(label: str, remaining_seconds: int) -> str:
    """Format timer label and remaining seconds into a compact pill string."""
    mins = max(0, remaining_seconds) // 60
    secs = max(0, remaining_seconds) % 60
    lbl = (label or "").strip().lower()
    names = {"집중": "집중", "focus": "집중", "휴식": "휴식", "rest": "휴식",
             "긴 휴식": "긴 휴식", "long rest": "긴 휴식"}
    clock = f"{mins:02d}:{secs:02d}"
    return f"{names[lbl]} {clock}" if lbl in names else clock


def paint_timer_badge(painter: QPainter, rect: QRect, text: str) -> None:
    """Render the timer badge: paper pill, hairline, ink text, leaf-green dot."""
    if not text:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    pill = QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5)
    radius = pill.height() / 2.0
    painter.setPen(QPen(theme.qcolor("line_strong"), 1))
    painter.setBrush(theme.qcolor("paper", 0.96))
    painter.drawRoundedRect(pill, radius, radius)

    font = QFont(theme.FONT_FAMILY, 9, QFont.Weight.Bold)
    painter.setFont(font)
    text_w = painter.fontMetrics().horizontalAdvance(text)
    dot, gap = 6, 5
    show_dot = text_w + dot + gap + 12 <= rect.width()
    left = rect.center().x() + 1 - (text_w + (dot + gap if show_dot else 0)) / 2
    if show_dot:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.qcolor("accent"))
        painter.drawEllipse(QRectF(left, rect.center().y() + 1 - dot / 2, dot, dot))
        left += dot + gap
    painter.setPen(theme.qcolor("ink"))
    painter.drawText(QRectF(left, rect.top(), text_w + 2, rect.height()),
                     Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)

    painter.restore()


class TimerBadge:
    """Namespace / helper for timer badge formatting and drawing."""

    format = staticmethod(format_badge_text)
    paint = staticmethod(paint_timer_badge)
