"""Non-blocking Win32 foreground focus guard scoped strictly to EDLaunch.exe.

Prevents Elite Dangerous Launcher (EDLaunch.exe) from stealing NVDA focus during
cold startup or background UIA operations while never interfering with other
applications or with EliteDangerous64.exe once the game launches.
"""
from __future__ import annotations

import time
from typing import Callable

import wx

from .launcher_event_monitor import WinForegroundEventHook
from .launcher_uia_proxy import (
    force_foreground_hwnd,
    get_foreground_pid,
    lock_foreground_window,
)


class LauncherFocusGuard:
    """Event-driven ``SetWinEventHook(EVENT_SYSTEM_FOREGROUND)`` focus reclaim controller."""

    def __init__(
        self,
        notebook: wx.Notebook,
        *,
        is_closing: Callable[[], bool],
        is_game_running: Callable[[], bool],
        get_edlaunch_pid: Callable[[], int | None],
        restore_focus: Callable[[wx.Window | None], bool] | None = None,
        get_fg_pid: Callable[[], int | None] = get_foreground_pid,
        lock_fg_window: Callable[[bool], bool] = lock_foreground_window,
        force_fg_hwnd: Callable[[int], bool] = force_foreground_hwnd,
    ) -> None:
        self._notebook = notebook
        self._is_closing = is_closing
        self._is_game_running = is_game_running
        self._get_edlaunch_pid = get_edlaunch_pid
        self._restore_focus = restore_focus
        self._get_fg_pid = get_fg_pid
        self._lock_fg_window = lock_fg_window
        self._force_fg_hwnd = force_fg_hwnd

        self.allow_launcher_focus = False
        self.action_needs_launcher_input = False
        self.reclaim_pending = False
        self.guard_until = 0.0
        self.guard_target: wx.Window | None = None
        self.hook = WinForegroundEventHook(self.on_foreground_pid_changed)

    def arm(self, duration_s: float, *, target: wx.Window | None = None) -> None:
        """Lock foreground + install Win32 EVENT_SYSTEM_FOREGROUND hook strictly against EDLaunch.exe."""
        if self._is_closing():
            return
        self.allow_launcher_focus = False
        self.guard_until = max(self.guard_until, time.monotonic() + max(0.5, duration_s))
        if target is not None:
            self.guard_target = target
        self._lock_fg_window(True)
        self.hook.start()
        fg_pid = self._get_fg_pid()
        if fg_pid is not None:
            self.on_foreground_pid_changed(fg_pid)

    def disarm(self, *, allow_launcher_focus: bool = False) -> None:
        self.allow_launcher_focus = allow_launcher_focus
        self.guard_until = 0.0
        self.guard_target = None
        self.hook.stop()
        self._lock_fg_window(False)

    def trim_to_settle(self, settle_s: float) -> None:
        if self.guard_until > 0.0:
            self.guard_until = min(self.guard_until, time.monotonic() + settle_s)

    def restore_window_focus(self, target: wx.Window | None) -> bool:
        if self._is_closing():
            return False
        ok = False
        try:
            top = wx.GetTopLevelParent(self._notebook)
            if top is not None:
                top.Raise()
                ok = bool(self._force_fg_hwnd(int(top.GetHandle())))
                if (
                    ok
                    and not self.allow_launcher_focus
                    and not self.action_needs_launcher_input
                    and time.monotonic() <= self.guard_until
                ):
                    self._lock_fg_window(True)
            if target is not None and target.IsEnabled():
                target.SetFocus()
        except RuntimeError:
            return False
        return ok

    def on_foreground_pid_changed(self, fg_pid: int) -> None:
        """WinEvent callback: defer focus reclaim via CallAfter so we never freeze the UI thread."""
        if (
            self._is_closing()
            or self.allow_launcher_focus
            or self.action_needs_launcher_input
            or time.monotonic() > self.guard_until
        ):
            if not self.action_needs_launcher_input and (
                self.allow_launcher_focus or time.monotonic() > self.guard_until
            ):
                self.disarm(allow_launcher_focus=self.allow_launcher_focus)
            return
        if self._is_game_running():
            self.disarm(allow_launcher_focus=True)
            return
        ed_pid = self._get_edlaunch_pid()
        if ed_pid is not None and fg_pid == ed_pid and not self.reclaim_pending:
            self.reclaim_pending = True
            try:
                wx.CallAfter(self.reclaim_focus_deferred)
            except RuntimeError:
                self.reclaim_pending = False

    def reclaim_focus_deferred(self, retries_left: int = 5) -> None:
        self.reclaim_pending = False
        if (
            self._is_closing()
            or self.allow_launcher_focus
            or self.action_needs_launcher_input
            or time.monotonic() > self.guard_until
        ):
            return
        ed_pid = self._get_edlaunch_pid()
        if ed_pid is not None and self._get_fg_pid() == ed_pid:
            restore_fn = self._restore_focus or self.restore_window_focus
            ok = restore_fn(self.guard_target)
            if not ok and retries_left > 0:
                self.reclaim_pending = True
                try:
                    wx.CallLater(250, self.reclaim_focus_deferred, retries_left - 1)
                except RuntimeError:
                    self.reclaim_pending = False
