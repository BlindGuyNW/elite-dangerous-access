import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from elite_access import i18n
from elite_access.desktop import Desktop, DesktopCancelled


class LauncherReadinessTests(unittest.TestCase):
    def setUp(self):
        self._lang_ctx = i18n.use_language('ko')
        self._lang_ctx.__enter__()
        self.addCleanup(self._lang_ctx.__exit__, None, None, None)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        helper = root / 'build/runner/desktop-helper.exe'
        helper.parent.mkdir(parents=True)
        helper.write_bytes(b'non-executable fixture')
        self.desktop = Desktop(root)
        self.target = {'pid': 17, 'creation': 100, 'path': 'C:/fixture/EDLaunch.exe'}
        self.now = 0.0
        self.addCleanup(patch.stopall)
        patch('elite_access.desktop.time.monotonic', side_effect=lambda: self.now).start()
        self.sleep = patch('elite_access.desktop.time.sleep', side_effect=self.advance).start()
        self.processes = patch('elite_access.desktop.processes', return_value=[self.target]).start()
        self.same_process = patch('elite_access.desktop.same_process', return_value=True).start()
        self.spawn = patch('elite_access.desktop.subprocess.Popen').start()
        self.run = patch('elite_access.desktop.subprocess.run').start()

    def advance(self, duration):
        self.now += duration

    @staticmethod
    def result(kind, **fields):
        return Mock(returncode=0, stdout=json.dumps({'kind': kind, **fields}))

    def ready(self):
        return self.result('launcher', product='Elite Dangerous: Horizons (FORC-FDEV-DO-38-IN-40)',
                           button='Play', enabled=True)

    def pending(self, reason='no_visible_primary_window'):
        return self.result('launcher_initializing', reason=reason)

    def assert_inspect_only(self):
        self.assertTrue(self.run.call_count)
        self.assertEqual({call.args[0][1] for call in self.run.call_args_list}, {'inspect'})

    def test_cold_start_launches_once_then_waits_for_window_and_controls(self):
        self.processes.side_effect = [[], [], [self.target], [self.target], [self.target]]
        self.run.side_effect = [self.pending(), self.pending('missing_launcher_controls'), self.ready()]
        self.assertEqual(self.desktop.launcher(self.target['path']), self.target)
        self.assertEqual(self.spawn.call_count, 1)
        self.assertEqual(self.run.call_count, 3)
        self.assertEqual(self.now, 1.0)
        self.assert_inspect_only()
        self.assertTrue(all(0 < call.kwargs['timeout'] <= 30 for call in self.run.call_args_list))

    def test_existing_initializing_launcher_is_not_launched_again(self):
        self.run.side_effect = [self.pending(), self.ready()]
        self.assertEqual(self.desktop.launcher(self.target['path']), self.target)
        self.spawn.assert_not_called()
        self.assertEqual(self.run.call_count, 2)
        self.assert_inspect_only()

    def test_login_is_terminal_read_only_state_without_retry_or_launch(self):
        self.run.return_value = self.result('launcher_login_required', button='Log In', enabled=True)
        self.assertEqual(self.desktop.launcher(self.target['path']), self.target)
        self.spawn.assert_not_called()
        self.assertEqual(self.run.call_count, 1)
        self.sleep.assert_not_called()
        self.assert_inspect_only()

    def test_login_inspection_never_invokes_play(self):
        self.run.return_value = self.result('launcher_login_required', button='Log In', enabled=True)
        with self.assertRaisesRegex(RuntimeError, 'Live Horizons'):
            self.desktop.call('play', self.target)
        self.assertEqual(self.run.call_count, 1)
        self.assert_inspect_only()

    def test_process_identity_is_pinned_during_initialization(self):
        replacement = dict(self.target, pid=18)
        self.processes.side_effect = [[self.target], [replacement]]
        self.run.return_value = self.pending()
        with self.assertRaisesRegex(RuntimeError, '프로세스가 변경'):
            self.desktop.launcher(self.target['path'])
        self.assertEqual(self.run.call_count, 1)
        self.spawn.assert_not_called()

    def test_same_pid_with_new_creation_is_not_accepted(self):
        self.processes.side_effect = [[self.target], [dict(self.target, creation=101)]]
        self.run.return_value = self.pending()
        with self.assertRaisesRegex(RuntimeError, '프로세스가 변경'):
            self.desktop.launcher(self.target['path'])
        self.assertEqual(self.run.call_count, 1)

    def test_vanished_pinned_process_is_not_relaunched(self):
        self.processes.side_effect = [[self.target], []]
        self.run.return_value = self.pending()
        with self.assertRaisesRegex(RuntimeError, '프로세스가 변경'):
            self.desktop.launcher(self.target['path'])
        self.spawn.assert_not_called()

    def test_multiple_launcher_processes_fail_before_inspection(self):
        self.processes.return_value = [self.target, dict(self.target, pid=18)]
        with self.assertRaisesRegex(RuntimeError, '여러 개'):
            self.desktop.launcher(self.target['path'])
        self.run.assert_not_called()
        self.spawn.assert_not_called()

    def test_duplicate_windows_or_control_error_is_never_retried(self):
        for message in ('target must have exactly one visible primary window',
                        'UIA control is not unique', 'launcher login and Play states are ambiguous'):
            with self.subTest(message=message):
                self.run.reset_mock()
                self.run.return_value = Mock(returncode=1, stderr=message)
                with self.assertRaisesRegex(RuntimeError, message):
                    self.desktop.launcher(self.target['path'])
                self.assertEqual(self.run.call_count, 1)
                self.spawn.assert_not_called()

    def test_pending_timeout_is_bounded_and_never_invokes_play(self):
        self.run.return_value = self.pending()
        with self.assertRaisesRegex(RuntimeError, '시간이 초과'):
            self.desktop.launcher(self.target['path'])
        self.assertEqual(self.now, 30)
        self.assert_inspect_only()
        self.assertTrue(all(0 < call.kwargs['timeout'] <= 30 for call in self.run.call_args_list))
        self.spawn.assert_not_called()

    def test_unknown_pending_reason_fails_without_retry(self):
        self.run.return_value = self.pending('unverified_state')
        with self.assertRaisesRegex(RuntimeError, '확인할 수 없습니다'):
            self.desktop.launcher(self.target['path'])
        self.assertEqual(self.run.call_count, 1)

    def test_stop_during_poll_prevents_further_inspection(self):
        stop = Mock()
        stop.is_set.return_value = False
        stop.wait.side_effect = lambda duration: setattr(stop.is_set, 'return_value', True)
        self.run.return_value = self.pending()
        with self.assertRaisesRegex(DesktopCancelled, '중지 요청'):
            self.desktop.launcher(self.target['path'], stop=stop)
        self.assertEqual(self.run.call_count, 1)
        stop.wait.assert_called_once_with(0.25)
        self.spawn.assert_not_called()

    def test_stop_before_start_has_no_launch_or_inspection(self):
        stop = threading.Event()
        stop.set()
        with self.assertRaisesRegex(DesktopCancelled, '중지 요청'):
            self.desktop.launcher(self.target['path'], stop=stop)
        self.spawn.assert_not_called()
        self.run.assert_not_called()
        self.processes.assert_not_called()

    def test_identity_change_after_native_inspection_rejects_result(self):
        self.same_process.side_effect = [True, True, False]
        self.run.return_value = self.ready()
        with self.assertRaisesRegex(RuntimeError, '프로세스가 변경'):
            self.desktop.launcher(self.target['path'])
        self.assertEqual(self.run.call_count, 1)

    def test_inspection_overall_deadline_is_not_renewed(self):
        def late_result(*args, **kwargs):
            self.advance(30)
            return self.ready()
        self.run.side_effect = late_result
        with self.assertRaisesRegex(RuntimeError, '시간이 초과'):
            self.desktop.launcher(self.target['path'])
        self.assertEqual(self.run.call_count, 1)
        self.assertEqual(self.run.call_args.kwargs['timeout'], 30)

    def disabled_play(self):
        return self.result('launcher', product='Elite Dangerous: Horizons (FORC-FDEV-DO-38-IN-40)',
                           button='Play', enabled=False)

    def test_disabled_play_waits_for_same_ready_launcher_without_invoking(self):
        self.run.side_effect = [self.disabled_play(), self.disabled_play(), self.ready()]
        self.assertEqual(self.desktop.launcher(self.target['path']), self.target)
        self.assertEqual(self.now, .5)
        self.assertEqual(self.run.call_count, 3)
        self.assert_inspect_only()
        self.spawn.assert_not_called()

    def test_disabled_play_timeout_is_bounded_and_names_the_pending_button(self):
        self.run.return_value = self.disabled_play()
        with self.assertRaisesRegex(RuntimeError, 'Play 버튼.*시간이 초과'):
            self.desktop.launcher(self.target['path'])
        self.assertEqual(self.now, 30)
        self.assert_inspect_only()
        self.spawn.assert_not_called()

    def test_window_and_disabled_play_share_one_deadline(self):
        calls = []
        def inspect(*args, **kwargs):
            calls.append(self.now)
            self.advance(10)
            return self.pending() if len(calls) == 1 else self.disabled_play()
        self.run.side_effect = inspect
        with self.assertRaisesRegex(RuntimeError, 'Play 버튼.*시간이 초과'):
            self.desktop.launcher(self.target['path'])
        self.assertEqual(len(calls), 3)
        self.assert_inspect_only()
        self.assertEqual([c.kwargs['timeout'] for c in self.run.call_args_list], [30,19.75,9.5])

    def test_stop_while_play_disabled_prevents_next_inspection(self):
        stop = Mock()
        stop.is_set.return_value = False
        stop.wait.side_effect = lambda _: setattr(stop.is_set, 'return_value', True)
        self.run.return_value = self.disabled_play()
        with self.assertRaises(DesktopCancelled):
            self.desktop.launcher(self.target['path'], stop=stop)
        self.assertEqual(self.run.call_count, 1)
        self.assert_inspect_only()

    def test_disabled_play_identity_change_is_never_relaunched(self):
        self.run.return_value = self.disabled_play()
        self.processes.side_effect = [[self.target], [dict(self.target, creation=101)]]
        with self.assertRaisesRegex(RuntimeError, '프로세스가 변경'):
            self.desktop.launcher(self.target['path'])
        self.assertEqual(self.run.call_count, 1)
        self.spawn.assert_not_called()

    def test_login_after_disabled_play_returns_for_user_without_invocation(self):
        self.run.side_effect = [self.disabled_play(), self.result('launcher_login_required',button='Log In',enabled=True)]
        self.assertEqual(self.desktop.launcher(self.target['path']), self.target)
        self.assertEqual(self.run.call_count, 2)
        self.assert_inspect_only()

    def test_other_product_operation_or_untyped_enabled_is_not_retried(self):
        base = dict(product='Elite Dangerous: Horizons (FORC-FDEV-DO-38-IN-40)',button='Play',enabled=False)
        for changed in ({'product':'Elite Dangerous: Odyssey'}, {'button':'Update'},
                        {'button':'Install'}, {'enabled':0}, {'enabled':None}):
            with self.subTest(changed=changed):
                self.run.reset_mock();self.sleep.reset_mock()
                self.run.return_value = self.result('launcher', **{**base,**changed})
                self.assertEqual(self.desktop.launcher(self.target['path']), self.target)
                self.assertEqual(self.run.call_count, 1)
                self.sleep.assert_not_called()
                self.assert_inspect_only()

    def test_readiness_and_cancellation_invariants_hold_under_english_locale(self):
        with i18n.use_language('en'):
            self.assertEqual(i18n.current_language(), 'en')
            # Cold-start ready path
            self.run.side_effect = [self.pending(), self.ready()]
            self.assertEqual(self.desktop.launcher(self.target['path']), self.target)
            self.assert_inspect_only()

            # Multiple launcher processes fail deterministically with RuntimeError
            self.run.reset_mock()
            self.run.side_effect = None
            self.processes.return_value = [self.target, dict(self.target, pid=18)]
            with self.assertRaises(RuntimeError):
                self.desktop.launcher(self.target['path'])
            self.run.assert_not_called()

            # Cancellation raises DesktopCancelled deterministically without invoking helper
            self.processes.return_value = [self.target]
            stop = threading.Event()
            stop.set()
            with self.assertRaises(DesktopCancelled):
                self.desktop.launcher(self.target['path'], stop=stop)


if __name__ == '__main__':
    unittest.main()
