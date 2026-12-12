"""Running-to-exited owner race using the real Python capability and fake Win32."""
from dataclasses import replace
import ctypes
import unittest

from elite_access import process_control as pc
from elite_access.windows_input_observer import OWNER_EXITED, OWNER_STOPPING, _OwnerCheckFailure
from input_fakes import wait_for
import test_input_terminal_identity as fixtures


class RunningOwnerTransitionTests(unittest.TestCase):
    setUp = fixtures.InputTerminalIdentityTests.setUp
    observer = fixtures.InputTerminalIdentityTests.observer

    def fail_image(self, *, wait_result=0, winerror=6, stop=False, change=None):
        def fail(*args):
            self.api.WaitForSingleObject.return_value = wait_result
            if stop:
                self.worker.stop.set()
            if change is not None:
                change()
            ctypes.set_last_error(winerror)
            return 0

        self.api.QueryFullProcessImageNameW.side_effect = fail

    def verdict(self):
        return self.worker._input_owner_verdict(self.context, self.owner)

    def test_live_identity_success_uses_original_path_and_no_second_wait(self):
        self.api.QueryFullProcessImageNameW.reset_mock()
        self.assertIs(self.verdict(), True)
        self.api.QueryFullProcessImageNameW.assert_called_once()
        self.api.WaitForSingleObject.assert_called_once_with(self.owner.handle, 0)
        self.api.GetExitCodeProcess.assert_not_called()

    def test_image_error_during_exit_verifies_original_terminal_owner(self):
        self.fail_image()
        self.api.GetProcessId.reset_mock()
        self.api.GetProcessTimes.reset_mock()
        self.api.QueryFullProcessImageNameW.reset_mock()
        self.assertIs(self.verdict(), OWNER_EXITED)
        self.assertEqual([c.args for c in self.api.WaitForSingleObject.call_args_list], [(self.owner.handle, 0)] * 2)
        self.assertEqual([c.args for c in self.api.GetProcessId.call_args_list], [(self.owner.handle,)] * 2)
        self.assertEqual([c.args[0] for c in self.api.GetProcessTimes.call_args_list], [self.owner.handle] * 2)
        self.api.QueryFullProcessImageNameW.assert_called_once()
        self.api.GetExitCodeProcess.assert_called_once()
        self.api.OpenProcess.assert_not_called()
        self.api.TerminateProcess.assert_not_called()

    def test_verified_exit_race_obeys_stop_and_foreign_cycle(self):
        self.fail_image(stop=True)
        self.assertIs(self.verdict(), OWNER_STOPPING)
        for mode in ('generation', 'context', 'saved_path'):
            with self.subTest(mode=mode):
                self.worker.stop.clear()
                self.api.WaitForSingleObject.return_value = 0x102
                self.worker.context = self.context
                self.worker.state['generation'] = self.context.generation
                self.worker.state['game'] = self.identity.copy()

                def change():
                    if mode == 'generation':
                        self.worker.state['generation'] += 1
                    elif mode == 'context':
                        self.worker.context = replace(self.context)
                    else:
                        self.worker.state['game']['path'] = 'C:/foreign.exe'

                self.fail_image(stop=True, change=change)
                expected = (_OwnerCheckFailure.GAME_IDENTITY_MISMATCH if mode == 'saved_path'
                            else _OwnerCheckFailure.CYCLE_CHANGED)
                self.assertIs(self.verdict(), expected)

    def test_image_query_failure_without_terminal_proof_remains_error(self):
        cases = ((0x102, True, pc._TerminalRecheck.STILL_RUNNING),
                 (0xffffffff, True, pc._TerminalRecheck.WAIT_FAILED),
                 (0, False, pc._TerminalRecheck.EXIT_CODE_UNAVAILABLE))
        original_exit = self.api.GetExitCodeProcess.side_effect
        for status, code_ok, expected in cases:
            with self.subTest(status=status, code_ok=code_ok):
                self.worker.stop.clear()
                self.api.WaitForSingleObject.return_value = 0x102
                self.api.GetExitCodeProcess.side_effect = original_exit if code_ok else lambda *args: 0
                self.fail_image(wait_result=status, stop=True)
                verdict = self.verdict()
                self.assertIs(verdict.stage, pc._RunningOwnerStage.IMAGE_QUERY_FAILED)
                self.assertIs(verdict.terminal_recheck, expected)
                self.assertFalse(verdict.exit_verified)

    def test_pre_query_failure_or_contradictory_identity_never_rechecks_exit(self):
        for mode in ('pid_error', 'times_error', 'pid_mismatch', 'creation_mismatch', 'path_mismatch'):
            with self.subTest(mode=mode):
                self.api.identity = self.identity.copy()
                self.api.GetProcessId.side_effect = lambda _: self.api.identity['pid']
                self.api.GetProcessTimes.side_effect = self.api.times
                self.api.WaitForSingleObject.reset_mock()
                self.api.QueryFullProcessImageNameW.reset_mock()
                self.api.QueryFullProcessImageNameW.side_effect = self.api.path
                if mode.endswith('error'):
                    def fail(*args):
                        ctypes.set_last_error(5)
                        return 0

                    name = 'GetProcessId' if mode == 'pid_error' else 'GetProcessTimes'
                    getattr(self.api, name).side_effect = fail
                    expected = pc._RunningOwnerStage.PID_CREATION_QUERY_FAILED
                elif mode == 'path_mismatch':
                    self.api.identity['path'] = 'C:/different.exe'
                    expected = pc._RunningOwnerStage.IMAGE_PATH_MISMATCH
                else:
                    self.api.identity[mode.split('_')[0]] += 1
                    expected = pc._RunningOwnerStage.PID_CREATION_MISMATCH
                verdict = self.verdict()
                self.assertIs(verdict.stage, expected)
                self.assertIs(verdict.terminal_recheck, pc._TerminalRecheck.NOT_ATTEMPTED)
                self.api.WaitForSingleObject.assert_called_once_with(self.owner.handle, 0)
                if mode != 'path_mismatch':
                    self.api.QueryFullProcessImageNameW.assert_not_called()
                if mode.endswith('error'):
                    self.assertEqual(verdict.failed_numeric_api.value, name)
                    self.assertEqual(verdict.winerror, 5)

    def test_reused_raw_handle_and_terminal_pid_creation_failure_are_rejected(self):
        for mode in ('pid', 'creation', 'query', 'closed'):
            with self.subTest(mode=mode):
                self.api.identity = self.identity.copy()
                self.api.GetProcessTimes.side_effect = self.api.times
                self.api.WaitForSingleObject.return_value = 0x102

                def after_image_check():
                    if mode == 'query':
                        def fail(*args):
                            ctypes.set_last_error(5)
                            return 0

                        self.api.GetProcessTimes.side_effect = fail
                    elif mode == 'closed':
                        self.owner.close()
                    else:
                        native = self.owner.handle
                        self.assertTrue(self.api.CloseHandle(native))
                        self.api.access[native] = self.owner.granted_access
                        self.api.identity[mode] += 1

                self.fail_image(change=after_image_check)
                verdict = self.verdict()
                expected = {'query': pc._TerminalRecheck.IDENTITY_QUERY_FAILED,
                            'closed': pc._TerminalRecheck.WAIT_FAILED}.get(mode, pc._TerminalRecheck.IDENTITY_MISMATCH)
                self.assertIs(verdict.terminal_recheck, expected)
                self.assertFalse(verdict.exit_verified)
                if mode == 'query':
                    self.assertEqual(verdict.terminal_winerror, 5)
                    self.assertIs(verdict.failed_numeric_api, pc._OwnerQueryAPI.GET_PROCESS_TIMES)

    def test_missing_numeric_winerror_does_not_recheck(self):
        self.api.QueryFullProcessImageNameW.side_effect = OSError('private message')
        verdict = self.verdict()
        self.assertIs(verdict.stage, pc._RunningOwnerStage.IMAGE_QUERY_FAILED)
        self.assertIsNone(verdict.winerror)
        self.assertIs(verdict.terminal_recheck, pc._TerminalRecheck.NOT_ATTEMPTED)
        self.api.WaitForSingleObject.assert_called_once_with(self.owner.handle, 0)

    def test_own_observer_ends_or_preserves_the_first_typed_error(self):
        observer, _ = self.observer()
        self.fail_image(wait_result=0x102)
        wait_for(lambda: observer.status()['error'])
        detail = observer.status()['error_detail']
        self.assertEqual(detail['owner_check_failure'], 'running_identity_unverified')
        self.assertEqual(detail['owner_identity_stage'], 'image_query_failed')
        self.assertEqual(detail['owner_identity_winerror'], 6)
        self.assertEqual(detail['owner_terminal_recheck'], 'still_running')
        self.api.WaitForSingleObject.return_value = 0
        self.assertTrue(observer.stop(1).complete)
        self.assertEqual(observer.status()['error_detail'], detail)
        self.assertFalse(observer.status()['owner_exit_verified'])
        self.assertFalse(observer.gate.can_observe())

    def test_observer_accepts_verified_race_and_unhooks_on_its_own_thread(self):
        observer, api = self.observer()
        self.fail_image()
        wait_for(lambda: observer.status()['owner_exit_verified'] or observer.status()['error'])
        self.assertTrue(observer.stop(1).complete)
        self.assertTrue(observer.status()['owner_exit_verified'])
        self.assertIsNone(observer.status()['error'])
        self.assertFalse(observer.gate.can_observe())
        self.assertEqual(len({entry[1] for entry in api.calls if entry[0] in ('install', 'unhook')}), 1)
