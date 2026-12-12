from dataclasses import replace
import threading
import unittest
from unittest.mock import patch

from elite_access.input_observation import InputEpochGate
from elite_access.windows_input_observer import WindowsInputObserver
from elite_access.product_provider import ProductContext
from input_fakes import Clock, FakeAPI, wait_for

CONTEXT = ProductContext('a' * 64, 'observer-fixture', 1, 11, 123, 'C:/fake/game.exe')


class GateTests(unittest.TestCase):
    def setUp(self):
        self.clock, self.owner = Clock(), object()
        self.gate = InputEpochGate(CONTEXT, self.owner, clock_ns=self.clock)
        self.gate.bind()
        self.gate.foreground(True, neutral=True)

    def stamp(self):
        self.clock.advance()
        return self.gate.stamp(CONTEXT, self.owner, self.clock())

    def test_equal_tick_preinput_and_cross_owner_cannot_output(self):
        self.assertIsNone(self.gate.stamp(CONTEXT, self.owner, self.clock()))
        self.clock.advance()
        self.assertIsNone(self.gate.stamp(replace(CONTEXT), self.owner, self.clock()))
        self.assertIsNone(self.gate.stamp(CONTEXT, object(), self.clock()))
        self.assertIsNone(self.gate.stamp(CONTEXT, self.owner, float(self.clock())))
        self.assertTrue(self.gate.current(self.stamp()))

    def test_down_repeat_up_invalidates_and_requires_new_start(self):
        old = self.stamp()
        self.clock.advance()
        self.gate.event(65, True)
        self.assertFalse(self.gate.current(old))
        self.assertIsNone(self.stamp())
        epoch = self.gate.status()['epoch']
        self.gate.event(65, True)
        self.assertEqual(self.gate.status()['epoch'], epoch + 1)
        self.clock.advance()
        self.gate.event(65, False)
        self.assertIsNone(self.gate.stamp(CONTEXT, self.owner, self.clock()))
        self.assertTrue(self.gate.current(self.stamp()))

    def test_missing_up_and_multiple_keys_remain_held(self):
        self.gate.event(65, True)
        self.gate.event(66, True)
        self.gate.event(65, False)
        self.assertIsNone(self.stamp())
        self.gate.foreground(True, neutral=True)
        self.assertIsNone(self.stamp())  # sampling cannot clear a missing up.
        self.gate.event(66, False)
        self.assertTrue(self.gate.current(self.stamp()))

    def test_foreground_loss_and_regain_require_neutral_and_new_fence(self):
        old = self.stamp()
        self.gate.foreground(False)
        epoch = self.gate.status()['epoch']
        self.gate.event(65, True)  # other-app key is not retained.
        self.assertEqual(self.gate.status()['epoch'], epoch)
        self.assertFalse(self.gate.current(old))
        self.gate.foreground(True)
        self.assertIsNone(self.stamp())
        self.gate.foreground(True, neutral=True)
        self.assertTrue(self.gate.current(self.stamp()))

    def test_failure_stop_and_new_cycle_never_reuse_stamp(self):
        old = self.stamp()
        other = InputEpochGate(CONTEXT, self.owner, clock_ns=self.clock)
        other.bind(); other.foreground(True, neutral=True)
        self.assertFalse(other.current(old))
        self.gate.fail('fake_failure')
        self.assertFalse(self.gate.current(old))
        self.gate.stop()
        with self.assertRaises(RuntimeError):
            self.gate.bind()

    def test_clock_regression_or_exception_fails_closed(self):
        old = self.stamp()
        self.clock.value = 0
        with self.assertRaises(RuntimeError):
            self.gate.event(65, True)
        self.assertFalse(self.gate.current(old))
        self.assertFalse(self.gate.can_observe())


class ObserverTests(unittest.TestCase):
    def setUp(self):
        self.api, self.owner, self.clock = FakeAPI(), object(), Clock()
        self.host_stop = threading.Event()
        self.valid = True
        self.checks = []
        def check(context, owner):
            self.checks.append(threading.get_ident())
            return context is CONTEXT and owner is self.owner and self.valid
        self.observer = WindowsInputObserver(CONTEXT, self.owner, owner_check=check,
            stop=self.host_stop, _api_factory=lambda: self.api, _clock_ns=self.clock)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.api.remove_allowed.set()
        self.observer.stop(1)

    def test_lazy_factory_and_same_thread_install_unhook(self):
        self.assertIsNone(self.observer._api)
        self.observer.start()
        self.assertTrue(self.observer.gate.can_observe())
        proof = self.observer.stop(1)
        self.assertTrue(proof.complete)
        tids = [call[1] for call in self.api.calls if call[0] in {'install', 'unhook'}]
        self.assertEqual(len(set(tids)), 1)
        self.assertNotEqual(tids[0], threading.get_ident())
        with self.assertRaises(RuntimeError):
            self.observer.start()

    def test_negative_code_forwarded_without_key_or_foreground_query(self):
        self.observer._api = self.api
        self.assertEqual(self.observer._callback(-1, 0x100, object()), 73)
        self.assertEqual([c[0] for c in self.api.calls], ['next'])

    def test_normal_system_injected_repeat_and_up_all_forward(self):
        self.observer.start()
        initial = self.observer.gate.status()['epoch']
        checks = len(self.checks)
        for message in [0x100, 0x100, 0x101, 0x104, 0x105]:
            self.clock.advance()
            self.assertEqual(self.api.callback(0, message, 65), 73)
        self.assertEqual(self.observer.gate.status()['epoch'], initial + 5)
        self.assertEqual(len(self.checks), checks)  # no owner query in callback.
        self.assertEqual(len([c for c in self.api.calls if c[0] == 'next']), 5)
        # Injected flags are never read or filtered: the callback consumes only
        # the vkCode DWORD, so the identical event path includes injected keys.

    def test_other_foreground_does_not_dereference_key_payload(self):
        self.observer.start()
        self.api.hwnd = 99
        self.assertEqual(self.api.callback(0, 0x100, object()), 73)
        self.assertFalse(self.observer.gate.can_observe())
        self.assertFalse(any(c[0] == 'key' for c in self.api.calls))

    def test_callback_error_still_forwards_and_revokes(self):
        self.observer.start()
        with patch.object(self.api, 'key', side_effect=KeyboardInterrupt):
            self.assertEqual(self.api.callback(0, 0x100, 65), 73)
        self.assertFalse(self.observer.gate.can_observe())
        self.assertEqual(self.observer.status()['error'], 'input_callback_failed')

    def test_install_and_message_loop_failure_cleanup(self):
        self.api.fail_install = True
        self.observer.start()
        self.assertTrue(self.observer.stop(1).complete)
        self.assertFalse(self.observer.gate.can_observe())
        self.assertTrue(self.observer.status()['error'])

    def test_unhook_failure_retains_thread_callback_until_retry(self):
        self.observer.start()
        self.api.fail_unhook = True
        proof = self.observer.stop(.08)
        self.assertFalse(proof.complete)
        self.assertFalse(proof.hook_removed)
        self.assertTrue(self.observer._thread.is_alive())
        self.assertIsNotNone(self.api.callback)
        self.api.remove_allowed.set()
        self.assertTrue(self.observer.stop(1).complete)

    def test_original_owner_loss_and_host_stop_revoke(self):
        self.observer.start()
        self.valid = False
        wait_for(lambda: self.observer.status()['error'] is not None)
        self.assertFalse(self.observer.gate.can_observe())
        self.assertTrue(self.observer.stop(1).complete)

    def test_delivery_checks_actual_foreground_without_waiting_for_poll(self):
        self.observer.start()
        self.assertTrue(self.observer.output_ready())
        self.api.hwnd = 99
        self.assertFalse(self.observer.output_ready())
        self.assertFalse(self.observer.gate.can_observe())

    def test_message_loop_failure_and_host_stop_cleanup(self):
        self.observer.start()
        self.api.fail_pump = True
        wait_for(lambda: self.observer.status()['error'] is not None)
        self.assertTrue(self.observer.stop(1).complete)

    def test_inflight_callback_retained_after_unhook_until_forward_returns(self):
        self.observer.start()
        entered, release = threading.Event(), threading.Event()
        original = self.api.call_next
        def held(*args):
            entered.set()
            release.wait(1)
            return original(*args)
        with patch.object(self.api, 'call_next', side_effect=held):
            callback = threading.Thread(target=lambda: self.api.callback(-1, 0x100, 65))
            callback.start()
            self.assertTrue(entered.wait(1))
            proof = self.observer.stop(.05)
            self.assertFalse(proof.complete)
            self.assertFalse(proof.callbacks_drained)
            release.set()
            callback.join(1)
            self.assertTrue(self.observer.stop(1).complete)

    def test_raw_keyboard_layout_ignores_injected_flags_and_scan_payload(self):
        import ctypes as C
        from ctypes import wintypes as W
        from elite_access.windows_input_observer import _WindowsAPI
        api = _WindowsAPI.__new__(_WindowsAPI)  # no WinDLL or actual OS call.
        api.C, api.W = C, W
        class Raw(C.Structure):
            _fields_ = [('vk', W.DWORD), ('scan', W.DWORD), ('flags', W.DWORD),
                        ('time', W.DWORD), ('extra', C.c_size_t)]
        for flags in (0, 0x10, 0x12, 0x90):
            raw = Raw(65, 0xdead, flags, 0xffffffff, 0x1234)
            self.assertEqual(api.key(C.addressof(raw)), 65)

    def test_game_window_change_rearms_epoch_and_requires_neutral(self):
        self.observer.start()
        old_epoch = self.observer.gate.status()['epoch']
        self.api.hwnd = 11
        self.api.is_neutral = False
        wait_for(lambda: self.observer._target_hwnd == 11)
        self.assertFalse(self.observer.output_ready())
        self.assertGreater(self.observer.gate.status()['epoch'], old_epoch)
        self.api.is_neutral = True
        wait_for(self.observer.output_ready)

    def test_neutral_sample_with_intervening_event_cannot_arm(self):
        self.observer.start()
        self.observer.gate.foreground(False)
        self.observer.gate.foreground(True)
        epoch = self.observer.gate.status()['epoch']
        self.observer.gate.event(65, True)
        self.assertFalse(self.observer.gate.arm_neutral(epoch))
        self.assertFalse(self.observer.gate.arm_neutral(self.observer.gate.status()['epoch']))
        self.observer.gate.event(65, False)
        self.assertTrue(self.observer.gate.arm_neutral(self.observer.gate.status()['epoch']))

    def test_stop_signal_closes_without_owner_reacquisition(self):
        self.observer.start()
        self.host_stop.set()
        wait_for(lambda: not self.observer._thread.is_alive())
        self.assertFalse(self.observer.output_ready())
        self.assertTrue(self.observer.stop(1).complete)
