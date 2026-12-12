"""Pending exit through the original process capability and fake Win32."""
from dataclasses import replace
import ctypes
import time
import unittest
from unittest.mock import Mock

from elite_access import process_control as pc
from elite_access.runtime import PRODUCT_ACTIVE, PRODUCT_OWNER_EXIT_PENDING
from elite_access.windows_input_observer import WindowsInputObserver
from input_fakes import Clock, FakeAPI, wait_for
import test_input_terminal_identity as fixtures


class RunningOwnerPendingTests(unittest.TestCase):
    setUp = fixtures.InputTerminalIdentityTests.setUp

    def create_observer(self, *, clock=time.monotonic_ns, start=True, opt_in=True):
        hook = FakeAPI()
        hook.pid = self.context.pid
        observer = WindowsInputObserver(
            self.context, self.owner, owner_check=self.worker._input_owner_verdict,
            owner_exit_check=self.worker._input_owner_exit_verdict if opt_in else None,
            stop=self.worker.stop, _api_factory=lambda: hook, _clock_ns=clock)
        self.worker.input_observer = observer
        self.addCleanup(lambda: (hook.remove_allowed.set(), observer.stop(1)))
        if start:
            self.assertIsNone(observer.start()['error'])
            self.assertTrue(observer.gate.can_observe())
        return observer, hook

    def image_failure(self, code=5):
        def fail(*args):
            ctypes.set_last_error(code)
            return 0
        self.api.QueryFullProcessImageNameW.reset_mock()
        self.api.QueryFullProcessImageNameW.side_effect = fail

    def test_late_signal_closes_gate_first_and_proves_original_exit(self):
        observer, hook = self.create_observer()
        self.image_failure()
        wait_for(lambda: (observer.owner_exit_transition or {}).get('status') == 'pending')
        self.assertFalse(observer.output_ready())
        self.assertFalse(observer.gate.can_observe())
        self.assertEqual(hook.callback(0, 0x100, 65), 73)
        self.assertFalse(any(call[0] == 'key' for call in hook.calls))
        self.assertEqual(self.worker.retained_game(), {'status': 'owner_exit_pending'})
        self.worker.state.update(phase=PRODUCT_ACTIVE, accepting_commands=True)
        self.worker.publish = Mock(side_effect=lambda phase, **kw: self.worker.state.update(
            phase=phase, accepting_commands=False))
        self.worker.refresh_speech = Mock()
        self.worker._publish_input_exit_pending()
        self.worker.publish.assert_called_once_with(PRODUCT_OWNER_EXIT_PENDING, required=False)
        self.assertFalse(self.worker.state['accepting_commands'])
        self.assertIsNone(self.worker.state['game_still_running'])
        self.assertNotIn('game_exit', self.worker.state)
        self.api.WaitForSingleObject.return_value = 0
        wait_for(lambda: observer.status()['owner_exit_verified'])
        self.assertTrue(observer.stop(1).complete)
        status = observer.status()
        self.assertIsNone(status['error'])
        self.assertEqual(status['owner_exit_transition']['status'], 'verified')
        self.assertEqual(status['owner_exit_transition']['exit_code'], 73)
        self.assertEqual(status['owner_exit_transition']['first_winerror'], 5)
        self.assertEqual(self.worker.retained_game()['exit_code'], 73)
        self.assertFalse(observer.gate.can_observe())
        self.assertEqual(len({call[1] for call in hook.calls if call[0] in ('install', 'unhook')}), 1)
        self.api.QueryFullProcessImageNameW.assert_called_once()
        self.assertEqual({call.args for call in self.api.WaitForSingleObject.call_args_list},
                         {(self.owner.handle, 0)})
        self.api.OpenProcess.assert_not_called()
        self.api.TerminateProcess.assert_not_called()

    def test_expiry_rejects_late_signal_and_image_recovery_never_rearms(self):
        clock = Clock()
        observer, _ = self.create_observer(clock=clock)
        self.image_failure()
        wait_for(lambda: (observer.owner_exit_transition or {}).get('status') == 'pending')
        self.api.QueryFullProcessImageNameW.side_effect = self.api.path
        clock.advance(250_000_000)
        wait_for(lambda: observer.status()['error'])
        self.assertTrue(observer.stop(1).complete)
        self.assertEqual(observer.owner_exit_transition['status'], 'expired')
        self.assertEqual(observer.status()['error_detail']['owner_identity_winerror'], 5)
        self.assertFalse(observer.gate.can_observe())
        self.assertFalse(observer.status()['owner_exit_verified'])
        self.api.QueryFullProcessImageNameW.assert_called_once()
        self.api.WaitForSingleObject.return_value = 0
        self.assertEqual(self.worker.retained_game()['status'], 'exited')
        self.assertEqual(observer.owner_exit_transition['status'], 'expired')

    def test_stop_interrupts_pending_without_classifying_exit(self):
        observer, _ = self.create_observer()
        self.image_failure()
        wait_for(lambda: (observer.owner_exit_transition or {}).get('status') == 'pending')
        self.worker.stop.set()
        self.assertTrue(observer.stop(1).complete)
        self.assertEqual(observer.owner_exit_transition['status'], 'stopped')
        self.assertTrue(observer.status()['stop_race_observed'])
        self.assertFalse(observer.status()['owner_exit_verified'])
        self.assertFalse(observer.gate.can_observe())
        self.assertIsNone(observer.status()['error'])

    def test_proof_returning_at_deadline_does_not_verify_pending(self):
        clock = Clock()
        observer, _ = self.create_observer(clock=clock)
        self.image_failure()
        wait_for(lambda: (observer.owner_exit_transition or {}).get('status') == 'pending')

        def slow_exit_code(*args):
            clock.advance(250_000_000)
            return self.api.exit_code(*args)

        self.api.GetExitCodeProcess.side_effect = slow_exit_code
        self.api.WaitForSingleObject.return_value = 0
        wait_for(lambda: observer.status()['error'])
        self.assertFalse(observer.status()['owner_exit_verified'])
        self.assertEqual(observer.owner_exit_transition['status'], 'expired')

    def test_foreign_cycle_and_numeric_identity_reject_pending_recheck(self):
        for cause in ('context', 'pid', 'creation', 'wait_failed', 'exit_code_unavailable'):
            with self.subTest(cause=cause):
                self.api.identity = self.identity.copy()
                self.worker.context = self.context
                self.api.QueryFullProcessImageNameW.side_effect = self.api.path
                self.api.WaitForSingleObject.return_value = 0x102
                self.api.GetExitCodeProcess.side_effect = self.api.exit_code
                observer, _ = self.create_observer()
                self.image_failure()
                wait_for(lambda: (observer.owner_exit_transition or {}).get('status') == 'pending')
                if cause == 'context':
                    self.worker.context = replace(self.context)
                elif cause in ('pid', 'creation'):
                    self.api.identity[cause] += 1
                elif cause == 'wait_failed':
                    self.api.WaitForSingleObject.return_value = 0xffffffff
                else:
                    self.api.GetExitCodeProcess.side_effect = lambda *args: 0
                    self.api.WaitForSingleObject.return_value = 0
                wait_for(lambda: observer.status()['error'])
                self.assertTrue(observer.stop(1).complete)
                transition = observer.owner_exit_transition
                self.assertEqual(transition['status'], 'recheck_rejected')
                if cause == 'context':
                    self.assertEqual(transition['failure'], 'cycle_changed')
                elif cause in ('pid', 'creation'):
                    self.assertEqual(transition['stage'], 'pid_creation_mismatch')
                else:
                    self.assertEqual(transition['terminal_recheck'], cause)
                self.assertEqual(observer.status()['error_detail']['owner_terminal_recheck'], 'still_running')
                self.assertFalse(observer.status()['owner_exit_verified'])
                self.assertFalse(observer.gate.can_observe())

    def test_stop_or_foreign_cycle_during_terminal_query_cannot_verify(self):
        for stop in (True, False):
            with self.subTest(stop=stop):
                self.worker.context = self.context
                self.worker.stop.clear()
                self.api.WaitForSingleObject.return_value = 0x102
                self.api.QueryFullProcessImageNameW.side_effect = self.api.path
                observer, _ = self.create_observer()
                self.image_failure()
                wait_for(lambda: (observer.owner_exit_transition or {}).get('status') == 'pending')

                def after_exit_code(*args):
                    if stop:
                        self.worker.stop.set()
                    else:
                        self.worker.context = replace(self.context)
                    return self.api.exit_code(*args)

                self.api.GetExitCodeProcess.side_effect = after_exit_code
                self.api.WaitForSingleObject.return_value = 0
                wait_for(lambda: not observer.status()['worker_alive'])
                self.assertFalse(observer.status()['owner_exit_verified'])
                self.assertEqual(observer.owner_exit_transition['status'], 'stopped' if stop else 'recheck_rejected')

    def test_only_opted_in_active_cycle_with_exact_error_enters_pending(self):
        for mode in ('startup', 'other_winerror', 'no_opt_in'):
            with self.subTest(mode=mode):
                self.api.QueryFullProcessImageNameW.side_effect = self.api.path
                observer, _ = self.create_observer(start=mode != 'startup', opt_in=mode != 'no_opt_in')
                self.image_failure(6 if mode == 'other_winerror' else 5)
                if mode == 'startup':
                    observer.start()
                wait_for(lambda: observer.status()['error'])
                self.assertTrue(observer.stop(1).complete)
                self.assertIsNone(observer.owner_exit_transition)
                self.assertEqual(observer.status()['error_detail']['owner_terminal_recheck'], 'still_running')

    def test_completed_recheck_rejects_replaced_original_even_with_same_saved_identity(self):
        observer, _ = self.create_observer()
        self.image_failure()
        wait_for(lambda: (observer.owner_exit_transition or {}).get('status') == 'pending')
        self.api.WaitForSingleObject.return_value = 0
        wait_for(lambda: observer.status()['owner_exit_verified'])
        self.api.identity['creation'] += 1
        with self.assertRaisesRegex(RuntimeError, 'product_input_observer_failed'):
            self.worker.retained_game()
        self.api.identity = self.identity.copy()
        self.worker.context = replace(self.context)
        with self.assertRaisesRegex(RuntimeError, 'product_input_observer_failed'):
            self.worker.retained_game()
        self.assertNotIn('game_exit', self.worker.state)
