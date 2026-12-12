import ctypes
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from elite_access import process_control


@unittest.skipUnless(process_control.os.name == 'nt', 'Windows process handles')
class ProcessExitWitnessTests(unittest.TestCase):
    def setUp(self):
        self.target = {'pid': 999, 'creation': 0x100000007, 'path': r'C:\fixture\game.exe'}
        self.handle = 0x123456789

        def times(handle, creation, *args):
            creation._obj.dwHighDateTime = 1
            creation._obj.dwLowDateTime = 7
            return 1

        def path(handle, flags, output, length):
            output.value = self.target['path']
            return 1

        def exit_code(handle, output):
            output._obj.value = 0
            return 1

        self.kernel = SimpleNamespace(
            OpenProcess=Mock(return_value=self.handle), CloseHandle=Mock(return_value=1),
            GetProcessTimes=Mock(side_effect=times), QueryFullProcessImageNameW=Mock(side_effect=path),
            WaitForSingleObject=Mock(return_value=0x102), GetExitCodeProcess=Mock(side_effect=exit_code))
        self.patcher = patch.object(process_control.win, 'kernel', self.kernel)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def witness(self):
        witness = process_control.ProcessExitWitness(self.target)
        self.addCleanup(witness.close)
        return witness

    def test_same_verified_64bit_handle_is_held_until_close(self):
        witness = self.witness()
        running = witness.probe()
        self.assertEqual(running['status'], 'running')
        self.assertIs(running['running'], True)
        self.assertFalse(running['signaled'])
        self.kernel.GetExitCodeProcess.assert_not_called()
        self.kernel.WaitForSingleObject.assert_called_once_with(self.handle, 0)
        self.assertIs(self.kernel.WaitForSingleObject.restype, ctypes.wintypes.DWORD)
        self.kernel.CloseHandle.assert_not_called()
        self.kernel.WaitForSingleObject.return_value = 0
        exited = witness.probe()
        self.assertEqual(exited['status'], 'exited')
        self.assertFalse(exited['running'])
        self.assertTrue(exited['signaled'])
        self.assertEqual(exited['exit_code'], 0)
        self.assertEqual(exited['identity'], self.target)
        self.kernel.OpenProcess.assert_called_once_with(0x101000, False, 999)
        witness.close()
        self.kernel.CloseHandle.assert_called_once_with(self.handle)
        self.assertEqual(witness.probe()['status'], 'unknown')

    def test_wait_failure_is_unknown_and_never_exit(self):
        witness = self.witness()
        self.kernel.WaitForSingleObject.return_value = 0xffffffff
        result = witness.probe()
        self.assertEqual(result['status'], 'unknown')
        self.assertIsNone(result['running'])
        self.assertIsNone(result['signaled'])
        self.kernel.GetExitCodeProcess.assert_not_called()

    def test_signaled_handle_without_exit_code_cannot_claim_complete_exit_evidence(self):
        witness = self.witness()
        self.kernel.WaitForSingleObject.return_value = 0
        self.kernel.GetExitCodeProcess.side_effect = None
        self.kernel.GetExitCodeProcess.return_value = 0
        result = witness.probe()
        self.assertEqual(result['status'], 'unknown')
        self.assertTrue(result['signaled'])
        self.assertIsNone(result['exit_code'])
        self.assertIsNone(result['running'])

    def test_nonzero_exit_code_is_preserved_even_if_it_equals_still_active(self):
        witness = self.witness()
        self.kernel.WaitForSingleObject.return_value = 0
        for code in (259, 0xc0000005):
            def exit_code(handle, output):
                output._obj.value = code
                return 1
            self.kernel.GetExitCodeProcess.side_effect = exit_code
            result = witness.probe()
            self.assertEqual(result['status'], 'exited')
            self.assertEqual(result['exit_code'], code)

    def test_failed_open_does_not_query_or_claim_an_exited_process(self):
        self.kernel.OpenProcess.return_value = None
        with self.assertRaises(OSError):
            process_control.ProcessExitWitness(self.target)
        self.kernel.WaitForSingleObject.assert_not_called()
        self.kernel.CloseHandle.assert_not_called()

    def test_reused_pid_or_unknown_identity_is_rejected_and_handle_closed(self):
        self.target['creation'] += 1
        with self.assertRaisesRegex(RuntimeError, '신원이 변경'):
            process_control.ProcessExitWitness(self.target)
        self.kernel.CloseHandle.assert_called_once_with(self.handle)
        self.kernel.WaitForSingleObject.assert_not_called()
        self.kernel.CloseHandle.reset_mock()
        self.kernel.GetProcessTimes.side_effect = None
        self.kernel.GetProcessTimes.return_value = 0
        with self.assertRaisesRegex(RuntimeError, '신원을 확인'):
            process_control.ProcessExitWitness(self.target)
        self.kernel.CloseHandle.assert_called_once_with(self.handle)

    def test_later_pid_lookup_is_not_used_for_exit_evidence(self):
        witness = self.witness()
        with patch.object(process_control.win, 'process_identity', return_value=None) as failed_lookup:
            self.assertEqual(witness.probe()['status'], 'running')
            self.kernel.WaitForSingleObject.return_value = 0
            self.assertEqual(witness.probe()['status'], 'exited')
        failed_lookup.assert_not_called()


if __name__ == '__main__':
    unittest.main()
