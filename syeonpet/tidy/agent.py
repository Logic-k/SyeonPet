"""Syeon watches the desktop and tidies it while carrying the files away.

The agent owns the schedule, the user's rules and the short animation:
carry the papers (``carry``), move the real files in small batches, put them
into the tidy folder (``putin``), then tell the app what happened. File work is
delegated to :mod:`syeonpet.tidy.core`, so nothing here touches paths directly.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from syeonpet.tidy import core
from syeonpet.tidy.core import TidyExecutor, TidyPlan, TidyRules

#: How often the animation state machine looks at the pet.
POLL_MS = 50
#: How often the desktop is re-checked while nothing is happening.
CHECK_SECONDS = 120
#: Give up waiting for a gesture after these, and finish the run anyway.
CARRY_TIMEOUT = 3.5
PUTIN_TIMEOUT = 4.0
#: No automatic pass right after launch; the user may still be working.
WARMUP_SECONDS = 300


def _bool(value, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().casefold()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off"):
            return False
    return default


class TidyAgent(QObject):
    """Schedule, rules and carry/putin choreography for desktop tidying."""

    changed = Signal()
    finished = Signal(object)  # core.RunResult

    def __init__(self, pet, behavior, bubble, config: dict | None = None, *,
                 settings=None, desktop: Path | None = None, parent=None,
                 clock=time.monotonic, wall_clock=time.time):
        super().__init__(parent)
        self.pet = pet
        self.behavior = behavior
        self.bubble = bubble
        self._config = dict(config or {})
        self.settings = settings
        self._desktop = Path(desktop) if desktop is not None else None
        self._clock = clock
        self._wall = wall_clock
        self._started = clock()
        self._rules: TidyRules | None = None
        self._window = None
        self._plan: TidyPlan | None = None
        self._executor: TidyExecutor | None = None
        self._auto = False
        self._phase = "idle"
        self._phase_started = 0.0
        self._next_check = 0.0
        self._callback = None

        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._poll)

        self._watch = QTimer(self)
        self._watch.setInterval(CHECK_SECONDS * 1000)
        self._watch.timeout.connect(self.maybe_auto)

    # --- rules ---------------------------------------------------------------
    @property
    def rules(self) -> TidyRules:
        if self._rules is None:
            self._rules = self._load_rules()
        return self._rules

    def _load_rules(self) -> TidyRules:
        data = dict(self._config)
        raw = None
        if self.settings is not None:
            try:
                raw = self.settings.value("rules", "", type=str)
            except (TypeError, ValueError):
                raw = None
        if isinstance(raw, str) and raw.strip():
            try:
                stored = json.loads(raw)
            except ValueError:
                stored = None
            if isinstance(stored, dict):
                data.update(stored)
        return TidyRules.from_dict(data)

    def save_rules(self, rules: TidyRules) -> TidyRules:
        self._rules = rules.normalized()
        if self.settings is not None:
            self.settings.setValue("rules", json.dumps(self._rules.to_dict(), ensure_ascii=False))
            self.settings.sync()
        self.changed.emit()
        return self._rules

    def update_rules(self, **changes) -> TidyRules:
        data = self.rules.to_dict()
        data.update(changes)
        return self.save_rules(TidyRules.from_dict(data))

    def set_auto_enabled(self, enabled: bool) -> TidyRules:
        return self.update_rules(auto_enabled=bool(enabled))

    @property
    def running(self) -> bool:
        return self._phase != "idle"

    @property
    def plan(self) -> TidyPlan | None:
        return self._plan

    # --- desktop -------------------------------------------------------------
    def desktop(self) -> Path | None:
        if self._desktop is not None:
            return self._desktop
        return core.desktop_directory()

    def preview(self, *, auto: bool = False, limit: int | None = None,
                extra_excludes=()) -> TidyPlan | None:
        desktop = self.desktop()
        if desktop is None or not desktop.is_dir():
            return None
        return core.build_plan(desktop, self.rules, auto=auto, limit=limit,
                               extra_excludes=extra_excludes)

    def tidy_root(self) -> Path | None:
        desktop = self.desktop()
        return None if desktop is None else desktop / self.rules.folder_name

    def latest_journal(self) -> Path | None:
        root = self.tidy_root()
        return core.latest_journal(root) if root is not None else None

    def undo(self) -> core.UndoResult:
        root = self.tidy_root()
        if root is None or self.running:
            return core.UndoResult()
        result = core.undo_last(root)
        self.changed.emit()
        return result

    # --- running a plan ------------------------------------------------------
    def start_plan(self, plan: TidyPlan, *, auto: bool = False, callback=None) -> bool:
        if self.running or not plan.moves:
            return False
        self._plan = plan
        self._executor = TidyExecutor(plan)
        self._callback = callback
        self._auto = auto
        self._phase_started = self._clock()
        self._phase = "carry" if self._animate("carry") else "moving"
        if not self._auto:
            self._remember_manual()
        self._timer.start()
        self.changed.emit()
        return True

    def start_manual(self, *, extra_excludes=(), callback=None) -> bool:
        plan = self.preview(extra_excludes=extra_excludes)
        if plan is None:
            return False
        return self.start_plan(plan, auto=False, callback=callback)

    def cancel(self) -> None:
        if self._executor is not None:
            self._executor.cancel()
        self._finish_run()

    def _animate(self, state: str) -> bool:
        if self.behavior is None or self.pet is None:
            return False
        try:
            return bool(self.behavior.play_extra_motion(state))
        except (AttributeError, RuntimeError):
            return False

    def _poll(self) -> None:
        if self._phase == "idle":
            self._timer.stop()
            return
        elapsed = self._clock() - self._phase_started
        if self._phase == "carry":
            if self._gesture_over("carry", elapsed, CARRY_TIMEOUT):
                self._phase, self._phase_started = "moving", self._clock()
        if self._phase == "moving":
            done = self._executor.step(3) if self._executor is not None else True
            if done:
                result = self._executor.result if self._executor is not None else None
                moved = bool(result and result.moved)
                if moved and self._animate("putin"):
                    self._phase, self._phase_started = "putin", self._clock()
                else:
                    self._phase = "done"
        if self._phase == "putin":
            if self._gesture_over("putin", self._clock() - self._phase_started, PUTIN_TIMEOUT):
                self._phase = "done"
        if self._phase == "done":
            self._finish_run()

    def _gesture_over(self, state: str, elapsed: float, timeout: float) -> bool:
        if elapsed >= timeout:
            return True
        pet = self.pet
        if pet is None:
            return True
        if getattr(pet, "state", None) != state:
            return True
        return bool(getattr(pet, "one_shot_finished", lambda: False)())

    def _finish_run(self) -> None:
        was_running = self._phase != "idle"
        result = self._executor.result if self._executor is not None else None
        self._timer.stop()
        self._phase = "idle"
        self._plan = None
        self._executor = None
        callback, self._callback = self._callback, None
        self.changed.emit()
        if not was_running:
            return
        if result is not None:
            self.finished.emit(result)
        if callback is not None:
            callback(result)

    # --- automatic watching --------------------------------------------------
    def start_watch(self) -> None:
        self._watch.start()

    def stop_watch(self) -> None:
        self._watch.stop()

    def maybe_auto(self) -> bool:
        """One quiet check: tidy only when the desktop is genuinely messy."""
        if self.running or not self.rules.auto_enabled:
            return False
        now = self._clock()
        if now - self._started < WARMUP_SECONDS or now < self._next_check:
            return False
        self._next_check = now + CHECK_SECONDS
        if self.desktop() is None or self.pet is None:
            return False
        if self._window_visible():
            return False
        if not self._idle_enough() or not self._speech_clear():
            return False
        if self._wall() - self._last_auto_epoch() < self.rules.auto_every_minutes * 60 - 30:
            return False
        plan = self.preview(auto=True, limit=self.rules.max_auto_files)
        if plan is None or not plan.moves:
            return False
        self._set_last_auto_epoch(self._wall())
        return self.start_plan(plan, auto=True)

    def _idle_enough(self) -> bool:
        pet, behavior = self.pet, self.behavior
        if pet is None or behavior is None:
            return False
        if not pet.isVisible() or getattr(pet, "_dragging", False):
            return False
        if getattr(behavior, "onboarding_active", False) or getattr(behavior, "_fell", False):
            return False
        if getattr(behavior, "sleeping", False) or getattr(behavior, "fully_asleep", False):
            return False
        return getattr(behavior, "mode", "") in ("idle", "walk")

    def _speech_clear(self) -> bool:
        if self.bubble is None:
            return True
        try:
            return bool(self.bubble.isHidden())
        except (AttributeError, RuntimeError):
            return True

    def _window_visible(self) -> bool:
        return self._window is not None and self._window.isVisible()

    # --- persisted pacing ----------------------------------------------------
    def _last_auto_epoch(self) -> float:
        if self.settings is None:
            return getattr(self, "_last_auto_memory", 0.0)
        try:
            return float(self.settings.value("last_auto_epoch", 0.0, type=float) or 0.0)
        except (TypeError, ValueError):
            return 0.0

    def _set_last_auto_epoch(self, value: float) -> None:
        self._last_auto_memory = float(value)
        if self.settings is not None:
            self.settings.setValue("last_auto_epoch", float(value))
            self.settings.sync()

    def _remember_manual(self) -> None:
        """A manual tidy also quiets the automatic one for a while."""
        self._set_last_auto_epoch(self._wall())

    # --- window --------------------------------------------------------------
    def window(self):
        if self._window is None:
            from syeonpet.tidy.window import TidyWindow
            self._window = TidyWindow(self)
        return self._window
