"""SyeonPet Quiet Atelier — pet, wardrobe, focus timer and free external AI images."""
from __future__ import annotations

import sys

# Never create unsigned cache files inside a verified update directory.
sys.dont_write_bytecode = True

import json
import math
import os
import random
from pathlib import Path

from version import (APP_VERSION, AUTO_UPDATE_ENABLED, DISTRIBUTION_CHANNEL,
                     PRIVATE_UPDATE_OWNER, PRIVATE_UPDATE_REPO)

ROOT = Path(__file__).resolve().parent
if __name__ == "__main__" and AUTO_UPDATE_ENABLED:
    import updater_core
    import updater_switch
    from update_trust import PUBLIC_KEY_BYTES, PRIVATE_PUBLIC_KEY_BYTES
    try:
        updater_switch.wait_for_restart(ROOT)
        trusted_key = (PRIVATE_PUBLIC_KEY_BYTES if DISTRIBUTION_CHANNEL == "private"
                       else PUBLIC_KEY_BYTES)
        _exit_code = updater_switch.bootstrap(ROOT, trusted_key, updater_core.verify_staged,
                                              base_version=APP_VERSION)
        if _exit_code is not None:
            raise SystemExit(_exit_code)
    except Exception:
        if os.environ.get("SYEONPET_UPDATE_CHILD"):
            raise
        message = ("업데이트 상태를 확인하지 못했어요. 열려 있는 션의 내용을 저장하고 "
                   "모두 종료한 뒤 다시 실행해 주세요. 계속 문제가 생기면 기존 폴더를 "
                   "보존한 채 도움을 요청해 주세요.")
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, message, "션 업데이트", 0x30)
        else:
            print(message, file=sys.stderr)
        raise SystemExit(1)

from PySide6.QtCore import QObject, QPoint, QSettings, QTimer, Qt
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QMessageBox, QSystemTrayIcon, QWidgetAction

from atelier_ui import AtelierWindow
from behavior import BehaviorController
from bubble import SpeechBubble
from focus_timer import FocusTimer
from motion_policy import MotionPreference, effective_reduced_motion, resume_motion_changes
from onboarding import OnboardingTour
from pet import ASSETS, PetWidget, SpriteBank
from syeonpet.atelier.gallery import Gallery
from syeonpet.pet.companion_care import (
    AMBIENT_INTERVAL_MAX_MINUTES, AMBIENT_INTERVAL_MINUTES, AmbientChatClock)
from syeonpet.pet.quick_bar import QuickActionBar, format_badge_text
from syeonpet.ui import theme
from syeonpet.ui.pet_menu import (add_focus_timer_menu, build_motion_menu, build_settings_menu,
                                  build_timer_menu)
from update_checker import UpdateChecker
import updater_switch
from updater_ui import UpdatePreparer
from private_update_ui import PrivateUpdateTokenDialog
from wardrobe import WardrobeWindow

INSTALL_ROOT = updater_switch.installation_root(ROOT)
CONFIG_PATH = INSTALL_ROOT / "config.json"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "SyeonPet"
DOUBLE_CLICK_CHOICES = (
    ("아틀리에 열기", "open_hub"),
    ("잠재우기", "sleep"), ("누워서 재우기", "liesleep"),
    ("축하하기", "celebrate"), ("춤추기", "dance"),
    ("점프하기", "jump"), ("인사하기", "wave"),
    ("기지개", "stretch"), ("꾸벅 인사", "bow"), ("없음", "none"),
)


# Config values are user-editable. Keep the same conservative bounds the
# runtime already assumes so a typo can never reach Qt, the pet physics or the
# onboarding renderer as a crashing type or an unbounded number.
_DISPLAY_SIZE_DEFAULT, _DISPLAY_SIZE_RANGE = 150, (64, 512)
_WALK_SPEED_DEFAULT, _WALK_SPEED_RANGE = 120.0, (20.0, 600.0)
_FRAME_BLEND_DEFAULT, _FRAME_BLEND_RANGE = 0.0, (0.0, 500.0)
_MOTION_AMPLITUDE_DEFAULT, _MOTION_AMPLITUDE_RANGE = 0.8, (0.0, 2.0)
_CLICK_ACTION_KEYS = ("click", "single_click", "double_click")
_CLICK_ACTION_VALUES = frozenset({
    "wave", "celebrate", "jump", "stretch", "bow", "dance", "sleep",
    "liesleep", "still", "idle", "wander", "open_hub", "none",
})


def _finite_number(value, default, low, high, *, integer=False):
    """Accept only real finite numbers, then clamp them to a safe range."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(number):
        return default
    number = max(float(low), min(float(high), number))
    return int(number) if integer else number


def _text_list(value) -> list:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item.strip()]


def _ambient_interval(value) -> list:
    """Two finite minutes in ``0 < low <= high <= 24h``, else the default."""
    default = list(AMBIENT_INTERVAL_MINUTES)
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return default
    low_raw, high_raw = value
    if (isinstance(low_raw, bool) or isinstance(high_raw, bool)
            or not isinstance(low_raw, (int, float))
            or not isinstance(high_raw, (int, float))):
        return default
    try:
        low, high = float(low_raw), float(high_raw)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(low) or not math.isfinite(high):
        return default
    if not 0 < low <= high <= AMBIENT_INTERVAL_MAX_MINUTES:
        return default
    return [low, high]


def _onboarding_steps(value) -> list:
    if not isinstance(value, list):
        return []
    steps = []
    for item in value:
        if not isinstance(item, dict):
            continue
        if all(isinstance(item.get(key), str) for key in ("title", "text", "anchor")):
            steps.append(item)
    return steps


def _clean_click_actions(value) -> dict:
    if not isinstance(value, dict):
        return {}
    return {
        key: action for key, action in value.items()
        if key in _CLICK_ACTION_KEYS and isinstance(action, str)
        and action in _CLICK_ACTION_VALUES
    }


def normalize_config(value) -> dict:
    """Preserve valid user settings while making every shipped field safe.

    Missing fields stay missing so existing ``cfg.get(name, default)`` call
    sites keep their product defaults. A present but invalid field is
    replaced by the same safe default instead of being passed to Qt or the
    behavior controller.
    """
    if not isinstance(value, dict):
        return {}
    result = dict(value)
    numeric_fields = {
        "display_size": (_DISPLAY_SIZE_DEFAULT, *_DISPLAY_SIZE_RANGE),
        "walk_speed": (_WALK_SPEED_DEFAULT, *_WALK_SPEED_RANGE),
        "frame_blend_ms": (_FRAME_BLEND_DEFAULT, *_FRAME_BLEND_RANGE),
        "motion_amplitude": (_MOTION_AMPLITUDE_DEFAULT, *_MOTION_AMPLITUDE_RANGE),
    }
    for key, (default, low, high) in numeric_fields.items():
        if key in result:
            result[key] = _finite_number(
                result[key], default, low, high, integer=(key == "display_size"))
    for key, default in (
        ("calm_mode", False),
        ("ambient_chatter", True),
        ("start_onboarding_on_launch", False),
    ):
        if key in result and not isinstance(result[key], bool):
            result[key] = default
    if "ambient_lines" in result:
        result["ambient_lines"] = _text_list(result["ambient_lines"])
    if "ambient_interval_minutes" in result:
        result["ambient_interval_minutes"] = _ambient_interval(
            result["ambient_interval_minutes"])
    if "onboarding_steps" in result:
        result["onboarding_steps"] = _onboarding_steps(result["onboarding_steps"])
    if "click_actions" in result:
        result["click_actions"] = _clean_click_actions(result["click_actions"])
    return result


def _click_actions(cfg) -> dict:
    """Only known action names may reach BehaviorController."""
    if not isinstance(cfg, dict):
        return {}
    return _clean_click_actions(cfg.get("click_actions", {}))


def load_pet_preferences(settings, cfg):
    """Keep existing pet preferences; removed assistant settings are never read."""
    if not isinstance(cfg, dict):
        cfg = {}

    def boolean(key, default):
        value = settings.value(key, default)
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.lower() in ("true", "false"):
            return value.lower() == "true"
        return default

    allowed = {name for _label, name in DOUBLE_CLICK_CHOICES}
    raw_cfg_double = _click_actions(cfg).get("double_click", "open_hub")
    default_double = raw_cfg_double if raw_cfg_double in allowed else "open_hub"
    double = settings.value("double_click", default_double)
    if not isinstance(double, str) or double not in allowed:
        double = default_double
    calm = cfg.get("calm_mode", False)
    if not isinstance(calm, bool):
        calm = False
    speech = cfg.get("ambient_chatter", True)
    if not isinstance(speech, bool):
        speech = True
    blend_ms = _finite_number(
        cfg.get("frame_blend_ms", _FRAME_BLEND_DEFAULT),
        _FRAME_BLEND_DEFAULT, *_FRAME_BLEND_RANGE)
    return {
        "calm": boolean("calm", calm),
        "speech": boolean("speech", speech),
        "blend": boolean("blend", blend_ms > 0),
        "double_click": double,
        "reduced_motion": boolean("reduced_motion", False),
        "follow_windows_motion": boolean("follow_windows_motion", True),
    }


def show_companion_message(behavior, bubble, speech_enabled, text):
    """A bubble only: wake ordinary sleep for a timer alert, never deep sleep."""
    if (not speech_enabled or behavior.fully_asleep or behavior.onboarding_active
            or behavior.pet._dragging or behavior._fell):
        return False
    if behavior.sleeping:
        behavior.wake()
    elif behavior.pet.state == "nuzzle":
        behavior.idle(reset_count=False)
    elif behavior.mode not in ("idle", "walk", "thinking"):
        return False
    saved = behavior._thinking_restore
    if saved is not None and saved["mode"] not in ("idle", "walk"):
        return False
    bubble.show_temporary(text)
    return True


def speak_ambient_line(behavior, bubble, speech_enabled, tour_active, clock, pick_line):
    """One quiet unprompted line, only while idle and no other bubble is open."""
    if (not speech_enabled or tour_active or behavior.pet._dragging or not bubble.isHidden()
            or behavior.mode != "idle" or not clock.due()):
        return False
    picked = pick_line()
    if not picked:
        return False
    msg, motion = picked
    bubble.show_temporary(msg)
    if motion and behavior.can_play_extra_motion(motion):
        behavior.play_extra_motion(motion)
    clock.spoke()
    return True


def popup_pet_menu(menu: QMenu, pet: PetWidget, position: QPoint) -> None:
    """Show the tray menu beside the pet, inside its current work area."""
    screen = QGuiApplication.screenAt(position) or pet.screen() or QGuiApplication.primaryScreen()
    if screen is not None:
        area = screen.availableGeometry()
        size = menu.sizeHint()
        position = QPoint(
            max(area.left(), min(position.x(), area.right() - size.width() + 1)),
            max(area.top(), min(position.y(), area.bottom() - size.height() + 1)),
        )
    menu.popup(position)


def bind_pet_menu(pet: PetWidget, menu: QMenu) -> None:
    pet.context_requested.connect(lambda position: popup_pet_menu(menu, pet, position))


def present_update_result(result: dict, tray: QSystemTrayIcon, dialogs: list) -> None:
    status = result.get("status")
    if not result.get("manual"):
        if status in ("ready", "available"):
            tray.showMessage("션 업데이트", result.get("message", "새 버전이 있습니다."))
        return
    box = QMessageBox(QMessageBox.Icon.Information, "션 업데이트",
                      result.get("message", "업데이트를 확인했습니다."), QMessageBox.StandardButton.Ok)
    dialogs.append(box)
    box.finished.connect(lambda _value: dialogs.remove(box))
    box.open()


def offer_update_restart(version: str, restart, dialogs: list,
                         seconds: int | None = None) -> QMessageBox | None:
    """Offer an explicit restart choice; never restart on a timer.

    ``seconds`` is accepted only for compatibility with the retired countdown
    API.  Closing the dialog, Escape, or choosing ``나중에`` keeps the app open.
    """
    if any(getattr(box, "_restart_offer", False) for box in dialogs):
        return None
    box = QMessageBox(QMessageBox.Icon.Information, "션 업데이트", "", QMessageBox.StandardButton.NoButton)
    box._restart_offer = True
    now = box.addButton("지금 다시 시작", QMessageBox.ButtonRole.AcceptRole)
    later = box.addButton("나중에", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(later)
    box.setEscapeButton(later)
    box.setText(
        f"새 버전 {version}을 준비했어요.\n"
        "‘지금 다시 시작’을 선택할 때만 새 버전을 적용해요.\n"
        "저장 이미지만 남아요. 저장한 이미지와 달리 작성 중이던 프롬프트는 보존되지 않아요. "
        "필요한 프롬프트는 미리 직접 보관해 주세요."
    )

    def finished(_value):
        if box in dialogs:
            dialogs.remove(box)
        if box.clickedButton() is now:
            restart()

    box.finished.connect(finished)
    dialogs.append(box)
    later.setFocus()
    box.open()
    return box


def load_config() -> dict:
    try:
        value = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError, RecursionError):
        return {}
    return normalize_config(value)


def autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, APP_NAME)
            return True
    except OSError:
        return False


def set_autostart(enabled: bool) -> None:
    if sys.platform != "win32":
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            exe = str(INSTALL_ROOT / "pythonw.exe")
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, f'"{exe}" "{INSTALL_ROOT / "main.py"}"')
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except OSError:
                pass


def main() -> int:
    cfg = load_config()
    app = QApplication.instance() or QApplication(sys.argv)
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    theme.apply_app_theme(app)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("션 아틀리에")

    motion_preference = MotionPreference(app)
    # Keep the existing pet-preference store so upgraded users retain their
    # quiet-mode, motion, opacity and onboarding choices.
    settings = QSettings("SyeonPet", "PetPreferences")
    preferences = load_pet_preferences(settings, cfg)

    def save_preference(key, value):
        settings.setValue(key, value)
        settings.sync()

    sprites = SpriteBank(ASSETS)
    pet = PetWidget(sprites, display_size=_finite_number(
        cfg.get("display_size", _DISPLAY_SIZE_DEFAULT),
        _DISPLAY_SIZE_DEFAULT, *_DISPLAY_SIZE_RANGE, integer=True))
    pet.set_reduced_motion(effective_reduced_motion(
        motion_preference.reduced, preferences["follow_windows_motion"], preferences["reduced_motion"]))
    pet.BLEND_MS = _finite_number(
        cfg.get("frame_blend_ms", _FRAME_BLEND_DEFAULT),
        _FRAME_BLEND_DEFAULT, *_FRAME_BLEND_RANGE)
    pet.crossfade = preferences["blend"]
    if pet.crossfade and pet.BLEND_MS <= 0:
        pet.BLEND_MS = 30.0
    pet.motion_amp = _finite_number(
        cfg.get("motion_amplitude", _MOTION_AMPLITUDE_DEFAULT),
        _MOTION_AMPLITUDE_DEFAULT, *_MOTION_AMPLITUDE_RANGE)
    bubble = SpeechBubble(pet)
    pet.bubble_widget = bubble
    behavior = BehaviorController(pet)
    behavior.base_walk_speed = _finite_number(
        cfg.get("walk_speed", behavior.WALK_SPEED),
        _WALK_SPEED_DEFAULT, *_WALK_SPEED_RANGE)
    behavior.WALK_SPEED = behavior.base_walk_speed
    behavior.click_actions.update(_click_actions(cfg))
    behavior.click_actions["double_click"] = preferences["double_click"]
    tour = OnboardingTour(
        pet, behavior, bubble, _onboarding_steps(cfg.get("onboarding_steps", [])))
    atelier = AtelierWindow(pet, gallery=Gallery())
    wardrobe_window = WardrobeWindow(pet)

    atelier.busy_changed.connect(lambda busy: behavior.begin_thinking() if busy else behavior.end_thinking())
    pet.show()

    ambient_lines = _text_list(cfg.get("ambient_lines", []))
    ambient_state = {"on": preferences["speech"]}
    ambient_clock = AmbientChatClock(cfg.get("ambient_interval_minutes", AMBIENT_INTERVAL_MINUTES))

    def pick_ambient_line():
        return (random.choice(ambient_lines), None) if ambient_lines else None

    def show_petting_line(line):
        if ambient_state["on"] and not tour.active:
            bubble.show_temporary(line, 3500)

    def after_image_created(_item):
        if ambient_state["on"] and not tour.active and not behavior.sleeping and not behavior._dragging and not behavior._fell:
            bubble.show_temporary("한 장을 완성했어요. 천천히 감상해 보세요.", 3500)
        behavior.celebrate_image_completion()

    atelier.image_created.connect(after_image_created)
    pet.petted.connect(show_petting_line)
    pet.clicked.connect(lambda: quick_bar.show_near_pet(pet.geometry(), pet.screen_bounds()))

    # A quiet three-action pill replaces the old office workspace shortcuts.
    quick_bar = QuickActionBar()
    quick_bar.open_atelier.connect(atelier.show_near_pet)
    quick_bar.open_wardrobe.connect(wardrobe_window.show_near_pet)

    ambient_timer = QTimer()
    ambient_timer.setInterval(60000)
    ambient_timer.timeout.connect(lambda: speak_ambient_line(
        behavior, bubble, ambient_state["on"], tour.active, ambient_clock, pick_ambient_line))
    ambient_timer.start()

    focus_timer = FocusTimer(app)

    def on_timer_changed():
        active = bool(focus_timer.label)
        quick_bar.set_timer_active(active)
        pet.set_timer_badge(format_badge_text(focus_timer.label, focus_timer.remaining_seconds) if active else "")

    focus_timer.changed.connect(on_timer_changed)

    def on_focus_expired(label):
        cycle = focus_timer.cycle
        if cycle is not None and label == "집중":
            if not pet.reduced_motion:
                behavior.play_one_shot("celebrate")
            show_companion_message(behavior, bubble, ambient_state["on"],
                                   f"{cycle['done']}라운드 집중 완료! 잠깐 쉬면서 몸을 풀어요.")
        elif cycle is not None:
            show_companion_message(behavior, bubble, ambient_state["on"], f"{label} 끝! 다시 집중을 시작해요.")
        else:
            show_companion_message(behavior, bubble, ambient_state["on"], f"{label} 시간이 끝났어요. 잠깐 몸을 풀어요.")

    focus_timer.expired.connect(on_focus_expired)
    quick_bar.toggle_timer.connect(
        lambda: focus_timer.cancel() if (focus_timer.label or focus_timer.completed_label)
        else focus_timer.start(25, "집중"))
    behavior.fully_asleep_changed.connect(lambda asleep: bubble.hide() if asleep else None)
    behavior.hub_requested.connect(atelier.show_near_pet)

    tray = QSystemTrayIcon(QIcon(str(ASSETS / "base-source.png")))
    tray.setToolTip("션 아틀리에")
    menu = QMenu()
    update_checker = UpdatePreparer(
        INSTALL_ROOT, parent=app, enabled=AUTO_UPDATE_ENABLED)
    update_dialogs: list = []

    def on_tray_activated(reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            if pet._click_through:
                pet.restore_click_through()
                if ambient_state["on"]:
                    bubble.show_temporary("클릭 통과 모드를 해제했어요!", 3000)
            else:
                atelier.show_near_pet()

    tray.activated.connect(on_tray_activated)
    motion_notice = QLabel("Windows 동작 줄이기 적용 중")
    motion_notice.setObjectName("motionPreferenceStatus")
    motion_notice.setContentsMargins(8, 4, 8, 4)
    motion_status = QWidgetAction(menu)
    motion_status.setDefaultWidget(motion_notice)
    menu.addAction(motion_status)
    act_resume_motion = menu.addAction(theme.line_icon("play"), "션 움직임 켜기")
    act_resume_motion.setVisible(False)

    def resume_motion():
        changes = resume_motion_changes(
            motion_preference.reduced, settings_actions["follow_windows"].isChecked(),
            settings_actions["quiet"].isChecked())
        for key, value in changes.items():
            save_preference(key, value)
        if "reduced_motion" in changes:
            settings_actions["quiet"].setChecked(False)
        if "follow_windows_motion" in changes:
            settings_actions["follow_windows"].setChecked(False)
        apply_motion_preference()
        if "follow_windows_motion" in changes:
            bubble.show_temporary("다시 움직일게요! 설정의 ‘Windows 동작 줄이기 따르기’로 되돌릴 수 있어요.", 5000)
        else:
            bubble.show_temporary("다시 움직일게요!", 3000)

    act_resume_motion.triggered.connect(resume_motion)
    act_atelier = menu.addAction(theme.line_icon("image"), "무료 AI로 한 장 만들기 (아틀리에)")
    act_atelier.triggered.connect(atelier.show_near_pet)
    act_wardrobe = menu.addAction(theme.line_icon("hanger"), "션이 옷장")
    act_wardrobe.triggered.connect(wardrobe_window.show_near_pet)
    timer_menu = menu.addMenu(theme.line_icon("timer"), "집중 · 휴식 타이머")
    build_timer_menu(timer_menu, focus_timer)
    motion_menu = menu.addMenu(theme.line_icon("music"), "재롱 · 휴식")
    motion_actions = build_motion_menu(motion_menu, behavior, tour)

    def toggle_speech(checked):
        ambient_state["on"] = checked
        save_preference("speech", checked)
        if not checked and not tour.active:
            bubble.hide()
            pet._relayout()

    def set_frame_blending(enabled):
        if enabled and pet.BLEND_MS <= 0:
            pet.BLEND_MS = 30.0
        pet.crossfade = enabled
        pet._update_mask()
        pet.update()
        save_preference("blend", enabled)

    def set_quiet_mode(enabled):
        save_preference("reduced_motion", enabled)
        apply_motion_preference()

    def set_follow_windows_motion(enabled):
        save_preference("follow_windows_motion", enabled)
        apply_motion_preference()

    settings_menu = menu.addMenu(theme.line_icon("settings"), "화면 · 설정 · 바로가기")
    settings_actions = build_settings_menu(
        settings_menu, pet, behavior, tour, update_checker,
        preferences, save_preference, ambient_state, toggle_speech,
        set_frame_blending, set_quiet_mode, set_follow_windows_motion,
        DOUBLE_CLICK_CHOICES, autostart_enabled, set_autostart)
    if DISTRIBUTION_CHANNEL == "private" and not AUTO_UPDATE_ENABLED:
        update_action = settings_actions.get("update")
        if update_action is not None:
            update_action.setText("비공개 배포 업데이트 안내")
    elif DISTRIBUTION_CHANNEL == "private" and AUTO_UPDATE_ENABLED:
        update_action = settings_actions.get("update")
        if update_action is not None:
            update_action.setText("비공개 업데이트 확인")

    def quit_app(restart=False):
        # Block new update queueing before any possibly slow shutdown work.
        # Every path that keeps the app open must release this gate again.
        update_checker.begin_shutdown()
        if AUTO_UPDATE_ENABLED:
            try:
                updater_switch.pending_version(INSTALL_ROOT)
            except Exception:
                update_checker.cancel_shutdown()
                box = QMessageBox(QMessageBox.Icon.Warning, "션 업데이트",
                                  "업데이트 상태를 확인하지 못해 종료를 보류했어요. 잠시 후 다시 시도해 주세요.",
                                  QMessageBox.StandardButton.Ok)
                update_dialogs.append(box)
                box.finished.connect(lambda _v: update_dialogs.remove(box))
                box.open()
                return
        if not atelier.shutdown(timeout_ms=2600):
            update_checker.cancel_shutdown()
            box = QMessageBox(QMessageBox.Icon.Information, "이미지 요청 정리 중",
                              "진행 중인 무료 이미지 요청을 안전하게 정리하고 있어요. 잠시 후 다시 종료해 주세요.",
                              QMessageBox.StandardButton.Ok)
            update_dialogs.append(box)
            box.finished.connect(lambda _v: update_dialogs.remove(box))
            box.open()
            return
        if restart:
            try:
                updater_switch.restart_after_exit(INSTALL_ROOT)
            except Exception:
                update_checker.cancel_shutdown()
                box = QMessageBox(QMessageBox.Icon.Warning, "션 업데이트",
                                  "션을 다시 시작하지 못했어요. 션을 종료한 뒤 직접 다시 실행하면 업데이트가 적용됩니다.",
                                  QMessageBox.StandardButton.Ok)
                update_dialogs.append(box)
                box.finished.connect(lambda _v: update_dialogs.remove(box))
                box.open()
                return
        app.quit()

    def open_private_token_dialog(recheck=False):
        dialog = PrivateUpdateTokenDialog()
        if dialog.exec() and recheck:
            QTimer.singleShot(0, lambda: update_checker.check(manual=True))

    if DISTRIBUTION_CHANNEL == "private" and AUTO_UPDATE_ENABLED:
        manage_tokens = settings_menu.addAction("비공개 업데이트 토큰 관리")
        manage_tokens.triggered.connect(lambda: open_private_token_dialog(recheck=True))

    def on_update_result(result):
        if (AUTO_UPDATE_ENABLED and result.get("status") == "ready"
                and result.get("version")):
            offer_update_restart(result["version"], lambda: quit_app(restart=True), update_dialogs)
        elif result.get("status") == "auth_required" and result.get("manual"):
            open_private_token_dialog(recheck=True)
        else:
            present_update_result(result, tray, update_dialogs)

    update_checker.completed.connect(on_update_result)
    act_quit = menu.addAction("종료")
    act_quit.triggered.connect(lambda: quit_app())

    def apply_motion_preference(_sys_val=None):
        from_windows = motion_preference.reduced and settings_actions["follow_windows"].isChecked()
        enabled = effective_reduced_motion(
            motion_preference.reduced, settings_actions["follow_windows"].isChecked(),
            settings_actions["quiet"].isChecked())
        pet.set_reduced_motion(enabled)
        tour.refresh_motion_policy()
        wardrobe_window.set_reduced_motion(enabled)
        motion_notice.setText("Windows 동작 줄이기 적용 중" if from_windows
                              else "고요 모드 · 그림과 타이머는 그대로 쓸 수 있어요")
        motion_status.setText(motion_notice.text())
        motion_status.setVisible(enabled)
        act_resume_motion.setText("션 움직임 켜기 (Windows 동작 줄이기 무시)" if from_windows
                                  else "션 움직임 켜기 (고요 모드 끄기)")
        act_resume_motion.setVisible(enabled)
        for act in motion_actions.values():
            act.setEnabled(not enabled)
        settings_actions["blend"].setEnabled(not enabled)

    motion_preference.changed.connect(apply_motion_preference)
    apply_motion_preference()
    tray.setContextMenu(menu)
    bind_pet_menu(pet, menu)
    tray.show()
    if AUTO_UPDATE_ENABLED:
        QTimer.singleShot(2500, lambda: update_checker.check(manual=False))
        QTimer.singleShot(0, updater_switch.notify_ready)
        if os.environ.get("SYEONPET_UPDATE_ROLLBACK") == "1":
            QTimer.singleShot(1500, lambda: tray.showMessage(
                "션 업데이트", "새 버전을 시작하지 못해 이전 버전으로 돌아왔어요."))
    tour.ended.connect(lambda outcome: save_preference("onboarding_seen", outcome))
    if cfg.get("start_onboarding_on_launch", False) and settings.value("onboarding_seen") is None:
        def start_first_tour():
            if not behavior.fully_asleep and not tour.active:
                save_preference("onboarding_seen", "shown")
                tour.start()
        QTimer.singleShot(1200, start_first_tour)
    exit_code = app.exec()
    motion_preference.changed.disconnect(apply_motion_preference)
    motion_preference.stop()
    motion_preference.deleteLater()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
