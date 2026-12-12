"""Owned fake backends/threads only. No collector, game, GUI or NVDA calls."""
from dataclasses import replace
import threading
import time
import unittest
from unittest.mock import Mock, patch

from elite_access.menu_acquisition import (
    AcquisitionError, AcquisitionNotReady, BackendCapture, HostContextProof,
    MenuAcquisition,
)
from elite_access.product_provider import ProductContext, ProviderStopProof


def clean():
    return ProviderStopProof(no_attach_verified=True, recovery_required=False, detail='owned_fake_closed')


class FakeBackend:
    def __init__(self, *, result=None, gate=None, close_gate=None, capture_error=None, close_failures=0):
        self.result = result or BackendCapture('captured', {'value': 'invented-alpha'}, 'fixture',
                                             ('invented/root-local-label',), True)
        self.gate, self.close_gate, self.error, self.close_failures = gate, close_gate, capture_error, close_failures
        self.entered, self.closing, self.closed = threading.Event(), threading.Event(), threading.Event()
        self.capture_thread = self.close_thread = None
        self.close_calls = 0

    def capture(self, context, control):
        self.capture_thread = threading.get_ident()
        self.entered.set()
        if self.gate:
            self.gate.wait(3)  # Deliberately non-cooperative fake callback.
        control.check()
        if self.error:
            raise self.error
        return self.result

    def close(self):
        self.close_thread = threading.get_ident()
        self.closing.set()
        self.close_calls += 1
        if self.close_gate:
            self.close_gate.wait(3)
        if self.close_calls <= self.close_failures:
            raise OSError('invented_cleanup_failure')
        self.closed.set()
        return clean()


class AcquisitionTests(unittest.TestCase):
    def setUp(self):
        self.no_process = patch('subprocess.Popen', side_effect=AssertionError('process_forbidden'))
        self.no_process.start()
        self.addCleanup(self.no_process.stop)
        self.context = ProductContext('a'*64, 'invented-session', 1, 1234, 999, 'C:/fixture/game.exe')
        self.handle = object()
        self.host_stop = threading.Event()
        self.services = []

    def check(self, context, handle):
        self.assertIs(handle, self.handle)
        return HostContextProof(context, 'owned-fixture-token', True, True)

    def service(self, backend=None, **kw):
        factory = None if backend is None else (backend if callable(backend) else lambda: backend)
        service = MenuAcquisition(factory, interval_seconds=kw.pop('interval_seconds', 5), **kw)
        self.services.append(service)
        self.addCleanup(self.cleanup, service)
        return service

    def cleanup(self, service):
        service.stop()
        run = service.run
        if run and run.thread:
            run.thread.join(4)
            self.assertFalse(run.thread.is_alive(), 'fake worker was left alive')

    def start(self, service, check=None):
        service.start(self.context, owned_handle=self.handle, host_check=check or self.check, stop=self.host_stop)

    def wait(self, predicate, timeout=2):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(.005)
        self.fail('fake worker deadline exceeded')

    def test_default_is_unready_without_backend_or_process(self):
        s = self.service(); self.start(s)
        self.assertEqual(s.poll()[0].kind, 'gap')
        self.assertFalse(s.status()['ready'])
        self.assertFalse(s.status()['acquisition_ready'])
        self.assertTrue(s.stop().complete)

    def test_capture_is_diagnostic_with_context_and_host_checkpoints(self):
        b = FakeBackend(); s = self.service(b); self.start(s)
        self.wait(lambda: s.status()['acquisition_ready'])
        events = s.poll(); self.assertEqual([e.kind for e in events], ['gap', 'captured'])
        e = events[-1]
        self.assertEqual(e.context, self.context)
        self.assertEqual(e.diagnostics['host_before'], e.diagnostics['host_after'])
        self.assertEqual(e.diagnostics['source'], 'fixture')
        self.assertTrue(e.diagnostics['host_checkpoints_verified'])
        self.assertTrue(e.diagnostics['backend_cleanup_verified'])
        self.assertTrue(e.diagnostics['acquisition_complete'])
        self.assertEqual(e.channel, 'menu_acquisition_diagnostic')
        self.assertIsNone(e.lifetime_generation)
        self.assertFalse(e.product_eligible)
        self.assertFalse(s.status()['ready'])
        self.assertTrue(s.status()['local_fields_ready'])
        self.assertEqual(b.capture_thread, b.close_thread)
        self.assertNotEqual(b.close_thread, threading.get_ident())

    def test_blocked_capture_stop_and_poll_do_not_close_concurrently_or_publish_late(self):
        gate = threading.Event(); self.addCleanup(gate.set)
        b = FakeBackend(gate=gate); s = self.service(b); self.start(s)
        self.assertTrue(b.entered.wait(1))
        before = time.monotonic(); proof = s.stop(); s.poll(); status = s.status()
        self.assertLess(time.monotonic()-before, .2)
        self.assertFalse(proof.complete); self.assertTrue(status['worker_alive'])
        self.assertFalse(b.closing.is_set())
        with self.assertRaisesRegex(AcquisitionError, 'cleanup_unverified'):
            s.start(replace(self.context, generation=2), owned_handle=self.handle, host_check=self.check)
        gate.set(); self.wait(lambda: s.stop().complete)
        self.assertNotIn('captured', [e.kind for e in s.poll()])

    def test_external_stop_immediately_discards_already_queued_capture(self):
        s = self.service(FakeBackend()); self.start(s)
        self.wait(lambda: s.status()['acquisition_ready'])
        self.host_stop.set()
        self.assertNotIn('captured', [e.kind for e in s.poll()])
        self.assertEqual(s.status()['local_fields_ready'], [])

    def test_stop_before_start_never_constructs_backend(self):
        factory = Mock(); s = self.service(factory); self.host_stop.set(); self.start(s)
        factory.assert_not_called()
        self.assertEqual(s.poll()[0].kind, 'stopped')
        self.assertTrue(s.stop().complete)

    def test_timeout_of_noncooperative_callback_is_not_completion(self):
        gate = threading.Event(); self.addCleanup(gate.set)
        b = FakeBackend(gate=gate); s = self.service(b, capture_timeout=.03); self.start(s)
        self.assertTrue(b.entered.wait(1)); time.sleep(.05)
        self.assertFalse(s.stop().complete)
        self.assertTrue(s.status()['worker_alive'])
        gate.set(); self.wait(lambda: s.stop().complete)
        self.assertFalse(any(e.kind == 'captured' for e in s.poll()))

    def test_deadline_poll_marks_gap_without_calling_blocked_backend(self):
        gate = threading.Event(); self.addCleanup(gate.set)
        b = FakeBackend(gate=gate); s = self.service(b, capture_timeout=.03); self.start(s)
        self.assertTrue(b.entered.wait(1)); time.sleep(.05)
        self.assertEqual(s.poll()[-1].reason, 'acquisition_deadline_exceeded')
        self.assertFalse(b.closing.is_set()); gate.set()
        self.wait(lambda: s.stop().complete)

    def test_close_block_keeps_proof_incomplete_and_discards_capture(self):
        gate = threading.Event(); self.addCleanup(gate.set)
        b = FakeBackend(close_gate=gate); s = self.service(b); self.start(s)
        self.assertTrue(b.closing.wait(1))
        self.assertFalse(s.stop().complete)
        self.assertEqual(b.close_calls, 1)
        gate.set(); self.wait(lambda: s.stop().complete)
        self.assertFalse(any(e.kind == 'captured' for e in s.poll()))

    def test_close_failure_retries_only_on_original_worker_and_never_resumes_early(self):
        b = FakeBackend(close_failures=2); s = self.service(b); self.start(s)
        self.wait(lambda: b.close_calls >= 1)
        self.assertFalse(s.stop().complete)
        s.poll(); self.wait(lambda: s.stop().complete)
        self.assertGreaterEqual(b.close_calls, 3)
        self.assertEqual(b.capture_thread, b.close_thread)
        self.assertFalse(any(e.kind == 'captured' for e in s.poll()))

    def test_after_checkpoint_owner_change_discards_payload(self):
        calls = 0
        def checked(ctx, handle):
            nonlocal calls
            calls += 1
            return HostContextProof(ctx, 'old' if calls == 1 else 'changed', True, True)
        s = self.service(FakeBackend()); self.start(s, checked)
        self.wait(lambda: s.status()['state'] == 'invalidated')
        events = s.poll()
        self.assertEqual(events[-1].kind, 'invalidated')
        self.assertNotIn('invented-alpha', str(events[-1].to_dict()))
        self.assertFalse(s.status()['acquisition_ready'])

    def test_wrong_context_or_unowned_host_never_starts_capture(self):
        for change in ({'context': replace(self.context, pid=999)}, {'running': False}, {'owned_handle_retained': False}):
            with self.subTest(change=change):
                factory = Mock(); s = self.service(factory)
                proof = HostContextProof(self.context, 'token', True, True)
                self.start(s, lambda *_: replace(proof, **change))
                self.wait(lambda: s.status()['state'] == 'invalidated')
                factory.assert_not_called(); s.stop()

    def test_unconfigured_pin_backend_is_unready_and_stops_cleanly(self):
        s = self.service(lambda: (_ for _ in ()).throw(AcquisitionNotReady('pins_missing')))
        self.start(s); self.wait(lambda: not s.status()['worker_alive'])
        self.assertTrue(s.stop().complete)
        self.assertFalse(s.status()['acquisition_ready'])

    def test_arbitrary_failing_factory_cannot_invent_no_attach_cleanup(self):
        s = self.service(lambda: (_ for _ in ()).throw(OSError('factory_unknown')))
        self.start(s); self.wait(lambda: not s.status()['worker_alive'])
        self.assertFalse(s.stop().complete)
        with self.assertRaises(AcquisitionError):
            s.start(replace(self.context, generation=2), owned_handle=self.handle, host_check=self.check)

    def test_unsupported_has_acquisition_ready_without_local_fields(self):
        b = FakeBackend(result=BackendCapture('unsupported', {'roots': []}, 'fixture', (), True))
        s = self.service(b); self.start(s); self.wait(lambda: s.status()['acquisition_ready'])
        self.assertEqual(s.poll()[-1].kind, 'unsupported')
        self.assertEqual(s.status()['local_fields_ready'], [])

    def test_unverified_pins_or_arbitrary_capture_type_never_escape(self):
        for result in (BackendCapture('captured', {}, pins_verified=False), {'outcome': 'captured'}):
            with self.subTest(result=result):
                b = FakeBackend(); b.result = result
                s = self.service(b); self.start(s)
                self.wait(lambda: s.status()['state'] == 'invalidated')
                self.assertEqual(s.poll()[-1].kind, 'invalidated'); s.stop()

    def test_capture_mutation_does_not_change_delivered_snapshot(self):
        b = FakeBackend(); s = self.service(b); self.start(s)
        self.wait(lambda: s.status()['acquisition_ready'])
        b.result.diagnostics['value'] = 'mutated'
        self.assertEqual(s.poll()[-1].diagnostics['raw_result']['value'], 'invented-alpha')

    def test_resume_requires_complete_cleanup_and_new_context(self):
        s = self.service(lambda: FakeBackend()); self.start(s)
        self.wait(lambda: s.status()['acquisition_ready']); old = s.run.run_id
        s.stop(); self.wait(lambda: s.stop().complete)
        with self.assertRaisesRegex(AcquisitionError, 'new_host_context'):
            self.start(s)
        s.start(replace(self.context, generation=2), owned_handle=self.handle, host_check=self.check)
        self.wait(lambda: s.status()['acquisition_ready'])
        self.assertNotEqual(s.run.run_id, old)
        self.assertTrue(all(e.context.generation == 2 for e in s.poll()))
        s.stop(); self.wait(lambda: s.stop().complete)
        with self.assertRaisesRegex(AcquisitionError, 'new_host_context'):
            s.start(self.context, owned_handle=self.handle, host_check=self.check)

    def test_final_host_checkpoint_follows_child_cleanup(self):
        b = FakeBackend(); calls = []
        def checked(ctx, handle):
            calls.append(b.closed.is_set())
            return self.check(ctx, handle)
        s = self.service(b); self.start(s, checked)
        self.wait(lambda: s.status()['acquisition_ready'])
        self.assertEqual(calls, [False, True])

    def test_wrong_cleanup_proof_never_publishes_and_is_retried(self):
        b = FakeBackend()
        original = b.close
        def close():
            if b.close_calls == 0:
                b.close_calls += 1
                return ProviderStopProof(instrumentation_used=True, restoration_verified=True,
                    no_attach_verified=False, recovery_required=False)
            return original()
        b.close = close
        s = self.service(b); self.start(s)
        self.wait(lambda: not s.status()['worker_alive'])
        self.assertTrue(s.stop().complete)
        self.assertGreaterEqual(b.close_calls, 2)
        self.assertNotIn('captured', [e.kind for e in s.poll()])

    def test_cancel_during_final_host_checkpoint_drops_finished_capture(self):
        gate = threading.Event(); entered = threading.Event(); self.addCleanup(gate.set)
        b = FakeBackend(); calls = 0
        def checked(ctx, handle):
            nonlocal calls
            calls += 1
            if calls == 2:
                entered.set(); gate.wait(3)
            return self.check(ctx, handle)
        s = self.service(b); self.start(s, checked)
        self.assertTrue(entered.wait(1)); self.assertTrue(b.closed.is_set())
        self.assertFalse(s.stop().complete); gate.set()
        self.wait(lambda: s.stop().complete)
        self.assertNotIn('captured', [e.kind for e in s.poll()])

    def test_success_then_failed_capture_has_no_previous_value_fallback(self):
        backends = iter((FakeBackend(), FakeBackend(capture_error=ValueError('invented_owner_changed'))))
        s = self.service(lambda: next(backends), interval_seconds=.05); self.start(s)
        self.wait(lambda: s.status()['acquisition_ready']); first = s.poll()[-1]
        self.wait(lambda: s.status()['state'] == 'invalidated')
        events = s.poll(); self.assertEqual(events[-1].kind, 'invalidated')
        self.assertGreater(events[-1].observation_revision, first.observation_revision)
        self.assertNotIn('invented-alpha', str(events[-1].to_dict()))
        self.assertEqual(s.status()['local_fields_ready'], [])

    def test_queue_overflow_is_explicit_gap_not_silent_old_data(self):
        s = self.service(lambda: FakeBackend(), interval_seconds=.01, max_events=2); self.start(s)
        self.wait(lambda: s.revision >= 6)
        events = s.poll()
        self.assertLessEqual(len(events), 2)
        self.assertTrue(any(e.reason == 'diagnostic_queue_overflow' for e in events))

    def test_low_capacity_queue_keeps_terminal_stop_after_overflow(self):
        b = FakeBackend(capture_error=AcquisitionNotReady('fixture_missing_pins'))
        s = self.service(b, max_events=2); self.start(s)
        self.wait(lambda: not s.status()['worker_alive'])
        events = s.poll()
        self.assertEqual([e.kind for e in events], ['gap', 'stopped'])
        self.assertEqual(events[0].reason, 'diagnostic_queue_overflow')
        self.assertEqual(events[-1].reason, 'fixture_missing_pins')
        self.assertTrue(s.stop().complete)

    def test_backend_invalidation_reason_is_history_with_original_timestamps(self):
        blocked = threading.Event(); self.addCleanup(blocked.set)
        first = FakeBackend(result=BackendCapture('invalidated', {'raw': 'kept'},
            'fixture', (), True, 'focus_binding_unverified'))
        second = FakeBackend(gate=blocked)
        backends = iter((first, second))
        s = self.service(lambda: next(backends), interval_seconds=.1); self.start(s)
        self.wait(lambda: s.status()['state'] == 'invalidated')
        state = s.status(); event = s.poll()[-1]
        self.assertEqual(state['reason'], 'focus_binding_unverified')
        history = state['last_observation']
        self.assertEqual(history['received_at'], event.received_at)
        self.assertEqual(history['capture_completed_at'], event.capture_completed_at)
        self.assertEqual(history['capture_id'], event.capture_id)
        self.assertFalse(history['product_eligible']); self.assertIsNone(history['lifetime_generation'])
        self.assertTrue(second.entered.wait(1))
        collecting = s.status()
        self.assertEqual(collecting['state'], 'collecting')
        self.assertIsNone(collecting['reason'])
        self.assertEqual(collecting['last_observation'], history)
        self.assertNotEqual(collecting['capture_id'], history['capture_id'])
        collecting['last_observation']['reason_code'] = 'external_mutation'
        self.assertEqual(s.status()['last_observation'], history)
        blocked.set(); self.wait(lambda: s.status()['acquisition_ready'])
        self.assertEqual(s.status()['last_observation']['kind'], 'captured')
        self.assertIsNone(s.status()['reason'])
        self.assertIsNone(s.status()['last_observation']['reason_code'])
        s.stop(); self.wait(lambda: s.stop().complete)
        gate = threading.Event(); self.addCleanup(gate.set)
        third = FakeBackend(gate=gate); s.factory = lambda: third
        s.start(replace(self.context, generation=2), owned_handle=self.handle, host_check=self.check)
        self.assertTrue(third.entered.wait(1))
        self.assertIsNone(s.status()['last_observation'])
        gate.set()

    def test_generic_capture_exception_has_safe_status_code_and_keeps_raw_trace_cause(self):
        s = self.service(FakeBackend(capture_error=ValueError('fixture private detail 0x1234')))
        self.start(s); self.wait(lambda: s.status()['state'] == 'invalidated')
        state, event = s.status(), s.poll()[-1]
        self.assertEqual(state['reason'], 'capture_exception')
        self.assertNotIn('private detail', str(state))
        self.assertEqual(event.reason, 'capture_exception')
        self.assertIn('private detail', event.diagnostics['exception']['message'])
        self.assertIsNone(state['last_observation']['capture_completed_at'])

    def test_reason_codes_are_bounded_and_cannot_change_success_scope(self):
        for outcome, reason in [('invalidated', 'unreviewed_text'), ('invalidated', []),
                                ('captured', 'native_mapping_changed'),
                                ('unsupported', 'focus_binding_unverified')]:
            with self.subTest(outcome=outcome, reason=reason), self.assertRaises(AcquisitionError):
                BackendCapture(outcome, {}, 'fixture', (), True, reason).checked_copy()
        b = FakeBackend(result=BackendCapture('invalidated', {}, 'fixture', (), True))
        s = self.service(b); self.start(s); self.wait(lambda: s.status()['state'] == 'invalidated')
        self.assertEqual(s.status()['reason'], 'capture_invalidated')
        self.assertFalse(s.status()['acquisition_ready'])

    def test_phase_durations_are_separate_from_deadline_and_use_public_call_boundaries(self):
        ticks = iter((100, 110, 200, 225, 300, 360, 400, 490, 500, 510))
        b = FakeBackend(); s = self.service(b, timing_clock_ns=lambda: next(ticks)); self.start(s)
        self.wait(lambda: s.status()['acquisition_ready'])
        state, event = s.status(), s.poll()[-1]
        timing = state['phase_timings']
        self.assertEqual(timing['capture_id'], event.capture_id)
        self.assertEqual(event.diagnostics['phase_timings'], timing)
        self.assertIsNone(timing['active_phase'])
        self.assertTrue(timing['all_finished_calls_timed'])
        self.assertFalse(timing['backend_subphases_measured'])
        expected = {'host_check_before': 10, 'backend_factory': 25,
                    'backend_capture_combined': 60, 'backend_close': 90, 'host_check_after': 10}
        self.assertEqual(set(timing['phases']), set(expected))
        for phase, elapsed in expected.items():
            self.assertEqual(timing['phases'][phase], {'calls': 1, 'returned': 1, 'raised': 0,
                'measured_elapsed_ns': elapsed, 'measurement_errors': 0})
        timing['phases']['backend_close']['calls'] = 999
        self.assertEqual(s.status()['phase_timings']['phases']['backend_close']['calls'], 1)
        self.assertEqual(b.capture_thread, b.close_thread)

    def test_timing_clock_failure_or_reversal_does_not_skip_capture_cleanup_or_host_check(self):
        for clock in (lambda: (_ for _ in ()).throw(OSError('fake_clock_failure')),
                      Mock(side_effect=[200, 100] * 5), lambda: float('nan')):
            with self.subTest(clock=clock):
                b = FakeBackend(); s = self.service(b, timing_clock_ns=clock); self.start(s)
                self.wait(lambda: s.status()['acquisition_ready'])
                timing = s.poll()[-1].diagnostics['phase_timings']
                self.assertFalse(timing['all_finished_calls_timed'])
                self.assertEqual(timing['phases']['backend_close']['returned'], 1)
                self.assertEqual(timing['phases']['host_check_after']['returned'], 1)
                self.assertEqual(timing['phases']['backend_close']['measurement_errors'], 1)
                self.assertTrue(b.closed.is_set()); s.stop()

    def test_capture_error_and_close_retries_retain_timing_without_false_completion(self):
        b = FakeBackend(capture_error=ValueError('fake_capture_error'), close_failures=2)
        s = self.service(b); self.start(s)
        self.wait(lambda: not s.status()['worker_alive'])
        self.assertTrue(s.stop().complete)
        timing = s.status()['phase_timings']['phases']
        self.assertEqual(timing['backend_capture_combined']['raised'], 1)
        self.assertEqual(timing['backend_close']['calls'], 3)
        self.assertEqual(timing['backend_close']['raised'], 2)
        self.assertEqual(timing['backend_close']['returned'], 1)
        self.assertEqual(timing['host_check_after']['calls'], 0)
        self.assertEqual(b.capture_thread, b.close_thread)
        events = s.poll(); self.assertNotIn('captured', [e.kind for e in events])
        self.assertEqual(events[-1].diagnostics['phase_timings']['phases'], timing)

    def test_inflight_close_and_stop_keep_owner_and_do_not_invent_elapsed_or_result(self):
        gate = threading.Event(); self.addCleanup(gate.set)
        b = FakeBackend(close_gate=gate); s = self.service(b); self.start(s)
        self.assertTrue(b.closing.wait(1)); self.assertFalse(s.stop().complete)
        state = s.status()
        self.assertEqual(state['phase_timings']['active_phase'], 'backend_close')
        self.assertEqual(state['phase_timings']['phases']['backend_close']['calls'], 1)
        self.assertEqual(state['phase_timings']['phases']['backend_close']['returned'], 0)
        self.assertEqual(state['phase_timings']['phases']['backend_close']['measured_elapsed_ns'], 0)
        self.assertIsNone(state['last_observation'])
        self.assertEqual(state['reason'], 'stop_requested')
        with self.assertRaises(AcquisitionError):
            s.start(replace(self.context, generation=2), owned_handle=self.handle, host_check=self.check)
        gate.set(); self.wait(lambda: s.stop().complete)
        self.assertIsNone(s.status()['phase_timings']['active_phase'])
        self.assertIsNone(s.status()['last_observation'])


if __name__ == '__main__':
    unittest.main()
