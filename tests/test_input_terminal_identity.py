"""Original process capability and observer shutdown with pure fake Win32 APIs."""
from dataclasses import replace
import threading
import unittest
from unittest.mock import Mock, patch

from elite_access import process_control as pc
from elite_access.product_provider import ProductContext
from elite_access.runtime import ProductWorker
from elite_access.windows_input_observer import OWNER_EXITED, OWNER_STOPPING, WindowsInputObserver
from input_fakes import Clock, FakeAPI, wait_for
from test_owned_process import FakeProcessAPI


class InputTerminalIdentityTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeProcessAPI()
        self.identity = self.api.identity.copy()
        access = pc._owned_rights(False, False)
        native = self.api.new_handle(access)
        self.owner = pc.OwnedProcessHandle._adopt(self.api, native, self.identity, access,
                                                 {'kind': 'fake_adopted_capability'})
        self.addCleanup(self.owner.close)
        self.worker = object.__new__(ProductWorker)
        self.worker.owned_handle = self.owner
        self.worker.stop = threading.Event()
        self.context = ProductContext('a' * 64, 'fixture', 1, self.identity['pid'],
                                      self.identity['creation'], self.identity['path'])
        self.worker.context = self.context
        self.worker.state = {'session_id': 'fixture', 'generation': 1,
                             'game': self.identity.copy(), 'game_owned': True}

    def observer(self):
        api = FakeAPI()
        api.pid = self.context.pid
        observer = WindowsInputObserver(self.context, self.owner, owner_check=self.worker._input_owner_verdict,
                                        stop=self.worker.stop, _api_factory=lambda: api, _clock_ns=Clock())
        self.addCleanup(lambda: (api.remove_allowed.set(), observer.stop(1)))
        self.assertIsNone(observer.start()['error'])
        self.assertTrue(observer.gate.can_observe())
        return observer, api

    def fail_image_query(self):
        self.api.QueryFullProcessImageNameW.side_effect = OSError(5, 'private image failure')

    def test_signaled_original_exit_survives_unavailable_image_query(self):
        self.api.WaitForSingleObject.return_value = 0
        self.api.QueryFullProcessImageNameW.reset_mock()
        self.api.GetProcessId.reset_mock()
        self.api.GetProcessTimes.reset_mock()
        self.fail_image_query()
        self.assertIs(self.worker.input_owner_check(self.context, self.owner), OWNER_EXITED)
        self.api.QueryFullProcessImageNameW.assert_not_called()
        self.api.GetProcessId.assert_called_once_with(self.owner.handle)
        self.api.GetProcessTimes.assert_called_once()
        self.assertEqual(self.api.GetProcessTimes.call_args.args[0], self.owner.handle)
        self.assertEqual(self.api.WaitForSingleObject.call_count, 2)
        self.assertEqual({call.args[0] for call in self.api.WaitForSingleObject.call_args_list}, {self.owner.handle})
        self.api.OpenProcess.assert_not_called()
        self.api.TerminateProcess.assert_not_called()

    def test_terminal_identity_query_failures_remain_unverified(self):
        self.api.WaitForSingleObject.return_value = 0
        self.api.QueryFullProcessImageNameW.reset_mock()
        for name in ('GetProcessId', 'GetProcessTimes'):
            with self.subTest(api=name), patch.object(self.api, name, return_value=0):
                self.assertIs(self.worker.input_owner_check(self.context, self.owner), False)
        self.api.QueryFullProcessImageNameW.assert_not_called()
        self.api.OpenProcess.assert_not_called()

    def test_reused_numeric_handle_with_changed_pid_or_creation_is_rejected(self):
        native = self.owner.handle
        self.assertTrue(self.api.CloseHandle(native))  # Simulate unsupported out-of-band close.
        self.api.access[native] = self.owner.granted_access
        self.api.WaitForSingleObject.return_value = 0
        self.api.QueryFullProcessImageNameW.reset_mock()
        for changed in ('pid', 'creation'):
            with self.subTest(changed=changed):
                self.api.identity = {**self.identity, changed: self.identity[changed] + 1}
                self.assertIs(self.worker.input_owner_check(self.context, self.owner), False)
        self.api.QueryFullProcessImageNameW.assert_not_called()
        self.api.OpenProcess.assert_not_called()

    def test_owner_close_between_terminal_proofs_rejects_reused_numeric_handle(self):
        original_probe = self.owner.probe
        native = self.owner.handle
        self.api.WaitForSingleObject.return_value = 0
        self.api.GetProcessId.reset_mock()
        self.api.GetProcessTimes.reset_mock()

        def probe_then_close():
            proof = original_probe()
            self.owner.close()
            self.api.access[native] = self.owner.granted_access
            return proof

        with patch.object(self.owner, 'probe', side_effect=probe_then_close):
            self.assertIs(self.worker.input_owner_check(self.context, self.owner), False)
        self.assertIsNone(self.owner.handle)
        self.api.WaitForSingleObject.assert_called_once_with(native, 0)
        self.api.GetProcessId.assert_not_called()
        self.api.GetProcessTimes.assert_not_called()

    def test_running_identity_query_is_still_required(self):
        self.fail_image_query()
        self.assertIs(self.worker.input_owner_check(self.context, self.owner), False)
        self.api.QueryFullProcessImageNameW.assert_called()

    def test_stop_during_verified_terminal_probe_is_stopping(self):
        fake_get_exit_code = self.api.GetExitCodeProcess.side_effect

        def exit_and_stop(handle, output):
            self.worker.stop.set()
            return fake_get_exit_code(handle, output)

        self.api.WaitForSingleObject.return_value = 0
        self.api.GetExitCodeProcess.side_effect = exit_and_stop
        self.assertIs(self.worker.input_owner_check(self.context, self.owner), OWNER_STOPPING)
        self.assertEqual(self.api.GetExitCodeProcess.call_count, 2)

    def test_missing_or_changed_second_exit_proof_is_rejected(self):
        self.api.WaitForSingleObject.side_effect = [0, 0x102]
        self.assertIs(self.worker.input_owner_check(self.context, self.owner), False)
        self.api.WaitForSingleObject.side_effect = [0, 0]
        fake_get_exit_code = self.api.GetExitCodeProcess.side_effect

        def differing_code(handle, output):
            fake_get_exit_code(handle, output)
            output._obj.value += self.api.GetExitCodeProcess.call_count
            return 1

        self.api.GetExitCodeProcess.side_effect = differing_code
        self.assertIs(self.worker.input_owner_check(self.context, self.owner), False)

    def test_foreign_context_handle_and_epoch_are_rejected_even_if_stop_set(self):
        self.worker.stop.set()
        self.assertIs(self.worker.input_owner_check(replace(self.context), self.owner), False)
        self.assertIs(self.worker.input_owner_check(self.context, Mock()), False)
        self.worker.state['generation'] += 1
        self.assertIs(self.worker.input_owner_check(self.context, self.owner), False)
        self.api.WaitForSingleObject.assert_not_called()

    def test_published_identity_changes_during_exit_cannot_become_stop(self):
        for key, value in (('pid', True), ('creation', 7), ('path', 'C:/other.exe')):
            with self.subTest(key=key):
                self.worker.stop.clear()
                self.worker.state['game'] = self.identity.copy()
                self.api.WaitForSingleObject.return_value = 0

                def change_identity(handle, output):
                    self.worker.state['game'][key] = value
                    self.worker.stop.set()
                    return self.api.exit_code(handle, output)

                self.api.GetExitCodeProcess.side_effect = change_identity
                self.assertIs(self.worker.input_owner_check(self.context, self.owner), False)

    def test_closed_original_handle_remains_unverified(self):
        self.owner.close()
        self.assertIs(self.worker.input_owner_check(self.context, self.owner), False)
        self.api.WaitForSingleObject.assert_not_called()
        self.api.OpenProcess.assert_not_called()

    def test_observer_verified_exit_revokes_output_and_unhooks_on_original_thread(self):
        observer, api = self.observer()
        self.fail_image_query()
        self.api.WaitForSingleObject.return_value = 0
        wait_for(lambda: observer.status()['owner_exit_verified'] or observer.status()['error'])
        self.assertTrue(observer.stop(1).complete)
        status = observer.status()
        self.assertTrue(status['owner_exit_verified'])
        self.assertIsNone(status['error'])
        self.assertFalse(observer.gate.can_observe())
        self.assertEqual(len({x[1] for x in api.calls if x[0] in ('install', 'unhook')}), 1)

    def test_running_failure_retains_specific_bounded_reason_after_later_exit(self):
        observer, _ = self.observer()
        self.fail_image_query()
        wait_for(lambda: observer.status()['error'])
        self.api.WaitForSingleObject.return_value = 0
        self.assertTrue(observer.stop(1).complete)
        status = observer.status()
        self.assertEqual(status['error'], 'input_observer_RuntimeError')
        self.assertEqual(status['error_detail']['stage'], 'sample_owner')
        self.assertEqual(status['error_detail']['reason'], 'input_original_owner_changed')
        self.assertEqual(status['error_detail']['owner_check_failure'], 'running_identity_unverified')
        self.assertNotIn('private image failure', repr(status))
        self.assertFalse(status['owner_exit_verified'])
        self.assertFalse(observer.gate.can_observe())


if __name__ == '__main__':
    unittest.main()
