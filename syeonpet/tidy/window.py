"""바탕화면 정리 창 — 미리보기, 규칙, 실행과 되돌리기.

The window never moves files itself: it asks :class:`TidyAgent` for a preview,
lets the user uncheck what should stay, and hands the accepted plan back so the
pet can carry the files away.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

from syeonpet.tidy import core
from syeonpet.ui import theme


def _short(text: str, limit: int = 40) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


class TidyWindow(QWidget):
    """Modeless preview of the next tidy run with the rules that shape it."""

    def __init__(self, agent):
        super().__init__()
        self.agent = agent
        self._plan: core.TidyPlan | None = None
        self._busy = False
        self.setWindowTitle("바탕화면 정리")
        self.setObjectName("tidy")
        self.resize(470, 580)
        self.setMinimumSize(380, 440)
        self.setStyleSheet(
            theme.qss_window("QWidget#tidy, QWidget#tidyBody", "10pt")
            + theme.qss_actions("QWidget#tidy")
            + theme.qss_controls("QWidget#tidy")
            + theme.qss_fields("QWidget#tidy")
            + f"QLabel#title {{ font-size: 17pt; font-weight: bold; }}"
            + f"QLabel#hint {{ color: {theme.css('muted')}; }}"
            + f"QSpinBox {{ background-color: {theme.css('field')}; color: {theme.css('ink')};"
            + f" border: 1px solid {theme.css('line_strong')}; border-radius: 6px; padding: 3px 4px; }}"
            + f"QPushButton#tidyStart {{ font-weight: bold; }}"
        )
        self._build()
        agent.changed.connect(self._on_agent_changed)
        agent.finished.connect(self._on_finished)

    # --- layout --------------------------------------------------------------
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(7)

        title = QLabel("바탕화면 정리")
        title.setObjectName("title")
        outer.addWidget(title)

        hint = QLabel("바탕화면이 어질러지면 션이 파일을 정리함으로 옮겨요.\n"
                      "바로가기·폴더·숨김 파일과 방금 만든 파일은 그대로 둬요.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.hint = hint
        outer.addWidget(hint)

        self.summary = QLabel("바탕화면을 살펴보는 중이에요…")
        self.summary.setWordWrap(True)
        self.summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        outer.addWidget(self.summary)

        self.list = QListWidget()
        self.list.setAccessibleName("정리할 파일 목록")
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.list.setMinimumHeight(140)
        outer.addWidget(self.list, 1)

        self.skip_summary = QLabel("")
        self.skip_summary.setObjectName("hint")
        self.skip_summary.setWordWrap(True)
        self.skip_summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        outer.addWidget(self.skip_summary)

        keep_row = QHBoxLayout()
        keep_row.setSpacing(6)
        keep_row.addWidget(self._button("선택한 파일은 두기", self._keep_selected,
                                        "지금 고른 파일을 앞으로 정리하지 않아요.", variant="chip"))
        keep_row.addWidget(self._button("정리 안 함 목록 지우기", self._clear_exclusions,
                                        "직접 지정한 예외 목록을 비워요.", variant="ghost"))
        keep_row.addStretch(1)
        outer.addLayout(keep_row)

        self.excludes = QLabel("")
        self.excludes.setObjectName("hint")
        self.excludes.setWordWrap(True)
        self.excludes.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        outer.addWidget(self.excludes)

        entry_row = QHBoxLayout()
        entry_row.setSpacing(6)
        self.exclude_input = QLineEdit()
        self.exclude_input.setPlaceholderText("정리하지 않을 이름이나 무늬  예: 보고서*, 급한 메모.docx")
        self.exclude_input.setAccessibleName("정리하지 않을 파일 이름")
        self.exclude_input.returnPressed.connect(self._add_exclusions)
        entry_row.addWidget(self.exclude_input, 1)
        entry_row.addWidget(self._button("추가", self._add_exclusions, "예외 목록에 더해요.", variant="chip"))
        outer.addLayout(entry_row)

        options = QHBoxLayout()
        options.setSpacing(10)
        self.auto_box = QCheckBox("자동 정리")
        self.auto_box.setToolTip("조용할 때 바탕화면을 살펴보고 스스로 정리해요.")
        self.auto_box.toggled.connect(self._apply_options)
        options.addWidget(self.auto_box)
        self.threshold = QSpinBox()
        self.threshold.setRange(3, 100)
        self.threshold.setSuffix("개 넘으면")
        self.threshold.setAccessibleName("자동 정리 기준 파일 수")
        self.threshold.setToolTip("바탕화면에 옮길 파일이 이보다 많을 때만 자동으로 정리해요.")
        self.threshold.valueChanged.connect(self._apply_options)
        options.addWidget(self.threshold)
        options.addStretch(1)
        outer.addLayout(options)

        options2 = QHBoxLayout()
        options2.setSpacing(10)
        self.keep_shortcuts = QCheckBox("바로가기 그대로")
        self.keep_shortcuts.setToolTip("바탕화면의 바로가기는 옮기지 않아요.")
        self.keep_shortcuts.toggled.connect(self._apply_options)
        options2.addWidget(self.keep_shortcuts)
        self.by_kind = QCheckBox("종류별 폴더로 나누기")
        self.by_kind.setToolTip("사진·문서·압축처럼 종류별 폴더에 넣어요.")
        self.by_kind.toggled.connect(self._apply_options)
        options2.addWidget(self.by_kind)
        options2.addStretch(1)
        outer.addLayout(options2)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        outer.addWidget(self.status)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.refresh_button = self._button("새로 고침", self.refresh, "바탕화면을 다시 살펴봐요.")
        actions.addWidget(self.refresh_button)
        self.undo_button = self._button("되돌리기", self._undo, "방금 옮긴 파일을 원래 자리로 돌려놔요.")
        actions.addWidget(self.undo_button)
        actions.addStretch(1)
        self.open_button = self._button("정리함 열기", self._open_root, "정리함 폴더를 열어요.", variant="ghost")
        actions.addWidget(self.open_button)
        self.start_button = self._button("정리 시작", self._start, "션이 파일을 정리함에 담아요.", variant="primary")
        self.start_button.setObjectName("tidyStart")
        actions.addWidget(self.start_button)
        outer.addLayout(actions)

    def _button(self, text: str, slot, tooltip: str = "", *, variant: str = "") -> QPushButton:
        button = QPushButton(text)
        if variant:
            button.setProperty("variant", variant)
        if tooltip:
            button.setToolTip(tooltip)
        button.clicked.connect(lambda _checked=False: slot())
        return button

    # --- data ----------------------------------------------------------------
    def refresh(self) -> None:
        self._sync_options()
        self.hint.setText(f"바탕화면이 어질러지면 션이 파일을 ‘{self.agent.rules.folder_name}’으로 옮겨요.\n"
                          "바로가기·폴더·숨김 파일과 방금 만든 파일은 그대로 둬요.")
        if self.agent.running:
            self._set_busy(True)
            return
        plan = self.agent.preview()
        self._plan = plan
        self.list.clear()
        if plan is None:
            self.summary.setText("바탕화면을 찾지 못했어요.")
            self.skip_summary.setText("")
            self.summary.setProperty("role", "alert")
            self._restyle(self.summary)
            self.start_button.setEnabled(False)
            self.undo_button.setEnabled(False)
            return
        self.summary.setProperty("role", "")
        self._restyle(self.summary)
        if not plan.moves:
            self.summary.setText(f"바탕화면 파일 {plan.file_count}개 · 지금은 정리할 파일이 없어요 🌱")
        else:
            self.summary.setText(f"바탕화면 파일 {plan.file_count}개 · 옮길 파일 {plan.move_count}개")
        for move in plan.moves:
            item = QListWidgetItem(f"{_short(move.name)}   ·   {move.category}")
            item.setToolTip(f"{move.source.name}\n→ {move.destination}")
            item.setData(Qt.ItemDataRole.UserRole, str(move.source))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.list.addItem(item)
        reasons = plan.skip_reasons()
        if reasons:
            parts = [f"{reason} {count}개" for reason, count in reasons.items()]
            self.skip_summary.setText("그대로 두는 파일: " + " · ".join(parts))
        else:
            self.skip_summary.setText("")
        self._show_exclusions()
        self.undo_button.setEnabled(self.agent.latest_journal() is not None)
        self.start_button.setEnabled(bool(plan.moves) and not self._busy)
        if not self._busy and not self.status.text():
            self.status.setText("‘정리 시작’을 누르면 션이 파일을 옮겨요." if plan.moves
                                else "정리할 파일이 생기면 알려드릴게요.")

    def _sync_options(self) -> None:
        rules = self.agent.rules
        with QSignalBlocker(self.auto_box), QSignalBlocker(self.threshold), \
                QSignalBlocker(self.keep_shortcuts), QSignalBlocker(self.by_kind):
            self.auto_box.setChecked(rules.auto_enabled)
            self.threshold.setValue(rules.clutter_threshold)
            self.keep_shortcuts.setChecked(rules.keep_shortcuts)
            self.by_kind.setChecked(rules.organize_by_kind)

    def _show_exclusions(self) -> None:
        rules = self.agent.rules
        entries = [*rules.exclude_names, *rules.exclude_globs,
                   *(f"*{suffix}" for suffix in rules.exclude_extensions)]
        self.excludes.setText("정리하지 않기로 한 파일: " + ", ".join(entries) if entries
                              else "정리하지 않기로 한 파일: 없음")

    # --- actions -------------------------------------------------------------
    def _apply_options(self, *_args) -> None:
        if self._busy:
            return
        self.agent.update_rules(
            auto_enabled=self.auto_box.isChecked(),
            clutter_threshold=self.threshold.value(),
            keep_shortcuts=self.keep_shortcuts.isChecked(),
            organize_by_kind=self.by_kind.isChecked(),
        )
        self.status.setText("")
        self.refresh()

    def _checked_sources(self) -> list[Path]:
        return [Path(str(self.list.item(index).data(Qt.ItemDataRole.UserRole)))
                for index in range(self.list.count())
                if self.list.item(index).checkState() == Qt.CheckState.Checked]

    def _start(self) -> None:
        if self._busy or self._plan is None:
            return
        checked = set(self._checked_sources())
        desktop = self.agent.desktop()
        if desktop is None:
            self.status.setText("바탕화면을 찾지 못했어요.")
            return
        excluded = [move.source for move in self._plan.moves if move.source not in checked]
        plan = core.build_plan(desktop, self.agent.rules, extra_excludes=excluded)
        if not plan.moves:
            self.status.setText("지금 옮길 파일이 없어요. 다음에 다시 살펴볼게요.")
            self.refresh()
            return
        if not self.agent.start_plan(plan, auto=False):
            self.status.setText("지금은 정리를 시작할 수 없어요. 잠시 뒤 다시 눌러 주세요.")
            return
        self._set_busy(True)
        self.status.setText("션이 파일을 옮기고 있어요…")

    def _keep_selected(self) -> None:
        names = []
        for item in self.list.selectedItems():
            path = Path(str(item.data(Qt.ItemDataRole.UserRole)))
            names.append(path.name)
        if not names:
            self.status.setText("목록에서 먼저 파일을 골라 주세요.")
            return
        rules = self.agent.rules
        keep = list(rules.exclude_names)
        keep.extend(name for name in names if name not in keep)
        self.agent.update_rules(exclude_names=keep)
        self.status.setText(f"{len(names)}개를 ‘정리하지 않기로 한 파일’에 더했어요.")
        self.refresh()

    def _add_exclusions(self) -> None:
        text = self.exclude_input.text().strip()
        if not text:
            return
        names = list(self.agent.rules.exclude_names)
        globs = list(self.agent.rules.exclude_globs)
        for token in [part.strip() for part in text.replace(";", ",").split(",") if part.strip()]:
            if any(ch in token for ch in "*?["):
                if token not in globs:
                    globs.append(token)
            elif token not in names:
                names.append(token)
        self.exclude_input.clear()
        self.agent.update_rules(exclude_names=names, exclude_globs=globs)
        self.status.setText("정리하지 않을 파일을 기억했어요.")
        self.refresh()

    def _clear_exclusions(self) -> None:
        if not (self.agent.rules.exclude_names or self.agent.rules.exclude_globs):
            self.status.setText("지운 예외 목록이 없어요.")
            return
        self.agent.update_rules(exclude_names=[], exclude_globs=[])
        self.status.setText("예외 목록을 비웠어요.")
        self.refresh()

    def _undo(self) -> None:
        if self._busy:
            return
        result = self.agent.undo()
        if result.journal is None:
            self.status.setText("되돌릴 정리 기록이 없어요.")
        elif result.restored:
            note = f"{result.restored}개를 원래 자리로 되돌렸어요."
            if result.blocked:
                note += f" {result.blocked}개는 같은 이름이 있어 두었어요."
            self.status.setText(note)
        else:
            self.status.setText("되돌릴 파일이 남아 있지 않아요.")
        self.refresh()

    def _open_root(self) -> None:
        root = self.agent.tidy_root()
        if root is None:
            self.status.setText("바탕화면을 찾지 못했어요.")
            return
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError:
            self.status.setText("정리함 폴더를 열지 못했어요.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(root)))

    # --- state ---------------------------------------------------------------
    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for widget in (self.start_button, self.refresh_button, self.undo_button,
                       self.auto_box, self.threshold, self.keep_shortcuts, self.by_kind):
            widget.setEnabled(not busy)
        if busy:
            self.status.setText("션의 정리를 기다리는 중이에요…")

    def _on_agent_changed(self) -> None:
        if self.agent.running:
            self._set_busy(True)
        elif self._busy:
            self._set_busy(False)
            self.refresh()

    def _on_finished(self, result) -> None:
        self._set_busy(False)
        if result is None:
            self.refresh()
            return
        if result.failed:
            self.status.setText(f"{result.moved}개를 옮겼어요. {result.failed}개는 사용 중이라 그대로 뒀어요.")
        elif result.cancelled:
            self.status.setText(f"{result.moved}개를 옮긴 뒤 멈췄어요.")
        else:
            self.status.setText(f"{result.moved}개를 정리함에 담았어요. 되돌리기로 취소할 수 있어요.")
        self.refresh()

    def _restyle(self, widget: QWidget) -> None:
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    # --- window --------------------------------------------------------------
    def show_near_pet(self) -> None:
        self.status.setText("")
        self.refresh()
        self.show()
        self._fit_to_work_area()
        self.raise_()
        self.activateWindow()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self._fit_to_work_area()

    def _fit_to_work_area(self) -> None:
        pet = getattr(self.agent, "pet", None)
        screen = pet.screen() if isinstance(pet, QWidget) else None
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        bounds = screen.availableGeometry()
        self.setMaximumSize(bounds.width(), bounds.height())
        if isinstance(pet, QWidget):
            self.move(pet.x() + pet.width() + 12, pet.y() - 40)
        frame = self.frameGeometry()
        self.move(max(bounds.left() + 4, min(frame.x(), bounds.right() + 1 - frame.width() - 4)),
                  max(bounds.top() + 4, min(frame.y(), bounds.bottom() + 1 - frame.height() - 4)))
