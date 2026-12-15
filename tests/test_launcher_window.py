"""Headless wxPython GUI smoke tests for the window-only NVDA launcher frame."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch

import wx

from elite_access import i18n
from elite_access.launcher_controller import LauncherController
from elite_access.launcher_settings import (
    LauncherSettings,
    VALID_LANGUAGES,
    load_launcher_settings,
    save_launcher_settings,
)
from elite_access.launcher_window import (
    LauncherFrame,
    ShortcutHelpDialog,
    WINDOW_TITLES,
    WINDOW_TITLE_EN,
    WINDOW_TITLE_KO,
    _activate_existing_window,
    window_title,
)


def _extract_mnemonic(label: str) -> str | None:
    match = re.search(r'(?<!&)&([A-Za-z0-9])', label)
    return match.group(1).upper() if match else None


class LauncherWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = wx.App.Get() or wx.App(False)

    def setUp(self):
        self._prev_lang = i18n.get_language_setting()
        self.addCleanup(i18n.set_language, self._prev_lang)
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.project = Path(self.td.name)
        save_launcher_settings(self.project, LauncherSettings(auto_attach=False, language='ko'))
        self.fake_speech = Mock(available=Mock(return_value=True), name='prism')
        self.controller = LauncherController(
            self.project,
            process_finder=lambda _exe: [],
            speech_factory=lambda: self.fake_speech,
            preset_status_fn=lambda **_kw: {'active': False, 'ship_preset': 'KeyboardMouseOnly'},
            preset_apply_fn=lambda **_kw: {'active': True, 'ship_preset': 'EliteAccessKeyboard'},
            preset_restore_fn=lambda **_kw: {'active': False, 'ship_preset': 'KeyboardMouseOnly'},
        )
        self.addCleanup(self.controller.shutdown)

    def _assert_unique_mnemonics(self, frame: LauncherFrame) -> None:
        controls = [
            frame.btn_toggle,
            frame.btn_reconnect,
            frame.btn_restart,
            frame.btn_exit,
            frame.lbl_verbosity,
            frame.lbl_language,
            frame.chk_horizon,
            frame.chk_proximity,
            frame.chk_post_jump,
            frame.chk_auto_attach,
            frame.chk_eddn,
            frame.btn_preset_apply,
            frame.btn_preset_restore,
            frame.btn_speech_test,
            frame.btn_help,
        ]
        seen: dict[str, str] = {}
        for ctrl in controls:
            label = ctrl.GetLabel()
            mnemonic = _extract_mnemonic(label)
            self.assertIsNotNone(mnemonic, f'Missing mnemonic in label: {label!r}')
            assert mnemonic is not None
            self.assertNotIn(
                mnemonic,
                seen,
                f'Duplicate mnemonic &{mnemonic}: {label!r} conflicts with {seen.get(mnemonic)!r}',
            )
            seen[mnemonic] = label

    def test_window_only_frame_exposes_accessible_controls_and_persists_settings(self):
        with i18n.use_language('ko'):
            frame = LauncherFrame(self.controller, auto_start=False)
            try:
                self.assertEqual(frame.GetTitle(), WINDOW_TITLE_KO)
                self.assertEqual(window_title(), WINDOW_TITLE_KO)
                self.assertEqual(frame.notebook.GetPageCount(), 4)
                self.assertEqual(
                    [frame.notebook.GetPageText(i) for i in range(4)],
                    ['모드', '엘리트 런처', '런처 설정', 'GalNet / 뉴스'],
                )
                # Game not running -> opens on Elite Launcher tab with unified Steam launcher gate
                self.assertEqual(frame.notebook.GetSelection(), frame.launcher_tabs.controls_page_index)
                self.assertEqual(frame.btn_launch_game.GetLabel(), '엘리트 런처 열기 - Steam(&P)')
                # Window-only: no TaskBarIcon attribute anywhere on frame
                self.assertFalse(hasattr(frame, 'tray_icon'))
                self.assertEqual(frame.status_ctrl.GetName(), '현재 상태')
                self.assertEqual(frame.choice_verbosity.GetName(), '안내량')
                self.assertEqual(frame.choice_language.GetName(), '언어')
                self.assertEqual(frame.choice_language.GetItems(), ['자동 (Windows)', '한국어', 'English'])
                self.assertEqual(frame.log_ctrl.GetName(), '최근 활동 로그')
                self.assertIn('모드 상태:', frame.status_ctrl.GetValue())
                self._assert_unique_mnemonics(frame)

                # Change verbosity via wx.Choice event
                frame.choice_verbosity.SetSelection(2)  # verbose
                frame._on_verbosity_changed(wx.CommandEvent(wx.wxEVT_CHOICE))
                self.assertEqual(load_launcher_settings(self.project).verbosity, 'verbose')

                # Toggle checkboxes
                self.assertTrue(frame.chk_proximity.GetValue())
                self.assertFalse(frame.chk_eddn.GetValue())
                frame.chk_horizon.SetValue(False)
                frame.chk_proximity.SetValue(False)
                frame.chk_post_jump.SetValue(False)
                frame.chk_auto_attach.SetValue(True)
                frame.chk_eddn.SetValue(True)
                frame._on_checkbox_changed(wx.CommandEvent(wx.wxEVT_CHECKBOX))
                saved = load_launcher_settings(self.project)
                self.assertFalse(saved.horizon_beacon_enabled)
                self.assertFalse(saved.proximity_audio_enabled)
                self.assertFalse(saved.post_jump_avoidance_enabled)
                self.assertTrue(saved.auto_attach)
                self.assertTrue(saved.eddn_enabled)

                # Trigger speech test & preset buttons
                frame._on_speech_test(wx.CommandEvent(wx.wxEVT_BUTTON))
                self.fake_speech.speak.assert_called()
                frame._on_preset_apply(wx.CommandEvent(wx.wxEVT_BUTTON))
                self.assertTrue(self.controller.snapshot().preset_active)
                frame._on_preset_restore(wx.CommandEvent(wx.wxEVT_BUTTON))
                self.assertFalse(self.controller.snapshot().preset_active)

                # Shortcut help dialog constructs cleanly with accessible text control
                dlg = ShortcutHelpDialog(frame, self.controller.shortcut_help_text())
                try:
                    self.assertEqual(dlg.GetTitle(), '단축키 도움말')
                    self.assertEqual(dlg.text_ctrl.GetName(), '단축키 도움말 내용')
                    self.assertEqual(dlg.close_btn.GetLabel(), '닫기(&C)')
                    self.assertIn('왼쪽 Alt + P', dlg.text_ctrl.GetValue())
                    self.assertIn('왼쪽 Alt + B', dlg.text_ctrl.GetValue())
                finally:
                    dlg.Destroy()
            finally:
                frame.Close()
                self._app.ProcessPendingEvents()

    def test_live_language_switch_ko_to_en_and_back_refreshes_entire_frame(self):
        frame = LauncherFrame(self.controller, auto_start=False)
        try:
            self.assertEqual(frame.GetTitle(), WINDOW_TITLE_KO)
            self.assertEqual(frame.choice_language.GetSelection(), VALID_LANGUAGES.index('ko'))
            self.assertEqual(frame.btn_toggle.GetLabel(), '안내 시작(&S)')
            self._assert_unique_mnemonics(frame)

            # Switch to English via the Language selector control
            frame.choice_language.SetSelection(VALID_LANGUAGES.index('en'))
            frame._on_language_changed(wx.CommandEvent(wx.wxEVT_CHOICE))
            self._app.ProcessPendingEvents()

            self.assertEqual(i18n.current_language(), 'en')
            self.assertEqual(load_launcher_settings(self.project).language, 'en')
            self.assertEqual(frame.GetTitle(), WINDOW_TITLE_EN)
            self.assertEqual(frame.status_box.GetLabel(), 'Current Status')
            self.assertEqual(frame.ctrl_box.GetLabel(), 'Mod Controls')
            self.assertEqual(frame.settings_box.GetLabel(), 'Accessibility Settings')
            self.assertEqual(frame.tools_box.GetLabel(), 'Tools & Keyboard Preset')
            self.assertEqual(frame.log_box.GetLabel(), 'Recent Activity Log')
            self.assertEqual(frame.btn_toggle.GetLabel(), '&Start Guidance')
            self.assertIn('&EDDN', frame.chk_eddn.GetLabel())
            self.assertEqual(frame.btn_reconnect.GetLabel(), '&Reconnect Mod')
            self.assertEqual(frame.btn_launch_game.GetLabel(), 'Open Elite Launcher - Steam (&P)')
            self.assertEqual(
                [frame.notebook.GetPageText(i) for i in range(4)],
                ['Mod', 'Elite Launcher', 'Launcher Settings', 'GalNet & News'],
            )
            self.assertEqual(frame.btn_restart.GetLabel(), 'Restart &Launcher')
            self.assertEqual(frame.btn_exit.GetLabel(), 'E&xit (Keep Game)')
            self.assertEqual(frame.choice_verbosity.GetItems(), ['Quiet', 'Normal', 'Verbose'])
            self.assertEqual(frame.choice_verbosity.GetName(), 'Verbosity')
            self.assertEqual(frame.choice_language.GetItems(), ['Auto (Windows)', 'Korean', 'English'])
            self.assertEqual(frame.choice_language.GetName(), 'Mod Language')
            self.assertEqual(frame.choice_language.GetSelection(), VALID_LANGUAGES.index('en'))
            self.assertEqual(frame.status_ctrl.GetName(), 'Current Status')
            self.assertEqual(frame.log_ctrl.GetName(), 'Recent Activity Log')
            self.assertEqual(frame.chk_proximity.GetLabel(), 'Enable Pr&oximity Audio Alerts')
            self.assertIn('Mod status:', frame.status_ctrl.GetValue())
            self.assertIn('Language: English', frame.status_ctrl.GetValue())
            self._assert_unique_mnemonics(frame)

            # Active/waiting snapshot updates toggle button label to English Pause mnemonic
            active_snap = replace(self.controller.snapshot(), active_or_waiting=True)
            frame.apply_snapshot(active_snap)
            self.assertEqual(frame.btn_toggle.GetLabel(), '&Pause Guidance')
            self._assert_unique_mnemonics(frame)

            # ShortcutHelpDialog renders in English while English is active
            dlg_en = ShortcutHelpDialog(frame, self.controller.shortcut_help_text())
            try:
                self.assertEqual(dlg_en.GetTitle(), 'Shortcut Help')
                self.assertEqual(dlg_en.text_ctrl.GetName(), 'Shortcut help content')
                self.assertEqual(dlg_en.close_btn.GetLabel(), '&Close')
                self.assertIn('Left Alt + P', dlg_en.text_ctrl.GetValue())
                self.assertIn('Left Alt + B', dlg_en.text_ctrl.GetValue())
            finally:
                dlg_en.Destroy()

            # Switch back to Korean live
            frame.choice_language.SetSelection(VALID_LANGUAGES.index('ko'))
            frame._on_language_changed(wx.CommandEvent(wx.wxEVT_CHOICE))
            self._app.ProcessPendingEvents()

            self.assertEqual(i18n.current_language(), 'ko')
            self.assertEqual(load_launcher_settings(self.project).language, 'ko')
            self.assertEqual(frame.GetTitle(), WINDOW_TITLE_KO)
            self.assertEqual(frame.btn_toggle.GetLabel(), '안내 시작(&S)')
            self.assertEqual(frame.choice_language.GetItems(), ['자동 (Windows)', '한국어', 'English'])
            self.assertEqual(frame.choice_language.GetSelection(), VALID_LANGUAGES.index('ko'))
            self.assertIn('모드 상태:', frame.status_ctrl.GetValue())
            self._assert_unique_mnemonics(frame)
        finally:
            frame.Close()
            self._app.ProcessPendingEvents()

    def test_activate_existing_window_searches_all_localized_titles(self):
        fake_user32 = MagicMock()
        # Simulate an already-running window whose title is in English
        fake_user32.FindWindowW.side_effect = lambda _cls, title: 0xBEEF if title == WINDOW_TITLE_EN else 0
        with patch('elite_access.launcher_window.os.name', 'nt'), \
             patch('elite_access.launcher_window.ctypes.WinDLL', return_value=fake_user32):
            self.assertTrue(_activate_existing_window())
        searched = [call.args[1] for call in fake_user32.FindWindowW.call_args_list]
        self.assertEqual(searched, list(WINDOW_TITLES))
        fake_user32.ShowWindow.assert_called_once_with(0xBEEF, 9)
        fake_user32.SetForegroundWindow.assert_called_once_with(0xBEEF)

        # Returns False when no localized title matches
        fake_user32.reset_mock()
        fake_user32.FindWindowW.side_effect = None
        fake_user32.FindWindowW.return_value = 0
        with patch('elite_access.launcher_window.os.name', 'nt'), \
             patch('elite_access.launcher_window.ctypes.WinDLL', return_value=fake_user32):
            self.assertFalse(_activate_existing_window())
        fake_user32.ShowWindow.assert_not_called()


if __name__ == '__main__':
    unittest.main()
