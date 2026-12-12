"""Pure read-only UIA proxy client for Elite Dangerous Launcher (EDLaunch.exe).

Reads structured UI Automation state and dispatches allowlisted non-destructive
UIA patterns through ``build/runner/desktop-helper.exe`` so our native wxPython
window can expose EDLaunch controls as standard Windows IAccessible/UIA widgets
without DLL injection, memory patching, or credential automation.
"""
from __future__ import annotations

from dataclasses import dataclass
import ctypes
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import subprocess
from typing import Any

from . import i18n
from .windows import processes


_SW_SHOW = 5
_SW_RESTORE = 9
_HWND_TOPMOST = -1
_HWND_NOTOPMOST = -2
_SWP_NOMOVE = 0x0002
_SWP_NOSIZE = 0x0001
_SWP_SHOWWINDOW = 0x0040
_LSFW_LOCK = 1
_LSFW_UNLOCK = 2
_WM_NULL = 0x0000
_SMTO_ABORTIFHUNG = 0x0002


def lock_foreground_window(lock: bool) -> bool:
    """Ask Windows to block/allow background processes from calling SetForegroundWindow."""
    if os.name != 'nt':
        return False
    try:
        user = ctypes.WinDLL('user32', use_last_error=True)
        user.LockSetForegroundWindow.argtypes = [W.UINT]
        user.LockSetForegroundWindow.restype = W.BOOL
        return bool(user.LockSetForegroundWindow(_LSFW_LOCK if lock else _LSFW_UNLOCK))
    except Exception:
        return False


def get_foreground_pid() -> int | None:
    """Return the PID owning the current Windows foreground HWND, or None."""
    if os.name != 'nt':
        return None
    try:
        user = ctypes.WinDLL('user32', use_last_error=True)
        user.GetForegroundWindow.restype = W.HWND
        user.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
        user.GetWindowThreadProcessId.restype = W.DWORD
        fg = user.GetForegroundWindow()
        if not fg:
            return None
        pid = W.DWORD(0)
        user.GetWindowThreadProcessId(fg, ctypes.byref(pid))
        return int(pid.value) if pid.value else None
    except Exception:
        return None


def force_foreground_hwnd(hwnd: int) -> bool:
    """Bring ``hwnd`` reliably to the Windows 11 foreground without freezing on hung windows.

    Checks foreground thread responsiveness via a 50ms ``SendMessageTimeoutW(WM_NULL)``
    probe before briefly attaching input threads for ``SetForegroundWindow``.
    """
    if os.name != 'nt' or not hwnd:
        return False
    try:
        user = ctypes.WinDLL('user32', use_last_error=True)
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        user.GetForegroundWindow.restype = W.HWND
        user.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
        user.GetWindowThreadProcessId.restype = W.DWORD
        kernel.GetCurrentThreadId.restype = W.DWORD
        user.AttachThreadInput.argtypes = [W.DWORD, W.DWORD, W.BOOL]
        user.AttachThreadInput.restype = W.BOOL
        user.LockSetForegroundWindow.argtypes = [W.UINT]
        user.LockSetForegroundWindow.restype = W.BOOL
        user.SendMessageTimeoutW.argtypes = [
            W.HWND, W.UINT, W.WPARAM, W.LPARAM, W.UINT, W.UINT, ctypes.POINTER(ctypes.c_size_t),
        ]
        user.SendMessageTimeoutW.restype = W.LPARAM
        user.IsIconic.argtypes = [W.HWND]
        user.IsIconic.restype = W.BOOL
        user.ShowWindow.argtypes = [W.HWND, ctypes.c_int]
        user.ShowWindow.restype = W.BOOL
        user.BringWindowToTop.argtypes = [W.HWND]
        user.BringWindowToTop.restype = W.BOOL
        user.SetForegroundWindow.argtypes = [W.HWND]
        user.SetForegroundWindow.restype = W.BOOL
        user.SetActiveWindow.argtypes = [W.HWND]
        user.SetActiveWindow.restype = W.HWND
        user.SetWindowPos.argtypes = [W.HWND, W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT]
        user.SetWindowPos.restype = W.BOOL

        fg = user.GetForegroundWindow()
        if fg == hwnd:
            return True

        # Ensure any previous LSFW_LOCK does not block our own foreground restoration.
        user.LockSetForegroundWindow(_LSFW_UNLOCK)
        user.ShowWindow(hwnd, _SW_RESTORE if user.IsIconic(hwnd) else _SW_SHOW)
        user.BringWindowToTop(hwnd)
        user.SetForegroundWindow(hwnd)
        if user.GetForegroundWindow() == hwnd:
            return True

        # Only attach input queues if the current foreground window responds within 50ms (prevents UI freezes).
        fg_tid = user.GetWindowThreadProcessId(fg, None) if fg else 0
        cur_tid = kernel.GetCurrentThreadId()
        responsive = True
        if fg and fg_tid and fg_tid != cur_tid:
            res_out = ctypes.c_size_t(0)
            responsive = bool(
                user.SendMessageTimeoutW(fg, _WM_NULL, 0, 0, _SMTO_ABORTIFHUNG, 50, ctypes.byref(res_out)),
            )
        if responsive and fg_tid and fg_tid != cur_tid:
            attached = bool(user.AttachThreadInput(cur_tid, fg_tid, True))
            try:
                user.BringWindowToTop(hwnd)
                user.SetForegroundWindow(hwnd)
                user.SetActiveWindow(hwnd)
            finally:
                if attached:
                    user.AttachThreadInput(cur_tid, fg_tid, False)
            if user.GetForegroundWindow() == hwnd:
                return True

        flags = _SWP_NOMOVE | _SWP_NOSIZE | _SWP_SHOWWINDOW
        user.SetWindowPos(hwnd, _HWND_TOPMOST, 0, 0, 0, 0, flags)
        user.SetWindowPos(hwnd, _HWND_NOTOPMOST, 0, 0, 0, 0, flags)
        user.BringWindowToTop(hwnd)
        user.SetForegroundWindow(hwnd)
        return bool(user.GetForegroundWindow() == hwnd)
    except Exception:
        return False


def match_selected_version_index(
    selected_product: str,
    versions: tuple[str, ...],
    *,
    default_index: int = 0,
) -> int:
    """Return index in ``versions`` matching ``selected_product`` (stripping optional SKU suffix).

    Returns ``-1`` if ``versions`` is empty, or ``default_index`` when ``selected_product`` is empty
    or does not match any entry.
    """
    if not versions:
        return -1
    raw = (selected_product or '').strip()
    pretty = raw.rsplit(' (', 1)[0].strip() if ' (' in raw and raw.endswith(')') else raw
    for candidate in (pretty, raw):
        if not candidate:
            continue
        low = candidate.casefold()
        for idx, ver in enumerate(versions):
            if ver.strip().casefold() == low:
                return idx
        for idx, ver in enumerate(versions):
            vlow = ver.strip().casefold()
            if vlow and (low.startswith(vlow) or vlow.startswith(low)):
                return idx
    return default_index


ALLOWLISTED_OPTION_IDS: tuple[str, ...] = (
    'PART_MultiThreadDownloadCB',
    'PART_CacheCheckCB',
    'PART_VirtualCacheCB',
    'PART_CheckForXInputCB',
)

# Matches isAllowlistedPrimaryButtonLabel() in runner/launcher_uia.hpp across Frontier locales.
ALLOWLISTED_PRIMARY_ACTION_LABELS: frozenset[str] = frozenset({
    # English
    'play', 'update', 'install',
    # Deutsch
    'spielen', 'aktualisieren', 'installieren',
    # Français
    'jouer', 'mise à jour', 'mettre à jour', 'installer',
    # Español
    'jugar', 'actualizar', 'instalar',
    # Português
    'jogar', 'atualizar',
    # Русский
    'играть', 'обновить', 'установить',
})


def is_allowlisted_primary_action_label(label: str) -> bool:
    """Return True if ``label`` is a safe localized Play/Update/Install action allowlisted by desktop-helper."""
    return (label or '').strip().casefold() in ALLOWLISTED_PRIMARY_ACTION_LABELS

_OPTION_LABELS: dict[str, tuple[str, str]] = {
    'PART_MultiThreadDownloadCB': ('멀티스레드 다운로드 사용', 'Enable Multi-Threaded Download'),
    'PART_CacheCheckCB': ('캐시 검사 사용', 'Enable Cache Check'),
    'PART_VirtualCacheCB': ('가상 캐시 사용', 'Enable Virtual Cache'),
    'PART_CheckForXInputCB': ('XInput 컨트롤러 확인', 'Check for XInput'),
}


def option_display_label(part_id: str, raw_label: str = '', *, lang: str | None = None) -> str:
    pair = _OPTION_LABELS.get(part_id)
    if pair is not None:
        return i18n.pick(pair[0], pair[1], lang=lang)
    return raw_label or part_id


@dataclass(frozen=True)
class LauncherPrimaryButton:
    label: str = ''
    enabled: bool = False
    visible: bool = False


@dataclass(frozen=True)
class LauncherOptionItem:
    id: str
    label: str
    checked: bool
    enabled: bool
    visible: bool = True


@dataclass(frozen=True)
class LauncherLanguageItem:
    label: str
    selected: bool
    enabled: bool


@dataclass(frozen=True)
class LauncherNewsArticle:
    section: str
    title: str
    date: str
    body: str


@dataclass(frozen=True)
class LauncherUiState:
    page: str = 'not_running'
    server_status: str = ''
    launcher_version: str = ''
    selected_product: str = ''
    registered_name: str = ''
    arx_balance: str = ''
    download_text: str = ''
    login_required: bool = False
    primary_button: LauncherPrimaryButton = LauncherPrimaryButton()
    versions: tuple[str, ...] = ()
    options: tuple[LauncherOptionItem, ...] = ()
    languages: tuple[LauncherLanguageItem, ...] = ()
    news: tuple[LauncherNewsArticle, ...] = ()


def parse_launcher_state(payload: dict[str, Any]) -> LauncherUiState:
    pb = payload.get('primary_button') or {}
    primary = LauncherPrimaryButton(
        label=str(pb.get('label') or ''),
        enabled=bool(pb.get('enabled', False)),
        visible=bool(pb.get('visible', False)),
    )
    options = tuple(
        LauncherOptionItem(
            id=str(item.get('id') or ''),
            label=str(item.get('label') or ''),
            checked=bool(item.get('checked', False)),
            enabled=bool(item.get('enabled', False)),
            visible=bool(item.get('visible', True)),
        )
        for item in (payload.get('options') or ())
        if isinstance(item, dict) and item.get('id')
    )
    languages = tuple(
        LauncherLanguageItem(
            label=str(item.get('label') or ''),
            selected=bool(item.get('selected', False)),
            enabled=bool(item.get('enabled', False)),
        )
        for item in (payload.get('languages') or ())
        if isinstance(item, dict) and item.get('label')
    )
    news = tuple(
        LauncherNewsArticle(
            section=str(item.get('section') or ''),
            title=str(item.get('title') or ''),
            date=str(item.get('date') or ''),
            body=str(item.get('body') or ''),
        )
        for item in (payload.get('news') or ())
        if isinstance(item, dict) and item.get('title')
    )
    versions = tuple(str(v) for v in (payload.get('versions') or ()) if str(v).strip())
    return LauncherUiState(
        page=str(payload.get('page') or 'unknown'),
        server_status=str(payload.get('server_status') or ''),
        launcher_version=str(payload.get('launcher_version') or ''),
        selected_product=str(payload.get('selected_product') or ''),
        registered_name=str(payload.get('registered_name') or ''),
        arx_balance=str(payload.get('arx_balance') or ''),
        download_text=str(payload.get('download_text') or ''),
        login_required=bool(payload.get('login_required', False)),
        primary_button=primary,
        versions=versions,
        options=options,
        languages=languages,
        news=news,
    )


def format_launcher_state_summary(
    state: LauncherUiState,
    *,
    game_running: bool = False,
    lang: str | None = None,
) -> str:
    if state.page == 'not_running':
        return i18n.pick(
            'Elite Dangerous 런처(EDLaunch.exe)가 실행 중이 아닙니다.\n아래 "엘리트 런처 열기 - Steam" 버튼으로 런처를 열면 상태가 자동으로 동기화됩니다.',
            'Elite Dangerous Launcher (EDLaunch.exe) is not running.\nUse "Open Elite Launcher - Steam" below to open it; status syncs automatically.',
            lang=lang,
        )
    lines: list[str] = []
    if state.login_required:
        lines.append(
            i18n.pick(
                '상태: 로그인 또는 Steam 계정 확인 필요 (보안을 위해 아래 "런처 창에서 로그인" 또는 "런처 창 직접 열기 - 로그인용"으로 직접 입력해 주세요)',
                'Status: Login or Steam confirmation required (for security, use "Sign In in Launcher" or "Open Launcher Window (Login)" below to sign in directly)',
                lang=lang,
            ),
        )
    else:
        page_labels = {
            'front': i18n.pick('메인 화면', 'Main Page', lang=lang),
            'manage': i18n.pick('제품 관리 화면', 'Manage Product', lang=lang),
            'versions': i18n.pick('버전 선택 화면', 'Versions Page', lang=lang),
            'settings': i18n.pick('런처 전역 설정', 'Global Launcher Settings', lang=lang),
            'initializing': i18n.pick('초기화 중', 'Initializing', lang=lang),
        }
        lines.append(
            i18n.t(
                '런처 화면: {page}',
                'Launcher Page: {page}',
                lang=lang,
                page=page_labels.get(state.page, state.page),
            ),
        )
    if state.selected_product:
        lines.append(i18n.t('선택된 버전: {v}', 'Selected Version: {v}', lang=lang, v=state.selected_product))
    if state.primary_button.label:
        btn_status = i18n.pick('사용 가능', 'Ready', lang=lang) if state.primary_button.enabled else i18n.pick('비활성', 'Disabled', lang=lang)
        lines.append(
            i18n.t(
                '기본 버튼: {label} ({status})',
                'Primary Action: {label} ({status})',
                lang=lang,
                label=state.primary_button.label,
                status=btn_status,
            ),
        )
    if state.server_status:
        lines.append(state.server_status)
    if state.download_text:
        lines.append(i18n.t('다운로드: {d}', 'Download: {d}', lang=lang, d=state.download_text))
    if state.launcher_version:
        lines.append(state.launcher_version)
    if game_running:
        lines.append(
            i18n.pick(
                '참고: EliteDangerous64.exe가 이미 실행 중입니다.',
                'Note: EliteDangerous64.exe is already running.',
                lang=lang,
            ),
        )
    return '\r\n'.join(lines)


class LauncherUiaProxy:
    """Thin process-verified client wrapping ``desktop-helper.exe`` UIA launcher commands."""

    def __init__(self, project_root: Path, *, helper_path: Path | None = None, process_lister=processes) -> None:
        self.project_root = Path(project_root).resolve()
        self.helper = (helper_path or (self.project_root / 'build' / 'runner' / 'desktop-helper.exe')).resolve()
        self._processes = process_lister

    def find_launcher(self) -> dict[str, Any] | None:
        found = self._processes('EDLaunch.exe')
        return found[0] if found else None

    def is_game_running(self) -> bool:
        return bool(self._processes('EliteDangerous64.exe'))

    def _call_helper(self, action: str, *extra_args: str, timeout: float = 20.0) -> dict[str, Any]:
        target = self.find_launcher()
        if target is None:
            raise RuntimeError(
                i18n.pick(
                    '실행 중인 Elite Dangerous 런처(EDLaunch.exe)를 찾지 못했습니다.',
                    'Running Elite Dangerous Launcher (EDLaunch.exe) was not found.',
                ),
            )
        if not self.helper.is_file():
            raise RuntimeError(
                i18n.t(
                    '데스크톱 헬퍼를 찾을 수 없습니다: {path}',
                    'Desktop helper binary not found: {path}',
                    path=self.helper,
                ),
            )
        cmd = [
            str(self.helper),
            action,
            str(target['pid']),
            str(target['creation']),
            str(target['path']),
            *extra_args,
        ]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=timeout,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        if result.returncode != 0:
            err = (result.stderr or result.stdout or '').strip()
            raise RuntimeError(err or f'desktop-helper {action} failed (exit {result.returncode})')
        return json.loads(result.stdout)

    def read_state(self) -> LauncherUiState:
        if self.find_launcher() is None:
            return LauncherUiState(page='not_running')
        return parse_launcher_state(self._call_helper('launcher-state', timeout=15.0))

    def fetch_versions(self) -> tuple[str, ...]:
        data = self._call_helper('launcher-action', 'list-versions', timeout=20.0)
        return tuple(str(v) for v in (data.get('versions') or ()) if str(v).strip())

    def select_version(self, product_name: str) -> dict[str, Any]:
        clean = str(product_name or '').strip()
        if not clean:
            raise ValueError('product_name is required')
        return self._call_helper('select-product', clean, timeout=25.0)

    def play_current(self) -> dict[str, Any]:
        return self._call_helper('launcher-action', 'play-current', timeout=15.0)

    def check_for_updates(self) -> dict[str, Any]:
        return self._call_helper('launcher-action', 'manage-check-updates', timeout=15.0)

    def validate_files(self) -> dict[str, Any]:
        return self._call_helper('launcher-action', 'manage-validate', timeout=15.0)

    def open_global_settings(self) -> tuple[tuple[LauncherOptionItem, ...], tuple[LauncherLanguageItem, ...]]:
        data = self._call_helper('launcher-action', 'open-settings', timeout=25.0)
        parsed = parse_launcher_state(data)
        return parsed.options, parsed.languages

    def toggle_option(self, part_id: str) -> bool:
        if part_id not in ALLOWLISTED_OPTION_IDS:
            raise ValueError(f'Option id is not allowlisted: {part_id}')
        data = self._call_helper('launcher-action', 'toggle-option', part_id, timeout=15.0)
        return bool(data.get('checked', False))

    def select_language(self, language_label: str) -> dict[str, Any]:
        clean = str(language_label or '').strip()
        if not clean:
            raise ValueError('language_label is required')
        return self._call_helper('launcher-action', 'select-language', clean, timeout=15.0)

    def return_to_front(self) -> dict[str, Any]:
        return self._call_helper('launcher-action', 'return-front', timeout=15.0)

    def focus_launcher_for_login(self) -> dict[str, Any]:
        return self._call_helper('focus', timeout=10.0)
