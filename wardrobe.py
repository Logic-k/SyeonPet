"""Local, reversible accessories for Syeon's original sprite frames."""
from __future__ import annotations

import re
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRect, QSettings, QSignalBlocker, QSize, QStandardPaths, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter, QPen, QPixmap, QPolygonF, QRegion, QTransform
from PySide6.QtWidgets import (QAbstractButton, QBoxLayout, QButtonGroup, QCheckBox, QComboBox,
                               QFileDialog, QFrame, QHBoxLayout, QLabel, QLayout, QPushButton,
                               QScrollArea, QSizePolicy, QSlider, QVBoxLayout, QWidget)

from syeonpet.ui import theme
from wardrobe_presets import PRESETS, decorate_preset, find_green_leaf_bounds


CHOICES = {
    "original": ("기본 모습", "원래 션의 모습이에요."),
    "bow": ("하늘 리본", "잎 옆에 자연스럽게 묶은 하늘색 나비 리본이에요."),
    "star": ("별 머리핀", "잎 끝에 살짝 꽂은 금빛 별 머리핀과 작은 반짝이가 있어요."),
    "cap": ("학사모", "머리 곡선에 맞춰 앉은 남색 학사모와 금빛 술이에요."),
    **PRESETS,
}
_HAIR_CACHE = OrderedDict()
#: Authored headwear illustrations.  Fractions are relative to the leaf box:
#: width scales the cropped art, cx/cy place its centre on the head curve.
_HEAD_ART = {
    "star": {"file": "head_star.png", "width": 0.82, "cx": 0.68, "cy": 0.46},
    "cap": {"file": "head_cap.png", "width": 0.98, "cx": 0.50, "cy": 0.10},
    "bow": {"file": "head_bow.png", "width": 0.88, "cx": 0.70, "cy": 0.35},
}
_HEAD_ART_CACHE: dict[str, QPixmap] = {}

_MOTION_NAMES = {
    "idle": "가만히 서기", "walk": "걷기", "wave": "인사하기",
    "sleep": "앉아서 자기", "drag": "끌려가기", "celebrate": "기뻐하기",
    "jump": "점프하기", "dance": "춤추기", "liesleep": "누워 자기",
    "still": "엎드려 자기", "thinking": "고민하기",
    "stretch": "기지개", "bow": "꾸벅 인사", "nuzzle": "쓰다듬 받기",
    "carry": "정리할 파일 나르기", "carry_walk": "파일 나르며 걷기", "putin": "정리함에 담기",
    "sleep_bridge": "연결 · 눕기", "wake_bridge": "연결 · 일어나기",
    "turn_bridge": "연결 · 옆으로 돌기", "turn_front": "연결 · 정면으로 돌기",
}


def _settings(settings=None):
    return settings if settings is not None else QSettings("SyeonPet", "Wardrobe")


def read_wardrobe_choice(settings=None) -> str:
    value = _settings(settings).value("accessory", "original", type=str)
    return value if value in CHOICES else "original"


def write_wardrobe_choice(choice: str, settings=None) -> str:
    if choice not in CHOICES:
        raise ValueError("알 수 없는 꾸미기 항목입니다.")
    s = _settings(settings)
    s.setValue("accessory", choice)
    s.sync()
    return choice


def pack_root() -> Path:
    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)) / "SyeonPet" / "wardrobe" / "packs"


def read_pack_choice(settings=None) -> str:
    name = _settings(settings).value("pack", "original", type=str)
    return name if name == "original" or re.fullmatch(r"pack-[0-9a-f]{32}", name or "") else "original"


def write_pack_choice(name, settings=None):
    if name != "original" and not re.fullmatch(r"pack-[0-9a-f]{32}", name):
        raise ValueError("올바르지 않은 외형 이름입니다.")
    s = _settings(settings)
    s.setValue("pack", name)
    s.sync()


def _hair_bounds(pm: QPixmap):
    """Use the biggest green region, not other green pixels in the frame."""
    key = pm.cacheKey()
    if key in _HAIR_CACHE:
        _HAIR_CACHE.move_to_end(key)
        return _HAIR_CACHE[key]
    result = _find_hair_bounds(pm)
    _HAIR_CACHE[key] = result
    if len(_HAIR_CACHE) > 512:
        _HAIR_CACHE.popitem(last=False)
    return result


def _find_hair_bounds(pm: QPixmap):
    image = pm.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    width, height = image.width(), image.height()
    if not width or not height:
        return None
    return find_green_leaf_bounds(bytes(image.bits()), width, height, image.bytesPerLine() // 4)


def _head_art(choice: str) -> QPixmap:
    meta = _HEAD_ART.get(choice)
    if meta is None:
        return QPixmap()
    if choice not in _HEAD_ART_CACHE:
        path = Path(__file__).resolve().parent / "assets" / "wardrobe_presets" / meta["file"]
        pixmap = QPixmap(str(path))
        if not pixmap.isNull():
            bounds = QRegion(pixmap.mask()).boundingRect()
            if not bounds.isEmpty():
                # Drop transparent padding so the anchor refers to the visible
                # illustration, including its soft contact shadow.
                pixmap = pixmap.copy(bounds)
        _HEAD_ART_CACHE[choice] = pixmap
    return _HEAD_ART_CACHE[choice]


def _decorate_with_head_art(frame: QPixmap, choice: str, bounds) -> QPixmap | None:
    """Place authored headwear on the leaf curve with the leaf as its anchor."""
    meta = _HEAD_ART.get(choice)
    asset = _head_art(choice)
    if meta is None or asset.isNull():
        return None
    left, top, right, bottom = bounds
    leaf_width = max(1, right - left + 1)
    leaf_height = max(1, bottom - top + 1)
    width = max(1, round(leaf_width * meta["width"]))
    item = asset.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation)
    cx = left + (right - left) * meta["cx"]
    cy = top + (bottom - top) * meta["cy"]
    x = max(0, min(256 - item.width(), round(cx - item.width() / 2)))
    y = max(0, min(256 - item.height(), round(cy - item.height() / 2)))
    result = frame.copy()
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.drawPixmap(x, y, item)
    painter.end()
    return result


def decorate_frame(frame: QPixmap, choice: str) -> QPixmap:
    """Return a composited frame; source assets are never modified."""
    if choice == "original" or choice not in CHOICES or frame.isNull():
        return frame
    if choice in PRESETS:
        return decorate_preset(frame, choice)
    bounds = _hair_bounds(frame)
    if bounds is None:
        return frame
    if choice in _HEAD_ART:
        dressed = _decorate_with_head_art(frame, choice, bounds)
        if dressed is not None:
            return dressed
    left, top, right, bottom = bounds
    x = left + (right - left) * 0.70
    y = top + (bottom - top) * 0.45
    scale = max(0.65, min(1.4, (right - left) / 80))
    result = frame.copy()
    p = QPainter(result)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(x, y)
    p.scale(scale, scale)
    p.setPen(QPen(QColor("#363046"), 2.5))
    if choice == "bow":
        p.setBrush(QColor("#7dd9ee"))
        p.drawPolygon(QPolygonF([QPointF(-3, 0), QPointF(-21, -11), QPointF(-19, 12)]))
        p.drawPolygon(QPolygonF([QPointF(3, 0), QPointF(21, -11), QPointF(19, 12)]))
        p.setBrush(QColor("#fff4c7"))
        p.drawEllipse(QPointF(0, 0), 5, 5)
    elif choice == "star":
        import math
        points = []
        for i in range(10):
            radius = 15 if i % 2 == 0 else 7
            angle = -math.pi / 2 + i * math.pi / 5
            points.append(QPointF(radius * math.cos(angle), radius * math.sin(angle)))
        p.setBrush(QColor("#ffd755"))
        p.drawPolygon(QPolygonF(points))
    else:
        p.setBrush(QColor("#405782"))
        p.drawPolygon(QPolygonF([QPointF(-22, -2), QPointF(0, -13),
                                QPointF(22, -2), QPointF(0, 9)]))
        p.drawLine(QPointF(-12, 4), QPointF(-12, 12))
        p.drawLine(QPointF(-12, 12), QPointF(12, 12))
        p.drawLine(QPointF(12, 12), QPointF(12, 4))
        p.setPen(QPen(QColor("#ffd755"), 2.5))
        p.drawLine(QPointF(19, -1), QPointF(19, 13))
    p.end()
    return result


#: Collection filters, in the order they appear above the outfit cards.
_GROUPS = (
    ("all", "전체"),
    ("base", "기본"),
    ("head", "머리"),
    ("neck", "목도리"),
    ("body", "의상"),
)
_OUTFIT_GROUP = {
    "original": "base",
    "bow": "head", "star": "head", "cap": "head", "beret": "head",
    "sunhat": "head", "ribbon_hat": "head",
    "scarf_blue": "neck", "scarf_pink": "neck", "scarf_lavender": "neck",
    "cardigan": "body", "cardigan_mint": "body", "apron": "body",
    "sailor": "body", "cape_cozy": "body",
}
# Keep related looks together so the collection reads as a wardrobe, not a list.
_DISPLAY_ORDER = (
    "original", "bow", "star", "cap", "beret", "sunhat", "ribbon_hat",
    "scarf_blue", "scarf_pink", "scarf_lavender",
    "cardigan", "cardigan_mint", "apron", "sailor", "cape_cozy",
)
PREVIEW_SIZE = 170
_CARD_SIZE = QSize(108, 136)
_THUMB_CACHE = OrderedDict()


def _outfit_thumbnail(pet, choice: str) -> QPixmap:
    """Small, real dressed frame for an outfit card (cached, never mutates)."""
    base = ((pet.sprites.states.get("idle") or {}).get("frames") or [None])[0]
    if base is None or base.isNull():
        return QPixmap()
    key = (base.cacheKey(), choice)
    if key in _THUMB_CACHE:
        _THUMB_CACHE.move_to_end(key)
        return _THUMB_CACHE[key]
    dressed = decorate_frame(base, choice)
    thumb = dressed.scaled(70, 70, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
    _THUMB_CACHE[key] = thumb
    if len(_THUMB_CACHE) > 96:
        _THUMB_CACHE.popitem(last=False)
    return thumb


class _FlowLayout(QLayout):
    """Qt's wrapping flow layout; cards and filter chips reflow with width."""

    def __init__(self, parent=None, h_spacing=8, v_spacing=8):
        super().__init__(parent)
        self._items = []
        self._h, self._v = h_spacing, v_spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            widget = item.widget()
            if widget is not None and not widget.isHidden():
                size = size.expandedTo(item.sizeHint())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(),
                            margins.top() + margins.bottom())

    def _do_layout(self, rect, test_only):
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x, y, line_height = area.x(), area.y(), 0
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h
            if next_x - self._h > area.right() + 1 and line_height > 0:
                x, y = area.x(), y + line_height + self._v
                next_x = x + hint.width() + self._h
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - area.y()


_ARROW_KEYS = (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down)


class FilterChip(QPushButton):
    """Category chip with arrow-key navigation inside its exclusive group."""

    def __init__(self, text, group_key, parent=None):
        super().__init__(text, parent)
        self.group_key = group_key
        self.navigate = None

    def keyPressEvent(self, event):
        if event.key() in _ARROW_KEYS and self.navigate is not None:
            if self.navigate(self.group_key, event.key()):
                event.accept()
                return
        super().keyPressEvent(event)


class OutfitCard(QAbstractButton):
    """A large, keyboard-focusable wardrobe tile with a real dressed thumbnail."""

    def __init__(self, choice, title, category, description, thumbnail, parent=None):
        super().__init__(parent)
        self.choice = choice
        self.navigate = None
        self._title = title
        self._category = category
        self._thumbnail = thumbnail
        self.setCheckable(True)
        self.setAutoExclusive(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(title + " 입기")
        self.setAccessibleDescription(description)
        self.setToolTip(f"{title} · {category}\n{description}")

    def keyPressEvent(self, event):
        if event.key() in _ARROW_KEYS and self.navigate is not None:
            if self.navigate(self.choice, event.key()):
                event.accept()
                return
        super().keyPressEvent(event)

    def sizeHint(self):
        return _CARD_SIZE

    def minimumSizeHint(self):
        return _CARD_SIZE

    def set_thumbnail(self, thumbnail):
        self._thumbnail = thumbnail
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect().adjusted(1, 1, -2, -2)
        hovered = self.underMouse()
        if self.isChecked():
            background = theme.qcolor("accent_soft")
            border = QPen(theme.qcolor("accent"), 1.5)
        elif hovered:
            background = theme.qcolor("hover")
            border = QPen(theme.qcolor("line_strong"), 1.0)
        else:
            background = theme.qcolor("field")
            border = QPen(theme.qcolor("line"), 1.0)
        if self.isDown():
            background = theme.qcolor("pressed")
        painter.setPen(border)
        painter.setBrush(background)
        painter.drawRoundedRect(rect, 10, 10)

        # Thumbnail frame
        thumb_rect = QRect(0, 0, 70, 70)
        thumb_rect.moveCenter(QPoint(rect.center().x(), rect.top() + 39))
        painter.setPen(QPen(theme.qcolor("line"), 1.0))
        painter.setBrush(theme.qcolor("paper"))
        painter.drawRoundedRect(thumb_rect.adjusted(-2, -2, 2, 2), 8, 8)
        if not self._thumbnail.isNull():
            painter.drawPixmap(thumb_rect.topLeft(), self._thumbnail)

        # Category and title
        painter.setFont(QFont(self.font().family(), 8))
        painter.setPen(theme.qcolor("muted"))
        category_rect = QRect(4, rect.top() + 78, rect.width() - 8, 14)
        painter.drawText(category_rect, int(Qt.AlignmentFlag.AlignCenter), self._category)
        painter.setFont(QFont(self.font().family(), 9, QFont.Weight.DemiBold))
        painter.setPen(theme.qcolor("accent_ink" if self.isChecked() else "ink"))
        title_rect = QRect(4, rect.top() + 94, rect.width() - 8, 30)
        metrics = painter.fontMetrics()
        elided = metrics.elidedText(self._title, Qt.TextElideMode.ElideRight, title_rect.width())
        painter.drawText(title_rect, int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                         elided)

        if self.isChecked():
            # Selected check badge in the top-right corner.
            badge = QRect(rect.right() - 23, rect.top() + 6, 17, 17)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.qcolor("accent"))
            painter.drawEllipse(badge)
            painter.setPen(QPen(theme.qcolor("on_accent"), 1.8))
            painter.drawPolyline([QPointF(badge.left() + 4, badge.top() + 9),
                                  QPointF(badge.left() + 7, badge.top() + 12),
                                  QPointF(badge.left() + 13, badge.top() + 5)])

        if self.hasFocus():
            focus = rect.adjusted(3, 3, -3, -3)
            focus_pen = QPen(theme.qcolor("accent"), 2.0)
            painter.setPen(focus_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(focus, 8, 8)
        painter.end()


class WardrobeWindow(QWidget):
    """Modeless style studio. Changes appear on the pet immediately."""

    def __init__(self, pet):
        super().__init__()
        self.pet = pet
        self.setWindowTitle("션이 옷장")
        self.resize(640, 840)
        self.setMinimumSize(350, 300)
        self.setObjectName("wardrobe")
        self.setStyleSheet(theme.qss_window("QWidget#wardrobe, QWidget#wardrobeBody", "10pt")
                           + theme.qss_wardrobe())
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        self.scroll = QScrollArea(self)
        self.scroll.setAccessibleName("션 옷장 선택 영역")
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        # Never demand horizontal space: cards and chips wrap into the viewport.
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("wardrobeBody")
        self.scroll.setWidget(body)
        outer.addWidget(self.scroll)
        self.body_layout = QVBoxLayout(body)
        self.body_layout.setContentsMargins(8, 8, 8, 10)
        self.body_layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(10)
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("션이 옷장")
        title.setObjectName("wardrobeTitle")
        subtitle = QLabel("스타일 스튜디오 · 옷을 고르면 션에게 바로 적용돼요.")
        subtitle.setObjectName("wardrobeSubtitle")
        subtitle.setWordWrap(True)
        subtitle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box, 1)
        self.current_badge = QLabel("착용 중")
        self.current_badge.setObjectName("wardrobeBadge")
        self.current_badge.setAccessibleName("지금 션이 착용 중인 옷")
        header.addWidget(self.current_badge, 0, Qt.AlignmentFlag.AlignTop)
        self.body_layout.addLayout(header)

        # Hero stage: the big preview and the current look's name/description.
        hero = QFrame()
        hero.setObjectName("wardrobeHero")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(12, 12, 12, 12)
        hero_layout.setSpacing(12)
        self._hero_layout = hero_layout
        self.preview = QLabel()
        self.preview.setObjectName("wardrobePreview")
        self.preview.setFixedSize(PREVIEW_SIZE, PREVIEW_SIZE)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setAccessibleName("선택한 꾸미기 미리보기")
        hero_layout.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignCenter)
        right = QVBoxLayout()
        right.setSpacing(4)
        eyebrow = QLabel("지금 입은 모습")
        eyebrow.setObjectName("wardrobeEyebrow")
        self.look_name = QLabel()
        self.look_name.setObjectName("wardrobeLookName")
        self.look_name.setWordWrap(True)
        self.look_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.look_description = QLabel()
        self.look_description.setObjectName("wardrobeLookDescription")
        self.look_description.setWordWrap(True)
        self.look_description.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        hint = QLabel("옷을 고르면 션에게 바로 적용돼요.\n"
                      "가져온 외형이나 일부 자세에서는 옷이 가려질 수 있어요.")
        hint.setObjectName("wardrobeHint")
        hint.setWordWrap(True)
        hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        right.addWidget(eyebrow)
        right.addWidget(self.look_name)
        right.addWidget(self.look_description)
        right.addStretch(1)
        right.addWidget(hint)
        hero_layout.addLayout(right, 1)
        self.body_layout.addWidget(hero)

        # Motion studio.
        motion_card = QFrame()
        motion_card.setObjectName("wardrobeMotion")
        motion_layout = QVBoxLayout(motion_card)
        motion_layout.setContentsMargins(12, 10, 12, 10)
        motion_layout.setSpacing(6)
        motion_top = QHBoxLayout()
        motion_title = QLabel("움직임 미리보기")
        motion_title.setObjectName("wardrobeSectionTitle")
        self.preview_count = QLabel()
        self.preview_count.setObjectName("wardrobeCount")
        self.preview_count.setAccessibleName("미리보기 프레임 위치")
        motion_top.addWidget(motion_title)
        motion_top.addStretch(1)
        motion_top.addWidget(self.preview_count)
        motion_layout.addLayout(motion_top)
        motion_row = QHBoxLayout()
        motion_row.setSpacing(6)
        self.motion_combo = QComboBox()
        self.motion_combo.setAccessibleName("미리 볼 움직임")
        self.motion_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.motion_combo.setMinimumContentsLength(6)
        self.motion_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        motion_row.addWidget(self.motion_combo, 1)
        motion_layout.addLayout(motion_row)
        preview_line = QHBoxLayout()
        preview_line.setSpacing(6)
        self.preview_play = QPushButton("재생")
        self.preview_play.setAccessibleName("움직임 미리보기 재생")
        self.preview_play.setAccessibleDescription("선택한 움직임을 반복해서 미리 봅니다.")
        self.preview_play.setToolTip("움직임을 반복해서 미리 봐요.")
        self.preview_play.ensurePolished()
        self.preview_play.setText("일시정지")
        self.preview_play.setMinimumWidth(self.preview_play.sizeHint().width())
        self.preview_play.setText("재생")
        self.preview_play.clicked.connect(self._toggle_preview)
        preview_line.addWidget(self.preview_play)
        self.preview_flip = QCheckBox("좌우 반전")
        self.preview_flip.setAccessibleName("미리보기 좌우 반전")
        self.preview_flip.setToolTip("미리보기만 반전하며 실제 션의 움직임은 바꾸지 않아요.")
        self.preview_flip.toggled.connect(self._refresh_preview)
        preview_line.addWidget(self.preview_flip)
        preview_line.addStretch(1)
        motion_layout.addLayout(preview_line)
        self.preview_slider = QSlider(Qt.Orientation.Horizontal)
        self.preview_slider.setAccessibleName("미리보기 프레임 선택")
        self.preview_slider.setTracking(True)
        self.preview_slider.valueChanged.connect(self._refresh_preview)
        motion_layout.addWidget(self.preview_slider)
        self.repeat_hint = QLabel("미리보기는 반복 재생돼요.")
        self.repeat_hint.setObjectName("wardrobeHint")
        self.repeat_hint.setWordWrap(True)
        self.repeat_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        motion_layout.addWidget(self.repeat_hint)
        self.body_layout.addWidget(motion_card)

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._advance_preview)
        self._preview_playing = False
        self._reduced_motion = False
        self._fill_motions()
        self.motion_combo.currentIndexChanged.connect(self._motion_changed)

        # Collection header and wrapping category chips.
        collection_header = QHBoxLayout()
        collection_title = QLabel("스타일 컬렉션")
        collection_title.setObjectName("wardrobeSectionTitle")
        self.collection_count = QLabel()
        self.collection_count.setObjectName("wardrobeHint")
        collection_header.addWidget(collection_title)
        collection_header.addStretch(1)
        collection_header.addWidget(self.collection_count)
        self.body_layout.addLayout(collection_header)
        self.filter_widget = QWidget()
        self.filter_flow = _FlowLayout(self.filter_widget, 6, 6)
        self.filter_group = QButtonGroup(self)
        self.filter_group.setExclusive(True)
        self.filter_buttons = {}
        counts = {key: sum(1 for name in CHOICES if _OUTFIT_GROUP.get(name) == key)
                  for key, _label in _GROUPS}
        for key, label in _GROUPS:
            count = len(CHOICES) if key == "all" else counts[key]
            chip = FilterChip(f"{label} {count}", key)
            chip.setObjectName("wardrobeChip")
            chip.setCheckable(True)
            chip.setAccessibleName(f"{label} 옷만 보기")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.navigate = self._move_filter_focus
            chip.clicked.connect(lambda checked, group=key: self._set_filter(group)
                                 if checked else None)
            self.filter_group.addButton(chip)
            self.filter_buttons[key] = chip
            self.filter_flow.addWidget(chip)
        self.filter_buttons["all"].setChecked(True)
        self.filter_widget.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.body_layout.addWidget(self.filter_widget)

        # Outfit cards: actual dressed idle-frame thumbnails, flowing with width.
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = {}
        self.grid_widget = QWidget()
        self.card_flow = _FlowLayout(self.grid_widget, 8, 8)
        for name in _DISPLAY_ORDER:
            label, description = CHOICES[name]
            group_label = dict(_GROUPS)[_OUTFIT_GROUP.get(name, "base")]
            card = OutfitCard(name, label, group_label, description,
                              _outfit_thumbnail(pet, name))
            card.navigate = self._move_card_focus
            self.group.addButton(card)
            card.setChecked(name == pet.wardrobe_choice)
            card.toggled.connect(lambda checked, key=name: self._select(key)
                                 if checked else None)
            self.buttons[name] = card
            self.card_flow.addWidget(card)
        self.body_layout.addWidget(self.grid_widget)
        self._filter = "all"
        self._update_collection_count()

        # Hidden compatibility control for existing callers and saved workflows.
        self.choice_combo = QComboBox(body)
        self.choice_combo.setAccessibleName("입힐 옷 빠른 선택")
        for name in _DISPLAY_ORDER:
            self.choice_combo.addItem(CHOICES[name][0], name)
        self.choice_combo.setCurrentIndex(max(0, self.choice_combo.findData(pet.wardrobe_choice)))
        self.choice_combo.setVisible(False)
        self.choice_combo.currentIndexChanged.connect(self._choose_from_combo)

        # Appearance packs are secondary, so they sit below the look cards.
        pack_card = QFrame()
        pack_card.setObjectName("wardrobePack")
        pack_layout = QVBoxLayout(pack_card)
        pack_layout.setContentsMargins(12, 10, 12, 10)
        pack_layout.setSpacing(6)
        pack_title = QLabel("외형 팩")
        pack_title.setObjectName("wardrobeSectionTitle")
        pack_layout.addWidget(pack_title)
        pack_line = QHBoxLayout()
        pack_line.setSpacing(6)
        self.pack_combo = QComboBox()
        self.pack_combo.setAccessibleName("적용할 외형 팩")
        self.pack_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.pack_combo.setMinimumContentsLength(6)
        self.pack_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        pack_line.addWidget(self.pack_combo, 1)
        self.add_pack = QPushButton("가져오기")
        self.add_pack.setAccessibleName("로컬 외형 팩 가져오기")
        self.add_pack.setToolTip("외형 팩 폴더를 골라 가져옵니다. 원본 파일은 그대로 보관돼요.")
        self.add_pack.clicked.connect(self._choose_pack_folder)
        pack_line.addWidget(self.add_pack)
        pack_layout.addLayout(pack_line)
        self.pack_status = QLabel(pet.wardrobe_pack_error or
                                  "로컬 외형 팩을 가져와 션의 모습을 바꿀 수 있어요.")
        self.pack_status.setWordWrap(True)
        self.pack_status.setObjectName("wardrobeHint")
        self.pack_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        pack_layout.addWidget(self.pack_status)
        self.body_layout.addWidget(pack_card)
        self._picker = None
        self._fill_packs()
        self.pack_combo.currentIndexChanged.connect(self._select_pack)

        self.body_layout.addStretch(1)
        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer_hint = QLabel("모든 변경은 바로 적용되고 원본 파일은 바뀌지 않아요.")
        footer_hint.setObjectName("wardrobeHint")
        footer_hint.setWordWrap(True)
        footer_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer.addWidget(footer_hint, 1)
        self.close_button = QPushButton("닫기")
        self.close_button.setProperty("variant", "primary")
        self.close_button.setAccessibleName("션 옷장 닫기")
        self.close_button.clicked.connect(self.close)
        footer.addWidget(self.close_button)
        self.body_layout.addLayout(footer)

        order = [*self.filter_buttons.values(), self.motion_combo, self.preview_play,
                 self.preview_flip, self.preview_slider, *self.buttons.values(),
                 self.pack_combo, self.add_pack, self.close_button]
        for previous, following in zip(order, order[1:]):
            QWidget.setTabOrder(previous, following)
        self._update_look_details(pet.wardrobe_choice)
        self._refresh_preview()

    def _update_collection_count(self):
        visible = sum(1 for name in _DISPLAY_ORDER
                      if self._filter == "all" or _OUTFIT_GROUP.get(name) == self._filter)
        label = dict(_GROUPS).get(self._filter, "전체")
        self.collection_count.setText(f"{label} {visible}가지")

    def _set_filter(self, group):
        if group not in self.filter_buttons:
            return
        self._filter = group
        for name, card in self.buttons.items():
            card.setVisible(group == "all" or _OUTFIT_GROUP.get(name) == group)
        self._update_collection_count()
        self.card_flow.invalidate()
        self.grid_widget.updateGeometry()
        if self.grid_widget.layout() is not None:
            self.grid_widget.layout().activate()

    def _move_filter_focus(self, group, key):
        keys = [name for name, _label in _GROUPS]
        if group not in keys:
            return False
        step = -1 if key in (Qt.Key.Key_Left, Qt.Key.Key_Up) else 1
        target = keys[(keys.index(group) + step) % len(keys)]
        button = self.filter_buttons[target]
        button.setChecked(True)
        button.setFocus(Qt.FocusReason.TabFocusReason)
        self._set_filter(target)
        return True

    def _move_card_focus(self, choice, key):
        visible = [name for name in _DISPLAY_ORDER if not self.buttons[name].isHidden()]
        if not visible:
            return False
        step = -1 if key in (Qt.Key.Key_Left, Qt.Key.Key_Up) else 1
        index = visible.index(choice) if choice in visible else 0
        target = visible[(index + step) % len(visible)]
        card = self.buttons[target]
        card.setFocus(Qt.FocusReason.TabFocusReason)
        card.setChecked(True)
        return True

    def _update_look_details(self, choice):
        label, description = CHOICES.get(choice, CHOICES["original"])
        self.look_name.setText(label)
        self.look_description.setText(description)
        self.look_name.setAccessibleName(f"현재 옷: {label}")

    def _refresh_card_thumbnails(self):
        for name, card in self.buttons.items():
            card.set_thumbnail(_outfit_thumbnail(self.pet, name))
        self.grid_widget.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        direction = (QBoxLayout.Direction.TopToBottom if self.width() < 500
                     else QBoxLayout.Direction.LeftToRight)
        if self._hero_layout.direction() != direction:
            self._hero_layout.setDirection(direction)

    def _fit_to_work_area(self):
        geo = self.pet.sprite_rect_global()
        screen = QGuiApplication.screenAt(geo.center()) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        self._fit_to_bounds(screen.availableGeometry())

    def _fit_to_bounds(self, bounds):
        """Account for native frame margins, including negative monitor origins."""
        if bounds.isEmpty():
            return
        frame = self.frameGeometry()
        extra_width = max(0, frame.width() - self.width())
        extra_height = max(0, frame.height() - self.height())
        available_width = max(1, bounds.width() - extra_width - 8)
        available_height = max(1, bounds.height() - extra_height - 8)
        self.setMinimumSize(min(350, available_width), min(300, available_height))
        self.resize(min(self.width(), available_width), min(self.height(), available_height))
        frame = self.frameGeometry()
        self.move(max(bounds.left() + 4, min(frame.x(), bounds.right() + 1 - frame.width() - 4)),
                  max(bounds.top() + 4, min(frame.y(), bounds.bottom() + 1 - frame.height() - 4)))

    def show_near_pet(self) -> None:
        self.show()
        self._fit_to_work_area()
        self.raise_()
        self.activateWindow()

    def showEvent(self, event):
        super().showEvent(event)
        self._fit_to_work_area()
        QTimer.singleShot(0, self, self._fit_to_work_area)
        self.buttons[self.pet.wardrobe_choice].setFocus(Qt.FocusReason.OtherFocusReason)

    def _select(self, choice):
        if choice not in CHOICES:
            return
        self.pet.set_wardrobe_choice(choice)
        with QSignalBlocker(self.choice_combo):
            self.choice_combo.setCurrentIndex(max(0, self.choice_combo.findData(choice)))
        self._update_look_details(choice)
        self._refresh_preview()

    def _choose_from_combo(self):
        choice = self.choice_combo.currentData()
        if choice in self.buttons:
            self.buttons[choice].setChecked(True)

    def _preview_meta(self):
        source = self.pet.sprites.states.get(self.motion_combo.currentData()) or {}
        return source.get("playback", source)

    def _refresh_preview(self):
        meta = self._preview_meta()
        if not meta or not meta.get("frames"):
            self.preview.clear()
            self.preview_count.setText("0 / 0")
            self.preview_count.setAccessibleName("미리보기 프레임이 없어요")
            return
        frames = meta["frames"]
        index = min(self.preview_slider.value(), len(frames) - 1)
        preview = self.pet._frame_pm(index, self.motion_combo.currentData(),
                                     self.preview_flip.isChecked())
        if offset := meta.get("render_offset_y", 0):
            canvas = QPixmap(preview.size())
            canvas.fill(Qt.GlobalColor.transparent)
            painter = QPainter(canvas)
            painter.drawPixmap(0, offset, preview)
            painter.end()
            preview = canvas
        self.preview.setPixmap(preview.scaled(PREVIEW_SIZE, PREVIEW_SIZE,
                                              Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))
        self.preview_count.setText(f"{index + 1} / {len(frames)}")
        self.preview_count.setAccessibleName(f"미리보기 프레임 {index + 1} / {len(frames)}")

    def _fill_motions(self):
        previous = self.motion_combo.currentData()
        with QSignalBlocker(self.motion_combo):
            self.motion_combo.clear()
            for state, name in _MOTION_NAMES.items():
                meta = self.pet.sprites.states.get(state)
                if meta and meta.get("frames"):
                    self.motion_combo.addItem(name, state)
            selected = self.motion_combo.findData(previous)
            self.motion_combo.setCurrentIndex(selected if selected >= 0 else 0)
        self._motion_changed()

    def _motion_changed(self):
        meta = self._preview_meta()
        count = len(meta.get("frames", ()))
        self.preview_count.setMinimumWidth(
            self.preview_count.fontMetrics().horizontalAdvance(f"{count} / {count}"))
        with QSignalBlocker(self.preview_slider):
            self.preview_slider.setRange(0, max(0, count - 1))
            self.preview_slider.setValue(0)
        self.preview_slider.setEnabled(count > 1)
        self.preview_play.setEnabled(count > 1 and not self._reduced_motion)
        self._refresh_preview()
        if self._preview_playing:
            self._schedule_preview()

    def _toggle_preview(self):
        if self._reduced_motion:
            return
        self._preview_playing = not self._preview_playing
        self.preview_play.setText("일시정지" if self._preview_playing else "재생")
        self.preview_play.setAccessibleName("움직임 미리보기 일시정지" if self._preview_playing
                                            else "움직임 미리보기 재생")
        if self._preview_playing:
            self._schedule_preview()
        else:
            self._preview_timer.stop()

    def _schedule_preview(self):
        meta = self._preview_meta()
        durations = meta.get("durations") or []
        index = self.preview_slider.value()
        duration = durations[index % len(durations)] if durations else 150
        self._preview_timer.start(max(20, int(duration)))

    def _advance_preview(self):
        if not self._preview_playing:
            return
        self.preview_slider.setValue((self.preview_slider.value() + 1) % (self.preview_slider.maximum() + 1))
        self._schedule_preview()

    def _stop_preview(self):
        self._preview_timer.stop()
        self._preview_playing = False
        self.preview_play.setText("재생")
        self.preview_play.setAccessibleName("움직임 미리보기 재생")

    def set_reduced_motion(self, enabled: bool):
        self._reduced_motion = enabled
        if enabled:
            self._stop_preview()
        self.preview_play.setEnabled(self.preview_slider.maximum() > 0 and not enabled)
        self.preview_play.setToolTip(
            "동작 줄이기 적용 중 · 프레임을 직접 선택해 보세요."
            if enabled else "움직임을 반복해서 미리 봐요.")
        self.preview_play.setAccessibleDescription(
            self.preview_play.toolTip() if enabled else "선택한 움직임을 반복해서 미리 봅니다.")
        self.repeat_hint.setText(self.preview_play.toolTip() if enabled
                                 else "미리보기는 반복 재생돼요.")

    def hideEvent(self, event):
        self._stop_preview()
        super().hideEvent(event)

    def closeEvent(self, event):
        self._stop_preview()
        super().closeEvent(event)

    def _fill_packs(self):
        with QSignalBlocker(self.pack_combo):
            self.pack_combo.clear()
            self.pack_combo.addItem("기본 외형", "original")
            root = pack_root()
            if root.is_dir():
                for folder in sorted(root.iterdir(), key=lambda p: p.name):
                    if folder.is_dir() and re.fullmatch(r"pack-[0-9a-f]{32}", folder.name):
                        self.pack_combo.addItem("가져온 외형 " + folder.name[-6:], folder.name)
            index = self.pack_combo.findData(self.pet.wardrobe_pack)
            self.pack_combo.setCurrentIndex(max(0, index))

    def _select_pack(self):
        name = self.pack_combo.currentData()
        if not name:
            return
        try:
            self.pet.set_wardrobe_pack(name)
        except (ValueError, OSError) as exc:
            self.pack_status.setText(str(exc))
            with QSignalBlocker(self.pack_combo):
                self.pack_combo.setCurrentIndex(max(0, self.pack_combo.findData(self.pet.wardrobe_pack)))
            return
        self.pack_status.setText("선택한 외형을 적용했어요. 원본 파일은 그대로 보관돼요.")
        self._fill_motions()
        self._refresh_card_thumbnails()

    def _choose_pack_folder(self):
        if self._picker is not None:
            self._picker.raise_()
            return
        picker = QFileDialog(self, "가져올 외형 팩 폴더 선택")
        picker.setFileMode(QFileDialog.FileMode.Directory)
        picker.setOption(QFileDialog.Option.ShowDirsOnly, True)
        picker.fileSelected.connect(self._import_pack)
        picker.finished.connect(lambda _: setattr(self, "_picker", None))
        self._picker = picker
        picker.open()

    def _import_pack(self, folder):
        from wardrobe_packs import import_sprite_pack
        try:
            result = import_sprite_pack(Path(folder), pack_root())
            self.pet.set_wardrobe_pack(result.name)
        except (ValueError, OSError) as exc:
            self.pack_status.setText("가져오지 못했어요: " + str(exc))
            return
        self._fill_packs()
        self.pack_status.setText("외형 팩을 가져와 적용했어요. 기존 파일은 그대로 보관돼요.")
        self._fill_motions()
        self._refresh_card_thumbnails()
