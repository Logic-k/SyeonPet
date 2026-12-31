"""Background update preparation and restart snapshots for the Qt application."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QObject, Signal

import updater_core
import updater_switch
import private_update
from update_trust import PUBLIC_KEY_BYTES, PRIVATE_PUBLIC_KEY_BYTES
from version import (APP_VERSION, AUTO_UPDATE_ENABLED, DISTRIBUTION_CHANNEL,
                     PRIVATE_UPDATE_GUIDE)

_MAX_DRAFT_BYTES = 20 * 1024 * 1024
_RESTORED_RETENTION_SECONDS = 7 * 24 * 3600


class UpdatePreparer(QObject):
    """Prepare signed updates without blocking the single Qt event loop."""

    completed = Signal(object)

    def __init__(self, install_root, parent=None, enabled=AUTO_UPDATE_ENABLED):
        super().__init__(parent)
        self.install_root = Path(install_root)
        self.enabled = bool(enabled)
        self._lock = threading.Lock()
        self._running = False
        self._manual = False
        self._rerun_manual = False
        self._shutting_down = False

    def begin_shutdown(self):
        # Serialize with queue_update: a download completing during quit must
        # not activate a version after the draft preservation decision.
        with self._lock:
            self._shutting_down = True

    def cancel_shutdown(self):
        with self._lock:
            self._shutting_down = False

    def check(self, manual=False):
        if not self.enabled:
            # A private build never touches the public update service or starts
            # a worker.  A user-initiated check gets local manual-install help.
            if manual:
                result = {
                    'status': 'manual',
                    'version': APP_VERSION,
                    'manual': True,
                    'message': PRIVATE_UPDATE_GUIDE,
                }
                try:
                    self.completed.emit(result)
                except RuntimeError:
                    pass
            return

        with self._lock:
            if self._running:
                self._manual |= bool(manual)
                if manual:
                    # A manual check requested while a worker is using an older
                    # token must not be silently coalesced into that worker.
                    self._rerun_manual = True
                return
            self._manual = bool(manual)
            self._running = True

        def work():
            try:
                if DISTRIBUTION_CHANNEL == "private":
                    try:
                        token = private_update.load_token()
                    except private_update.PrivateUpdateAuthError as exc:
                        result = {'status': 'auth_required', 'message': str(exc)}
                    else:
                        if token is None:
                            result = {
                                'status': 'auth_required',
                                'version': APP_VERSION,
                                'message': ('비공개 자동 업데이트를 사용하려면 GitHub 저장소 읽기 토큰을 연결해 주세요.'),
                            }
                        else:
                            result = private_update.prepare_private_update(
                                APP_VERSION, updater_switch.state_directory(self.install_root),
                                PRIVATE_PUBLIC_KEY_BYTES, token)
                else:
                    result = updater_core.prepare_update(
                        APP_VERSION, updater_switch.state_directory(self.install_root),
                        PUBLIC_KEY_BYTES)
                silent = result.get('status') == 'auth_required' and not self._manual
                if result['status'] in ('ready', 'already_ready'):
                    not_queued = ('새 버전을 업데이트 대기열에 넣지 않았어요. '
                                  '기존 션은 계속 사용할 수 있어요.')
                    with self._lock:
                        if self._shutting_down:
                            result['status'] = 'shutting_down'
                            result['message'] = ('션을 종료하는 중이라 이번에는 새 버전을 준비하지 않았어요. '
                                                 '기존 션은 계속 사용할 수 있어요.')
                        else:
                            try:
                                queued = updater_switch.queue_update(
                                    self.install_root, result['version'],
                                    current_version=APP_VERSION)
                            except updater_switch.SwitchError:
                                # A broken staging directory must not crash the tray.
                                queued = None
                            if queued:
                                result['status'] = 'ready'
                                result['message'] = (f"새 버전 {result['version']}을 준비했어요. "
                                                     "션을 종료하고 다시 실행하면 적용됩니다.")
                            elif queued is None:
                                result['status'] = 'unavailable'
                                result['message'] = not_queued
                            else:
                                pending = updater_switch.pending_version(self.install_root)
                                if pending:
                                    result['status'] = 'ready'
                                    result['version'] = pending
                                    result['message'] = (f"새 버전 {pending}은 이미 준비되어 있어요. "
                                                         "션을 종료하고 다시 실행하면 적용됩니다.")
                                else:
                                    result['status'] = 'unavailable'
                                    result['message'] = not_queued
                elif result.get('status') == 'current':
                    result['message'] = '현재 버전이 최신입니다.'
                    silent = False
            except private_update.PrivateUpdateAuthError as exc:
                result = {'status': 'auth_required', 'message': str(exc)}
                silent = not self._manual
            except updater_core.UpdateError as exc:
                # Core messages are fixed local strings, never server bodies.
                result = {'status': 'unavailable', 'message':
                          str(exc) + ' 기존 션은 계속 사용할 수 있어요.'}
                silent = False
            except Exception:
                # Do not expose downloaded content, local paths or tokens in UI.
                result = {'status': 'unavailable', 'message':
                          '업데이트를 준비하지 못했어요. 인터넷 연결을 확인한 후 다시 시도해 주세요. '
                          '기존 션은 계속 사용할 수 있어요.'}
                silent = False
            with self._lock:
                result['manual'] = self._manual
                rerun = self._rerun_manual
                self._rerun_manual = False
                self._manual = False
                self._running = False
            if rerun:
                self.check(manual=True)
                return
            try:
                if not silent:
                    self.completed.emit(result)
            except RuntimeError:
                pass

        try:
            threading.Thread(target=work, daemon=True, name='syeon-update-prepare').start()
        except Exception:
            with self._lock:
                self._running = False
                manual = self._manual
                self._manual = False
                self._rerun_manual = False
            self.completed.emit({'status': 'unavailable', 'manual': manual,
                                 'message': '업데이트 확인을 시작하지 못했어요.'})


class _DraftLock:
    """OS lock releases automatically on crash; no other process may claim it."""

    def __init__(self, path):
        self._file = open(path, 'a+b')
        if self._file.seek(0, os.SEEK_END) == 0:
            self._file.write(b'\0')
            self._file.flush()
        self._file.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._file.close()
            raise

    def close(self):
        if self._file.closed:
            return
        self._file.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
        self._file.close()


class RestartDrafts:
    """Keep independent snapshots for each instance until a clean exit.

    The original is retained even after restoration, so a failed candidate can
    be retried by the previous version without deleting the user's words.
    Restored copies older than ``_RESTORED_RETENTION_SECONDS`` are pruned so
    plaintext snapshots cannot accumulate on a machine that updates often.
    """

    def __init__(self, install_root):
        self.directory = updater_switch.state_directory(install_root) / 'drafts'
        self._claimed = None
        self._lock = None

    def save(self, panel):
        data = json.dumps(panel.export_update_state(), ensure_ascii=False,
                          separators=(',', ':')).encode('utf-8')
        if len(data) > _MAX_DRAFT_BYTES:
            raise ValueError('대화가 너무 커서 업데이트용으로 저장하지 못했어요.')
        self.directory.mkdir(parents=True, exist_ok=True)
        if self.directory.is_symlink():
            raise ValueError('대화 저장 위치를 확인하지 못했어요.')
        target = self.directory / (uuid.uuid4().hex + '.json')
        fd, tmp = tempfile.mkstemp(prefix='.draft-', suffix='.tmp', dir=self.directory)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            # A unique path avoids overwriting any earlier user draft.
            if target.exists():
                raise FileExistsError('대화 저장 파일이 이미 있습니다.')
            os.replace(tmp, target)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return target

    def restore(self, panel):
        if not self.directory.exists():
            return False
        if self.directory.is_symlink():
            raise ValueError('대화 저장 위치를 확인하지 못했어요.')
        for path in sorted(self.directory.glob('*.json'), key=lambda p: p.name):
            if (path.is_symlink() or len(path.stem) != 32
                    or any(c not in '0123456789abcdef' for c in path.stem)):
                continue
            lock_path = path.with_suffix('.lock')
            if lock_path.is_symlink():
                raise ValueError('대화 잠금 위치를 확인하지 못했어요.')
            try:
                lock = _DraftLock(lock_path)
            except OSError:
                continue
            try:
                if not path.exists():
                    lock.close()
                    continue
                if path.stat().st_size > _MAX_DRAFT_BYTES:
                    raise ValueError('복원할 대화가 너무 커요.')
                data = json.loads(path.read_text(encoding='utf-8'))
                visible = panel.restore_update_state(data)
                self._claimed, self._lock = path, lock
                # The snapshot this session owns is still *.json, so pruning the
                # retained copies here cannot touch the current rollback file.
                self.prune_restored()
                return visible
            except Exception:
                lock.close()
                raise
        return False

    def finish_cleanly(self):
        if self._claimed is None:
            return
        try:
            restored = self._claimed.with_suffix('.restored')
            if not restored.exists():
                self._claimed.rename(restored)
        finally:
            self._lock.close()
            self._claimed = self._lock = None

    def prune_restored(self, now=None):
        """Delete retained snapshots past retention; startup must never fail."""
        if not self.directory.exists() or self.directory.is_symlink():
            return 0
        moment = time.time() if now is None else now
        removed = 0
        for path in self.directory.glob('*.restored'):
            if (path.is_symlink() or path == self._claimed
                    or len(path.stem) != 32
                    or any(c not in '0123456789abcdef' for c in path.stem)):
                continue
            try:
                if moment - path.stat().st_mtime <= _RESTORED_RETENTION_SECONDS:
                    continue
                path.unlink()
            except OSError:
                # A locked or already removed backup must not stop the start.
                continue
            removed += 1
        return removed

    def remaining_count(self):
        if not self.directory.exists():
            return 0
        return sum(1 for path in self.directory.glob('*.json')
                   if path != self._claimed and not path.is_symlink())


def prepare_quit(preparer, drafts, panel, install_root):
    """Freeze queueing, then preserve drafts if an update became pending.

    An empty panel is not snapshotted: otherwise every quit would leave a
    draft that auto-opens a blank window on the next launch.
    """
    preparer.begin_shutdown()
    try:
        pending_check = getattr(panel, "has_pending_work", None)
        has_work = pending_check() if callable(pending_check) else True
        if updater_switch.pending_version(install_root) and has_work:
            drafts.save(panel)
    except Exception:
        preparer.cancel_shutdown()
        raise
