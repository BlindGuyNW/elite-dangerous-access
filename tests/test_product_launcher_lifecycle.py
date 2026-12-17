"""Whole-worker launcher lifecycle regressions; no real process, input or NVDA.

Import the shared fixture module rather than its TestCase class so unittest
discovery collects only this module's lifecycle tests.
"""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'tests'), str(ROOT)]

import test_product_runtime as fixtures
from elite_access.runtime import session_bootstrap
from elite_access.desktop import _check_stop
from elite_access.i18n import use_language
from elite_access.windows import HotkeyConflictError, hotkey_conflict_message


class ProductLauncherLifecycleTests(unittest.TestCase):
    def make_worker(self):
        case = fixtures.ProductWorkerTests(methodName='runTest')
        case.setUp()
        self.addCleanup(case.doCleanups)
        worker = case.worker
        worker.owned_handle = None
        worker.state.update(game=None, game_owned=False, owned_game_handle_retained=False)
        return case, worker

    def bootstrap_patches(self, case):
        stack = case.stack
        stack.enter_context(patch.object(session_bootstrap, 'discover_install', return_value=case.worker.install))
        stack.enter_context(patch.object(session_bootstrap, 'read_bindings', return_value={}))
        stack.enter_context(patch.object(session_bootstrap, 'TraceStore', return_value=case.worker.store))

    def test_user_stop_during_readiness_is_clean_closed_without_play(self):
        case, worker = self.make_worker()
        self.bootstrap_patches(case)
        def cancel(*_args, **kwargs):
            self.assertIs(kwargs['stop'], worker.stop)
            worker.stop.set()
            _check_stop(worker.stop)
        case.desktop.return_value.launcher.side_effect = cancel
        worker.run()
        self.assertEqual(worker.state['phase'], 'closed')
        self.assertNotEqual(worker.state.get('stop_reason'), 'startup_failed')
        self.assertIsNone(worker.state.get('last_error'))
        case.desktop.return_value.call.assert_not_called()
        case.acquire.assert_not_called()
        self.assertNotIn('launch', worker.state)
        self.assertIsNone(worker.hotkeys)
        self.assertIsNone(worker.transport)

    def test_login_required_whole_worker_retains_action_and_no_play(self):
        case, worker = self.make_worker()
        self.bootstrap_patches(case)
        case.desktop.return_value.launcher.return_value = {
            'pid': 12, 'creation': 100, 'path': 'fixture-launcher'}
        case.desktop.return_value.call.return_value = {
            'kind': 'launcher_login_required', 'button': 'log in', 'enabled': True}
        worker.run()
        self.assertEqual(worker.state['required_user_action'], 'launcher_login')
        self.assertEqual(worker.state['last_error'], 'launcher_authentication_required')
        self.assertEqual(worker.state['phase'], 'failed')
        self.assertEqual([call.args[0] for call in case.desktop.return_value.call.call_args_list], ['inspect'])
        self.assertNotIn('launch', worker.state)
        case.acquire.assert_not_called()
        self.assertIsNone(worker.hotkeys)
        self.assertIsNone(worker.transport)

    def test_stop_during_final_inspection_is_clean_closed_without_play(self):
        case, worker = self.make_worker()
        self.bootstrap_patches(case)
        case.desktop.return_value.launcher.return_value = {
            'pid': 12, 'creation': 100, 'path': 'fixture-launcher'}
        def cancel(action, *_args, **kwargs):
            self.assertEqual(action, 'inspect')
            self.assertIs(kwargs['stop'], worker.stop)
            worker.stop.set()
            _check_stop(worker.stop)
        case.desktop.return_value.call.side_effect = cancel
        worker.run()
        self.assertEqual(worker.state['phase'], 'closed')
        self.assertIsNone(worker.state.get('last_error'))
        self.assertEqual([call.args[0] for call in case.desktop.return_value.call.call_args_list], ['inspect'])
        case.acquire.assert_not_called()
        self.assertNotIn('launch', worker.state)

    def test_genuine_uia_error_is_not_hidden_by_concurrent_stop(self):
        case, worker = self.make_worker()
        self.bootstrap_patches(case)
        def fail(*_args, **_kwargs):
            worker.stop.set()
            raise RuntimeError('UIA control is not unique')
        case.desktop.return_value.launcher.side_effect = fail
        worker.run()
        self.assertEqual(worker.state['phase'], 'failed')
        self.assertEqual(worker.state.get('last_error'), 'UIA control is not unique')
        case.desktop.return_value.call.assert_not_called()
        case.acquire.assert_not_called()

    def test_hotkey_conflict_speaks_reason_and_fix_in_both_languages(self):
        for lang, expected in (('en', 'Another program is using'), ('ko', '다른 프로그램이')):
            with self.subTest(lang=lang):
                case, worker = self.make_worker()
                # The shared fixture pins Korean; switch after it is built.
                self.enterContext(use_language(lang))
                self.bootstrap_patches(case)
                case.transport_class.return_value.available.return_value = True
                message = hotkey_conflict_message(['F12'])
                case.hotkeys_class.return_value.__enter__.side_effect = HotkeyConflictError(message)
                notices = []
                with patch.object(worker, 'notice', side_effect=lambda text, **_kw: notices.append(text)):
                    worker.run()
                self.assertEqual(worker.state['phase'], 'failed')
                self.assertEqual(notices, [message])
                self.assertIn(expected, message)
                self.assertIn('Ctrl+Alt+F12', message)
                case.acquire.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)
