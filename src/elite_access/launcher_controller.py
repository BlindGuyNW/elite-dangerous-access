"""Headless controller orchestrating the window-only accessibility launcher.

Separates all game-detection, live read-only attach/detach, worker lifecycle,
settings persistence, keyboard preset management, and Steam launch logic from
the wxPython view so every behavior is deterministic and unit-testable.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid
from typing import Any, Callable

from . import i18n
from .desktop import Desktop, DesktopCancelled
from .environment import discover_install
from .keyboard_preset import apply_keyboard_preset, keyboard_preset_status, restore_keyboard_preset
from .launcher_help import _SHORTCUT_HELP_EN, _SHORTCUT_HELP_KO
from .launcher_settings import LauncherSettings, load_launcher_settings, save_launcher_settings
from .runtime import PRODUCT_ACTIVE, PRODUCT_RECOVERY, PRODUCT_STOPPED, ProductWorker
from .speech_service import PrismBackend
from .windows import processes


KST = timezone(timedelta(hours=9))
_UNSET = object()

_PHASE_LABELS: dict[str, tuple[str, str]] = {
    'idle': ('대기 중', 'Idle'),
    'waiting_for_game': ('게임 실행 대기 중', 'Waiting for game'),
    'launching_game': ('Steam으로 런처 여는 중', 'Opening launcher via Steam'),
    'connecting': ('실행 중인 게임에 연결 중', 'Connecting to running game'),
    'connected': ('연결됨 (접근성 안내 활성)', 'Connected (accessibility active)'),
    'paused': ('일시정지 (게임 유지)', 'Paused (game kept running)'),
    'stopping': ('정리 중', 'Stopping'),
    'error': ('오류 발생', 'Error'),
}

_VERBOSITY_LABELS: dict[str, tuple[str, str]] = {
    'quiet': ('조용함 (quiet)', 'Quiet'),
    'normal': ('보통 (normal)', 'Normal'),
    'verbose': ('자세함 (verbose)', 'Verbose'),
}

_LANGUAGE_LABELS: dict[str, tuple[str, str]] = {
    'auto': ('자동 (Windows)', 'Auto (Windows)'),
    'ko': ('한국어', 'Korean'),
    'en': ('English', 'English'),
}

# Explicit Korean lookup aliases retained for backward compatibility.
PHASE_LABELS_KR: dict[str, str] = {key: pair[0] for key, pair in _PHASE_LABELS.items()}
VERBOSITY_LABELS_KR: dict[str, str] = {key: pair[0] for key, pair in _VERBOSITY_LABELS.items()}


def phase_label(phase: str, *, lang: str | None = None) -> str:
    pair = _PHASE_LABELS.get(phase)
    return i18n.pick(pair[0], pair[1], lang=lang) if pair is not None else phase


def verbosity_label(verbosity: str, *, lang: str | None = None) -> str:
    pair = _VERBOSITY_LABELS.get(verbosity)
    return i18n.pick(pair[0], pair[1], lang=lang) if pair is not None else verbosity


def language_label(code: str, *, lang: str | None = None) -> str:
    pair = _LANGUAGE_LABELS.get(code)
    return i18n.pick(pair[0], pair[1], lang=lang) if pair is not None else code


def shortcut_help_text(*, lang: str | None = None) -> str:
    return i18n.pick(_SHORTCUT_HELP_KO, _SHORTCUT_HELP_EN, lang=lang)


def __getattr__(name: str) -> Any:
    if name == 'SHORTCUT_HELP_TEXT':
        return shortcut_help_text()
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


@dataclass(frozen=True)
class LauncherSnapshot:
    phase: str
    phase_label: str
    game_detected: bool
    game_pid: int | None
    attach_mode: str | None
    build_id: str | None
    nvda_status: str
    preset_active: bool
    preset_ship_name: str | None
    settings: LauncherSettings
    last_error: str | None
    status_text: str
    log_lines: tuple[str, ...]
    active_or_waiting: bool


def _default_worker_factory(config: dict, *, on_state_change=None):
    return ProductWorker(config, on_state_change=on_state_change)


class LauncherController:
    """Thread-safe controller backing the window-only wxPython launcher."""

    POLL_WAIT_SECONDS = 0.8

    def __init__(
        self,
        project: Path,
        *,
        install_root: str | None = None,
        on_update: Callable[[LauncherSnapshot], None] | None = None,
        worker_factory=_default_worker_factory,
        process_finder: Callable[[str], list[dict]] = processes,
        speech_factory: Callable[[], Any] = PrismBackend,
        preset_status_fn=keyboard_preset_status,
        preset_apply_fn=apply_keyboard_preset,
        preset_restore_fn=restore_keyboard_preset,
        discover_install_fn=discover_install,
        desktop_factory=Desktop,
    ) -> None:
        self.project = Path(project).resolve()
        self._lock = threading.RLock()
        self._launcher_uia_lock = threading.Lock()
        self._on_update = on_update
        self._worker_factory = worker_factory
        self._process_finder = process_finder
        self._speech_factory = speech_factory
        self._preset_status_fn = preset_status_fn
        self._preset_apply_fn = preset_apply_fn
        self._preset_restore_fn = preset_restore_fn
        self._discover_install_fn = discover_install_fn
        self._desktop_factory = desktop_factory

        self._settings = load_launcher_settings(self.project)
        if install_root and install_root != self._settings.install_root:
            self._settings = replace(self._settings, install_root=install_root)
        i18n.set_language(self._settings.language)

        self._phase = 'idle'
        self._game_detected = False
        self._game_pid: int | None = None
        self._attach_mode: str | None = None
        self._build_id: str | None = None
        self._nvda_state = 'unchecked'
        self._nvda_detail: str | None = None
        self._preset_active = False
        self._preset_ship_name: str | None = None
        self._last_error_code: str | None = None
        self._last_error_detail: str | None = None
        self._logs: deque[str] = deque(maxlen=80)

        self._desired_active = False
        self._reconnect_requested = False
        self._closing = threading.Event()
        self._wake = threading.Event()
        self._launch_stop = threading.Event()
        self._worker: Any = None
        self._supervisor: threading.Thread | None = None
        self._launch_thread: threading.Thread | None = None

        self._refresh_environment_probe(notify=False)
        self._append_log(
            i18n.pick(
                '실행기를 준비했습니다. 게임을 끄지 않고 언제든 연결하거나 해제할 수 있습니다.',
                'Launcher is ready. You can attach or detach anytime without closing the game.',
            ),
            notify=False,
        )

    def _clear_error_locked(self) -> None:
        self._last_error_code = None
        self._last_error_detail = None

    def _set_error_locked(self, code: str, detail: str | None = None) -> None:
        self._last_error_code = code
        self._last_error_detail = detail

    def _format_last_error_locked(self) -> str | None:
        code = self._last_error_code
        if code is None:
            return None
        if code == 'launcher_login_required':
            return i18n.pick(
                '런처 로그인이 필요합니다. 런처에서 로그인한 뒤 실행해 주세요.',
                'Launcher login is required. Please sign in through the launcher and try again.',
            )
        if code == 'launcher_not_ready':
            return i18n.t(
                '런처가 게임 실행 준비 상태가 아닙니다 (현재 버튼: {button}).',
                'Launcher is not ready to start the game (current button: {button}).',
                button=self._last_error_detail or i18n.pick('미확인', 'unknown'),
            )
        if code == 'multiple_game_processes':
            return i18n.pick(
                '게임 프로세스가 여러 개 실행 중이어서 연결할 수 없습니다.',
                'Cannot attach because multiple game processes are running.',
            )
        return self._last_error_detail

    def _format_nvda_status_locked(self) -> str:
        state = self._nvda_state
        if state == 'available':
            return i18n.t('정상 ({backend})', 'OK ({backend})', backend=self._nvda_detail or 'prism')
        if state == 'unavailable':
            return i18n.pick('연결되지 않음', 'Not connected')
        if state == 'delivery_failed':
            return i18n.pick('전달 오류', 'Delivery error')
        if state == 'error':
            return i18n.t('오류 ({err})', 'Error ({err})', err=self._nvda_detail or 'Error')
        return i18n.pick('미확인', 'Not checked')

    def set_on_update(self, callback: Callable[[LauncherSnapshot], None] | None) -> None:
        with self._lock:
            self._on_update = callback

    def _emit_update(self) -> None:
        snap = self.snapshot()
        with self._lock:
            cb = self._on_update
        if callable(cb):
            try:
                cb(snap)
            except Exception:
                pass

    def _append_log(self, message: str, *, notify: bool = True) -> None:
        stamp = datetime.now(KST).strftime('%H:%M:%S')
        with self._lock:
            self._logs.append(f'[{stamp}] {message}')
        if notify:
            self._emit_update()

    def _refresh_environment_probe(self, *, notify: bool = True) -> None:
        found = self._safe_find_games()
        preset_active = False
        preset_ship: str | None = None
        try:
            inst = Path(self._settings.install_root) if self._settings.install_root else None
            pst = self._preset_status_fn(install_root=inst)
            preset_active = bool(pst.get('active'))
            raw_ship = pst.get('ship_preset')
            preset_ship = str(raw_ship) if isinstance(raw_ship, str) and raw_ship else None
        except Exception:
            pass
        with self._lock:
            self._game_detected = bool(found)
            self._game_pid = found[0].get('pid') if len(found) == 1 else None
            self._preset_active = preset_active
            self._preset_ship_name = preset_ship
        if notify:
            self._emit_update()

    def _safe_find_games(self) -> list[dict]:
        try:
            found = self._process_finder('EliteDangerous64.exe')
            return list(found) if isinstance(found, (list, tuple)) else []
        except Exception:
            return []

    def snapshot(self) -> LauncherSnapshot:
        with self._lock:
            phase = self._phase
            label = phase_label(phase)
            if self._game_detected and self._game_pid is not None:
                game_txt = i18n.t('실행 중 (PID {pid})', 'Running (PID {pid})', pid=self._game_pid)
            elif self._game_detected:
                game_txt = i18n.pick('실행 중', 'Running')
            else:
                game_txt = i18n.pick('실행되지 않음', 'Not running')
            if self._attach_mode == 'attached_readonly' and phase == 'connected':
                game_txt += i18n.pick(' — 읽기 전용 무중단 연결', ' — read-only live attach')
            if self._preset_active:
                preset_txt = i18n.pick('EliteAccessKeyboard 적용됨', 'EliteAccessKeyboard active')
            elif self._preset_ship_name:
                preset_txt = i18n.t(
                    '미적용 (현재: {name})',
                    'Not applied (current: {name})',
                    name=self._preset_ship_name,
                )
            else:
                preset_txt = i18n.pick('미적용', 'Not applied')
            nvda_status = self._format_nvda_status_locked()
            last_error = self._format_last_error_locked()
            lines = [
                i18n.t('모드 상태: {label}', 'Mod status: {label}', label=label),
                i18n.t('게임 상태: {game}', 'Game status: {game}', game=game_txt),
                i18n.t('음성 출력(NVDA/Prism): {nvda}', 'Speech output (NVDA/Prism): {nvda}', nvda=nvda_status),
                i18n.t('키보드 프리셋: {preset}', 'Keyboard preset: {preset}', preset=preset_txt),
                i18n.t(
                    '안내량: {verb}',
                    'Verbosity: {verb}',
                    verb=verbosity_label(self._settings.verbosity),
                ),
                i18n.t(
                    '언어: {language}',
                    'Language: {language}',
                    language=language_label(self._settings.language),
                ),
            ]
            if self._build_id:
                lines.append(i18n.t('게임 빌드: {bid}...', 'Game build: {bid}...', bid=self._build_id[:16]))
            if last_error:
                lines.append(i18n.t('최근 오류: {err}', 'Last error: {err}', err=last_error))
            active_or_waiting = self._desired_active and phase in {
                'waiting_for_game', 'launching_game', 'connecting', 'connected',
            }
            return LauncherSnapshot(
                phase=phase,
                phase_label=label,
                game_detected=self._game_detected,
                game_pid=self._game_pid,
                attach_mode=self._attach_mode,
                build_id=self._build_id,
                nvda_status=nvda_status,
                preset_active=self._preset_active,
                preset_ship_name=self._preset_ship_name,
                settings=self._settings,
                last_error=last_error,
                status_text='\r\n'.join(lines),
                log_lines=tuple(self._logs),
                active_or_waiting=active_or_waiting,
            )

    def start(self) -> None:
        with self._lock:
            if self._supervisor is not None and self._supervisor.is_alive():
                return
            self._closing.clear()
            if self._settings.auto_attach:
                self._desired_active = True
            self._supervisor = threading.Thread(
                target=self._supervisor_loop, name='launcher-supervisor', daemon=True,
            )
            self._supervisor.start()
        self._wake.set()
        self._emit_update()

    def start_or_resume(self) -> None:
        with self._lock:
            self._desired_active = True
            self._clear_error_locked()
        self._append_log(i18n.pick('접근성 안내 연결을 시작합니다.', 'Starting accessibility guidance.'))
        self._wake.set()

    def pause_mod(self) -> None:
        with self._lock:
            self._desired_active = False
            self._reconnect_requested = False
            worker = self._worker
            if worker is not None:
                self._phase = 'stopping'
        self._append_log(
            i18n.pick(
                '접근성 안내 일시정지를 요청했습니다 (게임은 유지됩니다).',
                'Requested pause of accessibility guidance (game stays running).',
            ),
        )
        if worker is not None:
            worker.request_stop()
        self._wake.set()
        self._emit_update()

    def reconnect_mod(self) -> None:
        with self._lock:
            self._desired_active = True
            self._reconnect_requested = True
            self._clear_error_locked()
            worker = self._worker
            if worker is not None:
                self._phase = 'stopping'
        self._append_log(
            i18n.pick(
                '게임을 유지한 채 모드 재연결을 시작합니다.',
                'Reconnecting accessibility mod while keeping the game running.',
            ),
        )
        if worker is not None:
            worker.request_stop()
        self._wake.set()
        self._emit_update()

    def update_setting(
        self,
        *,
        verbosity: str | None = None,
        horizon_beacon_enabled: bool | None = None,
        post_jump_avoidance_enabled: bool | None = None,
        auto_attach: bool | None = None,
        language: str | None = None,
        proximity_audio_enabled: bool | None = None,
        seamless_post_jump_beacon: bool | None = None,
    ) -> LauncherSettings:
        with self._lock:
            merged = self._settings.to_dict()
            for key, val in (
                ('verbosity', verbosity),
                ('horizon_beacon_enabled', horizon_beacon_enabled),
                ('post_jump_avoidance_enabled', post_jump_avoidance_enabled),
                ('auto_attach', auto_attach),
                ('language', language),
                ('proximity_audio_enabled', proximity_audio_enabled),
                ('seamless_post_jump_beacon', seamless_post_jump_beacon),
            ):
                if val is not None:
                    merged[key] = val
            updated = LauncherSettings.from_mapping(merged)
            self._settings = save_launcher_settings(self.project, updated)
            worker = self._worker
        if language is not None:
            i18n.set_language(self._settings.language)
        if worker is not None and hasattr(worker, 'apply_settings'):
            worker.apply_settings(self._settings)
        horizon_txt = i18n.pick('켜짐', 'on') if self._settings.horizon_beacon_enabled else i18n.pick('꺼짐', 'off')
        proximity_txt = i18n.pick('켜짐', 'on') if self._settings.proximity_audio_enabled else i18n.pick('꺼짐', 'off')
        avoid_txt = i18n.pick('켜짐', 'on') if self._settings.post_jump_avoidance_enabled else i18n.pick('꺼짐', 'off')
        self._append_log(
            i18n.t(
                '설정을 저장했습니다 (안내량={verbosity}, 언어={language}, 수평 유도음={horizon}, 근접 오디오 알림={proximity}, 항성 자동 회피={post_jump}).',
                'Settings saved (verbosity={verbosity}, language={language}, horizon beacon={horizon}, proximity audio={proximity}, post-jump avoidance={post_jump}).',
                verbosity=self._settings.verbosity,
                language=language_label(self._settings.language),
                horizon=horizon_txt,
                proximity=proximity_txt,
                post_jump=avoid_txt,
            ),
        )
        return self._settings

    def apply_preset(self) -> dict[str, Any]:
        inst = Path(self._settings.install_root) if self._settings.install_root else None
        result = self._preset_apply_fn(install_root=inst)
        with self._lock:
            self._preset_active = bool(result.get('active'))
            self._preset_ship_name = result.get('ship_preset')
            worker = self._worker
        if worker is not None and hasattr(worker, 'reload_bindings'):
            worker.reload_bindings()
        msg = i18n.pick(
            'EliteAccessKeyboard 키보드 프리셋을 적용했습니다.',
            'Applied the EliteAccessKeyboard flight preset.',
        )
        self._speak_notice(msg)
        self._append_log(msg)
        return result

    def restore_preset(self) -> dict[str, Any]:
        inst = Path(self._settings.install_root) if self._settings.install_root else None
        result = self._preset_restore_fn(install_root=inst)
        with self._lock:
            self._preset_active = bool(result.get('active'))
            self._preset_ship_name = result.get('ship_preset')
            worker = self._worker
        if worker is not None and hasattr(worker, 'reload_bindings'):
            worker.reload_bindings()
        msg = i18n.pick(
            '이전 키보드 프리셋 설정으로 복원했습니다.',
            'Restored the previous keyboard preset.',
        )
        self._speak_notice(msg)
        self._append_log(msg)
        return result

    def _speak_notice(self, text: str) -> bool:
        try:
            backend = self._speech_factory()
            if backend.available():
                backend.speak(text, interrupt=True)
                with self._lock:
                    self._nvda_state = 'available'
                    self._nvda_detail = str(getattr(backend, 'name', 'prism') or 'prism')
                return True
            with self._lock:
                self._nvda_state = 'unavailable'
                self._nvda_detail = None
            return False
        except Exception as error:
            with self._lock:
                self._nvda_state = 'error'
                self._nvda_detail = type(error).__name__
            return False

    def test_speech(self) -> bool:
        ok = self._speak_notice(
            i18n.pick(
                'Elite Dangerous 접근성 실행기 음성 출력이 정상 작동 중입니다.',
                'Elite Dangerous Accessibility Launcher speech output is working normally.',
            ),
        )
        self._append_log(
            i18n.pick('NVDA/Prism 음성 테스트를 완료했습니다.', 'NVDA/Prism speech test completed.')
            if ok
            else i18n.pick(
                'NVDA/Prism 음성 출력에 연결하지 못했습니다.',
                'Could not connect to NVDA/Prism speech output.',
            ),
        )
        return ok

    def shortcut_help_text(self) -> str:
        return shortcut_help_text()

    def open_launcher_via_steam(self) -> bool:
        """Open Elite Dangerous Launcher via Steam without auto-selecting versions or auto-clicking Play."""
        found = self._safe_find_games()
        if found:
            self._append_log(
                i18n.pick(
                    '게임이 이미 실행 중입니다. 자동으로 연결합니다.',
                    'Game is already running. Attaching automatically.',
                ),
            )
            self._speak_notice(
                i18n.pick(
                    '게임이 이미 실행 중입니다. 접근성 안내를 연결합니다.',
                    'Game is already running. Connecting accessibility guidance.',
                ),
            )
            self.start_or_resume()
            return False
        with self._lock:
            if self._launch_thread is not None and self._launch_thread.is_alive():
                return False
            self._desired_active = True
            self._phase = 'launching_game'
            self._clear_error_locked()
            self._launch_stop.clear()
            self._launch_thread = threading.Thread(
                target=self._run_steam_launch, name='launcher-steam-start', daemon=True,
            )
            self._launch_thread.start()
        self._append_log(
            i18n.pick(
                'Steam으로 Elite Dangerous 런처 열기를 요청했습니다.',
                'Requested opening Elite Dangerous Launcher via Steam.',
            ),
        )
        self._emit_update()
        return True

    def launch_game_via_steam(self) -> bool:
        """Backward-compatible alias for opening the Elite Dangerous Launcher via Steam."""
        return self.open_launcher_via_steam()

    def _run_steam_launch(self) -> None:
        try:
            install = self._discover_install_fn(self._settings.install_root)
            desktop = self._desktop_factory(self.project)
            with self._launcher_uia_lock:
                if self._launch_stop.is_set():
                    raise DesktopCancelled('launch cancelled')
                if isinstance(desktop, Desktop):
                    desktop.launcher(install['launcher'], stop=self._launch_stop, timeout=45.0)
                else:
                    desktop.launcher(install['launcher'], stop=self._launch_stop)
            with self._lock:
                if self._phase == 'launching_game':
                    self._phase = 'waiting_for_game'
            self._append_log(
                i18n.pick(
                    'Elite Dangerous 런처가 열렸습니다. 런처 탭에서 버전을 확인하고 실행해 주세요.',
                    'Elite Dangerous Launcher is open. Check your version and start the game from the Launcher tab.',
                ),
            )
        except DesktopCancelled:
            with self._lock:
                if self._phase == 'launching_game':
                    self._phase = 'waiting_for_game'
            self._append_log(
                i18n.pick('런처 열기 요청이 취소되었습니다.', 'Launcher open request was cancelled.'),
            )
        except Exception as error:
            with self._lock:
                self._set_error_locked('raw', str(error))
                if self._phase == 'launching_game':
                    self._phase = 'waiting_for_game'
            self._append_log(
                i18n.t(
                    '런처 열기 요청 중 오류: {error}',
                    'Error opening launcher: {error}',
                    error=error,
                ),
            )
        finally:
            self._wake.set()
            self._emit_update()

    def build_restart_argv(self, *, current_pid: int | None = None) -> list[str]:
        pid = os.getpid() if current_pid is None else int(current_pid)
        exe = Path(sys.executable)
        pythonw = exe.with_name('pythonw.exe')
        interpreter = str(pythonw if pythonw.is_file() else exe)
        argv = [
            interpreter, '-m', 'elite_access.launcher_window',
            '--project', str(self.project),
            '--wait-pid', str(pid),
        ]
        if self._settings.install_root:
            argv.extend(['--install-root', self._settings.install_root])
        return argv

    def spawn_replacement_launcher(self) -> subprocess.Popen:
        argv = self.build_restart_argv()
        return subprocess.Popen(
            argv,
            cwd=str(self.project),
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )

    def shutdown(self, timeout: float = 5.0) -> None:
        self._closing.set()
        self._launch_stop.set()
        with self._lock:
            self._desired_active = False
            self._reconnect_requested = False
            worker = self._worker
            sup = self._supervisor
        if worker is not None:
            worker.request_stop()
        self._wake.set()
        if sup is not None and sup.is_alive() and threading.current_thread() is not sup:
            sup.join(timeout=timeout)

    def _on_worker_state(self, worker_state: dict) -> None:
        wphase = worker_state.get('phase')
        game = worker_state.get('game')
        nvda = worker_state.get('nvda')
        with self._lock:
            if isinstance(game, dict) and isinstance(game.get('pid'), int):
                self._game_detected = True
                self._game_pid = game['pid']
            if worker_state.get('game_attach_mode'):
                self._attach_mode = str(worker_state['game_attach_mode'])
            if worker_state.get('build_id'):
                self._build_id = str(worker_state['build_id'])
            if nvda == 'available':
                self._nvda_state = 'available'
                self._nvda_detail = str(worker_state.get('speech_backend') or 'prism')
            elif nvda == 'unavailable':
                self._nvda_state = 'unavailable'
                self._nvda_detail = None
            elif nvda == 'delivery_failed':
                self._nvda_state = 'delivery_failed'
                self._nvda_detail = None
            if wphase == PRODUCT_ACTIVE:
                self._phase = 'connected'
                self._clear_error_locked()
            elif wphase in {'preflight', 'product_starting'}:
                self._phase = 'connecting'
            elif wphase == 'waiting_for_game':
                self._phase = 'waiting_for_game'
            elif wphase == PRODUCT_RECOVERY:
                self._phase = 'stopping'
            elif wphase == 'failed' and worker_state.get('last_error'):
                self._set_error_locked('raw', str(worker_state['last_error']))
        self._emit_update()

    @staticmethod
    def _cleanup_aborted_worker(worker: Any) -> None:
        if worker is None:
            return
        if hasattr(worker, 'request_stop'):
            try:
                worker.request_stop()
            except Exception:
                pass
        if hasattr(worker, 'close'):
            try:
                worker.close()
            except Exception:
                pass

    def _build_worker_config(self) -> dict[str, Any]:
        session_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-') + uuid.uuid4().hex[:8]
        return {
            'mode': 'product',
            'session_id': session_id,
            'project': str(self.project),
            'install_root': self._settings.install_root,
            'observe_existing': False,
            'attach_existing': True,
            'auto_launch': False,
            'exit_on_stop': True,
            'launch_token': uuid.uuid4().hex,
            'background': False,
            'settings': self._settings.to_dict(),
        }

    def _supervisor_loop(self) -> None:
        while not self._closing.is_set():
            with self._lock:
                want_active = self._desired_active
                reconnecting = self._reconnect_requested
                self._reconnect_requested = False

            found = self._safe_find_games()
            with self._lock:
                self._game_detected = bool(found)
                self._game_pid = found[0].get('pid') if len(found) == 1 else None

            if not want_active:
                with self._lock:
                    if self._phase not in {'idle', 'paused'}:
                        self._phase = 'paused'
                self._emit_update()
                self._wake.wait(self.POLL_WAIT_SECONDS)
                self._wake.clear()
                continue

            if not found:
                with self._lock:
                    launching = self._phase == 'launching_game' or (
                        self._launch_thread is not None and self._launch_thread.is_alive()
                    )
                    if not launching:
                        self._phase = 'waiting_for_game'
                    self._attach_mode = None
                self._emit_update()
                self._wake.wait(self.POLL_WAIT_SECONDS)
                self._wake.clear()
                continue

            if len(found) > 1:
                with self._lock:
                    self._phase = 'error'
                    self._set_error_locked('multiple_game_processes')
                self._emit_update()
                self._wake.wait(self.POLL_WAIT_SECONDS * 2)
                self._wake.clear()
                continue

            # Game is running — start an in-process read-only attached ProductWorker.
            with self._lock:
                if self._closing.is_set() or not self._desired_active:
                    self._phase = 'idle' if self._closing.is_set() else 'paused'
                    aborted_before_create = True
                else:
                    self._phase = 'connecting'
                    self._clear_error_locked()
                    aborted_before_create = False
            if aborted_before_create:
                self._emit_update()
                if self._closing.is_set():
                    break
                continue
            if reconnecting:
                self._append_log(
                    i18n.t(
                        '실행 중인 게임(PID {pid})에 다시 연결합니다.',
                        'Reconnecting to running game (PID {pid}).',
                        pid=found[0]['pid'],
                    ),
                )
            else:
                self._append_log(
                    i18n.t(
                        '실행 중인 게임(PID {pid})을 감지해 연결합니다.',
                        'Detected running game (PID {pid}); attaching.',
                        pid=found[0]['pid'],
                    ),
                )

            config = self._build_worker_config()
            worker = None
            try:
                worker = self._worker_factory(config, on_state_change=self._on_worker_state)
                with self._lock:
                    if self._closing.is_set() or not self._desired_active:
                        self._phase = 'idle' if self._closing.is_set() else 'paused'
                        aborted_before_run = True
                    else:
                        self._worker = worker
                        aborted_before_run = False
                if aborted_before_run:
                    self._cleanup_aborted_worker(worker)
                    if self._closing.is_set():
                        self._emit_update()
                        break
                    self._append_log(
                        i18n.pick(
                            '접근성 안내를 일시정지했습니다 (게임은 계속 실행됩니다).',
                            'Paused accessibility guidance (game keeps running).',
                        ),
                    )
                    continue
                worker.run()
                wstate = getattr(worker, 'state', {}) or {}
                last_err = wstate.get('last_error')
                stop_reason = wstate.get('stop_reason')
                with self._lock:
                    self._worker = None
                    still_want = self._desired_active
                    want_reconn = self._reconnect_requested
                    if self._closing.is_set():
                        self._phase = 'idle'
                    elif want_reconn:
                        self._phase = 'connecting'
                    elif not still_want:
                        self._phase = 'paused'
                    elif stop_reason == 'game_exited':
                        self._phase = 'waiting_for_game'
                        self._game_detected = False
                        self._game_pid = None
                        self._attach_mode = None
                    elif last_err:
                        self._phase = 'error'
                        self._set_error_locked('raw', str(last_err))
                        self._desired_active = False
                    else:
                        self._phase = 'paused' if not still_want else 'waiting_for_game'
                if stop_reason == 'game_exited':
                    self._append_log(
                        i18n.pick(
                            '게임이 종료되었습니다. 다음 실행을 자동으로 대기합니다.',
                            'Game exited. Waiting automatically for the next launch.',
                        ),
                    )
                elif last_err and not self._closing.is_set():
                    self._append_log(
                        i18n.t(
                            '연결이 중단되었습니다: {err}',
                            'Connection interrupted: {err}',
                            err=last_err,
                        ),
                    )
                elif not self._closing.is_set() and not want_reconn and not still_want:
                    self._append_log(
                        i18n.pick(
                            '접근성 안내를 일시정지했습니다 (게임은 계속 실행됩니다).',
                            'Paused accessibility guidance (game keeps running).',
                        ),
                    )
                self._emit_update()
            except Exception as error:
                with self._lock:
                    self._worker = None
                    closing = self._closing.is_set()
                    if closing:
                        self._phase = 'idle'
                    elif not self._desired_active:
                        self._phase = 'paused'
                    else:
                        self._phase = 'error'
                        self._set_error_locked('raw', str(error))
                        self._desired_active = False
                if not closing:
                    self._append_log(i18n.t('연결 실패: {error}', 'Attach failed: {error}', error=error))
                self._emit_update()
            if self._closing.is_set():
                break
            self._wake.wait(0.2)
            self._wake.clear()
