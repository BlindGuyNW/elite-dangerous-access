"""Accessible wxPython dialog for inspecting, downloading, and confirming updates."""
from __future__ import annotations

from pathlib import Path
import shutil
import tempfile
import threading
from typing import Any, Callable

import wx

from . import i18n
from .updater import (
    StagedUpdate,
    UpdateCancelledError,
    UpdateCheckResult,
    consume_update_result_file,
    download_and_stage_update,
    format_update_check_summary,
)


def consume_temp_update_result(result_file: Path | None) -> dict[str, Any] | None:
    """Consume a post-update result file only when it resides inside the OS temp directory."""
    if result_file is None:
        return None
    try:
        temp_root = Path(tempfile.gettempdir()).resolve(strict=False)
        resolved = Path(result_file).resolve(strict=False)
        if not resolved.is_relative_to(temp_root):
            return None
    except OSError:
        return None
    return consume_update_result_file(resolved)


def prompt_uac_confirmation(parent: wx.Window, title: str) -> bool:
    """Ask for explicit confirmation before triggering a Windows UAC elevation prompt."""
    return wx.MessageBox(
        i18n.pick(
            '설치 폴더가 읽기 전용이므로 파일을 교체하기 위해 Windows 관리자 권한(UAC) 승인이 필요합니다. '
            '계속하면 관리자 권한 창이 열리며, 업데이트 완료 후 실행기는 일반 권한으로 다시 시작됩니다.',
            'The install folder is read-only, so Windows administrator approval (UAC) is required to replace files. '
            'After updating, the launcher will restart with standard user permissions. Continue?',
        ),
        title,
        wx.OK | wx.CANCEL | wx.ICON_INFORMATION,
        parent,
    ) == wx.OK


def update_button_label(result: UpdateCheckResult | None, *, checking: bool = False) -> str:
    if checking:
        return i18n.pick('업데이트 확인 중...(&G)', 'Checking Updates... (&G)')
    if result is not None and result.remote is not None:
        if result.status == 'hotfix_available':
            return i18n.t(
                '핫픽스 있음 (v{ver}) (&G)',
                'Hotfix Available (v{ver}) (&G)',
                ver=result.remote.version,
            )
        if result.status == 'update_available':
            return i18n.t(
                '업데이트 있음 (v{ver}) (&G)',
                'Update Available (v{ver}) (&G)',
                ver=result.remote.version,
            )
    return i18n.pick('업데이트 확인(&G)', 'Check for Updates (&G)')


def _format_size(num_bytes: int) -> str:
    if num_bytes >= 1024 * 1024:
        return f'{num_bytes / (1024 * 1024):.1f} MB'
    if num_bytes >= 1024:
        return f'{num_bytes / 1024:.0f} KB'
    return f'{num_bytes} B'


def build_update_dialog_summary(
    result: UpdateCheckResult,
    *,
    game_running: bool,
    needs_uac: bool,
) -> str:
    lines = [format_update_check_summary(result)]
    cur = result.installed.version or i18n.pick('알 수 없음', 'unknown')
    lines.append(i18n.t('현재 버전: v{ver}', 'Current version: v{ver}', ver=cur.lstrip('v')))
    if result.remote is not None:
        tag_label = result.remote.tag
        if result.status == 'hotfix_available':
            lines.append(
                i18n.t(
                    '새 릴리즈: {tag} (같은 태그 핫픽스)',
                    'Latest release: {tag} (same-tag hotfix)',
                    tag=tag_label,
                ),
            )
        else:
            lines.append(i18n.t('새 릴리즈: {tag}', 'Latest release: {tag}', tag=tag_label))
        if result.remote.zip_size > 0:
            lines.append(
                i18n.t(
                    '다운로드 크기: {size}',
                    'Download size: {size}',
                    size=_format_size(result.remote.zip_size),
                ),
            )
    if not result.can_apply:
        if result.installed.is_git_checkout:
            lines.append(
                i18n.pick(
                    '개발 체크아웃(.git)에서는 자동 교체가 비활성화되어 있습니다. git pull을 사용하세요.',
                    'Automatic replacement is disabled in a Git checkout. Use git pull instead.',
                ),
            )
        else:
            lines.append(
                i18n.pick(
                    '포터블 설치가 아니므로 GitHub 릴리즈에서 수동으로 업데이트하세요.',
                    'This is not a portable install. Please update manually from the GitHub release.',
                ),
            )
    else:
        if game_running:
            lines.append(
                i18n.pick(
                    '안내: 게임은 닫히지 않지만 업데이트 재시작 중 몇 초간 음성 안내가 멈춥니다.',
                    'Note: The game will not be closed, but voice guidance pauses for a few seconds during restart.',
                ),
            )
        if needs_uac:
            lines.append(
                i18n.pick(
                    '안내: 설치 폴더가 읽기 전용입니다. 파일 교체를 위해 Windows 관리자 권한(UAC) 승인이 필요하며, 완료 후 실행기는 일반 권한으로 다시 시작됩니다.',
                    'Note: The install folder is read-only. Windows administrator approval (UAC) will be requested to swap files, and the launcher will restart with standard permissions.',
                ),
            )
    return '\r\n'.join(lines)


class UpdateDialog(wx.Dialog):
    """Accessible dialog displaying an available update and managing download/staging."""

    def __init__(
        self,
        parent: wx.Window | None,
        result: UpdateCheckResult,
        *,
        game_running: bool = False,
        needs_uac: bool = False,
        download_fn: Callable[..., StagedUpdate] = download_and_stage_update,
        on_log: Callable[[str], None] | None = None,
        on_notice: Callable[[str], Any] | None = None,
    ) -> None:
        title = (
            i18n.pick('모드 핫픽스 업데이트', 'Mod Hotfix Update')
            if result.status == 'hotfix_available'
            else i18n.pick('모드 업데이트 사용 가능', 'Mod Update Available')
        )
        super().__init__(
            parent,
            title=title,
            size=(620, 480),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.result = result
        self._game_running = bool(game_running)
        self._needs_uac = bool(needs_uac)
        self._download_fn = download_fn
        self._on_log = on_log
        self._on_notice = on_notice
        self._cancel_event = threading.Event()
        self._downloading = False
        self._closed = False
        self._last_progress_pct = -1
        self._last_progress_bytes = 0
        self._worker_thread: threading.Thread | None = None
        self.staged_update: StagedUpdate | None = None
        self.download_failed = False

        panel = wx.Panel(self)
        self._panel = panel
        sizer = wx.BoxSizer(wx.VERTICAL)

        summary_text = build_update_dialog_summary(
            result, game_running=self._game_running, needs_uac=self._needs_uac,
        )
        self.summary_ctrl = wx.TextCtrl(
            panel,
            value=summary_text,
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.VSCROLL,
            size=(-1, 130),
        )
        self.summary_ctrl.SetName(i18n.pick('업데이트 요약', 'Update summary'))
        sizer.Add(self.summary_ctrl, 0, wx.EXPAND | wx.ALL, 10)

        notes_lbl = wx.StaticText(panel, label=i18n.pick('릴리즈 노트(&N):', 'Release &notes:'))
        sizer.Add(notes_lbl, 0, wx.LEFT | wx.RIGHT, 10)
        raw_notes = (result.remote.body if result.remote is not None else '') or ''
        notes_text = raw_notes.strip() or i18n.pick(
            '등록된 릴리즈 노트가 없습니다.', 'No release notes provided.',
        )
        self.notes_ctrl = wx.TextCtrl(
            panel,
            value=notes_text,
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.VSCROLL,
        )
        self.notes_ctrl.SetName(i18n.pick('릴리즈 노트', 'Release notes'))
        sizer.Add(self.notes_ctrl, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        self.progress_label = wx.StaticText(panel, label='')
        sizer.Add(self.progress_label, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
        self.gauge = wx.Gauge(panel, range=100)
        self.gauge.SetName(i18n.pick('업데이트 진행률', 'Update progress'))
        sizer.Add(self.gauge, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_update = wx.Button(
            panel,
            label=i18n.pick('지금 업데이트(&U)', '&Update Now'),
        )
        self.btn_later = wx.Button(
            panel,
            id=wx.ID_CANCEL,
            label=(
                i18n.pick('나중에(&L)', '&Later')
                if result.can_apply
                else i18n.pick('닫기(&C)', '&Close')
            ),
        )
        self.btn_cancel = wx.Button(
            panel,
            label=i18n.pick('취소(&C)', '&Cancel'),
        )
        self.btn_cancel.Hide()
        self.btn_update.Enable(bool(result.can_apply))

        btn_row.AddStretchSpacer()
        btn_row.Add(self.btn_update, 0, wx.RIGHT, 6)
        btn_row.Add(self.btn_cancel, 0, wx.RIGHT, 6)
        btn_row.Add(self.btn_later, 0)
        sizer.Add(btn_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        panel.SetSizer(sizer)
        self.btn_update.Bind(wx.EVT_BUTTON, self._on_start_update)
        self.btn_cancel.Bind(wx.EVT_BUTTON, self._on_cancel_download)
        self.btn_later.Bind(wx.EVT_BUTTON, self._on_later)
        self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)
        self.Bind(wx.EVT_CLOSE, self._on_close)
        if result.can_apply:
            self.btn_update.SetDefault()
        else:
            self.btn_later.SetDefault()
        self.summary_ctrl.SetFocus()

    def _emit_log(self, msg: str) -> None:
        if callable(self._on_log):
            try:
                self._on_log(msg)
            except Exception:
                pass

    def _emit_notice(self, msg: str) -> None:
        if callable(self._on_notice):
            try:
                self._on_notice(msg)
            except Exception:
                pass

    def _on_char_hook(self, evt: wx.KeyEvent) -> None:
        if evt.GetKeyCode() == wx.WXK_ESCAPE and evt.GetModifiers() == 0 and self._downloading:
            self._on_cancel_download()
            return
        evt.Skip()

    def _set_downloading(self, active: bool, *, restore_focus: bool = True) -> None:
        self._downloading = active
        if active:
            self.btn_cancel.SetLabel(i18n.pick('취소(&C)', '&Cancel'))
            self.btn_cancel.Show(True)
            self.btn_cancel.Enable(True)
            self.SetEscapeId(self.btn_cancel.GetId())
            self.btn_cancel.SetFocus()
            self.btn_update.Enable(False)
            self.btn_later.Show(False)
        else:
            self.btn_update.Enable(bool(self.result.can_apply))
            self.btn_later.Show(True)
            self.SetEscapeId(wx.ID_CANCEL)
            if restore_focus:
                target = self.btn_update if self.btn_update.IsEnabled() else self.btn_later
                target.SetFocus()
            self.btn_cancel.Enable(False)
            self.btn_cancel.Show(False)
        self._panel.Layout()
        self.Layout()

    def _on_start_update(self, _evt: wx.CommandEvent | None = None) -> None:
        if self._downloading or not self.result.can_apply:
            return
        self._cancel_event.clear()
        self.download_failed = False
        self._last_progress_pct = -1
        self._last_progress_bytes = 0
        self.gauge.SetValue(0)
        self.progress_label.SetLabel(
            i18n.pick('업데이트를 다운로드하고 검증하는 중입니다...', 'Downloading and verifying update...'),
        )
        self._set_downloading(True)
        self._emit_log(i18n.pick('업데이트 다운로드를 시작합니다.', 'Starting update download.'))
        self._worker_thread = threading.Thread(
            target=self._run_download, name='launcher-update-download', daemon=True,
        )
        self._worker_thread.start()

    def _run_download(self) -> None:
        def _progress(downloaded: int, total: int | None) -> None:
            if total and total > 0:
                pct = max(0, min(100, int((downloaded * 100) // total)))
                if pct == self._last_progress_pct and downloaded < total:
                    return
                self._last_progress_pct = pct
            else:
                if downloaded - self._last_progress_bytes < 131072:
                    return
                self._last_progress_bytes = downloaded
            self._safe_call_after(self._on_progress, downloaded, total)

        try:
            staged = self._download_fn(
                self.result,
                progress_cb=_progress,
                cancel_event=self._cancel_event,
            )
            if self._closed:
                shutil.rmtree(staged.staging_root, ignore_errors=True)
            elif self._cancel_event.is_set():
                shutil.rmtree(staged.staging_root, ignore_errors=True)
                self._safe_call_after(self._on_cancelled)
            elif not self._safe_call_after(self._on_staged, staged):
                shutil.rmtree(staged.staging_root, ignore_errors=True)
        except UpdateCancelledError:
            self._safe_call_after(self._on_cancelled)
        except Exception as err:
            self._safe_call_after(self._on_failed, str(err))

    def _safe_call_after(self, fn: Callable[..., Any], *args: Any) -> bool:
        if self._closed:
            return False
        try:
            wx.CallAfter(fn, *args)
            return True
        except RuntimeError:
            return False

    def _on_progress(self, downloaded: int, total: int | None) -> None:
        if self._closed or self._cancel_event.is_set():
            return
        if total and total > 0:
            pct = max(0, min(100, int((downloaded * 100) // total)))
            self.gauge.SetValue(pct)
            if pct >= 100:
                self.progress_label.SetLabel(
                    i18n.pick('압축 해제 및 해시 검증 중입니다...', 'Extracting and verifying hashes...'),
                )
            else:
                self.progress_label.SetLabel(
                    i18n.t(
                        '다운로드 중: {pct}% ({done} / {total})',
                        'Downloading: {pct}% ({done} / {total})',
                        pct=pct,
                        done=_format_size(downloaded),
                        total=_format_size(total),
                    ),
                )
        else:
            self.gauge.Pulse()
            self.progress_label.SetLabel(
                i18n.t('다운로드 중: {done}', 'Downloading: {done}', done=_format_size(downloaded)),
            )

    def _on_staged(self, staged: StagedUpdate) -> None:
        if self._closed:
            shutil.rmtree(staged.staging_root, ignore_errors=True)
            return
        if self._cancel_event.is_set():
            shutil.rmtree(staged.staging_root, ignore_errors=True)
            self._on_cancelled()
            return
        self.staged_update = staged
        self.gauge.SetValue(100)
        self._set_downloading(False, restore_focus=False)
        if self.IsModal():
            self.EndModal(wx.ID_OK)

    def _on_cancelled(self) -> None:
        if self._closed:
            return
        msg = i18n.pick('업데이트 다운로드가 취소되었습니다.', 'Update download was cancelled.')
        self.progress_label.SetLabel(msg)
        self.gauge.SetValue(0)
        self._set_downloading(False)
        self._emit_log(msg)
        wx.MessageBox(msg, self.GetTitle(), wx.OK | wx.ICON_INFORMATION, self)

    def _on_failed(self, detail: str) -> None:
        if self._closed:
            return
        self.download_failed = True
        msg = i18n.t(
            '업데이트 준비에 실패했습니다: {err}',
            'Failed to prepare update: {err}',
            err=detail,
        )
        self.progress_label.SetLabel(msg)
        self.gauge.SetValue(0)
        self._set_downloading(False)
        self._emit_log(msg)
        wx.MessageBox(msg, self.GetTitle(), wx.OK | wx.ICON_ERROR, self)

    def _on_cancel_download(self, _evt: wx.CommandEvent | None = None) -> None:
        if not self._downloading or self._cancel_event.is_set():
            return
        self._cancel_event.set()
        msg = i18n.pick('취소하는 중입니다...', 'Cancelling...')
        self.progress_label.SetLabel(msg)
        self.btn_cancel.SetLabel(i18n.pick('취소 중...', 'Cancelling...'))
        if wx.Window.FindFocus() is self.btn_cancel:
            self.summary_ctrl.SetFocus()
        self.btn_cancel.Enable(False)
        self._panel.Layout()
        self._emit_notice(msg)

    def _on_later(self, _evt: wx.CommandEvent | None = None) -> None:
        if self._downloading:
            self._on_cancel_download()
            return
        self._closed = True
        if self.IsModal():
            self.EndModal(wx.ID_CANCEL)

    def _on_close(self, evt: wx.CloseEvent) -> None:
        self._closed = True
        self._cancel_event.set()
        if self.IsModal():
            self.EndModal(wx.ID_CANCEL)
        else:
            evt.Skip()
