"""Held process capability boundaries; real fixtures are our own Python children."""
import copy
import ctypes
from ctypes import wintypes as W
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from elite_access import process_control as pc


class FakeProcessAPI:
    def __init__(self):
        self.identity = {'pid': 999, 'creation': 0x100000007, 'path': r'C:\fixture\game.exe'}
        self.next_handle = 0x123456789
        self.access = {}
        self.OpenProcess = Mock(side_effect=self.open_process)
        self.DuplicateHandle = Mock(side_effect=self.duplicate)
        self.CloseHandle = Mock(side_effect=self.close)
        self.GetCurrentProcess = Mock(return_value=-1)
        self.GetProcessId = Mock(side_effect=lambda _: self.identity['pid'])
        self.GetProcessTimes = Mock(side_effect=self.times)
        self.QueryFullProcessImageNameW = Mock(side_effect=self.path)
        self.NtQueryObject = Mock(side_effect=self.query_object)
        self.WaitForSingleObject = Mock(return_value=0x102)
        self.GetExitCodeProcess = Mock(side_effect=self.exit_code)
        self.TerminateProcess = Mock(return_value=1)
        self.NtTerminateProcess = Mock(return_value=0)

    def new_handle(self, rights):
        self.next_handle += 1
        self.access[self.next_handle] = rights | 0x1000
        return self.next_handle

    def open_process(self, rights, inherit, pid):
        return self.new_handle(rights)

    def duplicate(self, current, source, target, output, rights, inherit, options):
        # Deliberately permits rights elevation, as real DuplicateHandle can.
        output._obj.value = self.new_handle(rights)
        return 1

    def close(self, handle):
        if handle not in self.access:
            ctypes.set_last_error(6)
            return 0
        del self.access[handle]
        return 1

    def query_object(self, handle, info_class, output, size, length):
        if handle not in self.access:
            return -1073741816  # STATUS_INVALID_HANDLE
        output._obj.GrantedAccess = self.access[handle]
        length._obj.value = ctypes.sizeof(pc._ObjectBasicInformation)
        return 0

    def times(self, handle, creation, *args):
        creation._obj.dwHighDateTime = self.identity['creation'] >> 32
        creation._obj.dwLowDateTime = self.identity['creation'] & 0xffffffff
        return 1

    def path(self, handle, flags, output, length):
        output.value = self.identity['path']
        return 1

    def exit_code(self, handle, output):
        output._obj.value = 73
        return 1


@unittest.skipUnless(os.name == 'nt', 'Windows process handles')
class OwnedProcessTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeProcessAPI()
        self.target = self.api.identity.copy()
        self.launcher = {'pid': 777, 'creation': 0x100000001, 'path': r'C:\fixture\launcher.exe'}
        self.launch = {'id': 'fixture-launch', 'launcher': self.launcher,
                       'requested_filetime': 0x100000004, 'preexisting_games': [],
                       'executable': self.target['path']}
        self.proof = {'verified': True, 'parent_link_verified': True,
                      'launch_id': self.launch['id'], 'game': self.target.copy(),
                      'launcher': self.launcher.copy(),
                      'ancestry': [{**self.launcher, 'child_pid': self.target['pid']}]}
        self.patcher = patch.object(pc, '_owned_process_api', return_value=self.api)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def owned(self):
        capability = pc.OwnedProcessHandle.acquire(self.target, launch=self.launch, provenance=self.proof)
        self.addCleanup(capability.close)
        return capability

    def test_game_opens_once_and_uses_one_64bit_handle_for_wait_and_termination(self):
        owned = self.owned()
        handle = owned.handle
        self.assertGreater(handle, 0xffffffff)
        self.api.OpenProcess.assert_called_once_with(0x100411, False, self.target['pid'])
        with patch.object(pc.win, 'process_identity', side_effect=AssertionError('PID reopen')):
            self.assertEqual(owned.status(), 'running')
            requested = owned.request_termination(exit_code=73)
            self.assertTrue(requested['request_accepted'])
            self.assertFalse(requested['signaled'])
            self.assertFalse(requested['termination_confirmed'])
            self.api.WaitForSingleObject.return_value = 0
            finished = owned.wait_exit(.001)
        self.assertTrue(finished['termination_confirmed'])
        self.assertTrue(finished['signaled'])
        self.assertEqual(finished['exit_code'], 73)
        self.api.TerminateProcess.assert_called_once_with(handle, 73)
        self.assertTrue(all(call.args[0] == handle for call in self.api.WaitForSingleObject.call_args_list))
        self.assertEqual(self.api.OpenProcess.call_count, 1)

    def test_invalid_or_incomplete_launch_proof_never_opens_pid(self):
        changes = [
            ('proof', 'verified', False), ('proof', 'verified', 1),
            ('proof', 'parent_link_verified', False), ('proof', 'launch_id', 'other'),
            ('proof', 'game', {**self.target, 'creation': 42}),
            ('proof', 'launcher', {**self.launcher, 'pid': 42}),
            ('proof', 'ancestry', []), ('proof', 'ancestry', [{**self.launcher, 'child_pid': 42}]),
            ('proof', 'ancestry', [{**self.launcher, 'creation': self.target['creation'] + 1,
                                      'child_pid': self.target['pid']}]),
            ('launch', 'preexisting_games', [self.target]), ('launch', 'requested_filetime', 2**64),
            ('launch', 'requested_filetime', True), ('launch', 'executable', 'other.exe'),
        ]
        for destination, key, value in changes:
            with self.subTest(destination=destination, key=key, value=value):
                launch, proof = copy.deepcopy(self.launch), copy.deepcopy(self.proof)
                (launch if destination == 'launch' else proof)[key] = value
                with self.assertRaises(ValueError):
                    pc.OwnedProcessHandle.acquire(self.target, launch=launch, provenance=proof)
        self.api.OpenProcess.assert_not_called()

    def test_ancestry_cycle_and_launcher_identity_substitution_rejected(self):
        for ancestry in ([{**self.target, 'child_pid': 999}],
                         [{**self.launcher, 'creation': 2, 'child_pid': 999}]):
            with self.subTest(ancestry=ancestry), self.assertRaises(ValueError):
                pc.OwnedProcessHandle.acquire(self.target, launch=self.launch,
                                             provenance={**self.proof, 'ancestry': ancestry})
        self.api.OpenProcess.assert_not_called()

    def test_actual_pid_creation_path_mismatch_closes_once(self):
        for key, value in (('pid', 1000), ('creation', 7), ('path', r'C:\other.exe')):
            with self.subTest(key=key):
                before = self.api.CloseHandle.call_count
                self.api.identity = {**self.target, key: value}
                with self.assertRaisesRegex(RuntimeError, '신원이 변경'):
                    pc.OwnedProcessHandle.acquire(self.target, launch=self.launch, provenance=self.proof)
                self.assertEqual(self.api.CloseHandle.call_count, before + 1)
                self.assertEqual(self.api.access, {})
        self.api.TerminateProcess.assert_not_called()

    def test_failed_open_is_not_exit_or_termination_success(self):
        self.api.OpenProcess.side_effect = None
        self.api.OpenProcess.return_value = None
        ctypes.set_last_error(5)
        with self.assertRaises(OSError):
            self.owned()
        self.api.WaitForSingleObject.assert_not_called()
        self.api.TerminateProcess.assert_not_called()
        self.api.CloseHandle.assert_not_called()

    def test_unknown_actual_access_fails_closed(self):
        self.api.NtQueryObject.side_effect = None
        self.api.NtQueryObject.return_value = -1
        with self.assertRaisesRegex(RuntimeError, '실제 권한'):
            self.owned()
        self.assertEqual(self.api.access, {})

    def test_unexpected_added_handle_rights_are_not_silently_accepted(self):
        def extra_rights(rights, inherit, pid):
            return self.api.new_handle(rights | 0x20)  # PROCESS_VM_WRITE
        self.api.OpenProcess.side_effect = extra_rights
        with self.assertRaises(PermissionError):
            self.owned()
        self.assertEqual(self.api.access, {})

    def test_owned_handle_signaled_with_259_is_exit_not_still_active(self):
        owned = self.owned()
        self.api.WaitForSingleObject.return_value = 0
        def still_active_exit_code(handle, output):
            output._obj.value = 259
            return 1
        self.api.GetExitCodeProcess.side_effect = still_active_exit_code
        result = owned.probe()
        self.assertEqual(result['status'], 'exited')
        self.assertEqual(result['exit_code'], 259)
        self.assertFalse(result['termination_confirmed'])

    def test_natural_exit_never_counts_as_accepted_termination(self):
        owned = self.owned()
        self.api.WaitForSingleObject.return_value = 0
        result = owned.request_termination()
        self.assertEqual(result['status'], 'exited')
        self.assertTrue(result['signaled'])
        self.assertFalse(result['request_accepted'])
        self.assertFalse(result['termination_confirmed'])
        self.api.TerminateProcess.assert_not_called()

    def test_exit_race_after_live_identity_denied_call_is_not_accepted(self):
        owned = self.owned()
        self.api.TerminateProcess.return_value = 0
        self.api.WaitForSingleObject.side_effect = [0x102, 0]
        ctypes.set_last_error(5)
        result = owned.request_termination()
        self.assertEqual(result['error'], 'termination_request_failed')
        self.assertTrue(result['signaled'])
        self.assertEqual(result['status'], 'exited')
        self.assertFalse(result['request_accepted'])
        self.assertFalse(result['termination_confirmed'])

    def test_access_denied_while_still_running_never_proves_exit(self):
        owned = self.owned()
        self.api.TerminateProcess.return_value = 0
        ctypes.set_last_error(5)
        result = owned.request_termination()
        self.assertEqual(result['winerror'], 5)
        self.assertEqual(result['status'], 'running')
        self.assertFalse(result['signaled'])
        self.assertFalse(result['request_accepted'])

    def test_wait_failed_or_exit_code_failed_remains_unknown(self):
        owned = self.owned()
        self.api.WaitForSingleObject.return_value = 0xffffffff
        self.assertEqual(owned.wait_exit(0)['status'], 'unknown')
        self.assertIsNone(owned.probe()['signaled'])
        self.api.WaitForSingleObject.return_value = 0
        self.api.GetExitCodeProcess.side_effect = None
        self.api.GetExitCodeProcess.return_value = 0
        result = owned.wait_exit(0)
        self.assertEqual(result['status'], 'unknown')
        self.assertTrue(result['signaled'])
        self.assertIsNone(result['exit_code'])
        self.assertFalse(result['termination_confirmed'])

    def test_accepted_termination_wait_does_not_requery_terminating_image(self):
        owned = self.owned()
        owned.request_termination()
        self.api.QueryFullProcessImageNameW.side_effect = AssertionError('terminating image is unavailable')
        result = owned.request_termination()
        self.assertTrue(result['request_accepted'])
        self.assertFalse(result['signaled'])
        self.api.WaitForSingleObject.return_value = 0
        self.assertTrue(owned.wait_exit(0)['termination_confirmed'])
        self.assertEqual(self.api.TerminateProcess.call_count, 1)

    def test_identity_unavailable_without_local_request_is_not_inferred_peer_success(self):
        owned = self.owned()
        self.api.QueryFullProcessImageNameW.side_effect = None
        self.api.QueryFullProcessImageNameW.return_value = 0
        self.api.WaitForSingleObject.side_effect = [0x102, 0]
        ctypes.set_last_error(5)
        result = owned.request_termination()
        self.assertTrue(result['signaled'])
        self.assertFalse(result['request_accepted'])
        self.assertFalse(result['termination_confirmed'])
        self.assertEqual(result['error'], 'termination_identity_unavailable')
        self.api.TerminateProcess.assert_not_called()

    def test_independent_duplicate_keeps_its_own_request_ledger(self):
        first = self.owned()
        second = first.duplicate(termination=True, inheritable=False)
        self.addCleanup(second.close)
        self.assertNotEqual(first.handle, second.handle)
        first.request_termination()
        self.api.WaitForSingleObject.return_value = 0
        self.assertTrue(first.wait_exit(0)['termination_confirmed'])
        self.assertFalse(second.request_termination()['request_accepted'])
        self.assertFalse(second.wait_exit(0)['termination_confirmed'])
        self.assertEqual(self.api.TerminateProcess.call_count, 1)

    def test_mismatch_never_terminates_and_identity_property_is_a_copy(self):
        owned = self.owned()
        supplied = owned.identity
        supplied['pid'] = 42
        self.assertEqual(owned.identity, self.target)
        result = owned.request_termination(supplied)
        self.assertEqual(result['error'], 'termination_identity_mismatch')
        self.assertFalse(result['termination_confirmed'])
        self.api.TerminateProcess.assert_not_called()

    def test_request_for_wrong_identity_never_reports_prior_request_as_confirmed(self):
        owned = self.owned()
        owned.request_termination()
        self.api.WaitForSingleObject.return_value = 0
        result = owned.request_termination({**self.target, 'pid': 42})
        self.assertTrue(result['request_accepted'])  # Historical local evidence only.
        self.assertFalse(result['termination_confirmed'])
        self.assertEqual(result['error'], 'termination_identity_mismatch')
        self.assertEqual(self.api.TerminateProcess.call_count, 1)

    def test_duplicate_restricts_access_and_refuses_later_escalation(self):
        owned = self.owned()
        limited = owned.duplicate(read_memory=True)
        self.addCleanup(limited.close)
        self.assertEqual(self.api.DuplicateHandle.call_args.args[4:], (0x100410, True, 0))
        self.assertTrue(limited.can_read_memory)
        self.assertFalse(limited.can_terminate)
        self.assertEqual(limited.request_termination()['error'], 'termination_not_authorized')
        before = self.api.DuplicateHandle.call_count
        with self.assertRaises(PermissionError):
            limited.duplicate(termination=True)
        self.assertEqual(self.api.DuplicateHandle.call_count, before)
        self.api.TerminateProcess.assert_not_called()

    def test_inherited_transfer_validates_restricts_and_consumes_original_once(self):
        original = self.api.new_handle(0x100411)
        adopted = pc.OwnedProcessHandle.from_inherited(original, self.target)
        self.addCleanup(adopted.close)
        self.assertNotEqual(original, adopted.handle)
        self.assertFalse(adopted.can_read_memory)
        self.api.CloseHandle.assert_called_once_with(original)
        self.assertEqual(self.api.DuplicateHandle.call_args.args[4:], (0x100401, False, 0))
        self.api.OpenProcess.assert_not_called()

    def test_inherited_readonly_handle_cannot_be_promoted_even_when_os_would_allow(self):
        original = self.api.new_handle(0x100400)
        with self.assertRaises(PermissionError):
            pc.OwnedProcessHandle.from_inherited(original, self.target, termination=True)
        self.api.DuplicateHandle.assert_not_called()
        self.api.OpenProcess.assert_not_called()
        self.api.CloseHandle.assert_called_once_with(original)

    def test_inherited_wrong_target_and_invalid_identity_are_consumed_without_duplicate(self):
        for expected in ({**self.target, 'pid': 42}, {**self.target, 'creation': True}):
            with self.subTest(expected=expected):
                original = self.api.new_handle(0x100411)
                with self.assertRaises((ValueError, RuntimeError)):
                    pc.OwnedProcessHandle.from_inherited(original, expected)
                self.assertNotIn(original, self.api.access)
        self.api.DuplicateHandle.assert_not_called()
        self.api.OpenProcess.assert_not_called()

    def test_inherited_duplicate_failure_consumes_original_without_pid_fallback(self):
        original = self.api.new_handle(0x100411)
        self.api.DuplicateHandle.side_effect = None
        self.api.DuplicateHandle.return_value = 0
        ctypes.set_last_error(5)
        with self.assertRaises(OSError):
            pc.OwnedProcessHandle.from_inherited(original, self.target)
        self.api.CloseHandle.assert_called_once_with(original)
        self.api.OpenProcess.assert_not_called()
        self.assertEqual(self.api.access, {})

    def test_inherited_final_identity_change_discards_both_handles(self):
        original = self.api.new_handle(0x100411)
        self.api.GetProcessId.side_effect = [self.target['pid'], self.target['pid'] + 1]
        with self.assertRaisesRegex(RuntimeError, '신원이 변경'):
            pc.OwnedProcessHandle.from_inherited(original, self.target)
        self.assertEqual(self.api.CloseHandle.call_count, 2)
        self.assertEqual(self.api.access, {})
        self.api.OpenProcess.assert_not_called()

    def test_invalid_or_already_closed_inherited_handle_cannot_be_adopted(self):
        for invalid in (0, -1, True, (1 << 64) - 1):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                pc.OwnedProcessHandle.from_inherited(invalid, self.target)
        with self.assertRaises(OSError):
            pc.OwnedProcessHandle.from_inherited(0x123456789, self.target)
        self.api.DuplicateHandle.assert_not_called()
        self.api.OpenProcess.assert_not_called()
        self.api.TerminateProcess.assert_not_called()

    def test_timeout_is_bounded_and_not_success(self):
        owned = self.owned()
        result = owned.wait_exit(.0001)
        self.assertEqual(result['error'], 'process_exit_timeout')
        self.api.WaitForSingleObject.assert_called_with(owned.handle, 1)
        for value in (-1, 31, float('nan'), float('inf'), True, '3'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                owned.wait_exit(value)

    def test_native_success_records_only_own_acceptance_and_preserves_unsigned_status(self):
        owned = self.owned()
        result = owned.request_termination_native(exit_code=0xe0425355)
        self.assertTrue(result['request_accepted'])
        self.assertFalse(result['signaled'])
        self.assertFalse(result['termination_confirmed'])
        self.assertFalse(result['termination_pending_verified'])
        self.assertTrue(result['native_call_performed'])
        self.assertEqual(result['native_status'], 0)
        self.assertEqual(result['native_status_hex'], '0x00000000')
        self.assertEqual(result['requested_exit_code'], 0xe0425355)
        self.api.NtTerminateProcess.assert_called_once_with(owned.handle, ctypes.c_int32(0xe0425355).value)
        self.api.TerminateProcess.assert_not_called()

    def test_native_already_terminating_is_distinct_from_request_acceptance_or_exit(self):
        owned = self.owned()
        self.api.NtTerminateProcess.return_value = ctypes.c_int32(0xc000010a).value
        result = owned.request_termination_native()
        self.assertFalse(result['request_accepted'])
        self.assertTrue(result['termination_pending_verified'])
        self.assertEqual(result['native_status'], 0xc000010a)
        self.assertEqual(result['native_status_hex'], '0xc000010a')
        self.assertFalse(result['signaled'])
        self.assertFalse(result['termination_confirmed'])
        self.assertIsNone(result['requested_exit_code'])
        self.api.QueryFullProcessImageNameW.side_effect = AssertionError('terminating image unavailable')
        repeat = owned.request_termination_native()
        self.assertTrue(repeat['termination_pending_verified'])
        self.assertFalse(repeat['native_call_performed'])
        self.assertEqual(self.api.NtTerminateProcess.call_count, 1)
        self.api.WaitForSingleObject.return_value = 0
        completed = owned.wait_exit(0)
        self.assertTrue(completed['signaled'])
        self.assertTrue(completed['termination_pending_verified'])
        self.assertFalse(completed['request_accepted'])
        self.assertFalse(completed['termination_confirmed'])
        owned.close()
        self.assertFalse(owned.probe()['termination_pending_verified'])

    def test_other_native_statuses_including_access_denied_never_verify_pending(self):
        owned = self.owned()
        for status in (0xc0000022, 0xc0000008, 0xc0000024, 0x103, 1, 0xffffffff):
            with self.subTest(status=hex(status)):
                self.api.NtTerminateProcess.return_value = ctypes.c_int32(status).value
                result = owned.request_termination_native()
                self.assertEqual(result['native_status'], status)
                self.assertFalse(result['request_accepted'])
                self.assertFalse(result['termination_pending_verified'])
                self.assertFalse(result['termination_confirmed'])
                self.assertEqual(result['error'], 'native_termination_request_failed')

    def test_win32_access_denied_and_non259_code_do_not_infer_native_pending(self):
        owned = self.owned()
        self.api.TerminateProcess.return_value = 0
        ctypes.set_last_error(5)
        result = owned.request_termination()
        self.assertFalse(result['termination_pending_verified'])
        self.assertIsNone(result['native_status'])
        self.api.NtTerminateProcess.assert_not_called()
        self.api.GetExitCodeProcess.assert_not_called()  # Unsignaled, even if underlying code would be non-259.

    def test_native_unavailable_or_identity_failure_never_sends_a_request(self):
        owned = self.owned()
        native = self.api.NtTerminateProcess
        self.api.NtTerminateProcess = None
        result = owned.request_termination_native()
        self.assertEqual(result['error'], 'native_termination_api_unavailable')
        self.assertFalse(result['termination_pending_verified'])
        self.api.NtTerminateProcess = native
        self.api.QueryFullProcessImageNameW.side_effect = None
        self.api.QueryFullProcessImageNameW.return_value = 0
        result = owned.request_termination_native()
        self.assertEqual(result['error'], 'termination_identity_unavailable')
        self.assertFalse(result['termination_pending_verified'])
        native.assert_not_called()

    def test_native_expected_identity_and_capability_access_remain_required(self):
        owned = self.owned()
        self.assertEqual(owned.request_termination_native({**self.target, 'pid': 42})['error'],
                         'termination_identity_mismatch')
        limited = owned.duplicate()
        self.addCleanup(limited.close)
        self.assertEqual(limited.request_termination_native()['error'], 'termination_not_authorized')
        self.api.NtTerminateProcess.assert_not_called()

    def test_native_request_after_local_win32_acceptance_only_waits(self):
        owned = self.owned()
        owned.request_termination()
        self.api.QueryFullProcessImageNameW.side_effect = AssertionError('terminating image unavailable')
        result = owned.request_termination_native()
        self.assertTrue(result['request_accepted'])
        self.assertFalse(result['native_call_performed'])
        self.assertIsNone(result['native_status'])
        self.api.NtTerminateProcess.assert_not_called()

    def test_native_pending_proof_is_not_copied_to_other_capability(self):
        owned = self.owned()
        other = owned.duplicate(termination=True, inheritable=False)
        self.addCleanup(other.close)
        self.api.NtTerminateProcess.return_value = ctypes.c_int32(0xc000010a).value
        owned.request_termination_native()
        self.assertTrue(owned.probe()['termination_pending_verified'])
        self.assertFalse(other.probe()['termination_pending_verified'])
        self.assertIsNone(other.probe()['native_status'])

    def test_close_failure_retains_handle_for_retry_and_closed_operations_fail(self):
        owned = self.owned()
        handle = owned.handle
        self.api.CloseHandle.side_effect = None
        self.api.CloseHandle.return_value = 0
        ctypes.set_last_error(6)
        with self.assertRaises(OSError):
            owned.close()
        self.assertEqual(owned.handle, handle)
        self.api.CloseHandle.side_effect = self.api.close
        owned.close()
        owned.close()
        self.assertIsNone(owned.handle)
        self.assertEqual(owned.status(), 'unknown')
        self.assertEqual(owned.request_termination()['error'], 'owned_handle_closed')
        self.assertFalse(owned.matches())
        with self.assertRaises(RuntimeError):
            owned.duplicate()


@unittest.skipUnless(os.name == 'nt', 'Own Windows Popen fixtures')
class OwnedProcessFixtureTests(unittest.TestCase):
    def child(self):
        child = subprocess.Popen([sys.executable, '-u', '-c',
                                  'import sys; print("ready", flush=True); sys.stdin.buffer.read(1)'],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(self.cleanup_child, child)
        self.assertEqual(child.stdout.readline(), b'ready\r\n')
        return child

    @staticmethod
    def cleanup_child(child):
        if child.poll() is None:
            child.kill()  # Popen's original handle, only this test's child.
        child.wait(timeout=5)
        for stream in (child.stdin, child.stdout, child.stderr):
            if stream:
                stream.close()

    def test_real_child_original_handle_and_two_independent_capabilities(self):
        child = self.child()
        with pc.OwnedProcessHandle.from_child(child) as owned:
            with owned.duplicate(termination=True, inheritable=False) as peer:
                self.assertEqual(owned.identity['pid'], child.pid)
                self.assertTrue(owned.matches())
                self.assertFalse(owned.can_read_memory)
                with patch.object(pc.win, 'process_identity', side_effect=AssertionError('PID reopen')):
                    accepted = owned.request_termination(exit_code=73)
                    finished = owned.wait_exit(3)
                    peer_result = peer.request_termination()
                self.assertTrue(accepted['request_accepted'])
                self.assertTrue(finished['termination_confirmed'])
                self.assertEqual(finished['exit_code'], 73)
                self.assertFalse(peer_result['request_accepted'])
                self.assertTrue(peer_result['signaled'])
                self.assertFalse(peer_result['termination_confirmed'])
                self.assertEqual(child.wait(timeout=3), 73)

    def test_real_launch_capability_acquires_only_own_fixture_once(self):
        with pc.OwnedProcessHandle.current_readonly() as launcher:
            child = self.child()
            with pc.OwnedProcessHandle.from_child(child, termination=False) as identity_source:
                target = identity_source.identity
            launch = {'id': 'owned-python-fixture', 'launcher': launcher.identity,
                      'requested_filetime': target['creation'] - 1, 'preexisting_games': [],
                      'executable': target['path']}
            proof = {'verified': True, 'parent_link_verified': True, 'launch_id': launch['id'],
                     'game': target, 'launcher': launcher.identity,
                     'ancestry': [{**launcher.identity, 'child_pid': child.pid}]}
            api = pc._owned_process_api()
            api.OpenProcess = Mock(wraps=api.OpenProcess)
            with patch.object(pc, '_owned_process_api', return_value=api):
                with pc.OwnedProcessHandle.acquire(target, launch=launch, provenance=proof) as owned:
                    self.assertTrue(owned.can_read_memory)
                    self.assertTrue(owned.can_terminate)
                    self.assertEqual(owned.identity, target)
                    self.assertTrue(owned.request_termination(exit_code=75)['request_accepted'])
                    self.assertTrue(owned.wait_exit(3)['termination_confirmed'])
            api.OpenProcess.assert_called_once_with(0x100411, False, child.pid)
            self.assertEqual(child.wait(timeout=3), 75)

    def test_private_api_declarations_leave_shared_windows_function_objects_unchanged(self):
        shared = {name: (id(getattr(pc.win.kernel, name)),
                         getattr(pc.win.kernel, name).argtypes,
                         getattr(pc.win.kernel, name).restype)
                  for name in ('OpenProcess', 'GetProcessTimes', 'QueryFullProcessImageNameW', 'CloseHandle')}
        with pc.OwnedProcessHandle.current_readonly():
            pass
        for name, (object_id, arguments, result) in shared.items():
            self.assertEqual(id(getattr(pc.win.kernel, name)), object_id)
            self.assertEqual(getattr(pc.win.kernel, name).argtypes, arguments)
            self.assertEqual(getattr(pc.win.kernel, name).restype, result)

    def test_real_natural_exit_is_observed_without_local_termination_claim(self):
        child = self.child()
        with pc.OwnedProcessHandle.from_child(child) as owned:
            child.stdin.write(b'x')
            child.stdin.flush()
            result = owned.wait_exit(3)
            self.assertTrue(result['signaled'])
            self.assertFalse(result['request_accepted'])
            self.assertFalse(result['termination_confirmed'])
            self.assertEqual(result['exit_code'], 0)
            self.assertFalse(owned.request_termination()['request_accepted'])

    def test_real_current_readonly_cannot_gain_terminate_or_memory_access(self):
        with pc.OwnedProcessHandle.current_readonly() as current:
            self.assertEqual(current.identity['pid'], os.getpid())
            self.assertEqual(current.status(), 'running')
            self.assertFalse(current.can_terminate)
            self.assertFalse(current.can_read_memory)
            with self.assertRaises(PermissionError):
                current.duplicate(termination=True)
            with self.assertRaises(PermissionError):
                current.duplicate(read_memory=True)

    def test_real_readonly_inherited_rights_cannot_be_expanded(self):
        # Supply a raw duplicated handle, because from_inherited consumes it.
        with pc.OwnedProcessHandle.current_readonly() as current:
            api = pc._owned_process_api()
            raw = pc._duplicate_process_handle(api, current.handle, 0x100400, inheritable=True)
            with self.assertRaises(PermissionError):
                pc.OwnedProcessHandle.from_inherited(raw, current.identity, termination=True)

    def test_real_child_handle_transfer_via_explicit_handle_list(self):
        child = self.child()
        with pc.OwnedProcessHandle.from_child(child) as owned:
            with owned.duplicate(termination=True, inheritable=True) as transfer:
                startup = subprocess.STARTUPINFO()
                startup.lpAttributeList = {'handle_list': [transfer.handle]}
                program = '''import json,sys
from elite_access.process_control import OwnedProcessHandle
with OwnedProcessHandle.from_inherited(int(sys.argv[1]), json.loads(sys.argv[2])) as held:
    request=held.request_termination(exit_code=74)
    result=held.wait_exit(3)
    print(json.dumps({'request':request,'result':result}),flush=True)
'''
                receiver = subprocess.run([sys.executable, '-c', program, str(transfer.handle),
                                           json.dumps(owned.identity)], startupinfo=startup, close_fds=True,
                                          capture_output=True, text=True, timeout=10,
                                          creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(receiver.returncode, 0, receiver.stderr)
                result = json.loads(receiver.stdout)
                self.assertTrue(result['request']['request_accepted'])
                self.assertTrue(result['result']['termination_confirmed'])
                self.assertEqual(result['result']['exit_code'], 74)
                self.assertEqual(owned.wait_exit(3)['status'], 'exited')
                self.assertFalse(owned.termination_requested)
                self.assertEqual(child.wait(timeout=3), 74)

    def test_real_native_request_uses_original_child_capability_and_waits_for_exit(self):
        child = self.child()
        with pc.OwnedProcessHandle.from_child(child) as owned:
            request = owned.request_termination_native(exit_code=76)
            self.assertEqual(request['native_status'], 0)
            self.assertTrue(request['request_accepted'])
            self.assertFalse(request['termination_pending_verified'])
            finished = owned.wait_exit(3)
            self.assertTrue(finished['termination_confirmed'])
            self.assertEqual(finished['exit_code'], 76)
            self.assertEqual(child.wait(timeout=3), 76)

    def test_real_attach_readonly_grants_vm_read_without_terminate_and_rejects_mismatch(self):
        child = self.child()
        with pc.OwnedProcessHandle.from_child(child, termination=False) as id_src:
            target = id_src.identity
        with self.assertRaises(ValueError):
            pc.OwnedProcessHandle.attach_readonly(target, expected_executable=r'C:\Wrong\EliteDangerous64.exe')
        with pc.OwnedProcessHandle.attach_readonly(target, expected_executable=target['path']) as attached:
            self.assertFalse(attached.can_terminate)
            self.assertTrue(attached.can_read_memory)
            self.assertEqual(attached.ownership['kind'], 'attached_readonly')
            self.assertEqual(attached.status(), 'running')
            self.assertEqual(attached.request_termination()['error'], 'termination_not_authorized')
            with self.assertRaises(PermissionError):
                attached.duplicate(termination=True)


if __name__ == '__main__':
    unittest.main()
