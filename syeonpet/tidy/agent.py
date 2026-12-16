"""Syeon watches the desktop and tidies it by carrying files one by one.

The agent owns the schedule, the user's rules and Syeon's tidy trip: she walks
to one desktop icon (``carry_walk``), picks the file up (``carry``), walks to
the tidy folder icon, puts it in (``putin``) and only then goes for the next
file; afterwards she walks back to where she was. File work is delegated to
:mod:`syeonpet.tidy.core` and the icon spots come from :mod:`syeonpet.tidy.icons`,
so nothing here touches paths or window handles directly.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from syeonpet.tidy import core, icons
from syeonpet.tidy.core import TidyExecutor, TidyPlan, TidyRules

#: How often the tidy trip advances the walk and checks the pet (60 Hz).
POLL_MS = 16
#: How often the desktop is re-checked while nothing is happening.
CHECK_SECONDS = 120
#: Give up waiting for a gesture after these, and finish the run anyway.
CARRY_TIMEOUT = 2.5
PUTIN_TIMEOUT = 4.0
#: Walking pace between desktop icons (logical px/s) and the shortest leg.
TRAVEL_SPEED = 620.0
MIN_TRAVEL_SECONDS = 0.3
#: No automatic pass right after launch; the user may still be working.
WARMUP_SECONDS = 300


def _qt_screens() -> list[tuple[str, int, int, int, int]]:
    from PySide6.QtGui import QGuiApplication
    screens = []
    for screen in QGuiApplication.screens():
        geometry = screen.geometry()
        screens.append((screen.name(), geometry.x(), geometry.y(),
                        geometry.width(), geometry.height()))
    return screens


class DesktopIconMap:
    """Desktop icon foot points in the pet's logical screen coordinates."""

    def __init__(self, reader=None, monitors=None, screens=None):
        self._reader = reader or icons.desktop_icons
        self._monitors = monitors or icons.physical_monitors
        self._screens = screens or _qt_screens

    def points(self) -> dict[str, tuple[int, int]]:
        try:
            spots = self._reader()
            if not spots:
                return {}
            monitors = self._monitors()
            screens = self._screens()
        except Exception:  # noqa: BLE001 - a missing icon map only skips the walk
            return {}
        result: dict[str, tuple[int, int]] = {}
        for spot in spots:
            x, y = icons.to_logical(spot.stand_x, spot.stand_y, monitors, screens)
            result[spot.name] = (x, y)
        return result


class TidyAgent(QObject):
    """Schedule, rules and the icon-to-icon carry trip for desktop tidying."""

    changed = Signal()
    finished = Signal(object)  # core.RunResult

    def __init__(self, pet, behavior, bubble, config: dict | None = None, *,
                 settings=None, desktop: Path | None = None, parent=None,
                 clock=time.monotonic, wall_clock=time.time, locator=None):
        super().__init__(parent)
        self.pet = pet
        self.behavior = behavior
        self.bubble = bubble
        self._config = dict(config or {})
        self.settings = settings
        self._desktop = Path(desktop) if desktop is not None else None
        self._clock = clock
        self._wall = wall_clock
        self._locator = locator if locator is not None else DesktopIconMap()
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
        self._animated = False
        self._origin: tuple[int, int] | None = None
        self._origin_facing = None
        self._travel: dict | None = None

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
        self._travel = None
        self._origin = self._pet_pos()
        self._origin_facing = getattr(self.pet, "facing_left", None)
        self._animated = self._begin_tidy()
        if self._animated:
            self._show_folder_icon()
            self._enter("to_source")
        else:
            self._phase = "moving"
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
        if self._animated:
            origin = self._origin
            if origin is not None and self._pet_pos() != origin:
                self._move_pet(*origin)
            self._animated = False
            self._end_tidy()
        self._finish_run()

    # --- tidy trip -----------------------------------------------------------
    def _begin_tidy(self) -> bool:
        if self.behavior is None or self.pet is None:
            return False
        try:
            return bool(self.behavior.begin_tidy())
        except (AttributeError, RuntimeError):
            return False

    def _end_tidy(self) -> None:
        if self.behavior is None:
            return
        try:
            self.behavior.end_tidy()
        except (AttributeError, RuntimeError):
            pass

    def _show(self, state: str) -> bool:
        if self.behavior is None:
            return False
        try:
            return bool(self.behavior.show_tidy_state(state))
        except (AttributeError, RuntimeError):
            return False

    def _show_folder_icon(self) -> None:
        """Create the tidy folder up front so its desktop icon is there to walk to."""
        root = self.tidy_root()
        if root is None:
            return
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

    def _enter(self, phase: str) -> None:
        self._phase = phase
        self._phase_started = self._clock()
        if phase == "to_source":
            self._prepare_source()
        elif phase == "pickup":
            self._show("carry")
        elif phase == "to_folder":
            target = self._icon_target(self.rules.folder_name)
            window_target = None if target is None else self._window_target_for(target)
            if window_target is None or not self._start_travel(window_target):
                self._enter("putin")
        elif phase == "putin":
            self._show("putin")
        elif phase == "return":
            self._start_return()

    def _prepare_source(self) -> None:
        executor = self._executor
        if executor is None:
            self._enter("return")
            return
        while executor.peek() is not None and not executor.peek().source.is_file():
            executor.step_one()
        move = executor.peek()
        if move is None:
            self._enter("return")
            return
        target = self._icon_target(move.name)
        window_target = None if target is None else self._window_target_for(target)
        if window_target is None or not self._start_travel(window_target):
            self._enter("pickup")

    def _start_return(self) -> None:
        origin = self._origin
        if origin is None or self._pet_pos() == origin:
            self._enter("done")
            return
        if not self._start_travel(origin, ("walk",)):
            self._move_pet(*origin)
            self._enter("done")

    def _poll_trip(self) -> None:
        if self._phase == "to_source":
            if self._travel is not None and self._advance_travel():
                self._enter("pickup")
        elif self._phase == "pickup":
            if self._gesture_over("carry", self._clock() - self._phase_started, CARRY_TIMEOUT):
                executor = self._executor
                outcome = executor.step_one() if executor is not None else None
                self._enter("to_folder" if outcome is not None and outcome[1] else "to_source")
        elif self._phase == "to_folder":
            if self._travel is not None and self._advance_travel():
                self._enter("putin")
        elif self._phase == "putin":
            if self._gesture_over("putin", self._clock() - self._phase_started, PUTIN_TIMEOUT):
                self._enter("to_source")
        elif self._phase == "return":
            if self._travel is not None and self._advance_travel():
                self._enter("done")

    def _icon_target(self, filename: str) -> tuple[int, int] | None:
        try:
            points = self._locator.points()
        except Exception:  # noqa: BLE001 - fall back to tidying in place
            return None
        return icons.match_icon(points, filename)

    def _window_target_for(self, feet: tuple[int, int]) -> tuple[int, int] | None:
        anchor = self._feet_anchor()
        pos = self._pet_pos()
        if anchor is None or pos is None:
            return None
        return round(pos[0] + feet[0] - anchor[0]), round(pos[1] + feet[1] - anchor[1])

    def _start_travel(self, window_target: tuple[int, int],
                      states: tuple[str, ...] = ("carry_walk", "walk")) -> bool:
        pos = self._pet_pos()
        if self.pet is None or pos is None:
            return False
        dx, dy = window_target[0] - pos[0], window_target[1] - pos[1]
        distance = math.hypot(dx, dy)
        if distance < 4:
            return False
        chosen = next((state for state in states if self._show(state)), None)
        if chosen is None:
            return False
        if dx:
            try:
                self.pet.facing_left = dx < 0
            except (AttributeError, RuntimeError):
                pass
        self._travel = {
            "x0": pos[0], "y0": pos[1], "dx": dx, "dy": dy,
            "start": self._clock(),
            "duration": max(MIN_TRAVEL_SECONDS, distance / TRAVEL_SPEED),
        }
        return True

    def _advance_travel(self) -> bool:
        travel = self._travel
        if travel is None:
            return True
        fraction = 1.0 if travel["duration"] <= 0 else min(
            1.0, (self._clock() - travel["start"]) / travel["duration"])
        eased = fraction * fraction * (3.0 - 2.0 * fraction)
        target = (round(travel["x0"] + travel["dx"] * eased),
                  round(travel["y0"] + travel["dy"] * eased))
        if self._pet_pos() != target:
            self._move_pet(*target)
        if fraction >= 1.0:
            self._travel = None
            return True
        return False

    def _pet_pos(self) -> tuple[int, int] | None:
        pet = self.pet
        if pet is None:
            return None
        try:
            return int(pet.x()), int(pet.y())
        except (AttributeError, TypeError, RuntimeError):
            return None

    def _feet_anchor(self) -> tuple[int, int] | None:
        pet = self.pet
        if pet is None:
            return None
        try:
            rect = pet.sprite_rect_global()
            return rect.x() + rect.width() // 2, rect.y() + rect.height()
        except (AttributeError, TypeError, RuntimeError):
            pos = self._pet_pos()
            if pos is None:
                return None
            try:
                return pos[0] + pet.width() // 2, pos[1] + pet.height()
            except (AttributeError, TypeError, RuntimeError):
                return None

    def _move_pet(self, x: int, y: int) -> None:
        try:
            self.pet.move(int(x), int(y))
        except (AttributeError, RuntimeError):
            pass

    def _poll(self) -> None:
        if self._phase == "idle":
            self._timer.stop()
            return
        if self._animated and self._interrupted():
            self._abort()
            return
        if self._phase == "moving":
            if self._executor is None or self._executor.step(3):
                self._enter("done")
        elif self._animated:
            self._poll_trip()
        if self._phase == "done":
            self._finish_run()

    def _interrupted(self) -> bool:
        pet, behavior = self.pet, self.behavior
        if pet is None or behavior is None:
            return True
        if getattr(pet, "_dragging", False):
            return True
        if getattr(behavior, "onboarding_active", False):
            return True
        return getattr(behavior, "mode", None) != "tidy"

    def _abort(self) -> None:
        """The user (or the tour) took the pet back mid-trip: stop quietly."""
        if self._executor is not None:
            self._executor.cancel()
        self._animated = False
        self._travel = None
        self._origin_facing = None
        self._finish_run()

    def _gesture_over(self, state: str, elapsed: float, timeout: float) -> bool:
        if elapsed >= timeout:
            return True
        pet = self.pet
        if pet is None or getattr(pet, "reduced_motion", False):
            return True
        if getattr(pet, "state", None) != state:
            return True
        return bool(getattr(pet, "one_shot_finished", lambda: False)())

    def _finish_run(self) -> None:
        was_running = self._phase != "idle"
        result = self._executor.result if self._executor is not None else None
        self._timer.stop()
        self._travel = None
        self._phase = "idle"
        self._plan = None
        self._executor = None
        self._origin = None
        self._animated = False
        callback, self._callback = self._callback, None
        facing, self._origin_facing = self._origin_facing, None
        if facing is not None and self.pet is not None:
            try:
                self.pet.facing_left = facing
            except (AttributeError, RuntimeError):
                pass
        self._end_tidy()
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

    def shutdown(self) -> None:
        """Stop on app quit without signals: journal the files already moved."""
        if self._executor is not None:
            self._executor.cancel()
        self._timer.stop()
        self._watch.stop()
        self._travel = None
        self._phase = "idle"
        self._plan = None
        self._executor = None
        self._callback = None
        self._animated = False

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
