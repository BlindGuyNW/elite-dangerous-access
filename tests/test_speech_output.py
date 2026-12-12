"""Event-driven in-process fakes only; no NVDA, game or process access."""
from datetime import datetime, timedelta, timezone
from dataclasses import replace
import threading
import time
import unittest
from unittest.mock import patch

from elite_access.protocol import SpeechLease, SpeechMessage
from elite_access.speech_output import ProductSpeechQueue


def message(key, *, priority=50, native=True, live=True):
    now = datetime.now(timezone.utc)
    lease = SpeechLease('build', 'fixture', 1, 'native' if native else 'status', 1,
                        now.isoformat(), (now + timedelta(seconds=10)).isoformat())
    return SpeechMessage(key, priority, key, live_eligible=live, lease=lease)


class Call:
    def __init__(self, text, token, callback, priority):
        self.text, self.token, self.callback, self.priority = text, token, callback, priority
        self.started = False
        self.finished = threading.Event()
        self.returned = threading.Event()
        self.result = None
        self.error = None

    def start(self):
        self.started = True
        self.callback()

    def finish(self, *, cancelled=False, **changes):
        self.result = {'outcome': 'cancelled' if cancelled else 'completed', 'submitted': True,
            'sync_returned': True, 'status_code': 1223 if cancelled else 0,
            'start_mark_received': self.started, 'end_mark_received': not cancelled,
            'callback_released': True, 'callback_error': None, 'user_heard': None, **changes}
        self.finished.set()


class FakeTransport:
    def __init__(self, *, auto_start=True):
        self.auto_start = auto_start
        self.condition = threading.Condition()
        self.calls = []
        self.cancellations = []
        self.cancel_entered = threading.Event()
        self.cancel_gate = None
        self.cancel_error = None

    def speak_ssml(self, text, *, token, on_started, priority):
        call = Call(text, token, on_started, priority)
        with self.condition:
            self.calls.append(call)
            self.condition.notify_all()
        try:
            if self.auto_start:
                call.start()
            if not call.finished.wait(3):
                raise RuntimeError('test failed to release fake speech')
            if call.error:
                raise call.error
            return call.result
        finally:
            call.returned.set()

    def cancel_speech(self):
        with self.condition:
            call = self.calls[-1]
            self.cancellations.append(call.token)
            self.cancel_entered.set()
            if self.cancel_error is None:
                call.finish(cancelled=True)
            self.condition.notify_all()
        if self.cancel_gate is not None and not self.cancel_gate.wait(3):
            raise RuntimeError('test failed to release fake cancel')
        if self.cancel_error:
            raise self.cancel_error
        return 0

    def call(self, index=0):
        with self.condition:
            if not self.condition.wait_for(lambda: len(self.calls) > index, timeout=1):
                raise AssertionError(f'No fake speech call {index}')
            return self.calls[index]

    def release_all(self):
        if self.cancel_gate is not None:
            self.cancel_gate.set()
        for call in self.calls:
            if not call.finished.is_set():
                call.finish()


class ProductSpeechQueueTests(unittest.TestCase):
    def setUp(self):
        self.outputs = []

    def make(self, *, transport=None, valid=None, max_pending=32):
        transport = transport or FakeTransport()
        output = ProductSpeechQueue(transport, is_current=valid or (lambda message: True), max_pending=max_pending)
        self.outputs.append((output, transport))
        return output, transport

    def tearDown(self):
        for output, transport in self.outputs:
            output.stop(0)
            transport.release_all()
            output.stop(1)
            self.assertFalse(output.status()['worker_alive'], output.status())
            self.assertFalse(output.status()['cancel_alive'], output.status())

    def wait(self, predicate):
        # Tests use an Event wait between observations, never a spin loop.
        until = time.monotonic() + 1
        while time.monotonic() < until:
            if predicate():
                return
            threading.Event().wait(.002)
        self.assertTrue(predicate())

    def test_warning_keeps_speaking_while_only_latest_menu_remains_pending(self):
        valid = {'warning', 'A', 'B', 'C'}
        output, transport = self.make(valid=lambda item: item.key in valid)
        output.enqueue([message('warning', priority=80, native=False)])
        warning = transport.call()
        self.wait(lambda: output.status()['start_mark_received'])
        output.enqueue([message('A'), message('B'), message('C')])
        valid.difference_update({'A', 'B'})
        output.refresh()
        self.assertEqual(output.status()['pending'], 1)
        self.assertFalse(transport.cancellations)
        warning.finish()
        self.assertEqual(transport.call(1).text, 'C')
        self.assertEqual([call.text for call in transport.calls], ['warning', 'C'])

    def test_callback_entry_and_queue_record_keep_original_times_through_delayed_drain(self):
        output, transport = self.make(transport=FakeTransport(auto_start=False))
        output.enqueue([message('timed')])
        call = transport.call()
        entered = ('2026-11-04T00:00:01+00:00', 100)
        recorded = ('2026-11-04T00:00:02+00:00', 200)
        with patch('elite_access.speech_output._event_time', side_effect=[entered, recorded]), \
                patch('elite_access.speech_output.time.perf_counter_ns', return_value=123):
            call.start()
        # Drain under a later clock: neither field may be assigned at drain.
        with patch('elite_access.speech_output._event_time',
                   return_value=('2026-11-04T00:01:00+00:00', 6000)):
            rows = output.drain_results()
        row = next(item for item in rows if item['kind'] == 'speech_started')
        self.assertEqual((row['start_callback_entered_at'], row['start_callback_entered_monotonic_ns']), entered)
        self.assertEqual(row['start_callback_entered_perf_counter_ns'], 123)
        self.assertEqual((row['event_observed_at'], row['event_observed_monotonic_ns']), recorded)
        self.assertEqual(row['token'], call.token)
        self.assertIsNone(row['user_heard'])
        self.assertFalse(output.drain_results())

    def test_speech_record_clock_does_not_make_an_expired_message_current(self):
        output, transport = self.make(valid=lambda item: False)
        observed = ('2026-11-04T00:00:01+00:00', 100)
        with patch('elite_access.speech_output._event_time', return_value=observed):
            self.assertEqual(output.enqueue([message('expired')])['accepted'], 0)
        rows = output.drain_results()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['kind'], 'speech_discarded')
        self.assertEqual(rows[0]['reason'], 'expired')
        self.assertEqual(rows[0]['event_observed_monotonic_ns'], 100)
        self.assertFalse(transport.calls)

    def test_start_callback_time_precedes_lock_wait_and_record_time(self):
        from elite_access.speech_output import _event_time
        output, transport = self.make(transport=FakeTransport(auto_start=False))
        output.enqueue([message('contended')])
        call = transport.call()
        entered = threading.Event()
        stamps = []

        def stamp():
            value = _event_time()
            stamps.append(value)
            entered.set()
            return value

        callback = threading.Thread(target=call.start)
        with patch('elite_access.speech_output._event_time', side_effect=stamp):
            with output._condition:
                callback.start()
                self.assertTrue(entered.wait(1))
                self.assertTrue(callback.is_alive())
                self.assertEqual(len(stamps), 1)
                self.assertFalse(any(row['kind'] == 'speech_started' for row in output._results))
            callback.join(1)
            self.assertFalse(callback.is_alive())
        row = next(item for item in output.drain_results() if item['kind'] == 'speech_started')
        self.assertEqual(row['start_callback_entered_monotonic_ns'], stamps[0][1])
        self.assertEqual(row['event_observed_monotonic_ns'], stamps[1][1])
        # The host's monotonic clock may resolve both calls to one tick.
        # Blocking/order are established by the held lock and entry Event.
        self.assertLessEqual(stamps[0][1], stamps[1][1])
        self.assertIsNone(row['user_heard'])

    def test_current_menu_replaces_pending_and_marks_exact_object_then_cancels_on_gap(self):
        valid = {'warning', 'A', 'B'}
        started = []
        finished = []
        transport = FakeTransport()
        output = ProductSpeechQueue(transport, is_current=lambda item: item.key in valid,
            on_message_started=started.append,
            on_message_finished=lambda item, result, verified: finished.append((item, result, verified)))
        self.outputs.append((output, transport))
        output.enqueue([message('warning', priority=80, native=False)])
        warning = transport.call()
        first, latest = message('A'), message('B')
        first = replace(first, lease=replace(first.lease, scope='current_menu'))
        latest = replace(latest, lease=replace(latest.lease, scope='current_menu'))
        output.enqueue([first, latest])
        self.assertEqual(output.status()['pending'], 1)
        warning.finish()
        self.assertEqual(transport.call(1).text, 'B')
        self.wait(lambda: any(item is latest for item in started))
        self.assertFalse(any(item is first for item in started))
        valid.clear()
        output.refresh()
        self.assertTrue(transport.cancel_entered.wait(1))
        self.wait(lambda: any(item is latest for item, _, _ in finished))
        result = next(row for row in finished if row[0] is latest)
        self.assertEqual(result[1]['outcome'], 'cancelled')
        self.assertTrue(result[2])

    def test_invalidation_before_start_mark_defers_cancel_until_exact_request_starts(self):
        valid = {'A'}
        output, transport = self.make(transport=FakeTransport(auto_start=False), valid=lambda item: item.key in valid)
        output.enqueue([message('A')])
        old = transport.call()
        valid.clear()
        output.refresh()
        valid.add('B')
        output.enqueue([message('B')])
        self.assertTrue(output.status()['cancel_requested'])
        self.assertFalse(transport.cancellations)
        old.start()
        self.assertTrue(transport.cancel_entered.wait(1))
        new = transport.call(1)
        self.assertEqual(new.text, 'B')
        self.assertEqual(transport.cancellations, [old.token])
        new.start()

    def test_unknown_without_new_message_cancels_current_native_and_clears_pending(self):
        valid = {'A', 'B'}
        output, transport = self.make(valid=lambda item: item.key in valid)
        output.enqueue([message('A')])
        first = transport.call()
        self.wait(lambda: output.status()['start_mark_received'])
        output.enqueue([message('B')])
        valid.clear()
        output.refresh()
        self.assertTrue(transport.cancel_entered.wait(1))
        self.wait(lambda: output.status()['active_key'] is None)
        self.assertEqual(transport.cancellations, [first.token])
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(output.status()['pending'], 0)

    def test_warning_preempts_native_then_rechecks_saved_current_menu(self):
        output, transport = self.make()
        output.enqueue([message('menu')])
        menu = transport.call()
        self.wait(lambda: output.status()['start_mark_received'])
        output.enqueue([message('danger', priority=100, native=False)])
        danger = transport.call(1)
        self.assertEqual((danger.text, danger.priority), ('danger', 2))
        self.assertEqual(transport.cancellations, [menu.token])
        danger.finish()
        self.assertEqual(transport.call(2).text, 'menu')

    def test_priority_order_is_kept_in_one_pending_batch(self):
        output, transport = self.make()
        output.enqueue([message('info', native=False, priority=10),
                        message('warn', native=False, priority=80),
                        message('critical', native=False, priority=100)])
        first = transport.call()
        self.assertEqual(first.text, 'critical')
        first.finish()
        second = transport.call(1)
        self.assertEqual((second.text, second.priority), ('warn', 1))
        second.finish()
        self.assertEqual(transport.call(2).text, 'info')
        self.assertFalse(transport.cancellations)

    def test_stale_warning_pending_is_removed_before_transport(self):
        valid = {'current', 'old-warning'}
        output, transport = self.make(valid=lambda item: item.key in valid)
        output.enqueue([message('current', native=False, priority=100)])
        current = transport.call()
        output.enqueue([message('old-warning', native=False, priority=80)])
        valid.remove('old-warning')
        output.refresh()
        current.finish()
        self.wait(lambda: output.status()['active_key'] is None)
        self.assertEqual(len(transport.calls), 1)

    def test_game_or_lease_can_become_invalid_between_enqueue_and_worker_send(self):
        output, transport = self.make(valid=lambda item: threading.current_thread().name != 'elite-product-speech')
        self.assertEqual(output.enqueue([message('gone')])['accepted'], 1)
        self.wait(lambda: output.status()['pending'] == 0)
        self.assertFalse(transport.calls)
        self.assertTrue(output.stop(1)['complete'])

    def test_replay_message_never_enters_transport(self):
        output, transport = self.make()
        self.assertEqual(output.enqueue([message('replay', live=False)])['accepted'], 0)
        self.assertTrue(output.stop(1)['complete'])
        self.assertFalse(transport.calls)

    def test_closed_output_rejects_new_work_and_stop_is_repeatable(self):
        output, transport = self.make()
        self.assertTrue(output.stop(1)['complete'])
        self.assertFalse(output.enqueue([message('late')])['accepting'])
        self.assertTrue(output.stop(0)['complete'])
        self.assertFalse(transport.calls)

    def test_stop_before_mark_retains_worker_then_late_mark_allows_cleanup(self):
        output, transport = self.make(transport=FakeTransport(auto_start=False))
        output.enqueue([message('unmarked')])
        current = transport.call()
        proof = output.stop(.01)
        self.assertFalse(proof['complete'])
        self.assertTrue(proof['worker_alive'])
        self.assertTrue(proof['recovery_required'])
        self.assertFalse(transport.cancellations)
        current.start()
        self.assertTrue(output.stop(1)['complete'])

    def test_late_cancel_return_blocks_next_warning_even_after_sync_returned(self):
        transport = FakeTransport()
        transport.cancel_gate = threading.Event()
        valid = {'A', 'warning'}
        output, transport = self.make(transport=transport, valid=lambda item: item.key in valid)
        output.enqueue([message('A')])
        old = transport.call()
        self.wait(lambda: output.status()['start_mark_received'])
        valid.remove('A')
        output.enqueue([message('warning', native=False, priority=100)])
        self.assertTrue(transport.cancel_entered.wait(1))
        self.assertTrue(old.returned.wait(1))
        self.wait(lambda: output.status()['sync_returned'])
        self.assertTrue(output.status()['cancel_alive'])
        self.assertEqual(len(transport.calls), 1)
        transport.cancel_gate.set()
        self.assertEqual(transport.call(1).text, 'warning')

    def test_cancel_failure_does_not_claim_cleanup_or_start_next_message(self):
        transport = FakeTransport()
        transport.cancel_error = OSError('invented cancellation failure')
        valid = {'A', 'next'}
        output, transport = self.make(transport=transport, valid=lambda item: item.key in valid)
        output.enqueue([message('A')])
        old = transport.call()
        self.wait(lambda: output.status()['start_mark_received'])
        valid.remove('A')
        output.enqueue([message('next')])
        self.assertTrue(transport.cancel_entered.wait(1))
        old.finish()
        self.wait(lambda: output.status()['recovery_required'])
        self.assertEqual(len(transport.calls), 1)
        self.assertFalse(output.stop(1)['complete'])

    def test_rpc_error_keeps_output_unverified(self):
        output, transport = self.make()
        output.enqueue([message('A')])
        current = transport.call()
        current.error = OSError('invented RPC exception')
        current.finished.set()
        self.wait(lambda: output.status()['recovery_required'])
        self.assertFalse(output.stop(1)['complete'])

    def test_transport_claims_do_not_replace_start_callback_or_release_proof(self):
        for mode in ('no_start', 'release_failed', 'nonobject'):
            with self.subTest(mode=mode):
                output, transport = self.make(transport=FakeTransport(auto_start=mode != 'no_start'))
                output.enqueue([message(mode)])
                current = transport.call()
                if mode == 'nonobject':
                    current.result = []
                    current.finished.set()
                else:
                    current.finish(start_mark_received=True,
                                   callback_released=mode != 'release_failed')
                self.wait(lambda: output.status()['recovery_required'])
                self.assertFalse(output.stop(1)['complete'])

    def test_sync_success_without_last_mark_is_completed_not_recovery(self):
        output, transport = self.make()
        output.enqueue([message('A')])
        current = transport.call()
        self.wait(lambda: output.status()['start_mark_received'])
        current.finish(end_mark_received=False)
        self.wait(lambda: output.status()['active_key'] is None)
        self.assertFalse(output.status()['recovery_required'])
        self.assertTrue(output.stop(1)['complete'])
        self.assertFalse(transport.cancellations)

    def test_success_without_any_mark_can_complete_stop_without_global_cancel(self):
        output, transport = self.make(transport=FakeTransport(auto_start=False))
        output.enqueue([message('short')])
        current = transport.call()
        self.assertFalse(output.stop(0)['complete'])
        self.assertFalse(transport.cancellations)
        current.finish(end_mark_received=False)
        self.assertTrue(output.stop(1)['complete'])
        self.assertFalse(transport.cancellations)
        finished = next(row for row in output.drain_results() if row['kind'] == 'speech_finished')
        self.assertTrue(finished['cleanup_verified'])
        self.assertFalse(finished['result']['start_mark_received'])
        self.assertIsNone(finished['user_heard'])

    def test_success_without_any_mark_can_advance_but_still_rechecks_next_message(self):
        valid = {'short', 'stale', 'next'}
        output, transport = self.make(transport=FakeTransport(auto_start=False),
                                      valid=lambda item: item.key in valid)
        output.enqueue([message('short', native=False)])
        current = transport.call()
        output.enqueue([message('stale', native=False), message('next', native=False)])
        valid.remove('stale')
        current.finish(end_mark_received=False)
        next_call = transport.call(1)
        self.assertEqual(next_call.text, 'next')
        self.assertFalse(transport.cancellations)
        next_call.finish(end_mark_received=False)
        self.assertTrue(output.stop(1)['complete'])

    def test_cancel_without_start_does_not_allow_next_speech_or_claim_sequence_cleanup(self):
        output, transport = self.make(transport=FakeTransport(auto_start=False))
        output.enqueue([message('unprocessed', native=False)])
        current = transport.call()
        output.enqueue([message('next', native=False)])
        # Even a transport claiming cancelled cannot replace start evidence:
        # NVDA's RPC can return 1223 before its queued speak action executes.
        current.finish(cancelled=True, client_rpc_cleanup_verified=True)
        self.wait(lambda: output.status()['recovery_required'])
        self.assertFalse(output.stop(1)['complete'])
        self.assertEqual(len(transport.calls), 1)
        self.assertFalse(transport.cancellations)
        self.assertEqual(output.status()['pending'], 0)

    def test_verified_prestart_settlement_advances_only_to_current_speech(self):
        peer = {'pid': 123, 'path': 'nvda.exe', 'creation': 456}
        valid = {'Continue', 'stale', 'Exit'}
        output, transport = self.make(transport=FakeTransport(auto_start=False),
                                      valid=lambda item: item.key in valid)
        output.enqueue([message('Continue')])
        cancelled = transport.call()
        output.enqueue([message('stale', native=False), message('Exit')])
        valid.remove('stale')
        cancelled.finish(cancelled=True, completion_basis='ordered_silent_ssml',
                         client_rpc_cleanup_verified=True, nvda_peer=peer, queue_settlement={
                             'utterance_token': cancelled.token, 'token': '3' * 32,
                             'outcome': 'completed', 'status_code': 0,
                             'submitted': True, 'sync_returned': True, 'start_mark_received': True,
                             'callback_released': True, 'client_rpc_cleanup_verified': True,
                             'nvda_peer': peer})

        next_call = transport.call(1)
        self.assertEqual(next_call.text, 'Exit')
        next_call.start()
        next_call.finish()
        self.wait(lambda: output.status()['active_key'] is None)
        self.assertTrue(output.stop(1)['complete'])
        records = output.drain_results()
        first = next(row for row in records if row['kind'] == 'speech_finished' and row['key'] == 'Continue')
        self.assertEqual(first['result']['outcome'], 'cancelled')
        self.assertTrue(first['cleanup_verified'])
        self.assertEqual([row['key'] for row in records if row['kind'] == 'speech_started'], ['Exit'])
        self.assertFalse(transport.cancellations)

    def test_success_with_explicit_transport_error_stays_unverified(self):
        output, transport = self.make(transport=FakeTransport(auto_start=False))
        output.enqueue([message('failed')])
        current = transport.call()
        current.finish(end_mark_received=False, error_type='OSError')
        self.wait(lambda: output.status()['recovery_required'])
        self.assertFalse(output.stop(1)['complete'])

    def test_external_cancel_after_start_is_a_valid_cancelled_outcome(self):
        output, transport = self.make()
        output.enqueue([message('A')])
        current = transport.call()
        self.wait(lambda: output.status()['start_mark_received'])
        current.finish(cancelled=True)
        self.wait(lambda: output.status()['active_key'] is None)
        self.assertFalse(transport.cancellations)
        self.assertTrue(output.stop(1)['complete'])

    def test_capacity_preserves_higher_priority_and_reports_discard(self):
        output, transport = self.make(max_pending=2)
        output.enqueue([message('active', native=False, priority=100)])
        active = transport.call()
        output.enqueue([message('low', native=False, priority=10), message('warning', native=False, priority=80),
                        message('critical', native=False, priority=100)])
        self.assertEqual(output.status()['pending'], 2)
        self.assertTrue(any(r.get('key') == 'low' and r.get('reason') == 'queue_capacity' for r in output.drain_results()))
        active.finish()
        self.assertEqual(transport.call(1).text, 'critical')

    def test_only_native_lease_not_a_key_prefix_is_focus_cancel_eligible(self):
        valid = {'native:pretend', 'new-menu'}
        output, transport = self.make(valid=lambda item: item.key in valid)
        output.enqueue([message('native:pretend', native=False)])
        active = transport.call()
        valid.remove('native:pretend')
        output.enqueue([message('new-menu')])
        self.assertFalse(transport.cancellations)
        active.finish()
        self.assertEqual(transport.call(1).text, 'new-menu')

    def test_explicit_stop_can_cancel_own_high_priority_speech(self):
        output, transport = self.make()
        output.enqueue([message('danger', native=False, priority=100)])
        current = transport.call()
        self.wait(lambda: output.status()['start_mark_received'])
        self.assertTrue(output.stop(1)['complete'])
        self.assertEqual(transport.cancellations, [current.token])

    def test_validity_callback_error_is_fail_closed_and_results_are_drained_by_host(self):
        def fail(message):
            raise ValueError('invented invalid game state')
        output, transport = self.make(valid=fail)
        self.assertEqual(output.enqueue([message('A')])['accepted'], 0)
        self.assertFalse(transport.calls)
        records = output.drain_results()
        self.assertTrue(any(r['kind'] == 'speech_validity_error' for r in records))
        self.assertEqual(output.drain_results(), [])

    def test_configuration_and_stop_deadline_are_bounded(self):
        with self.assertRaises(ValueError):
            ProductSpeechQueue(FakeTransport(), is_current=None)
        output, _ = self.make()
        for value in (-1, True, float('nan'), 11):
            with self.assertRaises(ValueError):
                output.stop(value)
        with self.assertRaises(ValueError):
            output.enqueue([{'text': 'untrusted'}])

    def test_actual_engine_lease_expiry_without_new_observation_cancels_menu(self):
        from elite_access.accessibility import AccessibilityEngine
        now = [datetime.now(timezone.utc)]
        engine = AccessibilityEngine(expected_build_id='build', expected_session_id='fixture', now=lambda: now[0])
        output, transport = self.make(valid=engine.message_is_current)
        output.enqueue([engine.make_message('menu', 50, 'native:menu', scope='native')])
        current = transport.call()
        self.wait(lambda: output.status()['start_mark_received'])
        now[0] += timedelta(seconds=6)
        output.refresh()
        self.assertTrue(transport.cancel_entered.wait(1))
        self.wait(lambda: output.status()['active_key'] is None)
        self.assertEqual(transport.cancellations, [current.token])

    def test_actual_engine_end_session_discards_all_pending_and_current_menu(self):
        from elite_access.accessibility import AccessibilityEngine
        engine = AccessibilityEngine(expected_build_id='build', expected_session_id='fixture')
        output, transport = self.make(valid=engine.message_is_current)
        output.enqueue([engine.make_message('menu', 50, 'native:menu', scope='native')])
        transport.call()
        self.wait(lambda: output.status()['start_mark_received'])
        engine.end_session()
        output.refresh()
        self.assertTrue(transport.cancel_entered.wait(1))
        self.wait(lambda: output.status()['active_key'] is None)
        self.assertTrue(output.stop(1)['complete'])

    def test_recreated_engine_epoch_rejects_old_pending_lease(self):
        from elite_access.accessibility import AccessibilityEngine
        first = AccessibilityEngine(expected_build_id='build', expected_session_id='same')
        current_engine = [first]
        output, transport = self.make(valid=lambda item: current_engine[0].message_is_current(item))
        output.enqueue([first.make_message('old', 50, 'native:old', scope='native')])
        transport.call()
        self.wait(lambda: output.status()['start_mark_received'])
        current_engine[0] = AccessibilityEngine(expected_build_id='build', expected_session_id='same')
        output.enqueue([current_engine[0].make_message('new', 50, 'native:new', scope='native')])
        self.assertEqual(transport.call(1).text, 'new')

    def test_delayed_old_start_callback_cannot_cancel_new_warning(self):
        output, transport = self.make()
        output.enqueue([message('A')])
        old = transport.call()
        self.wait(lambda: output.status()['start_mark_received'])
        old.finish()
        output.enqueue([message('warning', priority=100, native=False)])
        warning = transport.call(1)
        with self.assertRaisesRegex(RuntimeError, 'not for the current request'):
            old.callback()
        self.assertFalse(transport.cancellations)
        self.assertEqual(output.status()['active_token'], warning.token)

    def test_not_submitted_requires_no_sync_call_or_marks(self):
        for submitted in (False, True):
            with self.subTest(submitted=submitted):
                output, transport = self.make(transport=FakeTransport(auto_start=False))
                output.enqueue([message('unavailable')])
                call = transport.call()
                call.result = {'outcome': 'not_submitted', 'submitted': submitted,
                    'sync_returned': False, 'start_mark_received': False, 'end_mark_received': False,
                    'status_code': None, 'callback_released': True, 'callback_error': None}
                call.finished.set()
                self.wait(lambda: not output.status()['worker_alive'] or output.status()['active_key'] is None)
                self.assertEqual(output.stop(1)['complete'], not submitted)


if __name__ == '__main__':
    unittest.main()
