"""Integrated native wxPython IAccessible tabs proxying Elite Dangerous Launcher (EDLaunch.exe).

Mounts directly into LauncherFrame's top-level wx.Notebook alongside the Mod tab
using strictly standard Windows controls backed by event-driven UIA monitoring
(``watch-launcher``), ``Logs\\Client.log`` state/version resolution, and a Win32
``SetWinEventHook(EVENT_SYSTEM_FOREGROUND)`` focus guard — zero polling timers.
"""
from __future__ import annotations

from pathlib import Path
import threading
import time
from typing import Callable

import wx

from . import i18n
from .launcher_event_monitor import ClientLogSnapshot, LauncherEventMonitor
from .launcher_focus_guard import LauncherFocusGuard
from .launcher_tab_views import (
    apply_state_to_views,
    apply_tabs_language,
    build_controls_tab,
    build_news_tab,
    build_settings_tab,
    clear_settings_controls,
    guard_action_available,
    populate_languages_controls,
    populate_news_list,
    populate_options_controls,
    populate_versions_choice,
    render_primary_gate,
    render_status_and_primary,
    set_busy_controls,
    show_selected_news_article,
)
from .launcher_uia_proxy import (
    LauncherLanguageItem,
    LauncherNewsArticle,
    LauncherOptionItem,
    LauncherUiState,
    LauncherUiaProxy,
    force_foreground_hwnd,
    get_foreground_pid,
    is_allowlisted_primary_action_label,
    lock_foreground_window,
    match_selected_version_index,
)


_get_foreground_pid = get_foreground_pid
_force_foreground_hwnd = force_foreground_hwnd
_lock_foreground_window = lock_foreground_window


class EliteLauncherTabs:
    """Manages the Elite Launcher, Launcher Settings, and GalNet/News tabs inside LauncherFrame."""

    STEAM_LAUNCH_GUARD_S = 45.0
    ACTION_GUARD_S = 15.0
    SETTLE_GUARD_S = 2.5
    POST_SWITCH_READY_TIMEOUT_S = 6.0
    POST_SWITCH_READY_POLL_S = 0.2
    SETTINGS_OPEN_DEBOUNCE_MS = 250

    def __init__(
        self,
        notebook: wx.Notebook,
        project_root: Path,
        *,
        proxy: LauncherUiaProxy | None = None,
        on_open_via_steam: Callable[[], None] | None = None,
        auto_sync: bool = True,
    ) -> None:
        self.notebook = notebook
        self.proxy = proxy or LauncherUiaProxy(project_root)
        self._on_open_via_steam = on_open_via_steam
        self._busy = False
        self._closing = False
        self._has_refreshed = False
        self._launcher_identity: tuple[int, int] | None = None
        self._settings_loaded_for: tuple[int, int] | None = None
        self._edlaunch_on_settings = False
        self._edlaunch_on_manage = False
        self._settings_debounce_timer: wx.CallLater | None = None
        self._fallback_versions_fetched_for: tuple[int, int] | None = None
        self._last_summary = ''
        self._last_primary_label = ''
        self._state = LauncherUiState()
        self._versions: tuple[str, ...] = ()
        self._news: tuple[LauncherNewsArticle, ...] = ()
        self._languages: tuple[LauncherLanguageItem, ...] = ()
        self._option_checkboxes: dict[str, wx.CheckBox] = {}
        self._option_raw_labels: dict[str, str] = {}
        self._suppress_option_events = False
        self._suppress_version_events = False
        self._selected_version_override: str | None = None
        self._last_page_index = 0
        self._focus_primary_when_ready = False
        self._focused_ready_for_identity: tuple[int, int] | None = None
        self._controller_launching = False
        self._controller_game_running = False
        self._primary_gate_mode = 'open_steam'

        # Event-driven EDLaunch.exe-only foreground focus guard (SetWinEventHook, non-blocking)
        self._focus_guard = LauncherFocusGuard(
            notebook,
            is_closing=lambda: self._closing,
            is_game_running=self.proxy.is_game_running,
            get_edlaunch_pid=self._edlaunch_pid,
            restore_focus=lambda target: self._restore_window_focus(target),
            get_fg_pid=lambda: _get_foreground_pid(),
            lock_fg_window=lambda lock: _lock_foreground_window(lock),
            force_fg_hwnd=lambda hwnd: _force_foreground_hwnd(hwnd),
        )
        self._fg_hook = self._focus_guard.hook

        self._monitor = LauncherEventMonitor(
            self.proxy,
            on_state=self._on_monitor_state,
            on_launcher_absent=self._on_monitor_absent,
        )

        self.tab_controls = wx.Panel(notebook)
        build_controls_tab(self, self.tab_controls)
        self.controls_page_index = notebook.GetPageCount()
        notebook.AddPage(self.tab_controls, '')

        self.tab_settings = wx.Panel(notebook)
        build_settings_tab(self, self.tab_settings)
        self.settings_page_index = notebook.GetPageCount()
        notebook.AddPage(self.tab_settings, '')

        self.tab_news = wx.Panel(notebook)
        build_news_tab(self, self.tab_news)
        self.news_page_index = notebook.GetPageCount()
        notebook.AddPage(self.tab_news, '')

        self.refresh_language()
        if auto_sync:
            self.start_auto_sync()

    def refresh_language(self) -> None:
        """Re-apply localized labels, mnemonics, column headers, and accessible names across all 3 tabs."""
        apply_tabs_language(self)

    def start_auto_sync(self) -> None:
        if not self._closing:
            self._monitor.start()

    def wake_monitor(self) -> None:
        if not self._closing:
            self._monitor.wake()

    def mark_closing(self) -> None:
        self._closing = True
        self._cancel_settings_debounce()
        self.disarm_focus_guard()
        self._monitor.stop()

    def _cancel_settings_debounce(self) -> None:
        timer = self._settings_debounce_timer
        self._settings_debounce_timer = None
        if timer is not None:
            try:
                timer.Stop()
            except Exception:
                pass

    def expect_launcher_ready_focus(self) -> None:
        """Request switching to Elite Launcher tab and focusing Play once EDLaunch.exe becomes ready."""
        self._focus_primary_when_ready = True
        self._focused_ready_for_identity = None

    def sync_controller_snapshot(self, *, phase: str, game_detected: bool) -> None:
        """Keep the unified primary launch/play gate in lockstep with LauncherController."""
        launching = phase == 'launching_game'
        changed = (
            launching != self._controller_launching
            or game_detected != self._controller_game_running
        )
        self._controller_launching = launching
        self._controller_game_running = game_detected
        if game_detected:
            self.disarm_focus_guard(allow_launcher_focus=True)
        if changed:
            self._render_primary_gate()
            if self._has_refreshed:
                self._render_status_and_primary()

    def arm_focus_guard(self, duration_s: float, *, target: wx.Window | None = None) -> None:
        """Lock foreground + install Win32 EVENT_SYSTEM_FOREGROUND hook strictly against EDLaunch.exe."""
        self._focus_guard.arm(duration_s, target=target)

    def disarm_focus_guard(self, *, allow_launcher_focus: bool = False) -> None:
        self._focus_guard.disarm(allow_launcher_focus=allow_launcher_focus)

    def _edlaunch_pid(self) -> int | None:
        if self._launcher_identity is not None:
            return self._launcher_identity[0]
        launcher = self.proxy.find_launcher()
        if isinstance(launcher, dict):
            try:
                return int(launcher['pid'])
            except (KeyError, TypeError, ValueError):
                return None
        return None

    def _on_foreground_pid_changed(self, fg_pid: int) -> None:
        self._focus_guard.on_foreground_pid_changed(fg_pid)

    def _reclaim_focus_deferred(self, retries_left: int = 5) -> None:
        self._focus_guard.reclaim_focus_deferred(retries_left)

    # --- Event-driven monitor callbacks (called from background monitor thread) ---

    def _on_monitor_state(
        self,
        state: LauncherUiState,
        ident: tuple[int, int] | None,
        log_snap: ClientLogSnapshot,
    ) -> None:
        if self._closing:
            return
        try:
            wx.CallAfter(self._handle_monitor_state, state, ident, log_snap)
        except RuntimeError:
            pass

    def _on_monitor_absent(self) -> None:
        if self._closing:
            return
        try:
            wx.CallAfter(self._handle_monitor_absent)
        except RuntimeError:
            pass

    def _reset_launcher_session(self, ident: tuple[int, int] | None = None) -> None:
        self._cancel_settings_debounce()
        self._launcher_identity = ident
        self._settings_loaded_for = None
        self._edlaunch_on_settings = False
        self._edlaunch_on_manage = False
        self._fallback_versions_fetched_for = None
        self._focused_ready_for_identity = None
        self._selected_version_override = None

    def _handle_monitor_absent(self) -> None:
        if self._closing:
            return
        self._reset_launcher_session(None)
        self._apply_state(LauncherUiState(page='not_running'), update_feedback=False)

    def _handle_monitor_state(
        self,
        state: LauncherUiState,
        ident: tuple[int, int] | None,
        log_snap: ClientLogSnapshot,
    ) -> None:
        if self._closing:
            return
        if ident != self._launcher_identity:
            self._reset_launcher_session(ident)

        versions: tuple[str, ...] | None = None
        if state.page == 'versions' and state.versions:
            versions = state.versions
        elif log_snap.versions and not log_snap.has_unknown_sku:
            # Instant <1ms version list directly from Frontier's Client.log AvailableProjects!
            versions = log_snap.versions

        self._apply_state(state, versions=versions, update_feedback=False)

        # Fallback to one-time UIA fetch_versions ONLY if Client.log had no/unknown SKUs.
        need_uia_versions = (
            state.page == 'front'
            and not state.login_required
            and not self._busy
            and (not self._versions or log_snap.has_unknown_sku)
            and self._fallback_versions_fetched_for != ident
        )
        if need_uia_versions and ident is not None:
            self._fallback_versions_fetched_for = ident
            self._fetch_versions_fallback_async()

        if state.page == 'front' and self._versions:
            self._focus_guard.trim_to_settle(self.SETTLE_GUARD_S)

    def _is_settings_blocked_by_state(self) -> bool:
        return self._state.login_required or self._state.page in ('not_running', 'initializing', 'steam_confirm')

    def _on_settings_debounce_fire(self, ident: tuple[int, int]) -> None:
        self._settings_debounce_timer = None
        if self._closing or self._busy or self._launcher_identity != ident or self.proxy.is_game_running():
            return
        if self.notebook.GetSelection() != self.settings_page_index:
            return
        if self._is_settings_blocked_by_state() or self._settings_loaded_for == ident:
            return
        self._load_settings_async(ident)

    def _reconcile_selected_tab(self) -> None:
        """Align EDLaunch.exe page with the currently active tab after an async task finishes."""
        if self._closing or self._busy or self._launcher_identity is None or self.proxy.is_game_running():
            return
        current_page = self.notebook.GetSelection()
        ident = self._launcher_identity
        if current_page in (self.controls_page_index, self.news_page_index):
            if self._edlaunch_on_settings or (
                self._edlaunch_on_manage and not self._state.download_text.strip()
            ):
                self._settings_loaded_for = None
                self._return_front_async()
        elif current_page == self.settings_page_index:
            if not self._is_settings_blocked_by_state() and self._settings_loaded_for != ident:
                self._load_settings_async(ident)

    def on_tab_selected(self, page_index: int) -> None:
        prev_index = self._last_page_index
        self._last_page_index = page_index
        if page_index != self.settings_page_index:
            self._cancel_settings_debounce()
        if self._closing or self._busy:
            return
        ident = self._launcher_identity
        if ident is None:
            self._monitor.wake()
            return
        if self.proxy.is_game_running():
            return
        if page_index == self.settings_page_index:
            if self._is_settings_blocked_by_state():
                self._set_feedback(
                    i18n.pick(
                        '런처 초기화 또는 로그인이 완료된 뒤 설정을 불러올 수 있습니다.',
                        'Settings can load once launcher initialization and login finish.',
                    ),
                )
                return
            if self._settings_loaded_for != ident:
                if self.SETTINGS_OPEN_DEBOUNCE_MS > 0:
                    self._cancel_settings_debounce()
                    self._settings_debounce_timer = wx.CallLater(
                        self.SETTINGS_OPEN_DEBOUNCE_MS,
                        self._on_settings_debounce_fire,
                        ident,
                    )
                else:
                    self._load_settings_async(ident)
            return
        if page_index in (self.controls_page_index, self.news_page_index):
            if page_index == self.controls_page_index:
                wx.CallAfter(self._maybe_focus_primary_when_ready)
            if (
                self._edlaunch_on_settings
                or self._state.page == 'settings'
                or ((self._edlaunch_on_manage or self._state.page == 'manage') and not self._state.download_text.strip())
                or (prev_index == self.settings_page_index and self._settings_loaded_for == ident)
            ):
                self._settings_loaded_for = None
                self._return_front_async()

    def _set_feedback(self, msg: str) -> None:
        self.lbl_feedback.SetLabel(msg)
        self.lbl_settings_feedback.SetLabel(msg)

    def _set_busy(self, busy: bool, status_msg: str = '') -> None:
        set_busy_controls(self, busy, status_msg)

    def _restore_window_focus(self, target: wx.Window | None) -> bool:
        return self._focus_guard.restore_window_focus(target)

    def _run_async(
        self, label: str, fn: Callable[[], object], on_done: Callable[[object], None], *,
        on_error: Callable[[Exception], None] | None = None,
        restore_focus_to: wx.Window | None = None,
        guard_focus: bool = True,
        needs_launcher_input: bool = False,
        disable_controls: bool = True,
    ) -> None:
        if self._busy or self._closing:
            return
        self._focus_guard.action_needs_launcher_input = needs_launcher_input
        if guard_focus and not needs_launcher_input:
            self.arm_focus_guard(self.ACTION_GUARD_S, target=restore_focus_to)
        elif needs_launcher_input:
            _lock_foreground_window(False)
        elif not guard_focus:
            self.disarm_focus_guard(allow_launcher_focus=True)
        if disable_controls:
            self._set_busy(True, label)
        else:
            self._busy = True
            if label:
                self._set_feedback(label)

        def worker() -> None:
            try:
                result, err = fn(), None
            except Exception as exc:
                result, err = None, exc
            if self._closing:
                return
            try:
                wx.CallAfter(self._finish_async, result, err, on_done, on_error, restore_focus_to, guard_focus, disable_controls)
            except RuntimeError:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _finish_async(
        self, result: object, err: Exception | None, on_done: Callable[[object], None],
        on_error: Callable[[Exception], None] | None, restore_focus_to: wx.Window | None,
        guard_focus: bool, disable_controls: bool,
    ) -> None:
        if self._closing:
            return
        self._focus_guard.action_needs_launcher_input = False
        if disable_controls:
            self._set_busy(False)
        else:
            self._busy = False
            self._render_status_and_primary()
        if err is not None:
            if on_error is not None:
                try:
                    on_error(err)
                except Exception:
                    pass
            self._set_feedback(str(err))
            if guard_focus:
                self._restore_window_focus(restore_focus_to)
                self.arm_focus_guard(self.SETTLE_GUARD_S, target=restore_focus_to)
            return
        try:
            on_done(result)
        finally:
            if guard_focus:
                self._restore_window_focus(restore_focus_to)
                if self._state.page == 'front' and self._versions:
                    self._focus_guard.trim_to_settle(self.SETTLE_GUARD_S)
                else:
                    self.arm_focus_guard(self.SETTLE_GUARD_S, target=restore_focus_to)
        if guard_focus:
            self._reconcile_selected_tab()

    def _render_primary_gate(self) -> None:
        render_primary_gate(self)

    def _render_status_and_primary(self) -> None:
        render_status_and_primary(self)

    def _populate_versions(self, versions: tuple[str, ...], selected_product: str = '') -> None:
        populate_versions_choice(self, versions, selected_product)

    def _maybe_focus_primary_when_ready(self) -> None:
        if self._closing:
            return
        state = self._state
        ready = (
            state.page == 'front'
            and not state.login_required
            and is_allowlisted_primary_action_label(state.primary_button.label)
            and state.primary_button.enabled
            and bool(self._versions)
            and self.btn_primary.IsEnabled()
        )
        if not ready:
            return
        ident = self._launcher_identity
        already_focused = ident is not None and self._focused_ready_for_identity == ident
        on_controls_tab = self.notebook.GetSelection() == self.controls_page_index
        if not self._focus_primary_when_ready and (already_focused or not on_controls_tab):
            return
        if self._focus_primary_when_ready and not on_controls_tab:
            self.notebook.SetSelection(self.controls_page_index)
        self._focus_primary_when_ready = False
        if ident is not None:
            self._focused_ready_for_identity = ident
        self._restore_window_focus(self.btn_primary)

    def _apply_state(
        self,
        state: LauncherUiState,
        *,
        versions: tuple[str, ...] | None = None,
        update_feedback: bool = True,
    ) -> None:
        apply_state_to_views(self, state, versions=versions, update_feedback=update_feedback)

    def _clear_settings_controls(self) -> None:
        clear_settings_controls(self)

    def _populate_news(self, articles: tuple[LauncherNewsArticle, ...]) -> None:
        populate_news_list(self, articles)

    def _populate_options(self, options: tuple[LauncherOptionItem, ...]) -> None:
        populate_options_controls(self, options)

    def _populate_languages(self, langs: tuple[LauncherLanguageItem, ...]) -> None:
        populate_languages_controls(self, langs)

    def _fetch_versions_fallback_async(self) -> None:
        def _done(vers: object) -> None:
            vtuple = tuple(vers) if isinstance(vers, (list, tuple)) else ()
            if vtuple:
                self._populate_versions(vtuple, self._state.selected_product)
                self._maybe_focus_primary_when_ready()

        self._run_async(
            i18n.pick('신규 게임 버전 목록 확인 중...', 'Checking unknown game versions...'),
            self.proxy.fetch_versions,
            _done,
            restore_focus_to=None,
            guard_focus=True,
            disable_controls=False,
        )

    def _load_settings_async(self, ident: tuple[int, int]) -> None:
        def _done(pair: object) -> None:
            opts, langs = pair  # type: ignore[misc]
            self._settings_loaded_for = ident
            self._edlaunch_on_settings = True
            self._populate_options(opts)
            self._populate_languages(langs)
            self._set_feedback(i18n.pick('런처 전역 설정 동기화 완료', 'Global launcher settings synced'))

        self._run_async(
            i18n.pick('런처 전역 설정 불러오는 중...', 'Syncing global launcher settings...'),
            self.proxy.open_global_settings,
            _done,
            restore_focus_to=None,
            guard_focus=True,
            needs_launcher_input=True,
            disable_controls=False,
        )

    def _return_front_async(self) -> None:
        self._settings_loaded_for = None

        def _done(_res: object) -> None:
            self._edlaunch_on_settings = False
            self._edlaunch_on_manage = False
            self._set_feedback(i18n.pick('런처 메인 화면 동기화 완료', 'Launcher home synced'))

        self._run_async(
            i18n.pick('런처 메인 화면 복귀 중...', 'Returning launcher to home page...'),
            self.proxy.return_to_front,
            _done,
            restore_focus_to=None,
            guard_focus=True,
            disable_controls=False,
        )

    def _on_primary_gate(self, evt: wx.CommandEvent) -> None:
        mode = self._primary_gate_mode
        if mode == 'open_steam':
            self._on_open_steam_clicked(evt)
        elif mode == 'login':
            self._on_focus_login(evt)
        elif mode == 'play':
            self._on_play_primary(evt)

    def _on_open_steam_clicked(self, _evt: wx.CommandEvent) -> None:
        if not guard_action_available(self):
            return
        self.expect_launcher_ready_focus()
        self.arm_focus_guard(self.STEAM_LAUNCH_GUARD_S, target=self.btn_primary)
        self._monitor.wake()
        if callable(self._on_open_via_steam):
            self._on_open_via_steam()
            self._render_primary_gate()
            self._set_feedback(
                i18n.pick(
                    'Steam으로 런처를 여는 중입니다. 준비되면 포커스가 플레이 버튼으로 이동합니다.',
                    'Opening launcher via Steam. Focus will move to Play once ready.',
                ),
            )

    def _version_needing_switch(self) -> str | None:
        """Return the user-selected version if it differs from EDLaunch.exe's current product."""
        idx = self.choice_version.GetSelection()
        if idx == wx.NOT_FOUND or idx >= len(self._versions):
            return None
        candidate = self._versions[idx]
        cur_idx = match_selected_version_index(
            self._state.selected_product,
            self._versions,
            default_index=wx.NOT_FOUND,
        )
        if cur_idx != wx.NOT_FOUND and cur_idx == idx:
            return None
        return candidate

    def _wait_for_primary_ready_after_switch(self, select_result: object) -> None:
        """Wait boundedly if EDLaunch.exe briefly disables PART_BigBtn right after a version switch."""
        if isinstance(select_result, dict) and select_result.get('enabled') is True:
            return
        deadline = time.monotonic() + max(0.0, self.POST_SWITCH_READY_TIMEOUT_S)
        while not self._closing:
            state = self.proxy.read_state()
            if (
                state.page == 'front'
                and not state.login_required
                and state.primary_button.enabled
                and is_allowlisted_primary_action_label(state.primary_button.label)
            ):
                return
            if time.monotonic() >= deadline:
                return
            if self.POST_SWITCH_READY_POLL_S > 0:
                time.sleep(self.POST_SWITCH_READY_POLL_S)

    def _on_play_primary(self, _evt: wx.CommandEvent) -> None:
        if not guard_action_available(self):
            return
        chosen_version = self._version_needing_switch()
        self._selected_version_override = None

        def _play_task() -> dict:
            if chosen_version:
                sel_res = self.proxy.select_version(chosen_version)
                self._wait_for_primary_ready_after_switch(sel_res)
            if self._closing:
                return {}
            return self.proxy.play_current()

        label = (
            i18n.t('{v} 버전 전환 후 실행 중...', 'Switching to {v} and launching...', v=chosen_version)
            if chosen_version
            else i18n.pick('런처 기본 동작 실행 중...', 'Running primary launcher action...')
        )
        def _done(res: object) -> None:
            self._edlaunch_on_manage = False
            self._edlaunch_on_settings = False
            self._set_feedback(
                i18n.t(
                    '요청 완료: {label} (게임 창이 열리면 포커스가 자동으로 넘어갑니다)',
                    'Requested: {label} (focus will transfer to the game window automatically)',
                    label=res.get('label', 'Play') if isinstance(res, dict) else 'Play',
                ),
            )

        self._run_async(label, _play_task, _done, restore_focus_to=None, guard_focus=False)

    def _run_maintenance_action(
        self,
        *,
        progress_msg: str,
        done_msg: str,
        action_fn: Callable[[], dict],
        restore_focus_to: wx.Window,
    ) -> None:
        if not guard_action_available(self):
            return
        chosen_version = self._version_needing_switch()
        self._selected_version_override = None

        def _task() -> dict:
            if chosen_version:
                self.proxy.select_version(chosen_version)
            if self._closing:
                return {}
            return action_fn()

        def _done(res: object) -> None:
            if isinstance(res, dict) and res.get('returned_front') is True:
                self._edlaunch_on_manage = False
            self._set_feedback(done_msg)

        self._run_async(
            progress_msg,
            _task,
            _done,
            restore_focus_to=restore_focus_to,
            guard_focus=True,
            needs_launcher_input=bool(chosen_version),
        )

    def _on_check_updates(self, _evt: wx.CommandEvent) -> None:
        self._run_maintenance_action(
            progress_msg=i18n.pick('업데이트 확인 중...', 'Checking for updates...'),
            done_msg=i18n.pick('업데이트 확인을 요청했습니다.', 'Update check requested.'),
            action_fn=self.proxy.check_for_updates,
            restore_focus_to=self.btn_check_updates,
        )

    def _on_validate_files(self, _evt: wx.CommandEvent) -> None:
        self._run_maintenance_action(
            progress_msg=i18n.pick('게임 파일 무결성 검사 요청 중...', 'Requesting file validation...'),
            done_msg=i18n.pick('게임 파일 무결성 검사를 시작했습니다.', 'Game file validation started.'),
            action_fn=self.proxy.validate_files,
            restore_focus_to=self.btn_validate,
        )

    def _on_focus_login(self, _evt: wx.CommandEvent) -> None:
        if not guard_action_available(self):
            return
        self._run_async(
            i18n.pick('엘리트 런처 창으로 이동 중...', 'Focusing Elite Launcher window...'),
            self.proxy.focus_launcher_for_login,
            lambda _res: self._set_feedback(i18n.pick('엘리트 런처 창을 활성화했습니다.', 'Elite Launcher window focused.')),
            restore_focus_to=None,
            guard_focus=False,
        )

    def _on_version_choice_changed(self, _evt: wx.CommandEvent) -> None:
        """Record version selection locally with zero EDLaunch.exe interaction until Play/Update/Validate."""
        if self._suppress_version_events or self._closing:
            return
        idx = self.choice_version.GetSelection()
        if idx == wx.NOT_FOUND or idx >= len(self._versions):
            return
        chosen = self._versions[idx]
        cur_idx = match_selected_version_index(
            self._state.selected_product,
            self._versions,
            default_index=wx.NOT_FOUND,
        )
        if cur_idx != wx.NOT_FOUND and cur_idx == idx:
            self._selected_version_override = None
            self._set_feedback(i18n.t('현재 런처 버전: {v}', 'Current launcher version: {v}', v=chosen))
        else:
            self._selected_version_override = chosen
            self._set_feedback(
                i18n.t(
                    '선택 버전: {v} (실행·검사 시 자동 적용)',
                    'Selected version: {v} (applied on launch or maintenance)',
                    v=chosen,
                ),
            )

    def _set_option_checkbox(self, cb: wx.CheckBox, value: bool) -> None:
        self._suppress_option_events = True
        try:
            cb.SetValue(value)
        finally:
            self._suppress_option_events = False

    def _on_toggle_option(self, part_id: str, _evt: wx.CommandEvent) -> None:
        if self._suppress_option_events:
            return
        cb = self._option_checkboxes[part_id]
        previous_val = not bool(cb.GetValue())
        if self._busy or self._closing:
            self._set_option_checkbox(cb, previous_val)
            guard_action_available(self)
            return

        def _done(new_val: object) -> None:
            self._set_option_checkbox(cb, bool(new_val))
            self._set_feedback(
                i18n.t(
                    '{name}: {state}', '{name}: {state}',
                    name=cb.GetLabel(),
                    state=i18n.pick('켜짐', 'On') if new_val else i18n.pick('꺼짐', 'Off'),
                ),
            )

        def _revert(_err: Exception) -> None:
            self._set_option_checkbox(cb, previous_val)

        self._run_async(
            i18n.pick('옵션 변경 중...', 'Toggling option...'),
            lambda: self.proxy.toggle_option(part_id),
            _done,
            on_error=_revert,
            restore_focus_to=cb,
            guard_focus=True,
            needs_launcher_input=self._state.page != 'settings',
        )

    def _on_apply_language(self, _evt: wx.CommandEvent) -> None:
        if not guard_action_available(self):
            return
        idx = self.choice_launcher_lang.GetSelection()
        if idx == wx.NOT_FOUND or idx >= len(self._languages):
            return
        chosen = self._languages[idx].label

        def _done(_res: object) -> None:
            # Applying launcher language can reload or leave the settings page.
            self._settings_loaded_for = None
            self._set_feedback(
                i18n.t('런처 언어를 {lang}(으)로 적용했습니다.', 'Applied launcher language: {lang}.', lang=chosen),
            )

        self._run_async(
            i18n.t('런처 언어 적용 중: {lang}', 'Applying launcher language: {lang}', lang=chosen),
            lambda: self.proxy.select_language(chosen),
            _done,
            restore_focus_to=self.btn_apply_lang,
            guard_focus=True,
            needs_launcher_input=self._state.page != 'settings',
        )

    def _on_news_selected(self, evt: wx.ListEvent) -> None:
        show_selected_news_article(self, evt.GetIndex())
