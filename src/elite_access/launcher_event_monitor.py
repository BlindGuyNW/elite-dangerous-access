"""Event- and state-driven monitoring for Elite Dangerous Launcher (EDLaunch.exe).

Replaces timer polling with three pure read-only Windows/file event streams:
1. ``WinForegroundEventHook``: Win32 ``SetWinEventHook(EVENT_SYSTEM_FOREGROUND)``
   for 0ms foreground-steal callbacks without a polling timer or DLL injection.
2. ``parse_client_log_snapshot``: parses Frontier's official ``Logs\\Client.log``
   structured state transitions (``LogStarted``, ``Authenticated``,
   ``AvailableProjects``, ``ProjectStarted``) to obtain the account's full
   game-version list in <1ms without opening the launcher's Versions screen.
3. ``LauncherEventMonitor``: attaches a single persistent ``desktop-helper.exe
   watch-launcher`` subprocess (UIA PropertyChanged/StructureChanged + process
   SYNCHRONIZE handle) alongside ``Client.log`` change notifications.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes as W
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import threading
from typing import Any, Callable

from .launcher_uia_proxy import LauncherUiState, LauncherUiaProxy, parse_launcher_state


EVENT_SYSTEM_FOREGROUND = 0x0003
WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002

# Canonical Frontier SKU -> VersionsPage display name mapping (ordered as shown in EDLaunch.exe).
SKU_DISPLAY_ORDER: tuple[tuple[str, str], ...] = (
    ('FORC-FDEV-DO-1000', 'Elite Dangerous: Odyssey'),
    ('FORC-FDEV-DO-38-IN-40', 'Elite Dangerous: Horizons'),
    ('FORC-FDEV-D-1013', 'Legacy Horizons'),
    ('FORC-FDEV-D-1010', 'Legacy Elite Dangerous'),
    ('FORC-FDEV-D-1012', 'Elite Dangerous: Arena'),
    ('COMBAT_TUTORIAL_DEMO', 'Single Player Combat Training'),
)
KNOWN_SKU_DISPLAY_NAMES: dict[str, str] = {sku.casefold(): label for sku, label in SKU_DISPLAY_ORDER}
_SKU_ORDER_RANK: dict[str, int] = {sku.casefold(): idx for idx, (sku, _label) in enumerate(SKU_DISPLAY_ORDER)}

_CLIENT_LOG_LINE_RE = re.compile(r'^\d{8}-\d{6}:\s*(\{.*\})\s*;?\s*$')


def resolve_versions_from_skus(skus: tuple[str, ...] | list[str]) -> tuple[tuple[str, ...], bool]:
    """Map Frontier SKU codes from Client.log AvailableProjects to VersionsPage display names.

    Returns ``(display_names, has_unknown_sku)``. Unknown SKUs trigger a one-time UIA fallback.
    """
    unique: list[str] = []
    seen: set[str] = set()
    for raw in skus:
        code = str(raw or '').strip()
        if not code:
            continue
        low = code.casefold()
        if low not in seen:
            seen.add(low)
            unique.append(code)
    unique.sort(key=lambda c: _SKU_ORDER_RANK.get(c.casefold(), 1000))
    names: list[str] = []
    has_unknown = False
    for code in unique:
        label = KNOWN_SKU_DISPLAY_NAMES.get(code.casefold())
        if label is not None:
            names.append(label)
        else:
            has_unknown = True
    return tuple(names), has_unknown


@dataclass(frozen=True)
class ClientLogSnapshot:
    last_action: str = ''
    available_skus: tuple[str, ...] = ()
    available_projects_count: int = 0
    versions: tuple[str, ...] = ()
    has_unknown_sku: bool = False


def parse_client_log_text(text: str) -> ClientLogSnapshot:
    """Parse the latest EDLaunch.exe session from ``Logs\\Client.log`` without exposing PII."""
    last_action = ''
    session_skus: tuple[str, ...] = ()
    fallback_skus: tuple[str, ...] = ()
    avail_count = 0

    for line in text.splitlines():
        match = _CLIENT_LOG_LINE_RE.match(line.strip())
        if not match:
            continue
        try:
            payload = json.loads(match.group(1))
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, dict):
            continue
        action = str(payload.get('action') or '')
        if not action:
            continue
        if action == 'LogStarted':
            last_action = action
            session_skus = ()
            avail_count = 0
            continue
        last_action = action
        if action == 'AvailableProjects':
            raw_projects = str(payload.get('projects') or '').strip()
            if raw_projects.startswith('[') and raw_projects.endswith(']'):
                raw_projects = raw_projects[1:-1]
            parsed = tuple(p.strip() for p in raw_projects.split(',') if p.strip())
            if parsed:
                session_skus = parsed
                fallback_skus = parsed
                avail_count += 1

    skus = session_skus or fallback_skus
    versions, has_unknown = resolve_versions_from_skus(skus)
    return ClientLogSnapshot(
        last_action=last_action,
        available_skus=skus,
        available_projects_count=avail_count,
        versions=versions,
        has_unknown_sku=has_unknown,
    )


def read_client_log_snapshot(log_path: Path, *, max_tail_bytes: int = 65536) -> ClientLogSnapshot:
    """Read the tail of ``Logs\\Client.log`` and return its parsed state snapshot."""
    try:
        if not log_path.is_file():
            return ClientLogSnapshot()
        size = log_path.stat().st_size
        with log_path.open('rb') as handle:
            if size > max_tail_bytes:
                handle.seek(size - max_tail_bytes)
                handle.readline()  # discard partial first line
            raw = handle.read()
        return parse_client_log_text(raw.decode('utf-8', errors='replace'))
    except OSError:
        return ClientLogSnapshot()


def client_log_path_for_launcher(launcher_exe: str | Path | None) -> Path | None:
    if not launcher_exe:
        return None
    p = Path(str(launcher_exe))
    return p.parent / 'Logs' / 'Client.log'


class WinForegroundEventHook:
    """Out-of-process Win32 EVENT_SYSTEM_FOREGROUND hook (0ms callback, zero polling)."""

    _WINEVENTPROC = (
        ctypes.WINFUNCTYPE(
            None,
            W.HANDLE,
            W.DWORD,
            W.HWND,
            W.LONG,
            W.LONG,
            W.DWORD,
            W.DWORD,
        )
        if os.name == 'nt'
        else None
    )

    def __init__(self, on_foreground_pid: Callable[[int], None]) -> None:
        self._on_foreground_pid = on_foreground_pid
        self._hook: Any = None
        self._callback_ref: Any = None

    @property
    def active(self) -> bool:
        return self._hook is not None

    def start(self) -> bool:
        if os.name != 'nt' or self._hook is not None or self._WINEVENTPROC is None:
            return self._hook is not None
        try:
            user = ctypes.WinDLL('user32', use_last_error=True)
            user.SetWinEventHook.argtypes = [
                W.DWORD, W.DWORD, W.HMODULE, self._WINEVENTPROC, W.DWORD, W.DWORD, W.DWORD,
            ]
            user.SetWinEventHook.restype = W.HANDLE
            user.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
            user.GetWindowThreadProcessId.restype = W.DWORD

            def _proc(_hook, _event, hwnd, _id_obj, _id_child, _tid, _time) -> None:
                if not hwnd:
                    return
                pid = W.DWORD(0)
                user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value:
                    try:
                        self._on_foreground_pid(int(pid.value))
                    except Exception:
                        pass

            self._callback_ref = self._WINEVENTPROC(_proc)
            handle = user.SetWinEventHook(
                EVENT_SYSTEM_FOREGROUND,
                EVENT_SYSTEM_FOREGROUND,
                0,
                self._callback_ref,
                0,
                0,
                WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS,
            )
            if handle:
                self._hook = handle
                return True
            self._callback_ref = None
            return False
        except Exception:
            self._callback_ref = None
            return False

    def stop(self) -> None:
        if os.name != 'nt' or self._hook is None:
            return
        try:
            user = ctypes.WinDLL('user32', use_last_error=True)
            user.UnhookWinEvent.argtypes = [W.HANDLE]
            user.UnhookWinEvent.restype = W.BOOL
            user.UnhookWinEvent(self._hook)
        except Exception:
            pass
        finally:
            self._hook = None
            self._callback_ref = None


class LauncherEventMonitor:
    """Event-driven monitor combining ``watch-launcher`` UIA events and ``Client.log`` state."""

    def __init__(
        self,
        proxy: LauncherUiaProxy,
        *,
        on_state: Callable[[LauncherUiState, tuple[int, int] | None, ClientLogSnapshot], None],
        on_launcher_absent: Callable[[], None],
    ) -> None:
        self.proxy = proxy
        self._on_state = on_state
        self._on_launcher_absent = on_launcher_absent
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._watch_proc: subprocess.Popen[str] | None = None
        self._reported_absent = False
        self._last_log_sig: tuple[int, int] | None = None
        self._last_log_snap = ClientLogSnapshot()

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._wake.set()
            self._thread = threading.Thread(target=self._run_loop, name='edlaunch-event-monitor', daemon=True)
            self._thread.start()

    def wake(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._terminate_watch_proc()
        t = self._thread
        if t is not None and t.is_alive() and threading.current_thread() is not t:
            t.join(timeout=1.5)

    def _terminate_watch_proc(self) -> None:
        with self._lock:
            proc = self._watch_proc
            self._watch_proc = None
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.write('q\n')
                proc.stdin.flush()
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=0.6)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=1.0)
            except Exception:
                pass
        try:
            if proc.stdout is not None:
                proc.stdout.close()
        except Exception:
            pass

    def _read_log_for(self, launcher_path: str | None) -> ClientLogSnapshot:
        log_path = client_log_path_for_launcher(launcher_path)
        if log_path is None:
            return ClientLogSnapshot()
        try:
            stat = log_path.stat()
            mtime_ns = getattr(stat, 'st_mtime_ns', int(stat.st_mtime * 1e9))
            sig = (int(mtime_ns), int(stat.st_size))
            if sig != self._last_log_sig:
                self._last_log_sig = sig
                self._last_log_snap = read_client_log_snapshot(log_path)
        except OSError:
            pass
        return self._last_log_snap

    def _run_loop(self) -> None:
        while not self._stop.is_set():
            target = self.proxy.find_launcher()
            if not isinstance(target, dict) or not self.proxy.helper.is_file():
                if not self._reported_absent:
                    self._reported_absent = True
                    try:
                        self._on_launcher_absent()
                    except Exception:
                        pass
                self._wake.wait(1.0)
                self._wake.clear()
                continue

            self._reported_absent = False
            ident = (int(target['pid']), int(target['creation']))
            launcher_path = str(target.get('path') or '')
            cmd = [
                str(self.proxy.helper),
                'watch-launcher',
                str(target['pid']),
                str(target['creation']),
                launcher_path,
            ]
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    encoding='utf-8',
                    bufsize=1,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
            except Exception:
                self._wake.wait(1.0)
                self._wake.clear()
                continue

            with self._lock:
                self._watch_proc = proc

            try:
                assert proc.stdout is not None
                for raw_line in proc.stdout:
                    if self._stop.is_set():
                        break
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        payload = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    kind = payload.get('kind')
                    if kind == 'launcher_exited':
                        break
                    if kind == 'launcher_state':
                        state = parse_launcher_state(payload)
                        log_snap = self._read_log_for(launcher_path)
                        try:
                            self._on_state(state, ident, log_snap)
                        except Exception:
                            pass
            finally:
                self._terminate_watch_proc()

            if not self._stop.is_set():
                # Brief backoff only if the window wasn't created yet during initial boot
                self._wake.wait(0.4)
                self._wake.clear()
