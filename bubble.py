"""Speech bubble — a child widget at the top of the pet window.

Not a top-level window: some WMs refuse to map a second frameless window, and
one window keeps z-order trivially correct. Clicks reach it because the pet's
setMask() includes its rect while visible.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from syeonpet.ui import theme

# Room inside the widget for the soft shadow and the tail under the body.
SHADOW = 4
TAIL = 6
# The bubble hugs its text between these widths and wraps beyond the maximum.
MIN_WIDTH = 120
MAX_WIDTH = 280


class SpeechBubble(QWidget):
    next_clicked = Signal()
    prev_clicked = Signal()
    skip_clicked = Signal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._generation = 0
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        # Keep a normal pointer over the bubble and its buttons; otherwise it
        # would inherit the pet's petting hand.
        self.setCursor(Qt.CursorShape.ArrowCursor)

        self.text = QLabel()
        self.text.setWordWrap(True)
        self.setStyleSheet(
            f"QLabel {{ color: {theme.css('ink')}; font-family: {theme.FONT_QSS};"
            f" font-size: {theme.FONT_PX['body']}px; padding: 2px; }}"
            + theme.qss_button() + theme.qss_tooltip())

        self.btn_prev = QPushButton()
        self.btn_prev.setIcon(theme.line_icon("chevron_left"))
        self.btn_next = QPushButton("다음")
        self.btn_next.setProperty("variant", "primary")
        self.btn_next.setLayoutDirection(Qt.LayoutDirection.RightToLeft)  # arrow after the word
        self.btn_skip = QPushButton("건너뛰기")
        self.btn_skip.setProperty("variant", "ghost")
        for b in (self.btn_prev, self.btn_next, self.btn_skip):
            b.setIconSize(QSize(14, 14))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_prev.setFixedWidth(34)
        self.btn_prev.setAccessibleName("이전 안내")
        self.btn_prev.setToolTip("이전 안내로 돌아갑니다")
        self.btn_prev.clicked.connect(self.prev_clicked)
        self.btn_next.clicked.connect(self.next_clicked)
        self.btn_skip.clicked.connect(self.skip_clicked)

        self._button_row = row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.btn_prev)
        row.addWidget(self.btn_skip)
        row.addStretch(1)
        row.addWidget(self.btn_next)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(SHADOW + 12, SHADOW + 6, SHADOW + 12, SHADOW + TAIL + 8)
        lay.setSpacing(theme.SPACE["s"])
        lay.addWidget(self.text)
        lay.addLayout(row)
        self.setFixedWidth(MAX_WIDTH)
        self.hide()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().toRectF().adjusted(SHADOW + 0.5, SHADOW - 1.5, -SHADOW - 0.5, -SHADOW - TAIL - 0.5)
        cx = rect.center().x()
        tri = QPainterPath()
        tri.moveTo(cx - 6, rect.bottom() - 1)
        tri.lineTo(cx, rect.bottom() + TAIL)
        tri.lineTo(cx + 6, rect.bottom() - 1)
        tri.closeSubpath()

        path = QPainterPath()
        path.addRoundedRect(rect, theme.RADIUS["m"], theme.RADIUS["m"])
        path = path.united(tri).simplified()

        # Soft shadow: widening strokes, slightly lowered, build up a blur.
        p.save()
        p.translate(0, 1.5)
        for width in range(2 * SHADOW, 0, -2):
            p.setPen(QPen(theme.qcolor("shadow", 0.035), width))
            p.drawPath(path)
        p.restore()
        p.fillPath(path, theme.qcolor("paper"))
        p.setPen(QPen(theme.qcolor("line_strong"), 1))
        p.drawPath(path)
        p.end()

    def hide(self):
        self._generation += 1
        super().hide()
        parent = self.parentWidget()
        if getattr(parent, "bubble_widget", None) is self:
            parent._relayout()

    def show_step(self, text: str, index: int, total: int, interactive: bool):
        self._generation += 1
        self.text.setText(text)
        self.btn_prev.setVisible(interactive and index > 0)
        self.btn_skip.setVisible(interactive)
        last = index == total - 1
        self.btn_next.setText("완료" if last else "다음")
        self.btn_next.setIcon(theme.line_icon("chevron_right", "on_accent") if not last else QIcon())
        self.btn_next.setVisible(interactive)
        self._fit_width(interactive)
        self.adjustSize()
        self.show()

    def _fit_width(self, interactive: bool) -> None:
        self.text.ensurePolished()
        metrics = self.text.fontMetrics()
        wanted = max((metrics.horizontalAdvance(line) for line in self.text.text().splitlines()), default=0) + 8
        if interactive:
            self._button_row.invalidate()
            wanted = max(wanted, self._button_row.sizeHint().width())
        margins = self.layout().contentsMargins()
        wanted += margins.left() + margins.right()
        self.setFixedWidth(max(MIN_WIDTH, min(MAX_WIDTH, wanted)))

    def show_temporary(self, text: str, milliseconds: int = 5000):
        self.show_step(text, 0, 1, False)
        self.parentWidget()._relayout()
        self.parentWidget().raise_()
        generation = self._generation
        QTimer.singleShot(milliseconds, lambda: self._hide_temporary(generation))

    def _hide_temporary(self, generation):
        if generation == self._generation:
            self.hide()

    def anchor_to(self, pet_widget):
        pet_widget._relayout()
