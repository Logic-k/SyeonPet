"""Quiet Atelier — the image-first window and its small free-AI connection dialog."""
from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QPointF, QRect, QRectF, QSettings, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication,
                           QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QCheckBox, QDialog, QFrame,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QScrollArea, QSizePolicy,
                               QStackedWidget, QVBoxLayout, QWidget)

from syeonpet.atelier import credentials
from syeonpet.atelier.cloudflare import (CloudflareImageClient, validate_account_id,
                                         validate_api_token)
from syeonpet.atelier.gallery import Gallery, GalleryItem
from syeonpet.atelier.models import (AtelierError, DEFAULT_STEPS, IMAGE_MODEL_LABEL,
                                     MAX_IDEA_CHARS, MAX_PROMPT_CHARS)
from syeonpet.atelier.pollinations import (COOLDOWN_SECONDS, PROVIDER as POLLINATIONS_PROVIDER,
                                            cooldown_remaining as classic_cooldown_remaining,
                                            cooldown_reason as classic_cooldown_reason,
                                            failure_retry_remaining as classic_failure_retry_remaining)
from syeonpet.atelier.prompts import (STYLES, Style, build_skeleton_prompt,
                                      final_prompt_for_generation, style_for, validate_idea)
from syeonpet.atelier.workers import GenerateWorker, RefineWorker
from syeonpet.ui import theme

HELP_URL = "https://developers.cloudflare.com/workers-ai/get-started/rest-api/"
PRICING_URL = "https://developers.cloudflare.com/workers-ai/platform/pricing/"
DATA_URL = "https://developers.cloudflare.com/workers-ai/platform/data-usage/"
POLLINATIONS_DOC_URL = "https://github.com/pollinations/pollinations/blob/master/APIDOCS.md"
FREE_DAILY_NEURONS = 10_000


def _repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


class _EnterPushButton(QPushButton):
    """Push button that also activates with Enter/Return outside a dialog default button."""

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.isAutoRepeat():
            if self.isEnabled():
                self.click()
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            return
        super().keyReleaseEvent(event)


class _LeafMark(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(44, 44)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(theme.qcolor("line_strong"), 1))
        p.setBrush(QColor(theme.css_solid("canvas_warm")))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 13, 13)
        p.save()
        p.translate(22, 23)
        p.rotate(-28)
        leaf = QPainterPath()
        leaf.moveTo(0, 11)
        leaf.cubicTo(-13, 4, -11, -10, 0, -15)
        leaf.cubicTo(11, -9, 13, 4, 0, 11)
        gradient = QLinearGradient(0, -15, 0, 12)
        gradient.setColorAt(0, QColor("#7da888"))
        gradient.setColorAt(1, QColor("#507a5d"))
        p.fillPath(leaf, gradient)
        p.setPen(QPen(QColor(255, 255, 255, 155), 1.2))
        p.drawLine(QPointF(0, 8), QPointF(0, -9))
        p.restore()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#edb7b2"))
        p.drawEllipse(QPointF(32, 33), 3.2, 3.2)
        p.end()


class StyleCard(QAbstractButton):
    """Painter-drawn style ticket: a small original motif, name and tick."""

    def __init__(self, style: Style, parent=None):
        super().__init__(parent)
        self.style = style
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"{style.label} 스타일")
        self.setAccessibleDescription(style.description)
        self.setToolTip(style.description)
        self._hover = False
        self.setMinimumSize(134, 86)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(145, 90)

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        # Space is handled by QAbstractButton; Enter/Return need the same
        # activation on this custom button so a mood card is keyboard-operable.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.isAutoRepeat():
            self.click()
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            return
        super().keyReleaseEvent(event)

    def _motif(self, p: QPainter, r: QRectF) -> None:
        p.save()
        clip = QPainterPath()
        clip.addRoundedRect(r, 9, 9)
        p.setClipPath(clip)
        gradient = QLinearGradient(r.topLeft(), r.bottomRight())
        gradient.setColorAt(0, QColor(self.style.swatch))
        gradient.setColorAt(1, QColor("#fbf5ea"))
        p.fillRect(r, gradient)
        center = r.center()
        kind = self.style.id
        if kind == "paper":
            p.save()
            p.translate(center.x() - 14, center.y() + 1)
            p.rotate(-13)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(85, 92, 76, 25))
            p.drawRoundedRect(QRectF(-17, -11, 34, 24), 5, 5)
            p.setBrush(QColor("#8eb49a"))
            p.drawRoundedRect(QRectF(-19, -14, 32, 23), 5, 5)
            p.restore()
            p.save()
            p.translate(center.x() + 16, center.y() + 2)
            p.rotate(15)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#edb8b1"))
            p.drawRoundedRect(QRectF(-12, -11, 26, 21), 5, 5)
            p.restore()
            p.setPen(QPen(QColor("#5e8068"), 1.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(center.x() - 9, center.y() - 8, 17, 15), 25 * 16, 240 * 16)
        elif kind == "postcard":
            p.setPen(Qt.PenStyle.NoPen)
            for cx, cy, radius, color in ((center.x() - 28, center.y() - 8, 20, QColor(160, 196, 214, 95)),
                                          (center.x() + 16, center.y() + 7, 24, QColor(232, 181, 174, 95)),
                                          (center.x() + 47, center.y() - 9, 15, QColor(165, 197, 163, 100))):
                p.setBrush(color)
                p.drawEllipse(QPointF(cx, cy), radius, radius)
            p.setPen(QPen(QColor("#6b8892"), 1.4))
            wave = QPainterPath(QPointF(r.left() + 10, r.bottom() - 8))
            wave.cubicTo(r.left() + 45, r.bottom() - 29, r.left() + 76, r.bottom() - 4, r.right() - 10, r.bottom() - 18)
            p.drawPath(wave)
        elif kind == "storybook":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(239, 192, 131, 180))
            p.drawEllipse(QPointF(center.x() + 35, center.y() - 8), 10, 10)
            hill1 = QPainterPath(QPointF(r.left(), r.bottom()))
            hill1.cubicTo(r.left() + 35, center.y() - 4, center.x() + 18, center.y() + 2, r.right(), r.bottom() - 4)
            hill1.lineTo(r.right(), r.bottom())
            hill1.closeSubpath()
            p.setBrush(QColor("#a8c6ab"))
            p.drawPath(hill1)
            hill2 = QPainterPath(QPointF(center.x() - 30, r.bottom()))
            hill2.cubicTo(center.x(), center.y() - 2, r.right() - 20, center.y() + 7, r.right(), r.bottom() - 7)
            hill2.lineTo(r.right(), r.bottom())
            hill2.closeSubpath()
            p.setBrush(QColor("#7da58c"))
            p.drawPath(hill2)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(206, 174, 154, 70))
            p.drawEllipse(QPointF(center.x() - 35, center.y() - 5), 21, 17)
            p.drawEllipse(QPointF(center.x() + 4, center.y() + 3), 24, 20)
            p.drawEllipse(QPointF(center.x() + 41, center.y() + 3), 18, 16)
            p.setBrush(QColor(255, 244, 228, 185))
            p.drawEllipse(QPointF(center.x() - 4, center.y() - 3), 22, 17)
            p.setBrush(QColor(228, 183, 166, 210))
            p.drawEllipse(QPointF(center.x() + 27, center.y() - 4), 13, 11)
        p.restore()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        checked = self.isChecked()
        focused = self.hasFocus()
        bg = QColor(theme.css_solid("accent_soft", "field")) if checked else QColor("#fffdf9")
        if self._hover and not checked:
            bg = QColor("#fffaf3")
        # The keyboard ring is its own state: checked+focused gets a thicker
        # accent_deep stroke, never the same paint as already-checked+unfocused.
        if focused:
            border = QColor(theme.css("accent_deep"))
            width = 2.6
        elif checked:
            border = QColor(theme.css("accent"))
            width = 1.6
        else:
            # line_strong is an alpha token: qcolor() applies its transparency.
            # Passing the QSS rgba(...) string to QColor() is invalid and would
            # otherwise paint an unintended opaque black hairline.
            border = theme.qcolor("line_strong")
            width = 1.0
        p.setBrush(bg)
        p.setPen(QPen(border, width))
        p.drawRoundedRect(r, 14, 14)
        swatch = QRectF(10, 9, self.width() - 20, 38)
        self._motif(p, swatch)
        if checked:
            check_r = QRectF(swatch.right() - 23, swatch.top() + 5, 18, 18)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.css("accent_deep")))
            p.drawEllipse(check_r)
            p.setPen(QPen(QColor("#ffffff"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPolyline([QPointF(check_r.left() + 4.5, check_r.center().y() + 0.4),
                            QPointF(check_r.left() + 8.2, check_r.center().y() + 3.8),
                            QPointF(check_r.right() - 4.2, check_r.center().y() - 3.2)])
        p.setPen(QColor(theme.css("ink")))
        font = QFont(theme.FONT_FAMILY)
        font.setPixelSize(12)
        font.setBold(checked)
        p.setFont(font)
        p.drawText(QRectF(10, 52, self.width() - 20, 27),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.style.label)
        p.end()


class ScaledImageLabel(QLabel):
    """Show a generated image at the largest size that fits the stage."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._source = QPixmap()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setMinimumSize(80, 80)

    def set_source_pixmap(self, pixmap: QPixmap) -> None:
        self._source = QPixmap(pixmap)
        self._rescale()

    def clear_source(self) -> None:
        self._source = QPixmap()
        self.clear()

    def _rescale(self) -> None:
        if self._source.isNull():
            return
        width = max(40, self.width() - 6)
        height = max(40, self.height() - 6)
        self.setPixmap(self._source.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._rescale()


class GalleryThumb(QAbstractButton):
    """Rounded, locally cropped thumbnail for one saved image."""

    DAMAGED_LABEL = "열 수 없음"

    def __init__(self, item: GalleryItem, pixmap: QPixmap, parent=None):
        super().__init__(parent)
        self.item = item
        self._pixmap = pixmap
        # Public readable state: a null pixmap means this saved file could not be
        # decoded, so the thumb is marked broken before the user opens it.
        self.damaged = pixmap.isNull()
        self._selected = False
        self._hover = False
        self.setFixedSize(92, 88)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        style = next((s for s in STYLES if s.id == item.style_id), None)
        label = style.label if style else item.style_id
        if self.damaged:
            self.setToolTip(f"열 수 없는 저장 이미지 · {label} · {item.prompt[:100]}")
            self.setAccessibleName(f"열 수 없는 저장 이미지: {item.prompt[:60]}")
        else:
            self.setToolTip(f"{label} · {item.prompt[:100]}")
            self.setAccessibleName(f"저장한 이미지: {item.prompt[:60]}")

    def set_selected(self, selected: bool) -> None:
        if self._selected != selected:
            self._selected = bool(selected)
            self.update()

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.isAutoRepeat():
            self.click()
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            return
        super().keyReleaseEvent(event)

    def _paint_damaged(self, p: QPainter, target: QRectF) -> None:
        """Quiet broken-picture cue and short label inside the thumbnail crop."""
        alert = QColor(theme.css("alert_ink"))
        p.save()
        icon = QRectF(target.center().x() - 14, target.top() + 14, 28, 22)
        p.setPen(QPen(alert, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.setBrush(theme.qcolor("alert_soft"))
        p.drawRoundedRect(icon, 4.5, 4.5)
        # A tiny sun and hill read as a picture; one diagonal break marks that
        # this particular saved picture cannot be opened. The label below says
        # so in words too, never relying on color alone.
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(icon.left() + 7.2, icon.top() + 6.8), 2.1, 2.1)
        hill = QPainterPath(QPointF(icon.left() + 3, icon.bottom() - 4.5))
        hill.lineTo(icon.left() + 10, icon.center().y())
        hill.lineTo(icon.left() + 15.5, icon.bottom() - 6.5)
        hill.lineTo(icon.left() + 19.5, icon.bottom() - 9.5)
        hill.lineTo(icon.right() - 3, icon.bottom() - 4.5)
        p.drawPath(hill)
        p.drawLine(QPointF(icon.left() + 4.5, icon.top() + 0.5),
                   QPointF(icon.right() - 3.5, icon.bottom() - 1.5))
        p.setPen(alert)
        font = QFont(theme.FONT_FAMILY)
        font.setPixelSize(10)
        font.setBold(True)
        p.setFont(font)
        p.drawText(QRectF(target.left(), icon.bottom() + 3.0, target.width(), 16.0),
                   Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                   self.DAMAGED_LABEL)
        p.restore()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        target = QRectF(self.rect()).adjusted(2, 2, -2, -6)
        clip = QPainterPath()
        clip.addRoundedRect(target, 15, 15)
        p.save()
        p.setClipPath(clip)
        p.fillRect(target, QColor(theme.css_solid("canvas")))
        if not self._pixmap.isNull():
            side = int(min(target.width(), target.height()))
            scaled = self._pixmap.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                         Qt.TransformationMode.SmoothTransformation)
            x = int(target.center().x() - scaled.width() / 2)
            y = int(target.center().y() - scaled.height() / 2)
            p.drawPixmap(x, y, scaled)
        elif self.damaged:
            self._paint_damaged(p, target)
        p.restore()
        focused = self.hasFocus()
        if self._selected:
            # Inset the selected stroke just inside the crop so the outer focus
            # ring has room beside it without touching the widget edge.
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(theme.css("accent_deep")), 2.0))
            p.drawRoundedRect(target.adjusted(1.1, 1.1, -1.1, -1.1), 14, 14)
        elif self._hover or focused:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(theme.css("accent")), 1.4))
            p.drawRoundedRect(target, 15, 15)
        if focused:
            # Separate outer ring for keyboard focus: selected+focused shows both
            # the crop border and this ring, focused-unselected shows the accent
            # hover border plus the ring. Everything stays inside the 92x88 widget.
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(theme.css("accent_deep")), 1.4))
            p.drawRoundedRect(target.adjusted(-1.2, -1.2, 1.2, 1.2), 16.2, 16.2)
        p.end()


class CloudflareConnectDialog(QDialog):
    """Guided free-tier connection. Secrets go straight into DPAPI storage."""

    def __init__(self, existing: credentials.CloudflareCredentials | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("connectDialog")
        self.setWindowTitle("무료 이미지 연결")
        self.setModal(True)
        self.setMinimumWidth(540)
        self.setStyleSheet(theme.qss_atelier() + theme.qss_message_box())
        self._existing = existing
        self._credentials: credentials.CloudflareCredentials | None = None
        self._build()
        self._sync()
        # The form comes first: the dialog always opens in Account ID, never
        # on an info link or a dialog action, for both new and existing users.
        self.account_field.setFocus(Qt.FocusReason.OtherFocusReason)

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(12)
        title = QLabel("무료 이미지 AI")
        title.setObjectName("dialogTitle")
        root.addWidget(title)
        hint = QLabel("기본은 계정도 키도 없이 Pollinations Classic으로 바로 만들 수 있어요. Cloudflare를 선택해서 연결하면 더 많은 무료 배분과 워터마크 없는 FLUX 이미지를 써요.")
        hint.setObjectName("dialogHint")
        hint.setWordWrap(True)
        root.addWidget(hint)
        info = QLabel(
            "<b>기본 · 계정 없이 바로</b><br>"
            "· Pollinations Classic 공식 무료 경로 · 가입·키·카드 없음.<br>"
            "· 같은 인터넷 연결에서 <b>45초에 한 장</b>만 무료. JPEG 최대 768×768, <b>작은 Pollinations 로고</b>가 들어가요.<br>"
            "· 프롬프트가 주소에 실려 전송되고, 같은 주소의 결과는 공개 캐시로 다시 보일 수 있어요. 민감한 내용은 넣지 마세요.<br>"
            "· 무료 경로는 <b>best effort</b>이며 한도·모델·정책이 바뀔 수 있어요.<br><br>"
            "<b>선택 · Cloudflare를 연결하면</b><br>"
            "· 하루 <b>10,000 Neurons</b> 무료 배분을 내 Cloudflare 계정으로 사용해요.<br>"
            "· 한국 시간 <b>오전 9시</b>에 무료 배분이 초기화돼요.<br>"
            "· 이 앱은 <b>한 번에 한 장</b만 만들고 유료 결제·자동 충전을 하지 않아요.<br>"
            "· <b>Workers Free</b> 계정인지 확인해 주세요. 유료 플랜을 켰다면 초과 사용은 Cloudflare가 청구할 수 있어요.<br>"
            "· 표준 Workers AI 요청은 Cloudflare 문서상 보관·학습에 쓰지 않지만, 제3자 모델 약관은 함께 확인해 주세요.")
        info.setObjectName("dialogInfo")
        info.setWordWrap(True)
        info.setTextFormat(Qt.TextFormat.RichText)
        root.addWidget(info)
        links = QHBoxLayout()
        self.link_buttons: list[QPushButton] = []
        for label, url in (("Pollinations 무료 안내", POLLINATIONS_DOC_URL), ("Account ID·토큰 준비 방법", HELP_URL),
                           ("Cloudflare 한도 안내", PRICING_URL), ("데이터 정책", DATA_URL)):
            button = QPushButton(label)
            button.setObjectName("linkButton")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            # Info links are deliberately secondary: they never become the
            # Enter default ahead of the form's save action.
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, href=url: QDesktopServices.openUrl(QUrl(href)))
            links.addWidget(button)
            self.link_buttons.append(button)
        links.addStretch(1)
        root.addLayout(links)
        form_label = QLabel("Account ID")
        form_label.setObjectName("eyebrow")
        root.addWidget(form_label)
        self.account_field = QLineEdit()
        self.account_field.setObjectName("cloudField")
        self.account_field.setPlaceholderText("Cloudflare Account ID 32자리")
        self.account_field.setAccessibleName("Cloudflare Account ID")
        self.account_field.setMaxLength(32)
        root.addWidget(self.account_field)
        token_label = QLabel("Workers AI API 토큰")
        token_label.setObjectName("eyebrow")
        root.addWidget(token_label)
        self.token_field = QLineEdit()
        self.token_field.setObjectName("cloudField")
        self.token_field.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_field.setAccessibleName("Cloudflare Workers AI API 토큰")
        self.token_field.setMaxLength(512)
        root.addWidget(self.token_field)
        self.token_hint = QLabel()
        self.token_hint.setObjectName("dialogHint")
        self.token_hint.setWordWrap(True)
        root.addWidget(self.token_hint)
        self.ack = QCheckBox("Cloudflare Workers Free 플랜과 무료 배분·데이터 정책을 확인했어요.")
        self.ack.setObjectName("freeAck")
        root.addWidget(self.ack)
        self.error_label = QLabel()
        self.error_label.setObjectName("dialogError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        root.addWidget(self.error_label)
        buttons = QHBoxLayout()
        self.remove_button = QPushButton("연결 해제")
        self.remove_button.setObjectName("dialogRemove")
        self.remove_button.setAutoDefault(False)
        self.remove_button.clicked.connect(self._remove)
        buttons.addWidget(self.remove_button)
        buttons.addStretch(1)
        self.cancel_button = QPushButton("닫기")
        self.cancel_button.setObjectName("dialogCancel")
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_button)
        self.save_button = QPushButton("암호화해 저장")
        self.save_button.setObjectName("dialogSave")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self._save)
        buttons.addWidget(self.save_button)
        root.addLayout(buttons)
        # Form first, then dialog actions, then the secondary info links.
        # A hidden 연결 해제 button is skipped by Qt's focus chain naturally.
        QWidget.setTabOrder(self.account_field, self.token_field)
        QWidget.setTabOrder(self.token_field, self.ack)
        QWidget.setTabOrder(self.ack, self.cancel_button)
        QWidget.setTabOrder(self.cancel_button, self.save_button)
        QWidget.setTabOrder(self.save_button, self.link_buttons[0])
        QWidget.setTabOrder(self.link_buttons[0], self.link_buttons[1])
        QWidget.setTabOrder(self.link_buttons[1], self.link_buttons[2])
        QWidget.setTabOrder(self.link_buttons[2], self.link_buttons[3])
        QWidget.setTabOrder(self.link_buttons[3], self.remove_button)
        QWidget.setTabOrder(self.remove_button, self.account_field)
        self.account_field.textChanged.connect(self._sync)
        self.token_field.textChanged.connect(self._sync)
        self.ack.toggled.connect(self._sync)

    def _sync(self):
        sender = self.sender()
        if sender is self.account_field or sender is self.token_field:
            # Editing one field withdraws only that field's invalid cue and the
            # shared message. An invalid cue on the other field stays until it
            # is edited too, so a keyboard user can still see what remains.
            self._mark_invalid(sender, False)
            sender.setAccessibleDescription("")
            self.error_label.hide()
        has_existing = self._existing is not None
        self.token_hint.setText(
            "기존 토큰이 암호화돼 저장되어 있어요. 바꿀 때만 새 토큰을 입력하세요." if has_existing
            else "Cloudflare Workers AI 권한이 있는 API 토큰이 필요해요. 비밀번호처럼 가려서 표시돼요.")
        self.remove_button.setVisible(has_existing)
        account = self.account_field.text().strip()
        token = self.token_field.text().strip()
        token_ok = bool(token) or (has_existing and self._existing is not None
                                   and account.lower() == self._existing.account_id.lower())
        self.save_button.setEnabled(bool(account) and token_ok and self.ack.isChecked())

    def _mark_invalid(self, field: QLineEdit, invalid: bool):
        invalid = bool(invalid)
        if bool(field.property("invalid")) == invalid:
            return
        field.setProperty("invalid", invalid)
        _repolish(field)

    def _show_error(self, text: str, field: QLineEdit | None = None):
        self.error_label.setText(text)
        self.error_label.setAccessibleName("연결 입력 오류")
        self.error_label.setAccessibleDescription(text)
        self.error_label.show()
        for candidate in (self.account_field, self.token_field):
            marked = candidate is field
            self._mark_invalid(candidate, marked)
            candidate.setAccessibleDescription(text if marked else "")
        if field is not None:
            # Keep the message on screen while moving keyboard focus to the
            # invalid field; selectAll lets typing replace the bad value.
            field.setFocus(Qt.FocusReason.OtherFocusReason)
            field.selectAll()

    def _save(self):
        account = self.account_field.text().strip()
        token = self.token_field.text().strip()
        if self._existing is not None and not token and account.lower() == self._existing.account_id.lower():
            token = self._existing.api_token
        try:
            clean_account = validate_account_id(account)
        except AtelierError as exc:
            self._show_error(str(exc), field=self.account_field)
            return
        try:
            clean_token = validate_api_token(token)
        except AtelierError as exc:
            self._show_error(str(exc), field=self.token_field)
            return
        try:
            self._credentials = credentials.save_credentials(clean_account, clean_token)
        except AtelierError as exc:
            self._show_error(str(exc))
            return
        self.token_field.clear()
        self.accept()

    def _remove(self):
        try:
            credentials.clear_credentials()
        except AtelierError as exc:
            self._show_error(str(exc))
            return
        self._credentials = None
        self.token_field.clear()
        self.accept()

    def saved_credentials(self):
        return self._credentials


class AtelierWindow(QWidget):
    """One prompt box, four visual recipes, one large stage and a local gallery."""

    busy_changed = Signal(bool)
    image_created = Signal(object)

    def __init__(self, pet=None, *, gallery: Gallery | None = None, settings=None,
                 confirm_external: Callable[[], bool] | None = None,
                 confirm_delete: Callable[[], bool] | None = None,
                 confirm_clear_all: Callable[[], bool] | None = None, parent=None):
        super().__init__(parent)
        self.pet = pet
        self.gallery = gallery if gallery is not None else Gallery()
        self._settings = settings if settings is not None else QSettings("SyeonPet", "Atelier")
        self._confirm_external = confirm_external
        self._confirm_delete = confirm_delete
        self._confirm_clear_all = confirm_clear_all
        self._worker: RefineWorker | GenerateWorker | None = None
        self._busy_kind: str | None = None
        # UI's own completion-anchored Classic pause. This is separate from the
        # Pollinations client's start-anchored provider-politeness gate.
        self._cooldown_until = 0.0
        self._cooldown_timer = QTimer(self)
        self._cooldown_timer.setInterval(250)
        self._cooldown_timer.timeout.connect(self._tick_cooldown)
        self._refined = False
        self._original_idea: str | None = None
        self._setting_text = False
        self._current_style = STYLES[0].id
        self._current_item: GalleryItem | None = None
        self._current_image_bytes: bytes | None = None
        self._thumbs: dict[str, GalleryThumb] = {}
        self._gallery_total = 0
        self._error_retry_action = "generate"
        self._pending_record_delete: GalleryItem | None = None
        self._broken_item: GalleryItem | None = None
        self._result_pixmap = QPixmap()
        self._closing = False
        self.setObjectName("atelierRoot")
        self.setWindowTitle("션 아틀리에")
        self.setStyleSheet(theme.qss_atelier() + theme.qss_message_box())
        self.setMinimumSize(780, 600)
        self.resize(940, 710)
        self._build()
        self._refresh_connection()
        self._refresh_gallery()
        self._show_empty()
        self._update_counter()
        self.idea_input.setFocus()

    # -- construction ---------------------------------------------------------
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 20)
        root.setSpacing(14)
        root.addLayout(self._build_header())
        body = QHBoxLayout()
        body.setSpacing(24)
        body.addWidget(self._build_rail())
        body.addLayout(self._build_stage_column(), 1)
        root.addLayout(body, 1)

    def _build_header(self):
        row = QHBoxLayout()
        row.setSpacing(11)
        mark = _LeafMark(self)
        mark.setAccessibleName("션 아틀리에 잎 마크")
        row.addWidget(mark)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        title = QLabel("션 아틀리에")
        title.setObjectName("brandTitle")
        subtitle = QLabel("마음에 드는 장면을, 조용히 한 장으로")
        subtitle.setObjectName("brandSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        row.addLayout(titles)
        row.addStretch(1)
        self.connection_button = _EnterPushButton()
        self.connection_button.setObjectName("connectionButton")
        self.connection_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.connection_button.setToolTip("Cloudflare Workers AI 무료 이미지 연결 설정")
        self.connection_button.clicked.connect(self._open_connection)
        row.addWidget(self.connection_button, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    def _build_rail(self):
        rail = QWidget(self)
        rail.setObjectName("controlRail")
        rail.setFixedWidth(306)
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(0, 2, 0, 0)
        layout.setSpacing(8)
        eyebrow = QLabel("오늘의 생각")
        eyebrow.setObjectName("eyebrow")
        layout.addWidget(eyebrow)
        self.idea_input = QPlainTextEdit()
        self.idea_input.setObjectName("ideaInput")
        self.idea_input.setPlaceholderText("예: 비 오는 날 창가에서 책 읽는 고양이\n따뜻한 차 한 잔 옆에 두고 싶어요.")
        self.idea_input.setAccessibleName("만들고 싶은 장면")
        self.idea_input.setMinimumHeight(112)
        self.idea_input.setMaximumHeight(150)
        self.idea_input.setTabChangesFocus(True)
        self.idea_input.textChanged.connect(self._on_text_changed)
        layout.addWidget(self.idea_input)
        count_row = QHBoxLayout()
        count_row.setContentsMargins(2, 0, 2, 0)
        self.counter_label = QLabel()
        self.counter_label.setObjectName("counterLabel")
        count_row.addWidget(self.counter_label)
        count_row.addStretch(1)
        self.revert_button = _EnterPushButton("원문으로 되돌리기")
        self.revert_button.setObjectName("linkButton")
        self.revert_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.revert_button.clicked.connect(self._revert_prompt)
        self.revert_button.hide()
        count_row.addWidget(self.revert_button)
        layout.addLayout(count_row)
        self.refine_button = _EnterPushButton("프롬프트 다듬기")
        self.refine_button.setObjectName("refineButton")
        self.refine_button.setIcon(theme.line_icon("sparkles", "accent_deep"))
        self.refine_button.setIconSize(QSize(16, 16))
        self.refine_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refine_button.setAccessibleName("외부 무료 AI로 이미지 프롬프트 다듬기")
        self.refine_button.clicked.connect(self._refine_clicked)
        layout.addWidget(self.refine_button)
        self.prompt_note = QLabel("로그인 없이 쓰는 외부 무료 AI가 장면을 더 구체적으로 표현해요. 이 버튼을 누를 때만 원문이 전송돼요.")
        self.prompt_note.setObjectName("promptNote")
        self.prompt_note.setWordWrap(True)
        self.prompt_note.setMinimumHeight(34)
        layout.addWidget(self.prompt_note)
        line = QFrame()
        line.setObjectName("hairline")
        line.setFixedHeight(1)
        layout.addWidget(line)
        style_row = QHBoxLayout()
        style_row.setContentsMargins(0, 4, 0, 0)
        style_title = QLabel("분위기 고르기")
        style_title.setObjectName("eyebrow")
        style_row.addWidget(style_title)
        style_row.addStretch(1)
        self.style_hint = QLabel("한 가지")
        self.style_hint.setObjectName("styleHint")
        style_row.addWidget(self.style_hint)
        layout.addLayout(style_row)
        grid = QVBoxLayout()
        grid.setSpacing(7)
        self.style_group = QButtonGroup(self)
        self.style_group.setExclusive(True)
        self.style_cards: dict[str, StyleCard] = {}
        for offset in range(0, len(STYLES), 2):
            row = QHBoxLayout()
            row.setSpacing(7)
            for style in STYLES[offset:offset + 2]:
                card = StyleCard(style, rail)
                self.style_cards[style.id] = card
                self.style_group.addButton(card)
                card.clicked.connect(lambda checked=False, sid=style.id: self._style_chosen(sid))
                row.addWidget(card, 1)
            grid.addLayout(row)
        self.style_cards[self._current_style].setChecked(True)
        layout.addLayout(grid)
        self.style_description = QLabel()
        self.style_description.setObjectName("styleHint")
        self.style_description.setWordWrap(True)
        layout.addWidget(self.style_description)
        self._style_chosen(self._current_style)
        layout.addStretch(1)
        self.generate_button = _EnterPushButton("한 장 만들기")
        self.generate_button.setObjectName("generateButton")
        self.generate_button.setIcon(theme.line_icon("image", "on_accent"))
        self.generate_button.setIconSize(QSize(19, 19))
        self.generate_button.setMinimumHeight(48)
        self.generate_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.generate_button.setAccessibleName("외부 무료 AI로 이미지 한 장 만들기")
        self.generate_button.clicked.connect(self._generate_clicked)
        layout.addWidget(self.generate_button)
        note = QLabel("한 번에 한 장 · 결과는 이 PC에만 저장해요.\n외부 무료 AI로 프롬프트가 전송되니 민감한 내용은 적지 마세요.")
        note.setObjectName("privacyNote")
        note.setWordWrap(True)
        layout.addWidget(note)
        return rail

    def _build_stage_column(self):
        column = QVBoxLayout()
        column.setSpacing(10)
        frame = QFrame(self)
        frame.setObjectName("canvasFrame")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(16, 14, 16, 14)
        self.stage_stack = QStackedWidget()
        self.stage_stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")
        self.empty_page = self._build_empty_page()
        self.loading_page = self._build_loading_page()
        self.result_page = self._build_result_page()
        self.error_page = self._build_error_page()
        for page in (self.empty_page, self.loading_page, self.result_page, self.error_page):
            self.stage_stack.addWidget(page)
        layout.addWidget(self.stage_stack)
        column.addWidget(frame, 1)
        column.addLayout(self._build_gallery())
        return column

    def _host_pixmap(self) -> QPixmap:
        if self.pet is not None:
            try:
                pm = self.pet._frame_pm(0, state="idle")
                if not pm.isNull():
                    return pm.scaled(196, 196, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
            except Exception:
                pass
        return QPixmap()

    def _build_empty_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(8)
        layout.addStretch(2)
        self.empty_host = QLabel()
        self.empty_host.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_host.setAccessibleName("오늘의 션")
        pixmap = self._host_pixmap()
        if not pixmap.isNull():
            self.empty_host.setPixmap(pixmap)
            layout.addWidget(self.empty_host)
        title = QLabel("한 문장이면 충분해요")
        title.setObjectName("stageTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        body = QLabel("하고 싶은 장면을 적고, 마음에 드는 분위기를 고른 뒤\n‘한 장 만들기’를 눌러 보세요.")
        body.setObjectName("stageBody")
        body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.setWordWrap(True)
        layout.addWidget(body)
        layout.addStretch(3)
        return page

    def _build_loading_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 20, 28, 20)
        layout.setSpacing(12)
        layout.addStretch(2)
        self.loading_title = QLabel("무료 AI가 그림을 그리고 있어요")
        self.loading_title.setObjectName("stageTitle")
        self.loading_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.loading_title)
        body = QLabel("한 장에 조금 시간이 걸릴 수 있어요. 기다리는 동안 션이 옆에서 함께해요.\n결과가 나오면 이곳에 크게 보여 드릴게요.")
        body.setObjectName("stageBody")
        body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.setWordWrap(True)
        layout.addWidget(body)
        self.loading_bar = QProgressBar()
        self.loading_bar.setObjectName("atelierProgress")
        self.loading_bar.setTextVisible(False)
        self.loading_bar.setRange(0, 0)
        self.loading_bar.setMaximumWidth(280)
        layout.addWidget(self.loading_bar, 0, Qt.AlignmentFlag.AlignHCenter)
        self.loading_cancel = _EnterPushButton("그만 기다리기")
        self.loading_cancel.setObjectName("ghostAction")
        self.loading_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.loading_cancel.clicked.connect(self._cancel_worker)
        layout.addWidget(self.loading_cancel, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(3)
        return page

    def _build_result_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(8)
        self.result_image = ScaledImageLabel()
        self.result_image.setAccessibleName("생성한 이미지 미리보기")
        layout.addWidget(self.result_image, 1)
        self.result_meta = QLabel()
        self.result_meta.setObjectName("stageMeta")
        self.result_meta.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.result_meta)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        actions.addStretch(1)
        self.folder_button = _EnterPushButton("폴더 열기")
        self.folder_button.setObjectName("primaryAction")
        self.folder_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.folder_button.clicked.connect(self._open_folder)
        actions.addWidget(self.folder_button)
        self.retry_button = _EnterPushButton("다시 만들기")
        self.retry_button.setObjectName("ghostAction")
        self.retry_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.retry_button.setToolTip("지금 입력한 프롬프트로 한 장 더 만들어요. 무료 배분을 한 번 더 사용해요.")
        self.retry_button.clicked.connect(self._generate_clicked)
        actions.addWidget(self.retry_button)
        self.delete_button = _EnterPushButton("삭제")
        self.delete_button.setObjectName("dangerAction")
        self.delete_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.delete_button.clicked.connect(self._delete_current)
        actions.addWidget(self.delete_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        return page

    def _build_error_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 20, 28, 20)
        layout.setSpacing(10)
        layout.addStretch(2)
        icon = QLabel("◇")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setStyleSheet("font-size: 32px; color: " + theme.css("muted") + ";")
        layout.addWidget(icon)
        self.error_title = QLabel("한 장을 만들지 못했어요")
        self.error_title.setObjectName("stageTitle")
        self.error_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.error_title)
        self.error_message = QLabel()
        self.error_message.setObjectName("stageBody")
        self.error_message.setWordWrap(True)
        self.error_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.error_message)
        self.error_retry = _EnterPushButton("다시 시도")
        self.error_retry.setObjectName("primaryAction")
        self.error_retry.setCursor(Qt.CursorShape.PointingHandCursor)
        self.error_retry.clicked.connect(self._retry_error_action)
        layout.addWidget(self.error_retry, 0, Qt.AlignmentFlag.AlignHCenter)
        self.error_connection = _EnterPushButton("무료 이미지 연결 확인")
        self.error_connection.setObjectName("ghostAction")
        self.error_connection.setCursor(Qt.CursorShape.PointingHandCursor)
        self.error_connection.clicked.connect(self._open_connection)
        layout.addWidget(self.error_connection, 0, Qt.AlignmentFlag.AlignHCenter)
        # Destructive cleanup sits below the non-destructive recovery actions.
        # It is shown only for an unreadable saved image and always asks first.
        self.error_remove_broken = _EnterPushButton("손상된 항목 삭제")
        self.error_remove_broken.setObjectName("dangerAction")
        self.error_remove_broken.setCursor(Qt.CursorShape.PointingHandCursor)
        self.error_remove_broken.setToolTip(
            "이 항목만 정리해요. 확인하면 손상된 이미지 파일과 기록 하나만 삭제해요.")
        self.error_remove_broken.setAccessibleName("손상된 항목 삭제")
        self.error_remove_broken.clicked.connect(self._delete_broken_item)
        self.error_remove_broken.hide()
        layout.addWidget(self.error_remove_broken, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(3)
        return page

    def _build_gallery(self):
        row = QHBoxLayout()
        row.setContentsMargins(4, 0, 4, 0)
        title = QLabel("내 이미지")
        title.setObjectName("sectionTitle")
        row.addWidget(title)
        row.addStretch(1)
        self.gallery_count = QLabel()
        self.gallery_count.setObjectName("galleryHint")
        row.addWidget(self.gallery_count)
        self.clear_all_button = _EnterPushButton("전체 비우기")
        self.clear_all_button.setObjectName("galleryDanger")
        self.clear_all_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_all_button.setToolTip("이 PC에 저장한 내 이미지를 모두 비워요.")
        self.clear_all_button.setAccessibleName("저장한 이미지 전체 비우기")
        self.clear_all_button.clicked.connect(self._clear_all)
        self.clear_all_button.hide()
        row.addWidget(self.clear_all_button)
        column = QVBoxLayout()
        column.setSpacing(4)
        column.addLayout(row)
        self.gallery_scroll = QScrollArea()
        self.gallery_scroll.setObjectName("galleryScroll")
        # Only real thumbnails are stop controls; the scroll container itself
        # never takes a dead Tab stop (horizontal scrolling stays mouse/wheel).
        self.gallery_scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.gallery_scroll.setWidgetResizable(True)
        self.gallery_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.gallery_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.gallery_scroll.setFixedHeight(94)
        self.gallery_content = QWidget()
        self.gallery_content.setObjectName("galleryContent")
        self.gallery_content.setStyleSheet("QWidget#galleryContent { background: transparent; }")
        self.gallery_layout = QHBoxLayout(self.gallery_content)
        self.gallery_layout.setContentsMargins(0, 0, 0, 4)
        self.gallery_layout.setSpacing(4)
        self.gallery_scroll.setWidget(self.gallery_content)
        column.addWidget(self.gallery_scroll)
        return column

    # -- state and rendering ---------------------------------------------------
    def _clear_layout(self, layout):
        while layout.count():
            child = layout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _refresh_connection(self):
        try:
            connected = credentials.load_credentials() is not None
        except AtelierError:
            connected = False
        self._cloudflare_connected = connected
        self._active_image_provider = "cloudflare" if connected else POLLINATIONS_PROVIDER
        if connected:
            self.connection_button.setText("● Cloudflare 연결됨")
            self.connection_button.setToolTip("Cloudflare Workers AI 무료 배분으로 만드는 중 · 눌러서 변경")
            self.connection_button.setAccessibleName("Cloudflare 무료 이미지 연결됨. 눌러서 설정 변경")
        else:
            self.connection_button.setText("● 무료 AI 바로 사용")
            self.connection_button.setToolTip("계정 없이 Pollinations Classic으로 바로 만들 수 있어요 · Cloudflare 선택 연결")
            self.connection_button.setAccessibleName("무료 AI 바로 사용 가능. 계정 연결 없이 만들기. 눌러서 Cloudflare 선택 설정")
        self.connection_button.setProperty("connected", True)
        _repolish(self.connection_button)
        return connected

    def _refresh_gallery(self):
        try:
            items, total = self.gallery.summary(preview_limit=24)
        except Exception:
            items, total = [], 0
        self._gallery_total = total
        self._thumbs.clear()
        self._clear_layout(self.gallery_layout)
        if not items:
            hint = QLabel("만든 이미지는 이곳에 차례로 모여요.")
            hint.setObjectName("galleryHint")
            hint.setContentsMargins(2, 24, 0, 0)
            self.gallery_layout.addWidget(hint)
            self.gallery_layout.addStretch(1)
            self.gallery_count.setText("아직 없어요")
        else:
            for item in items:
                pixmap = QPixmap(str(self.gallery.image_path(item)))
                thumb = GalleryThumb(item, pixmap, self.gallery_content)
                thumb.clicked.connect(lambda _=False, saved=item: self._load_item(saved))
                self.gallery_layout.addWidget(thumb)
                self._thumbs[item.id] = thumb
            self.gallery_layout.addStretch(1)
            if total > len(items):
                self.gallery_count.setText(f"모두 {total}장 · 최근 {len(items)}장 표시")
            else:
                self.gallery_count.setText(f"{total}장 · 이 PC에만 저장")
        can_clear = total > 0 and self._busy_kind is None
        self.clear_all_button.setVisible(can_clear)
        self.clear_all_button.setEnabled(can_clear)
        self._sync_selected_thumb()
        self.gallery_content.adjustSize()

    def _sync_selected_thumb(self):
        selected_id = self._current_item.id if self._current_item is not None else None
        for item_id, thumb in self._thumbs.items():
            thumb.set_selected(item_id == selected_id)

    def _clear_broken_state(self):
        """Forget the broken saved entry and hide its destructive cleanup action."""
        self._broken_item = None
        self.error_remove_broken.hide()
        self.error_remove_broken.setEnabled(False)

    def _show_empty(self):
        self._pending_record_delete = None
        if self._error_retry_action == "delete_record":
            self._error_retry_action = "generate"
        self._clear_broken_state()
        self.stage_stack.setCurrentWidget(self.empty_page)

    def _show_loading(self, kind: str):
        self._pending_record_delete = None
        if self._error_retry_action == "delete_record":
            self._error_retry_action = "generate"
        self._clear_broken_state()
        if kind == "refine":
            self.loading_title.setText("무료 AI가 문장을 다듬고 있어요")
            self.loading_cancel.setText("그만 다듬기")
        else:
            self.loading_title.setText("무료 AI가 그림을 그리고 있어요")
            self.loading_cancel.setText("그만 기다리기")
        # The shared stop button is disabled while a worker stops; every new
        # request (refine or generate) starts with a fresh, enabled control.
        self.loading_cancel.setVisible(True)
        self.loading_cancel.setEnabled(True)
        self.stage_stack.setCurrentWidget(self.loading_page)
        # The control that started the request is disabled now, so put focus on
        # the visible stop action: Space/Enter cancels immediately.
        self.loading_cancel.setFocus(Qt.FocusReason.OtherFocusReason)

    def _show_result_item(self, item: GalleryItem, pixmap: QPixmap):
        self._pending_record_delete = None
        if self._error_retry_action == "delete_record":
            self._error_retry_action = "generate"
        self._clear_broken_state()
        self._current_item = item
        self._result_pixmap = QPixmap(pixmap)
        self.result_image.set_source_pixmap(pixmap)
        style = next((s for s in STYLES if s.id == item.style_id), None)
        if item.provider == POLLINATIONS_PROVIDER:
            parts = ["Pollinations Classic 무료", "계정 없이"]
        elif item.provider == "cloudflare":
            parts = [IMAGE_MODEL_LABEL, "Cloudflare 연결"]
        else:
            parts = [item.provider]
        if style is not None:
            parts.append(style.label)
        self.result_meta.setText(" · ".join(parts))
        self.result_image.setAccessibleDescription(f"생성 이미지: {item.prompt[:160]}")
        self.stage_stack.setCurrentWidget(self.result_page)
        self._sync_selected_thumb()

    def _load_item(self, item: GalleryItem):
        if self._busy_kind is not None:
            return
        try:
            pixmap = QPixmap(str(self.gallery.image_path(item)))
        except (AtelierError, OSError):
            pixmap = QPixmap()
        if pixmap.isNull():
            # The record still exists, so its thumbnail is marked unreadable and
            # stays in the structural count until the user explicitly removes it.
            # Opening it cannot generate a replacement, repair or delete the file;
            # offer the truthful local-load explanation, folder recovery first,
            # and a separate confirmed cleanup of only this broken entry.
            self._broken_item = item
            message = ("저장된 이미지를 열지 못했어요. 파일이 손상됐거나 이동됐을 수 있어요. "
                       "‘저장 폴더 열기’로 확인해 주세요.")
            self._set_prompt_note(message, error=True)
            self._show_error(message, title="저장된 이미지를 열지 못했어요", retry="open_folder")
            return
        self._show_result_item(item, pixmap)

    def _show_error(self, message: str, *, title: str = "한 장을 만들지 못했어요", retry: str = "generate"):
        if retry == "clear":
            action = "clear"
        elif retry == "delete_record" and self._pending_record_delete is not None:
            action = "delete_record"
        elif retry == "open_folder":
            action = "open_folder"
        else:
            action = "generate"
        if action != "delete_record":
            self._pending_record_delete = None
        if action == "open_folder":
            # Only the broken saved-image error keeps the destructive cleanup;
            # folder recovery stays the primary, enabled action.
            has_broken = self._broken_item is not None
            self.error_remove_broken.setVisible(has_broken)
            if not has_broken:
                self.error_remove_broken.setEnabled(False)
        else:
            self._clear_broken_state()
        self._error_retry_action = action
        self.error_title.setText(title)
        self.error_message.setText(message)
        if self._error_retry_action == "clear":
            self.error_retry.setText("전체 비우기 다시 시도")
            self.error_connection.hide()
        elif self._error_retry_action == "delete_record":
            self.error_retry.setText("기록 정리 다시 시도")
            self.error_connection.hide()
        elif self._error_retry_action == "open_folder":
            # A broken saved image is a local-file problem, not a connection or
            # generation problem: checking the folder stays the primary action,
            # with confirmed single-entry cleanup only as a secondary option.
            self.error_retry.setText("저장 폴더 열기")
            self.error_connection.hide()
        else:
            self.error_retry.setText("다시 시도")
            self.error_connection.show()
        self._sync_generation_controls()
        self.stage_stack.setCurrentWidget(self.error_page)
        self._focus_error_action()

    def _focus_error_action(self):
        """Focus the first enabled action on the error page, never hidden or disabled controls."""
        if self.error_retry.isEnabled() and not self.error_retry.isHidden():
            self.error_retry.setFocus(Qt.FocusReason.OtherFocusReason)
        elif not self.error_connection.isHidden() and self.error_connection.isEnabled():
            self.error_connection.setFocus(Qt.FocusReason.OtherFocusReason)
        elif self.generate_button.isEnabled():
            self.generate_button.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.idea_input.setFocus(Qt.FocusReason.OtherFocusReason)

    def _update_counter(self):
        text = self.idea_input.toPlainText()
        if self._refined:
            count = len(text)
            self.counter_label.setText(f"다듬은 프롬프트 {count} / {MAX_PROMPT_CHARS}")
            self.counter_label.setStyleSheet("color: " + theme.css("alert_ink") + ";" if count > MAX_PROMPT_CHARS else "")
        else:
            count = len(text)
            self.counter_label.setText(f"{count} / {MAX_IDEA_CHARS}")
            self.counter_label.setStyleSheet("color: " + theme.css("alert_ink") + ";" if count > MAX_IDEA_CHARS else "")

    def _on_text_changed(self):
        self._update_counter()
        if self._setting_text:
            return
        if self._refined and not self.idea_input.toPlainText().strip():
            self._original_idea = None
        elif not self._refined:
            self._original_idea = None
        if self._refined:
            self.prompt_note.setProperty("tone", "normal")
            self.prompt_note.setText("다듬은 프롬프트를 직접 고칠 수 있어요. ‘한 장 만들기’를 누르면 이 문장이 전송돼요.")
            _repolish(self.prompt_note)

    def _set_editor_text(self, text: str):
        self._setting_text = True
        try:
            self.idea_input.setPlainText(text)
        finally:
            self._setting_text = False
        self._update_counter()

    def _style_chosen(self, style_id: str):
        style = next((s for s in STYLES if s.id == style_id), STYLES[0])
        self._current_style = style.id
        self.style_description.setText(f"{style.label} · {style.description}")
        self.style_hint.setText("선택됨")
        if self._refined and self._original_idea is not None and not self._setting_text:
            self._refined = False
            self._set_editor_text(self._original_idea)
            self.idea_input.setProperty("refined", False)
            _repolish(self.idea_input)
            self.revert_button.hide()
            self._set_prompt_note("분위기를 바꿨어요. 원래 적은 장면으로 돌아왔어요. 다시 다듬거나 그대로 만들어 보세요.")
        self._update_counter()

    def _set_prompt_note(self, text: str, *, error: bool = False):
        self.prompt_note.setProperty("tone", "error" if error else "normal")
        self.prompt_note.setText(text)
        _repolish(self.prompt_note)

    def _revert_prompt(self):
        if self._busy_kind is not None or self._original_idea is None:
            return
        self._refined = False
        self._set_editor_text(self._original_idea)
        self.idea_input.setProperty("refined", False)
        _repolish(self.idea_input)
        self.revert_button.hide()
        self.style_hint.setText("선택됨")
        self._set_prompt_note("원래 적은 장면으로 되돌렸어요. 원하는 대로 고쳐서 다시 시도해 보세요.")
        self.idea_input.setFocus()

    def _set_busy(self, kind: str | None):
        was_busy = self._busy_kind is not None
        self._busy_kind = kind
        busy = kind is not None
        self.idea_input.setReadOnly(busy)
        self.refine_button.setEnabled(not busy)
        for card in self.style_cards.values():
            card.setEnabled(not busy)
        self.revert_button.setEnabled(not busy)
        self.folder_button.setEnabled(not busy)
        self.delete_button.setEnabled(not busy)
        self.error_connection.setEnabled(not busy)
        self.error_remove_broken.setEnabled(not busy and self._broken_item is not None)
        can_clear = not busy and self._gallery_total > 0
        self.clear_all_button.setEnabled(can_clear)
        self.clear_all_button.setVisible(can_clear)
        self.refine_button.setText("다듬는 중…" if kind == "refine" else "프롬프트 다듬기")
        self._sync_generation_controls()
        if busy != was_busy:
            self.busy_changed.emit(busy)

    def _cooldown_remaining(self) -> int:
        """Whole seconds the accountless UI must still wait; the later of two gates.

        Accountless Classic deliberately has two independent 45-second layers:

        * PollinationsClassicClient is the provider-politeness transport gate.
          A successful image keeps its full 45-second interval measured from
          the original request start. Expiry of that core gate alone does not
          re-enable the UI.
        * On a successful Classic image the UI additionally anchors its own
          visible pause to result completion (``completion + 45 seconds``; see
          ``_generation_succeeded``). This is intentionally more conservative
          than the provider's minimum.

        ``max`` therefore enforces the later gate. After a slow generation the
        effective UI wait is typically completion + 45 seconds, approximately
        request start + 45 seconds + generation time. Core rate-limit, retry,
        rejection and ambiguous-failure handling is unchanged. A connected
        Cloudflare account is not subject to these accountless limits.
        """
        if getattr(self, "_cloudflare_connected", False):
            return 0
        own = max(0, math.ceil(self._cooldown_until - time.monotonic()))
        return max(own, classic_cooldown_remaining())

    def _failure_retry_wait(self) -> int:
        """Failure-origin Classic wait only; success intervals and server limits stay free-image waits."""
        if getattr(self, "_cloudflare_connected", False):
            return 0
        return classic_failure_retry_remaining()

    def _failure_wait_is_ambiguous(self) -> bool:
        """True when the previous request's outcome is unknown and the conservative window is running."""
        if getattr(self, "_cloudflare_connected", False):
            return False
        return classic_cooldown_reason() == "ambiguous"

    def _sync_generation_controls(self):
        busy = self._busy_kind is not None
        remaining = self._cooldown_remaining() if not busy else 0
        failure_remaining = self._failure_retry_wait() if not busy else 0
        can_generate = not busy and remaining == 0
        self.generate_button.setEnabled(can_generate)
        self.retry_button.setEnabled(can_generate)
        if self._error_retry_action in ("clear", "delete_record", "open_folder"):
            # These error actions never spend free AI quota, so the generation
            # cooldown must not disable them or overwrite their labels.
            self.error_retry.setEnabled(not busy)
        else:
            self.error_retry.setEnabled(can_generate)
            if not busy and remaining > 0:
                self.error_retry.setText(f"다시 시도 ({remaining}초 뒤)")
            else:
                self.error_retry.setText("다시 시도")
        self.error_remove_broken.setEnabled(not busy and self._broken_item is not None)
        if busy and self._busy_kind == "generate":
            self.generate_button.setText("그리는 중…")
        elif remaining > 0:
            if failure_remaining > 0:
                self.generate_button.setText(f"다시 시도까지 {remaining}초")
            else:
                self.generate_button.setText(f"다음 무료 이미지까지 {remaining}초")
        else:
            self.generate_button.setText("한 장 만들기")
        if remaining > 0 and not self._cooldown_timer.isActive():
            self._cooldown_timer.start()
        elif remaining == 0 and self._cooldown_timer.isActive():
            self._cooldown_timer.stop()

    def _tick_cooldown(self):
        remaining = self._cooldown_remaining()
        if remaining <= 0:
            self._cooldown_until = 0.0
            self._cooldown_timer.stop()
        self._sync_generation_controls()

    def _start_worker(self, worker):
        self._worker = worker
        worker.finished.connect(self._worker_finished)
        worker.start()

    def _worker_finished(self):
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.deleteLater()

    def _cancel_worker(self):
        worker = self._worker
        if worker is None:
            return
        worker.cancel()
        self.loading_cancel.setEnabled(False)
        self.loading_cancel.setText("그만 다듬는 중…" if self._busy_kind == "refine" else "그만두는 중…")

    # -- refinement ------------------------------------------------------------
    def _refine_clicked(self):
        if self._busy_kind is not None:
            return
        try:
            idea = validate_idea(self.idea_input.toPlainText())
        except AtelierError as exc:
            self._set_prompt_note(str(exc), error=True)
            self.idea_input.setFocus()
            return
        # Re-optimizing an already refined draft must not move the revert anchor:
        # it still belongs to the pre-refinement draft the user first submitted.
        if not self._refined or self._original_idea is None:
            self._original_idea = idea
        self._set_prompt_note("로그인 없는 외부 무료 AI가 장면을 다듬는 중이에요. 잠시만 기다려 주세요.")
        worker = RefineWorker(idea, self._current_style, self)
        worker.succeeded.connect(self._refine_succeeded)
        worker.failed.connect(self._refine_failed)
        worker.cancelled.connect(self._refine_cancelled)
        self._set_busy("refine")
        self._show_loading("refine")
        self._start_worker(worker)

    def _refine_succeeded(self, result):
        self._set_busy(None)
        if not getattr(result, "changed", True):
            # Kiro-style no-op: the optimizer kept the whole draft. Leave the
            # editor bytes, the refined state, its revert anchor and counters
            # exactly as they were; show an honest note instead of claiming a
            # rewrite happened.
            notes = {
                "declined_injection": "명령처럼 보이는 문구가 있어 외부 AI로 보내지 않았어요. 장면만 적어 다시 시도해 주세요.",
                "declined_credential": "토큰이나 비밀번호처럼 보이는 내용이 있어 외부 AI로 보내지 않았어요. 그 부분을 지우고 다시 시도해 주세요.",
                "unchanged": "이미 충분히 구체적인 문장이에요. 원문을 그대로 두었어요.",
            }
            reason = getattr(result, "reason", "unchanged")
            if reason == "rewritten":
                # Older/test results constructed with changed=False and no
                # explicit reason are treated as the ordinary unchanged no-op.
                reason = "unchanged"
            self._set_prompt_note(notes.get(reason,
                                             "원문을 그대로 두었어요."))
            if self._current_item is not None:
                self.stage_stack.setCurrentWidget(self.result_page)
            else:
                self._show_empty()
            self.idea_input.setFocus()
            return
        self._refined = True
        self._set_editor_text(result.text)
        self.idea_input.setProperty("refined", True)
        _repolish(self.idea_input)
        self.revert_button.show()
        self.style_hint.setText("선택됨")
        label = {"vireonix": "Vireonix", "jarvisclaw": "JarvisClaw", "kilo": "Kilo", "ovhcloud": "OVHcloud"}.get(result.provider, "외부 무료 AI")
        self._set_prompt_note(f"{label}가 이미지용 프롬프트로 다듬었어요. 마음에 안 들면 고치거나 원문으로 되돌리세요.")
        if self._current_item is not None:
            self.stage_stack.setCurrentWidget(self.result_page)
        else:
            self._show_empty()
        self.idea_input.setFocus()

    def _refine_failed(self, message: str):
        self._set_busy(None)
        self._set_prompt_note(message + " 원문 그대로 한 장 만들 수도 있어요.", error=True)
        if self._current_item is not None:
            self.stage_stack.setCurrentWidget(self.result_page)
        else:
            self._show_empty()
        self.idea_input.setFocus(Qt.FocusReason.OtherFocusReason)

    def _refine_cancelled(self):
        self._set_busy(None)
        self._set_prompt_note("다듬기를 그만뒀어요. 원문 그대로 한 장 만들 수 있어요.")
        if self._current_item is not None:
            self.stage_stack.setCurrentWidget(self.result_page)
        else:
            self._show_empty()
        self.idea_input.setFocus(Qt.FocusReason.OtherFocusReason)

    # -- connection and consent -----------------------------------------------
    def _open_connection(self):
        try:
            existing = credentials.load_credentials()
        except AtelierError:
            existing = None
        dialog = CloudflareConnectDialog(existing, self)
        dialog.exec()
        self._refresh_connection()
        self._sync_generation_controls()
        if dialog.saved_credentials() is not None:
            self._set_prompt_note("Cloudflare 연결을 안전하게 저장했어요. 이제 더 많은 무료 배분의 FLUX.1 schnell로 만들어요.")

    def _external_ai_acknowledged(self, provider: str) -> bool:
        value = self._settings.value(self._ack_key(provider), False)
        if not self._truthy_setting(value) and provider == "cloudflare":
            # Migration from the first trial build which had only Cloudflare.
            value = self._settings.value("external_ack", False)
        return self._truthy_setting(value)

    @staticmethod
    def _ack_key(provider: str) -> str:
        return "external_ack_pollinations" if provider == POLLINATIONS_PROVIDER else "external_ack_cloudflare"

    @staticmethod
    def _truthy_setting(value) -> bool:
        if isinstance(value, bool):
            return value
        return str(value).lower() in ("true", "1", "yes")

    def _ask_external_confirmation(self, provider: str) -> bool:
        if self._confirm_external is not None:
            return bool(self._confirm_external())
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        if provider == POLLINATIONS_PROVIDER:
            box.setWindowTitle("계정 없이 무료 AI로 이미지 만들기")
            box.setText("프롬프트를 Pollinations Classic 무료 이미지 AI로 보내 한 장을 만들어요.")
            box.setInformativeText(
                "· 가입·계정·API 키 없이 무료로 만들 수 있어요.\n"
                "· 같은 인터넷 연결에서 45초에 한 장, 최대 768×768 JPEG이며 작은 Pollinations 로고가 들어가요.\n"
                "· 프롬프트가 주소에 실려 전송되고, 같은 주소의 결과는 공개 캐시로 다른 사람도 볼 수 있어요.\n"
                "· 결과 이미지와 프롬프트 기록은 이 PC에만 저장돼요. 민감한 내용은 적지 마세요.\n\n"
                "이 확인은 이 공급자에 대해 한 번만 다시 묻지 않아요.")
        else:
            box.setWindowTitle("Cloudflare 무료 AI로 이미지 만들기")
            box.setText("프롬프트를 Cloudflare Workers AI로 보내 이미지 한 장을 만들어요.")
            box.setInformativeText(
                "· 내 Cloudflare 계정의 무료 배분(하루 10,000 Neurons)을 사용해요.\n"
                "· 결과 이미지와 프롬프트 기록은 이 PC에만 저장돼요.\n"
                "· 외부 전송 전 프롬프트를 확인했고, 민감한 내용이 없어요.\n\n"
                "이 확인은 이 공급자에 대해 한 번만 다시 묻지 않아요.")
        yes = box.addButton("동의하고 만들기", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        # Sending a prompt to an external AI is never the Enter/Space default:
        # the box opens on 취소, Return and Escape both cancel, and only a
        # deliberate non-default activation (Tab to 동의하고 만들기, then Space,
        # or an explicit click) agrees. Return stays cancel even after Tab.
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        yes.setAutoDefault(False)
        cancel.setAutoDefault(False)
        cancel.setFocus(Qt.FocusReason.OtherFocusReason)
        box.exec()
        return box.clickedButton() is yes

    # -- generation ------------------------------------------------------------
    def _generate_clicked(self):
        if self._busy_kind is not None or not self.isEnabled():
            return
        waiting = self._cooldown_remaining()
        if waiting > 0:
            if self._failure_retry_wait() > 0:
                self._set_prompt_note(
                    "직전 무료 요청이 이미지를 만들지 못했거나 아직 끝나지 않았어요. "
                    "버튼에 남은 시간이 표시되는 동안은 바로 다시 보낼 수 없고, "
                    "그 시간이 지나면 다시 시도할 수 있어요.", error=True)
            elif classic_cooldown_reason() == "rate_limit":
                self._set_prompt_note(
                    "무료 이미지 차례가 아니어서 서버가 잠시 기다리라고 알려 왔어요. "
                    "대기 중에는 남은 시간이 만들기 버튼에 표시돼요.", error=True)
            else:
                self._set_prompt_note(
                    "무료 이미지는 같은 인터넷 연결에서 45초에 한 장이에요. "
                    "대기 중에는 남은 시간이 만들기 버튼에 표시돼요.", error=True)
            return
        raw = self.idea_input.toPlainText().strip()
        if not raw:
            self._set_prompt_note("만들고 싶은 장면을 한글로 적어 주세요.", error=True)
            self.idea_input.setFocus()
            return
        try:
            if self._refined:
                final_prompt = final_prompt_for_generation(raw)
            else:
                final_prompt = build_skeleton_prompt(raw, self._current_style)
        except AtelierError as exc:
            self._set_prompt_note(str(exc), error=True)
            return
        try:
            creds = credentials.load_credentials()
        except AtelierError as exc:
            # A damaged optional Cloudflare link must not take away the
            # account-free default. Accountless needs no stored credentials.
            creds = None
        provider = "cloudflare" if creds is not None else POLLINATIONS_PROVIDER
        if not self._external_ai_acknowledged(provider):
            if not self._ask_external_confirmation(provider):
                self._set_prompt_note("전송을 취소했어요. 프롬프트는 그대로 남아 있어요.")
                return
            self._settings.setValue(self._ack_key(provider), True)
            self._settings.sync()
        self._pending_prompt = final_prompt
        if provider == POLLINATIONS_PROVIDER:
            self._set_prompt_note("계정 없는 Pollinations 무료 AI가 그림을 그리고 있어요. 보통 몇 초 정도 걸려요.")
            worker = GenerateWorker(final_prompt, self, provider=provider)
        else:
            self._set_prompt_note("프롬프트를 Cloudflare 무료 이미지 AI로 보내고 있어요. 마음에 드는 결과가 나왔는지 천천히 확인해 보세요.")
            worker = GenerateWorker(final_prompt, self, provider=provider,
                                    account_id=creds.account_id, api_token=creds.api_token)
        worker.succeeded.connect(self._generation_succeeded)
        worker.failed.connect(self._generation_failed)
        worker.cancelled.connect(self._generation_cancelled)
        self._set_busy("generate")
        self._show_loading("generate")
        self._start_worker(worker)

    def _generation_succeeded(self, image):
        accountless = image.provider == POLLINATIONS_PROVIDER
        if accountless:
            # Two deliberate 45-second layers; do not "fix" this by reusing the
            # core start anchor. The Pollinations client keeps its provider-
            # politeness deadline anchored to request_start + 45 s (for a very
            # slow response that deadline may already have passed). Here the
            # UI additionally anchors its own visible pause to the moment this
            # successful Classic image completes (completion + 45 s).
            #
            # _cooldown_remaining() takes max(), so the effective UI wait ends
            # at the later deadline: typically completion + 45 s, or about
            # request_start + 45 s + generation time. That is intentionally
            # more conservative than the provider minimum. Keep the visible
            # countdown and its timer synchronized to this later gate.
            self._cooldown_until = time.monotonic() + COOLDOWN_SECONDS
        self._set_busy(None)
        prompt = self._pending_prompt
        try:
            item = self.gallery.save(image.data, prompt=prompt, style_id=self._current_style,
                                     provider=image.provider, model=image.model)
            pixmap = QPixmap(str(self.gallery.image_path(item)))
            if pixmap.isNull():
                raise OSError("image decode failed")
        except (AtelierError, OSError, ValueError):
            self._show_error("이미지는 만들었지만 이 PC에 저장하지 못했어요. 저장 폴더에 쓸 수 있는 공간이 있는지 확인해 주세요.")
            return
        self._current_image_bytes = image.data
        self._show_result_item(item, pixmap)
        self._refresh_gallery()
        if accountless:
            self._set_prompt_note("계정 없이 한 장을 완성했어요. 무료 이미지는 같은 인터넷 연결에서 45초에 한 장이라 잠시 뒤에 다시 만들 수 있어요.")
        else:
            self._set_prompt_note("한 장을 완성했어요. 결과는 이 PC의 ‘내 이미지’에 저장됐어요.")
        # Generation is done: put the keyboard on the first meaningful result
        # action instead of leaving focus behind on a disabled control.
        self.folder_button.setFocus(Qt.FocusReason.OtherFocusReason)
        self.image_created.emit(item)

    def _generation_failed(self, message: str):
        self._set_busy(None)
        failure_wait = self._failure_retry_wait()
        if failure_wait > 0:
            if self._failure_wait_is_ambiguous():
                pause = ("방금 무료 요청이 끝나지 않아 서버에서 아직 이미지를 만들고 있을 수 있어요. "
                         "버튼에 남은 시간이 표시되는 동안은 안전을 위해 다시 시도할 수 없고, "
                         "그 시간이 지나면 다시 시도할 수 있어요.")
            else:
                pause = ("이미지가 만들어지지 않았어요. "
                         "버튼에 남은 시간이 표시되는 동안은 다시 시도할 수 없고, "
                         "그 시간이 지나면 다시 시도할 수 있어요.")
            # One composed message for both the error page and the prompt note.
            message = f"{message} {pause}"
        self._set_prompt_note(message, error=True)
        self._show_error(message)

    def _generation_cancelled(self):
        self._set_busy(None)
        note = "이번 이미지 만들기를 그만뒀어요. 프롬프트는 그대로 남아 있어요."
        failure_wait = self._failure_retry_wait()
        if failure_wait > 0:
            note += (" 방금 요청을 취소했지만 서버에서는 이미지를 계속 만들고 있을 수 있어요. "
                     "버튼에 남은 시간이 표시되는 동안은 안전을 위해 다시 시도할 수 없고, "
                     "그 시간이 지나면 다시 시도할 수 있어요.")
        self._set_prompt_note(note)
        if self._current_item is not None:
            self.stage_stack.setCurrentWidget(self.result_page)
            self.folder_button.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self._show_empty()
            if self.generate_button.isEnabled():
                self.generate_button.setFocus(Qt.FocusReason.OtherFocusReason)
            else:
                self.idea_input.setFocus(Qt.FocusReason.OtherFocusReason)

    def _open_folder(self):
        folder = None
        try:
            folder = self.gallery.images_dir
            folder.mkdir(parents=True, exist_ok=True)
            opened = QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        except Exception:
            opened = False
        if not opened:
            # openUrl() reports failure by returning False; without this check
            # the button appears to do nothing and the user is left guessing.
            # Include the concrete local path so it can be opened manually.
            path = f" 경로: {folder}" if folder is not None else ""
            self._set_prompt_note(
                "저장 폴더를 열지 못했어요. 이 PC의 앱 데이터 폴더를 확인해 주세요." + path,
                error=True)

    def _delete_current(self):
        item = self._current_item
        if item is None or self._busy_kind is not None:
            return
        if self._confirm_delete is not None:
            if not self._confirm_delete():
                return
        else:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle("이미지 삭제")
            box.setText("이 이미지를 이 PC에서 삭제할까요?")
            box.setInformativeText("삭제한 이미지는 되돌릴 수 없어요.")
            remove = box.addButton("삭제", QMessageBox.ButtonRole.DestructiveRole)
            cancel = box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
            # Deletion is cancel-safe: 취소 is the default, the Escape target,
            # and the explicitly focused button. Return/Escape/Space on that
            # initial focus never delete; Tab to 삭제 and Space/click still does.
            box.setDefaultButton(cancel)
            box.setEscapeButton(cancel)
            remove.setAutoDefault(False)
            cancel.setAutoDefault(False)
            cancel.setFocus(Qt.FocusReason.OtherFocusReason)
            box.exec()
            if box.clickedButton() is not remove:
                return
        try:
            result = self.gallery.delete(item.id)
        except Exception:
            # A background failure must not bubble out of a GUI slot or look
            # like success. The result and files are left as they were.
            result = None
        if result is None or (result.failures > 0 and result.images_removed == 0):
            # The image is still there (or we cannot prove it is gone): keep the
            # shown result and canvas, and never claim the deletion succeeded.
            self._set_prompt_note(
                "이미지를 삭제하지 못했어요. 이미지는 이 PC와 지금 화면에 그대로 남아 있어요. 잠시 뒤 다시 시도해 주세요.",
                error=True)
            # The shown result stays usable; its delete action is the immediate retry.
            self.delete_button.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        # The image is gone (or the pair was already absent), so the shown result is stale.
        self._pending_record_delete = None
        self._clear_shown_result()
        self._refresh_gallery()
        if result.failures > 0:
            # Only the record cleanup is left; retrying it must not ask again
            # to delete an image that is already gone.
            self._pending_record_delete = item
            self._show_error(
                "이미지는 지웠지만 이미지 기록 파일을 정리하지 못했어요. ‘기록 정리 다시 시도’를 누르면 이미지 없이 남은 기록만 다시 정리해요.",
                title="이미지 기록을 정리하지 못했어요", retry="delete_record")
            self._set_prompt_note(
                "이미지는 삭제했지만 기록 파일을 정리하지 못했어요. ‘기록 정리 다시 시도’를 눌러 남은 기록을 다시 정리해 주세요.",
                error=True)
            return
        if self._show_newest_or_empty():
            self._set_prompt_note("이미지를 삭제했어요. 다음 최근 이미지를 보여 드려요.")
            self.folder_button.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self._set_prompt_note("이미지를 이 PC에서 삭제했어요.")
            self.idea_input.setFocus(Qt.FocusReason.OtherFocusReason)

    def _clear_shown_result(self):
        self._current_item = None
        self._current_image_bytes = None
        self._result_pixmap = QPixmap()
        self.result_image.clear_source()

    def _show_newest_or_empty(self) -> bool:
        """Show the newest still-valid item, or the empty page when none remains."""
        try:
            remaining = self.gallery.items(limit=1_000_000)
        except Exception:
            remaining = []
        for item in remaining:
            try:
                pm = QPixmap(str(self.gallery.image_path(item)))
            except (AtelierError, OSError):
                continue
            if not pm.isNull():
                self._show_result_item(item, pm)
                return True
        self._show_empty()
        return False

    def _delete_broken_item(self):
        """Confirmed cleanup of only the unreadable saved gallery entry."""
        item = self._broken_item
        if item is None or self._busy_kind is not None:
            return
        if self._confirm_delete is not None:
            if not self._confirm_delete():
                return
        else:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("손상된 항목 정리")
            box.setText("이 저장 이미지는 열 수 없어요. 이 갤러리 항목과 손상된 이미지 파일 하나만 삭제할까요?")
            box.setInformativeText(
                "이 항목과 손상된 이미지 파일 하나만 이 PC에서 지워요. "
                "다른 저장 이미지와 외부에 복사해 둔 파일은 그대로 남아요.\n"
                "삭제한 항목은 되돌릴 수 없어요.")
            remove = box.addButton("항목 삭제", QMessageBox.ButtonRole.DestructiveRole)
            cancel = box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
            # Cleanup is cancel-safe like every other destructive action here:
            # 취소 is the default, Escape target and initial focus. Return,
            # Enterpad and Space on that focus cancel; Tab to 항목 삭제 and Space
            # (or a click) deletes only the broken exact image/record pair.
            box.setDefaultButton(cancel)
            box.setEscapeButton(cancel)
            remove.setAutoDefault(False)
            cancel.setAutoDefault(False)
            cancel.setFocus(Qt.FocusReason.OtherFocusReason)
            box.exec()
            if box.clickedButton() is not remove:
                return
        try:
            result = self.gallery.delete(item.id)
        except Exception:
            # A background failure must not bubble out of a GUI slot or look
            # like success: the broken entry stays visible and retryable.
            result = None
        failures = getattr(result, "failures", None) if result is not None else None
        images_removed = getattr(result, "images_removed", 0) if result is not None else 0
        if result is not None and failures == 0:
            # The broken entry is gone (or its pair was already absent). There
            # was no valid shown result, so only stale shown state is cleared.
            self._clear_broken_state()
            self._pending_record_delete = None
            self._error_retry_action = "generate"
            self._clear_shown_result()
            self._refresh_gallery()
            if self._show_newest_or_empty():
                self._set_prompt_note("손상된 항목을 갤러리에서 정리했어요. 다음 최근 이미지를 보여 드려요.")
                self.folder_button.setFocus(Qt.FocusReason.OtherFocusReason)
            else:
                self._set_prompt_note("손상된 항목을 갤러리에서 정리했어요.")
                self.idea_input.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        if failures is not None and failures > 0 and images_removed > 0:
            # The damaged image is already gone; only its generated record is
            # left. Retry the record cleanup without asking again to delete an
            # image that no longer exists, nor touching any other entry.
            self._clear_broken_state()
            self._refresh_gallery()
            self._pending_record_delete = item
            self._show_error(
                "손상된 이미지 파일은 정리했지만 이미지 기록 파일을 지우지 못했어요. "
                "‘기록 정리 다시 시도’를 누르면 이미지 없이 남은 기록만 다시 정리해요.",
                title="이미지 기록을 정리하지 못했어요", retry="delete_record")
            self._set_prompt_note(
                "손상된 이미지 파일은 정리했지만 기록 파일을 정리하지 못했어요. "
                "‘기록 정리 다시 시도’를 눌러 남은 기록을 다시 정리해 주세요.",
                error=True)
            return
        # Nothing was removed (or the result was unexpected): the broken entry
        # and its files stay exactly where they are. Stay on the truthful error
        # screen, keep cleanup visible and enabled for retry, and focus the safe
        # folder recovery rather than the destructive action.
        note = ("손상된 항목을 정리하지 못했어요. 파일이 다른 곳에서 사용 중이거나 잠겨 있을 수 있어요. "
                "손상된 항목과 파일은 이 PC에 그대로 남아 있어요. "
                "잠시 뒤 ‘손상된 항목 삭제’를 다시 시도해 주세요.")
        self._broken_item = item
        self._show_error(note, title="손상된 항목을 정리하지 못했어요", retry="open_folder")
        self._set_prompt_note(note, error=True)

    def _retry_delete_record(self):
        """Retry cleaning only the leftover record of an image already removed."""
        item = self._pending_record_delete
        if item is None or self._busy_kind is not None:
            return
        try:
            result = self.gallery.delete(item.id)
        except Exception:
            result = None
        if result is None or result.failures > 0:
            self._refresh_gallery()
            self._show_error(
                "이미지는 지웠지만 이미지 기록 파일을 아직 정리하지 못했어요. ‘기록 정리 다시 시도’를 누르면 이미지 없이 남은 기록만 다시 정리해요.",
                title="이미지 기록을 정리하지 못했어요", retry="delete_record")
            self._set_prompt_note(
                "이미지 기록 파일을 정리하지 못했어요. ‘기록 정리 다시 시도’를 눌러 남은 기록을 다시 정리해 주세요.",
                error=True)
            return
        self._pending_record_delete = None
        self._error_retry_action = "generate"
        self._refresh_gallery()
        shown = self._show_newest_or_empty()
        self._set_prompt_note("남은 기록 파일을 정리했어요.")
        if shown:
            self.folder_button.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.idea_input.setFocus(Qt.FocusReason.OtherFocusReason)

    def _retry_error_action(self):
        if self._error_retry_action == "clear":
            if self._busy_kind is None:
                self._run_clear_all()
        elif self._error_retry_action == "delete_record":
            if self._busy_kind is None:
                self._retry_delete_record()
        elif self._error_retry_action == "open_folder":
            if self._busy_kind is None:
                self._open_folder()
        else:
            self._generate_clicked()

    def _clear_all(self):
        if self._busy_kind is not None or self._gallery_total <= 0:
            return
        self._run_clear_all()

    def _run_clear_all(self):
        total = self._gallery_total
        if self._confirm_clear_all is not None:
            if not self._confirm_clear_all():
                return
        else:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("이미지 전체 비우기")
            box.setText(f"이 PC에 저장된 이미지 {total}장을 모두 삭제할까요?")
            box.setInformativeText("삭제한 이미지는 되돌릴 수 없어요. 외부에 복사해 둔 파일은 그대로 남아요.")
            remove = box.addButton("모두 삭제", QMessageBox.ButtonRole.DestructiveRole)
            cancel = box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
            # Same cancel-safe policy as single-image deletion: initial
            # Return/Escape/Space cancels; Tab to 모두 삭제 and Space deletes.
            box.setDefaultButton(cancel)
            box.setEscapeButton(cancel)
            remove.setAutoDefault(False)
            cancel.setAutoDefault(False)
            cancel.setFocus(Qt.FocusReason.OtherFocusReason)
            box.exec()
            if box.clickedButton() is not remove:
                return
        try:
            result = self.gallery.clear()
        except Exception:
            result = None
        # The shown image is no longer trustworthy once any clear was attempted.
        self._current_item = None
        self._current_image_bytes = None
        self._result_pixmap = QPixmap()
        self.result_image.clear_source()
        self._refresh_gallery()
        if result is not None and result.failures == 0:
            self._show_empty()
            self._set_prompt_note(f"저장한 이미지 {result.images_removed}장을 모두 비웠어요. 새로 만들면 이곳에 다시 모여요.")
            self.idea_input.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        if result is not None and result.failures > 0:
            self._show_error(
                "일부 이미지를 지우지 못했어요. 남은 이미지는 ‘내 이미지’에 그대로 보여요. 잠시 뒤 다시 시도해 주세요.",
                title="이미지를 모두 비우지 못했어요", retry="clear")
            self._set_prompt_note(
                "일부 파일을 지우지 못했어요. 남은 이미지는 ‘내 이미지’에 그대로 있어요. 잠시 뒤 다시 시도해 주세요.",
                error=True)
            return
        self._show_error(
            "이미지를 비우지 못했어요. 남은 이미지는 ‘내 이미지’에 그대로 보여요. 잠시 뒤 다시 시도해 주세요.",
            title="이미지를 모두 비우지 못했어요", retry="clear")
        self._set_prompt_note(
            "이미지를 모두 비우지 못했어요. 남은 이미지는 ‘내 이미지’에 그대로 있어요. 잠시 뒤 다시 시도해 주세요.",
            error=True)

    # -- window lifecycle ------------------------------------------------------
    def fit_to_work_area(self):
        screen = None
        if self.pet is not None:
            try:
                screen = QGuiApplication.screenAt(self.pet.geometry().center())
            except Exception:
                screen = None
        screen = screen or QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        if area.isEmpty():
            return
        # The native title bar and borders must fit too. Measure their current
        # overhead before choosing a smaller client size and minimum.
        frame = self.frameGeometry()
        extra_width = max(0, frame.width() - self.width())
        extra_height = max(0, frame.height() - self.height())
        width = min(self.width(), max(1, area.width() - 36),
                    max(1, area.width() - extra_width))
        height = min(self.height(), max(1, area.height() - 48),
                     max(1, area.height() - extra_height))
        # The regular minimum is 780x600, but fixed minima must never force the
        # window beyond a small work area. Keep it when the area allows it.
        self.setMinimumSize(min(780, width), min(600, height))
        self.resize(width, height)
        # Native frame metrics can change when the window is first shown. If
        # that makes the frame overflow, shrink once more by the exact excess.
        frame = self.frameGeometry()
        if frame.width() > area.width() or frame.height() > area.height():
            width = max(1, self.width() - max(0, frame.width() - area.width()))
            height = max(1, self.height() - max(0, frame.height() - area.height()))
            self.setMinimumSize(min(self.minimumWidth(), width),
                                min(self.minimumHeight(), height))
            self.resize(width, height)
            frame = self.frameGeometry()
        # Place the native frame, not only the client rect, inside the work
        # area. The usual breathing room is preferred when it fits.
        x = area.center().x() - frame.width() // 2
        y = area.bottom() - frame.height() - 26
        if self.pet is not None:
            try:
                x = self.pet.geometry().center().x() - frame.width() // 2
            except Exception:
                pass
        min_x = area.left() + 12
        max_x = area.right() + 1 - frame.width() - 12
        min_y = area.top() + 18
        max_y = area.bottom() + 1 - frame.height() - 12
        if max_x < min_x:
            min_x, max_x = area.left(), area.right() + 1 - frame.width()
        if max_y < min_y:
            min_y, max_y = area.top(), area.bottom() + 1 - frame.height()
        x = max(min_x, min(x, max_x))
        y = max(min_y, min(y, max_y))
        # move() addresses the client rect; translate the clamped frame origin
        # through the native frame offset (important on Windows and negative
        # monitor origins alike).
        geometry = self.geometry()
        x -= frame.left() - geometry.left()
        y -= frame.top() - geometry.top()
        self.move(x, y)
        # Enforce the final invariant once more after any window-manager
        # adjustment, without changing the chosen size.
        frame = self.frameGeometry()
        dx = 0
        if frame.left() < area.left():
            dx = area.left() - frame.left()
        elif frame.right() > area.right():
            dx = area.right() - frame.right()
        dy = 0
        if frame.top() < area.top():
            dy = area.top() - frame.top()
        elif frame.bottom() > area.bottom():
            dy = area.bottom() - frame.bottom()
        if dx or dy:
            self.move(self.x() + dx, self.y() + dy)

    def show_near_pet(self):
        self.show()
        # Fit after the native frame exists so frameGeometry() includes the
        # real title-bar/border margins on Windows.
        self.fit_to_work_area()
        self.raise_()
        self.activateWindow()
        self.idea_input.setFocus()

    def shutdown(self, timeout_ms: int = 2600) -> bool:
        """Cancel pending network work and report whether the thread stopped."""
        worker = self._worker
        if worker is None or not worker.isRunning():
            return True
        worker.cancel()
        return bool(worker.wait(max(1, int(timeout_ms))))

    def closeEvent(self, event):
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.cancel()
            if not worker.wait(2600):
                self._closing = True
                self._set_prompt_note("요청을 안전하게 정리하고 있어요. 잠시 후 창을 다시 닫아 주세요.")
                event.ignore()
                return
        super().closeEvent(event)
