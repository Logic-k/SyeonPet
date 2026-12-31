"""Accessible token setup for the private GitHub update repository."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QVBoxLayout)

from version import PRIVATE_UPDATE_OWNER, PRIVATE_UPDATE_REPO
import private_update


class PrivateUpdateTokenDialog(QDialog):
    """Masked token entry; saving delegates to Windows DPAPI storage."""

    def __init__(self, parent=None, *, token_loader=None, token_saver=None,
                 token_clearer=None):
        super().__init__(parent)
        self._load_token = token_loader or private_update.load_token
        self._save_token = token_saver or private_update.save_token
        self._clear_token = token_clearer or private_update.clear_token
        self.setWindowTitle("비공개 업데이트 연결")
        self.setModal(True)
        self.setMinimumWidth(500)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(12)
        title = QLabel("비공개 자동 업데이트 연결")
        title.setStyleSheet("font-size: 15px; font-weight: 600; color: #2f3e34;")
        root.addWidget(title)
        repo = f"{PRIVATE_UPDATE_OWNER}/{PRIVATE_UPDATE_REPO}"
        info = QLabel(
            f"비공개 GitHub 저장소 {repo}의 서명된 새 버전을 확인합니다.\n"
            "저장소 읽기 권한이 있는 GitHub 개인 액세스 토큰을 입력해 주세요.\n"
            "토큰은 Windows DPAPI로 암호화해 이 PC의 현재 사용자에게만 저장하며, "
            "앱 화면·로그·업데이트 파일에는 기록하지 않습니다.")
        info.setWordWrap(True)
        info.setAccessibleName("비공개 업데이트 연결 안내")
        root.addWidget(info)

        self.existing_label = QLabel("저장된 토큰이 있어요. 새 토큰으로 바꾸려면 아래에 새 값을 입력하세요.")
        self.existing_label.setWordWrap(True)
        self.existing_label.setVisible(False)
        root.addWidget(self.existing_label)

        self.token_field = QLineEdit(self)
        self.token_field.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_field.setMaxLength(512)
        self.token_field.setPlaceholderText("GitHub 개인 액세스 토큰 (화면에 표시되지 않음)")
        self.token_field.setAccessibleName("비공개 업데이트 GitHub 토큰")
        self.token_field.setAccessibleDescription("비공개 저장소 읽기 권한이 있는 개인 액세스 토큰")
        root.addWidget(self.token_field)

        self.error_label = QLabel(self)
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("color: #9a4a42;")
        self.error_label.setAccessibleName("비공개 업데이트 입력 오류")
        self.error_label.hide()
        root.addWidget(self.error_label)

        row = QHBoxLayout()
        self.remove_button = QPushButton("저장된 토큰 삭제", self)
        self.remove_button.setAutoDefault(False)
        self.remove_button.clicked.connect(self._remove_saved_token)
        row.addWidget(self.remove_button)
        row.addStretch(1)
        self.cancel_button = QPushButton("취소", self)
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.clicked.connect(self.reject)
        row.addWidget(self.cancel_button)
        self.save_button = QPushButton("저장하고 업데이트 확인", self)
        self.save_button.setDefault(True)
        self.save_button.setAutoDefault(True)
        self.save_button.clicked.connect(self._save_new_token)
        row.addWidget(self.save_button)
        root.addLayout(row)

        self._has_saved_token = False
        try:
            self._has_saved_token = self._load_token() is not None
        except ValueError:
            self._has_saved_token = False
            self._show_message(
                "저장된 토큰을 읽지 못했어요. 새 토큰을 입력하거나 저장된 토큰을 삭제해 주세요.",
                error=True)
        self.existing_label.setVisible(self._has_saved_token)
        # Removing the encrypted blob never requires decrypting it, so keep
        # this recovery action available even when reading the token failed.
        self.remove_button.setVisible(True)
        self.token_field.setFocus(Qt.FocusReason.OtherFocusReason)

    def _show_message(self, text: str, *, error: bool) -> None:
        self.error_label.setText(text)
        self.error_label.setStyleSheet("color: #9a4a42;" if error else "color: #3a664c;")
        self.error_label.setAccessibleDescription(text)
        self.error_label.show()

    def _save_new_token(self) -> None:
        try:
            self._save_token(self.token_field.text())
        except ValueError as exc:
            self._show_message(str(exc), error=True)
            self.token_field.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self.token_field.clear()
        self.accept()

    def _remove_saved_token(self) -> None:
        try:
            self._clear_token()
        except ValueError as exc:
            self._show_message(str(exc), error=True)
            return
        self.token_field.clear()
        self._has_saved_token = False
        self.existing_label.setVisible(False)
        self.remove_button.setVisible(False)
        self._show_message("저장된 토큰을 지웠어요. 새 토큰을 입력하면 다시 확인할 수 있어요.", error=False)
        self.token_field.setFocus(Qt.FocusReason.OtherFocusReason)
