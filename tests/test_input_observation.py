"""Regression tests for InputEpochGate clock resolution, held-key unwedging, and observer throttling."""
from __future__ import annotations

import threading
import time
import unittest

from elite_access.dashboard import VK_OEM_2
from elite_access.dashboard_input import DashboardKeyGate
from elite_access.input_observation import InputEpochGate
from elite_access.product_provider import ProductContext
from elite_access.windows_input_observer import WindowsInputObserver
from input_fakes import FakeAPI, wait_for


CONTEXT = ProductContext('a' * 64, 'input-obs-regression', 1, 11, 123, 'C:/fake/game.exe')


class InputObservationRegressionTests(unittest.TestCase):
    def test_default_clock_uses_perf_counter_ns_without_15ms_stall(self):
        owned = object()
        gate = InputEpochGate(CONTEXT, owned)
        self.assertIs(gate._clock, time.perf_counter_ns)
        gate.bind()
        gate.foreground(True, neutral=True)
        # Immediately after key-up, perf_counter_ns advances within microseconds
        # so stamp() succeeds without waiting for a 15.625ms monotonic_ns tick.
        gate.event(ord('S'), True)
        gate.event(ord('S'), False)
        stamp = None
        t0 = time.perf_counter()
        while stamp is None and (time.perf_counter() - t0) < 0.01:
            stamp = gate.stamp(CONTEXT, owned, gate.clock_ns())
        self.assertIsNotNone(stamp)
        self.assertTrue(gate.current(stamp))
        self.assertLess(time.perf_counter() - t0, 0.005)

    def test_consumed_key_up_clears_held_key_in_gate_and_observer(self):
        api = FakeAPI()
        owned = object()
        stop = threading.Event()
        dash_gate = DashboardKeyGate(toggle_vk=VK_OEM_2, require_alt=False)
        observer = WindowsInputObserver(
            CONTEXT,
            owned,
            owner_check=lambda ctx, h: ctx is CONTEXT and h is owned,
            stop=stop,
            dashboard_gate=dash_gate,
            _api_factory=lambda: api,
        )
        self.addCleanup(lambda: (api.remove_allowed.set(), observer.stop(1)))
        observer.start()
        self.assertTrue(observer.gate.can_observe())

        # 1. Hold 'S' while dashboard is closed -> enters InputEpochGate._held.
        self.assertEqual(api.callback(0, 0x100, ord('S')), 73)
        self.assertTrue(observer.gate.status()['keys_held'])
        self.assertFalse(observer.gate.can_observe())

        # 2. Tap '/' to open dashboard while 'S' is still held.
        self.assertEqual(api.callback(0, 0x100, VK_OEM_2), 1)
        self.assertEqual(api.callback(0, 0x101, VK_OEM_2), 1)
        self.assertTrue(dash_gate.is_open)

        # 3. OS auto-repeat KEY_DOWN for 'S' is consumed by DashboardKeyGate
        #    and added to DashboardKeyGate._suppressed_vks.
        self.assertEqual(api.callback(0, 0x100, ord('S')), 1)

        # 4. User releases 'S' -> DashboardKeyGate consumes KEY_UP (returns 1).
        #    InputEpochGate MUST still clear 'S' from _held so it never wedges!
        self.assertEqual(api.callback(0, 0x101, ord('S')), 1)
        self.assertFalse(observer.gate.status()['keys_held'])
        self.assertTrue(observer.gate.can_observe())

    def test_held_repeat_advances_epoch_without_waking_observable_waiter(self):
        owned = object()
        gate = InputEpochGate(CONTEXT, owned)
        gate.bind()
        gate.foreground(True, neutral=True)
        gate.event(ord('I'), True)
        gate.changed.clear()

        before_epoch = gate.status()['epoch']
        woke = threading.Event()
        cancel = threading.Event()

        def waiter():
            gate.wait_until_observable(0.5, cancelled=cancel)
            woke.set()

        th = threading.Thread(target=waiter, daemon=True)
        th.start()
        time.sleep(0.02)
        for _ in range(5):
            gate.event(ord('I'), True)
        self.assertEqual(gate.status()['epoch'], before_epoch + 5)
        self.assertFalse(gate.changed.is_set())
        self.assertFalse(woke.is_set())

        gate.event(ord('I'), False)
        self.assertTrue(woke.wait(0.5))
        th.join(0.5)

    def test_observer_throttles_owner_check_and_invalidates_on_hwnd_change(self):
        api = FakeAPI()
        owned = object()
        stop = threading.Event()
        checks = []

        def check(ctx, h):
            checks.append(time.monotonic())
            return ctx is CONTEXT and h is owned

        observer = WindowsInputObserver(
            CONTEXT,
            owned,
            owner_check=check,
            stop=stop,
            _api_factory=lambda: api,
        )
        # Keep periodic owner recheck interval large so wall-clock jitter cannot flake the test.
        observer._OWNER_CHECK_INTERVAL_S = 60.0
        self.addCleanup(lambda: (api.remove_allowed.set(), observer.stop(1)))
        observer.start()
        baseline = len(checks)
        # Rapid repeated _sample() calls on the same HWND should not hammer owner_check.
        for _ in range(10):
            observer._sample()
        self.assertEqual(len(checks), baseline)

        # Changing foreground HWND invalidates cache immediately and re-checks owner once.
        api.hwnd = 22
        wait_for(lambda: observer._target_hwnd == 22)
        self.assertEqual(len(checks), baseline + 1)

    def test_wait_until_observable_wakes_immediately_on_stop_or_fail(self):
        for action in ('stop', 'fail'):
            with self.subTest(action=action):
                owned = object()
                gate = InputEpochGate(CONTEXT, owned)
                gate.bind()
                gate.foreground(True, neutral=True)
                gate.event(ord('I'), True)  # not observable while held
                cancel = threading.Event()
                woke = threading.Event()

                def waiter():
                    gate.wait_until_observable(2.0, cancelled=cancel)
                    woke.set()

                th = threading.Thread(target=waiter, daemon=True)
                th.start()
                time.sleep(0.02)
                self.assertFalse(woke.is_set())
                t0 = time.monotonic()
                if action == 'stop':
                    gate.stop()
                else:
                    gate.fail('observer_lost')
                self.assertTrue(woke.wait(0.5))
                self.assertLess(time.monotonic() - t0, 0.3)
                th.join(0.5)

    def test_current_menu_provider_aligns_clock_with_default_perf_counter_input_gate(self):
        import hashlib
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        from elite_access.current_menu_provider import CurrentMenuProvider
        from elite_access.menu_acquisition import HostContextProof
        from elite_access.observation_context import CurrentContent
        from elite_access.product_provider import ProviderStopProof
        from native.current_menu_content import PreparedCurrentMenu

        owned = object()
        # Use a synthetic perf-like clock far removed from time.monotonic_ns() (e.g. +1e15 ns).
        base_perf = time.monotonic_ns() + 1_000_000_000_000_000
        tick = [base_perf]

        def perf_clock():
            tick[0] += 1_000
            return tick[0]

        gate = InputEpochGate(CONTEXT, owned, clock_ns=perf_clock)
        gate.bind()
        gate.foreground(True, neutral=True)

        prepared = PreparedCurrentMenu(
            CurrentContent('screen', 'btn', role='button', label='Continue',
                           focused=True, enabled=None, visible=None),
            hashlib.sha256(b'screen').hexdigest(),
            hashlib.sha256(b'btn:owner').hexdigest(),
            'supported_home',
        )
        closed = ProviderStopProof(no_attach_verified=True, recovery_required=False, detail='closed')

        class _ClockCheckReader:
            def __init__(self):
                self.prepared = None
                self.observations = None

            def bind_observation_context(self, observations):
                self.observations = observations

            def prepare(self, context, control, *, host_check):
                host_check()
                self.prepared = prepared
                return prepared

            def verify(self, request, control, *, host_check):
                host_check()
                request.check()
                return request.complete(
                    prepared.content,
                    context_fingerprint=prepared.context_fingerprint,
                    binding_fingerprint=prepared.binding_fingerprint,
                )

            def close(self):
                return closed

        reader = _ClockCheckReader()
        pins = SimpleNamespace(sources={
            'native/current_menu_reader.py': 'b' * 64,
            'native/current_menu_content.py': 'c' * 64,
        })
        provider = CurrentMenuProvider(
            Path('.'),
            host_check=lambda ctx, _h: HostContextProof(ctx, 'tok', True, True),
            _reader_factory=lambda _p, _pins: reader,
            _pins_loader=lambda _p: pins,
            _focus_cue=False,
        )
        provider.bind_input_gate(gate)
        stop = threading.Event()
        provider.start(CONTEXT, owned_handle=owned, stop=stop)
        try:
            self.assertTrue(provider.publication_ready.wait(2.0), 'provider must publish despite clock offset from monotonic_ns')
            msgs = provider.poll_messages(verified_only=True)
            self.assertEqual([m.text for m in msgs], ['Continue'])
            self.assertTrue(provider.message_is_current(msgs[0]))
            self.assertTrue(provider.status()['current_focus_available'])
            cert = reader.observations.current().certificate
            self.assertGreaterEqual(cert.started_ns, base_perf)
        finally:
            stop.set()
            self.assertTrue(provider.stop().complete)

    def test_flight_input_state_ignores_modifiers_nvda_chords_and_neutral_arm(self):
        t_ns = [1_000_000]
        owned = object()
        gate = InputEpochGate(CONTEXT, owned, clock_ns=lambda: t_ns[0])
        gate.bind()
        gate.foreground(True, neutral=False)
        t_ns[0] += 500_000
        self.assertTrue(gate.arm_neutral(gate.status()['epoch']))
        # arm_neutral advances human_input_state._last_time, NOT flight_input_state!
        self.assertEqual(gate.flight_input_state(), (False, -1))

        # Standalone Ctrl / Left Alt / Insert / CapsLock / Shift / Win do not touch flight_input_state
        for vk in (0xA2, 0xA4, 0xA5, 0x2D, 0x14, 0xA0, 0x5B):
            t_ns[0] += 100_000
            gate.event(vk, True)
            self.assertEqual(gate.flight_input_state(), (False, -1))
            t_ns[0] += 100_000
            gate.event(vk, False)
            self.assertEqual(gate.flight_input_state(), (False, -1))

        # Ctrl+Alt+R or Insert+T chords (even if modifier releases before letter) stay ignored
        t_ns[0] += 100_000
        gate.event(0xA2, True)
        gate.event(0xA4, True)
        gate.event(ord('R'), True)
        gate.event(0xA2, False)
        gate.event(0xA4, False)
        gate.event(ord('R'), False)
        self.assertEqual(gate.flight_input_state(), (False, -1))

        # Real flight key ('W') and Shift+W update flight_input_state immediately
        t_ns[0] += 100_000
        gate.event(ord('W'), True)
        self.assertEqual(gate.flight_input_state(), (True, t_ns[0]))
        t_ns[0] += 100_000
        gate.event(ord('W'), False)
        self.assertEqual(gate.flight_input_state(), (False, t_ns[0]))

    def test_observer_run_teardown_force_closes_dashboard_gate_and_clears_suppressed_keys(self):
        from unittest.mock import patch
        from elite_access.dashboard import VK_SPACE
        from elite_access.windows_input_observer import OWNER_EXITED

        for exit_via in ('host_stop', 'owner_exited'):
            with self.subTest(exit_via=exit_via):
                api = FakeAPI()
                owned = object()
                host_stop = threading.Event()
                owner_state = [True]

                def owner_check(ctx, h):
                    if ctx is not CONTEXT or h is not owned:
                        return False
                    return owner_state[0]

                dash_gate = DashboardKeyGate(toggle_vk=VK_OEM_2, require_alt=False)
                observer = WindowsInputObserver(
                    CONTEXT,
                    owned,
                    owner_check=owner_check,
                    stop=host_stop,
                    dashboard_gate=dash_gate,
                    _api_factory=lambda: api,
                )
                observer._OWNER_CHECK_INTERVAL_S = 0.01
                self.addCleanup(lambda obs=observer, a=api: (a.remove_allowed.set(), obs.stop(1)))
                observer.start()
                self.assertTrue(observer.gate.can_observe())

                # Open dashboard and hold Space so both _open and _suppressed_vks are active.
                self.assertEqual(api.callback(0, 0x100, VK_OEM_2), 1)
                self.assertEqual(api.callback(0, 0x101, VK_OEM_2), 1)
                self.assertEqual(dash_gate.commands.get_nowait(), 'toggle')
                self.assertEqual(api.callback(0, 0x100, VK_SPACE), 1)
                self.assertEqual(dash_gate.commands.get_nowait(), 'activate')
                self.assertTrue(dash_gate.is_open)
                self.assertIn(VK_SPACE, dash_gate._suppressed_vks)

                events = []
                original_unhook = api.unhook
                original_force_close = dash_gate.force_close

                def tracked_unhook(hook):
                    events.append('unhook')
                    return original_unhook(hook)

                def tracked_force_close():
                    events.append('force_close')
                    return original_force_close()

                with patch.object(api, 'unhook', side_effect=tracked_unhook), \
                        patch.object(dash_gate, 'force_close', side_effect=tracked_force_close) as force_close_mock:
                    if exit_via == 'host_stop':
                        host_stop.set()
                    else:
                        owner_state[0] = OWNER_EXITED
                    wait_for(lambda: not observer._thread.is_alive())

                # Verify _run() finally teardown invoked force_close after unhooking,
                # before observer.stop() is ever called.
                force_close_mock.assert_called_once()
                self.assertEqual(events, ['unhook', 'force_close'])
                self.assertIsNone(observer._hook)
                if exit_via == 'owner_exited':
                    self.assertTrue(observer.status()['owner_exit_verified'])
                self.assertFalse(dash_gate.is_open)
                self.assertEqual(dash_gate._suppressed_vks, set())
                self.assertEqual(dash_gate.commands.get_nowait(), 'force_close')
                self.assertTrue(dash_gate.commands.empty())
                # No lingering suppression on previously held key.
                self.assertFalse(dash_gate.handle_key(VK_SPACE, True))
                self.assertFalse(dash_gate.handle_key(VK_SPACE, False))
                self.assertTrue(observer.stop(1).complete)


if __name__ == '__main__':
    unittest.main()
