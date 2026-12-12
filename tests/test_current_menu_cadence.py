"""Check worker pacing with a virtual clock and the existing pure reader fixture."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import threading
import unittest


from elite_access import current_menu_provider as module
from elite_access.menu_acquisition import CaptureControl
from elite_access.observation_context import ObservationContext
import test_current_menu_provider as fixtures


class WaitEvent:
    def __init__(self, clock, stop_on):
        self.clock, self.stop_on = clock, stop_on
        self.stopped = False
        self.delays = []

    def is_set(self):
        return self.stopped

    def wait(self, delay):
        self.delays.append(delay)
        if len(self.delays) == self.stop_on:
            self.stopped = True
        if not self.stopped:
            self.clock.advance(round(delay * 1_000_000_000))
        return self.stopped


class PacedReader(fixtures.ControlledReader):
    def __init__(self, clock, durations):
        super().__init__(clock)
        self.durations = iter(durations)
        self.starts = []
        self.budgets = []

    def verify(self, request, control, *, host_check):
        self.starts.append(self.clock())
        self.budgets.append(control.deadline - control.clock())
        self.clock.advance(next(self.durations))
        return super().verify(request, control, host_check=host_check)


class CadenceTests(unittest.TestCase):
    def run_worker(self, durations, *, stop_on, steps=None, prepare_failure=False,
                   no_input=False, stop_host_after_success=False):
        host, clock = fixtures.SyntheticHost(), fixtures.Clock()
        reader = PacedReader(clock, durations)
        host_stop = threading.Event()
        if steps is None:
            steps = [fixtures.Step(after_complete=lambda _reader: host_stop.set() if stop_host_after_success else None)
                     for _ in durations]
        for step in steps:
            reader.steps.put(step)
        if prepare_failure:
            reader.prepare_error = ValueError('synthetic_prepare_failed')
        wait = WaitEvent(clock, stop_on)
        clock_time = SimpleNamespace(monotonic=lambda: clock() / 1_000_000_000,
                                     monotonic_ns=clock)
        pins = SimpleNamespace(sources={'native/current_menu_reader.py': 'b' * 64,
                                       'native/current_menu_content.py': 'c' * 64})
        provider = module.CurrentMenuProvider(Path('.'), host_check=host, _reader_factory=lambda *_: reader,
                                              _pins_loader=lambda _: pins)
        provider._context, provider._owned_handle = fixtures.CONTEXT, host.owner
        provider._cancel, provider._host_stop = wait, host_stop
        if no_input:
            provider._input_gate = Mock()
            provider._input_gate.status.return_value = {'epoch': None}
            provider._input_gate.can_observe.return_value = False
            provider._input_gate.wait_for_epoch_change.side_effect = (
                lambda epoch, delay, *, cancelled: cancelled.wait(delay))
        with patch.object(module, 'time', clock_time), \
                patch.object(module, 'CaptureControl', side_effect=lambda *args, **kwargs:
                    CaptureControl(*args, clock=clock_time.monotonic, **kwargs)), \
                patch.object(module, 'ObservationContext', side_effect=lambda *a, **k: ObservationContext(*a, clock_ns=clock, **k)), \
                patch.object(provider, '_publish_current', wraps=provider._publish_current) as published, \
                patch('subprocess.Popen', side_effect=AssertionError('process forbidden')):
            provider._run()
        self.assertTrue(provider._proof.complete)
        self.assertEqual(reader.close_count, 1)
        return reader, wait.delays, published.call_args_list

    def test_short_and_empty_work_still_has_minimum_start_interval(self):
        reader, delays, published = self.run_worker((0, 5_000_000, 0), stop_on=3)
        self.assertEqual([b - a for a, b in zip(reader.starts, reader.starts[1:])], [100_000_000] * 2)
        self.assertAlmostEqual(delays[0], .0999999)
        self.assertAlmostEqual(delays[1], .0949999)
        self.assertEqual(len(published), 3)

    def test_long_work_starts_next_fence_without_added_idle(self):
        reader, delays, published = self.run_worker((200_000_000, 400_000_000), stop_on=2)
        self.assertEqual(reader.starts[1] - reader.starts[0], 200_000_100)
        self.assertEqual(delays, [0.0, 0.0])
        self.assertEqual(reader.budgets, [1.5, 1.5])
        for call, start, work in zip(published, reader.starts, (200_000_000, 400_000_000), strict=True):
            cert = call.args[0].certificate
            self.assertEqual(cert.started_ns, start)
            self.assertEqual(cert.completed_ns, start + work + 100)
            self.assertEqual(cert.expires_ns - cert.completed_ns, 10_000_000_000)
            self.assertEqual(cert.max_fence_span_ns, 1_500_000_000)

    def test_failed_fence_still_backs_off_then_rediscovers(self):
        reader, delays, published = self.run_worker((20_000_000, 0), stop_on=2,
            steps=[fixtures.Step(outcome='error'), fixtures.Step()])
        self.assertEqual(reader.prepare_count, 2)
        self.assertEqual(reader.starts[1] - reader.starts[0], 270_000_100)
        self.assertEqual(delays[0], .25)
        self.assertEqual(len(published), 1)

    def test_failed_prepare_keeps_original_backoff(self):
        reader, delays, published = self.run_worker((), stop_on=1, prepare_failure=True)
        self.assertEqual(delays, [.25])
        self.assertEqual(reader.starts, [])
        self.assertEqual(published, [])

    def test_failed_refresh_gets_one_immediate_discovery_then_backoff(self):
        reader, delays, published = self.run_worker((200_000_000, 20_000_000, 0, 0), stop_on=4,
            steps=[fixtures.Step(), fixtures.Step(outcome='error'),
                   fixtures.Step(outcome='error'), fixtures.Step()])
        self.assertEqual(reader.prepare_count, 3)
        self.assertEqual(delays[:3], [0.0, 0.0, .25])
        self.assertLess(reader.starts[2] - reader.starts[1], 21_000_000)
        self.assertEqual(len(published), 2)

    def test_input_gate_wait_still_has_no_native_request(self):
        reader, delays, published = self.run_worker((), stop_on=1, no_input=True)
        self.assertEqual(delays, [.25])
        self.assertEqual(reader.starts, [])
        self.assertEqual(published, [])

    def test_cancel_at_pacing_wait_stops_before_next_fence(self):
        reader, delays, _ = self.run_worker((0, 0), stop_on=1)
        self.assertEqual(len(reader.starts), 1)
        self.assertGreater(delays[0], 0)

    def test_host_stop_with_zero_delay_stops_before_next_fence(self):
        reader, delays, _ = self.run_worker((200_000_000, 0), stop_on=2, stop_host_after_success=True)
        self.assertEqual(len(reader.starts), 1)
        self.assertEqual(delays, [0.0])
