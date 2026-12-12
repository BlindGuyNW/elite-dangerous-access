"""Pure worker/freshness tests. Threads are synthetic; process creation is blocked.

These tests do not authenticate the actual reader or source manifest. They test
the provider's ownership and message boundaries with an injected reader, clock,
pins loader and retained-host proof. ProductWorker owns the final live host check.
"""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import queue
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from elite_access import current_menu_provider as module
from elite_access.input_observation import InputEpochGate
from elite_access.menu_acquisition import HostContextProof
from elite_access.observation_context import CurrentContent, ObservationContext
from elite_access.product_provider import ProductContext, ProviderStopProof
from elite_access.trace import TraceStore, replay
from native.current_menu_content import PreparedCurrentMenu


CONTEXT = ProductContext('a' * 64, 'synthetic-provider', 1, 11, 123456,
                         'C:/synthetic/Game.exe')
CLOSED = ProviderStopProof(no_attach_verified=True, recovery_required=False,
    detail='read_only_synthetic_collector_closed_no_game_exit_requested')
PENDING = ProviderStopProof(pending_jobs=1, detail='synthetic_close_pending')


def prepared(label='Continue', control='A', *, context='screen', binding='owner', value=None):
    return PreparedCurrentMenu(
        CurrentContent(context, control, role='button', label=label, value=value,
                       focused=True, enabled=None, visible=None),
        hashlib.sha256(context.encode()).hexdigest(),
        hashlib.sha256((control + ':' + binding).encode()).hexdigest(),
        'supported_home')


class CardSpeechTests(unittest.TestCase):
    def test_frontier_connection_status_precedes_long_verified_description(self):
        status = "Can't connect to Frontier servers"
        body = 'In a Private Group Session you will only encounter Commanders who have been invited by the group\'s owner.'
        for paragraph_separator in ('\r\r', '\r\n\r\n', '\n\n'):
            with self.subTest(separator=paragraph_separator):
                card = replace(prepared('Private Group Session'), scope='supported_help',
                    context_texts=(('description', body + paragraph_separator + status),))
                output = module.focus_text(card)
                chunks = module._speech_chunks(output)
                self.assertGreater(len(chunks), 1)
                self.assertTrue(chunks[0].startswith('Private Group Session, ' + status))
                self.assertEqual(output.count(status), 1)
                self.assertTrue(output.endswith(body))
                self.assertIsNone(card.content.enabled)

    def test_unverified_or_unrelated_display_text_keeps_its_existing_order(self):
        status = "Can't connect to Frontier servers"
        for scope, description in (
                ('supported_help', 'Tip about the text ' + status),
                ('supported_help', 'Long description\n\n' + status + '. See help.'),
                ('supported_options', 'Long description\n\n' + status),
                ('supported_help', 'Ordinary description\n\n' + status + '\0')):
            with self.subTest(scope=scope, description=description):
                card = replace(prepared('Current card'), scope=scope, context_texts=(('description', description),))
                self.assertTrue(module.focus_text(card).startswith('Current card, 설명: '))


class Clock:
    def __init__(self):
        self.value = 1_000_000_000_000
        self.lock = threading.Lock()

    def __call__(self):
        with self.lock:
            return self.value

    def advance(self, ns):
        with self.lock:
            self.value += ns


class Step:
    def __init__(self, content=None, *, outcome='current', hold=False, after_complete=None):
        self.prepared = content or prepared()
        self.outcome = outcome
        self.after_complete = after_complete
        self.entered = threading.Event()
        self.release = threading.Event()
        self.returned = threading.Event()
        self.call_index = None
        if not hold:
            self.release.set()


class SyntheticHost:
    def __init__(self):
        self.owner = object()
        self.owner_token = 'original-retained-owner'
        self.context = CONTEXT
        self.running = self.retained = True
        self.error = None
        self.calls = []

    def __call__(self, context, owned_handle):
        if owned_handle is not self.owner:
            raise AssertionError('provider substituted original game capability')
        self.calls.append(threading.get_ident())
        if self.error:
            raise self.error
        return HostContextProof(self.context, self.owner_token, self.running, self.retained)


class ControlledReader:
    """Only the provider worker may call prepare/verify/close, including retries."""
    def __init__(self, clock):
        self.clock = clock
        self.prepared = None
        self.initial = prepared()
        self.steps = queue.Queue()
        self.calls = []
        self.worker = None
        self.prepared_event = threading.Event()
        self.close_entered = threading.Event()
        self.allow_close = threading.Event()
        self.allow_close.set()
        self.close_results = queue.Queue()
        self.observations = None
        self.close_count = 0
        self.prepare_count = 0
        self.verify_count = 0
        self.prepare_error = None
        self.menu_root_absent = False
        self.empty_reason = None
        self.block_prepare = None

    def touch(self, name):
        tid = threading.get_ident()
        if self.worker is None:
            self.worker = tid
        if tid != self.worker:
            raise AssertionError('reader called outside its original worker')
        self.calls.append((name, tid))

    def bind_observation_context(self, observations):
        self.touch('bind')
        if self.observations is not None:
            raise AssertionError('reader rebound')
        self.observations = observations

    def prepare(self, context, control, *, host_check):
        self.touch('prepare')
        self.prepare_count += 1
        control.check()
        host_check()
        self.prepared = self.initial
        self.prepared_event.set()
        if self.block_prepare is not None:
            while not self.block_prepare.wait(.005):
                control.check()
        if self.prepare_error:
            self.prepared = None
            raise self.prepare_error
        if self.menu_root_absent:
            self.prepared = None
        control.check()
        return self.prepared

    def verify(self, request, control, *, host_check):
        self.touch('verify')
        self.verify_count += 1
        step = None
        try:
            while step is None:
                control.check()
                try:
                    step = self.steps.get(timeout=.005)
                except queue.Empty:
                    pass
            step.call_index = self.verify_count
            step.entered.set()
            while not step.release.wait(.005):
                control.check()
            control.check()
            host_check()
            request.check()
            self.clock.advance(100)
            if step.outcome == 'error':
                self.prepared = None
                raise ValueError('synthetic_current_dependency_changed')
            if step.outcome == 'raw':
                self.prepared = None
                return {'verified': True, 'product_eligible': False, 'label': 'Unverified'}
            if step.outcome == 'clear':
                self.prepared = None
                return request.clear('focus_unknown')
            self.prepared = step.prepared
            result = request.complete(self.prepared.content,
                context_fingerprint=self.prepared.context_fingerprint,
                binding_fingerprint=self.prepared.binding_fingerprint)
            if step.after_complete:
                step.after_complete(self)
            return result
        finally:
            if step:
                step.returned.set()

    def close(self):
        self.touch('close')
        self.close_count += 1
        self.close_entered.set()
        self.prepared = None
        if not self.allow_close.is_set():
            return PENDING
        try:
            result = self.close_results.get_nowait()
        except queue.Empty:
            result = CLOSED
        if isinstance(result, BaseException):
            raise result
        return result


class CurrentMenuProviderTests(unittest.TestCase):
    def setUp(self):
        self.forbidden = patch('subprocess.Popen', side_effect=AssertionError('process_forbidden'))
        self.forbidden.start()
        self.addCleanup(self.forbidden.stop)
        self.clock = Clock()
        self.host = SyntheticHost()
        self.reader = ControlledReader(self.clock)
        self.stop_event = threading.Event()
        self.provider = None
        self.factories = []
        self.pins = SimpleNamespace(sources={
            'native/current_menu_reader.py': 'b' * 64,
            'native/current_menu_content.py': 'c' * 64})
        real_observations = ObservationContext
        factory = lambda *a, **kw: real_observations(*a, clock_ns=self.clock, **kw)
        self.patch_clock = patch.object(module, 'ObservationContext', factory)
        self.patch_time = patch.object(module, 'time', SimpleNamespace(
            monotonic_ns=self.clock, monotonic=time.monotonic, sleep=time.sleep))
        self.patch_clock.start()
        self.patch_time.start()
        # Clean the worker before removing clock/forbidden patches.
        self.addCleanup(self.patch_clock.stop)
        self.addCleanup(self.patch_time.stop)
        self.addCleanup(self.finish)

    def wait_for(self, predicate, timeout=2, detail='condition'):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = predicate()
            if result:
                return result
            time.sleep(.005)
        self.fail('timed out waiting for ' + detail)

    def start(self, *, pins_loader=None, host_check=None, context=CONTEXT, input_gate=None, focus_cue=False):
        def factory(project, pins):
            self.factories.append((threading.get_ident(), pins))
            return self.reader
        self.provider = module.CurrentMenuProvider(Path('.'), host_check=host_check or self.host,
            _reader_factory=factory, _pins_loader=pins_loader or (lambda project: self.pins), _focus_cue=focus_cue)
        if input_gate is not None:
            self.provider.bind_input_gate(input_gate)
        self.provider.start(context, owned_handle=self.host.owner, stop=self.stop_event)
        return self.provider

    def finish(self):
        if self.provider is None:
            return
        self.reader.allow_close.set()
        self.stop_event.set()
        self.provider.stop()
        if self.provider._thread:
            self.provider._thread.join(2)
            self.assertFalse(self.provider._thread.is_alive(), 'synthetic worker cleanup must complete')

    def send(self, content=None, *, outcome='current', hold=False, after_complete=None):
        step = Step(content, outcome=outcome, hold=hold, after_complete=after_complete)
        self.reader.steps.put(step)
        self.assertTrue(step.entered.wait(2), 'synthetic fence not entered')
        return step

    def message(self):
        return self.wait_for(self.provider.poll_messages, detail='current message')[0]

    def accept(self, content=None):
        step = self.send(content)
        self.assertTrue(step.returned.wait(1))
        return self.message()

    def test_prepare_does_not_emit_before_completed_fresh_fence(self):
        self.start()
        self.assertTrue(self.reader.prepared_event.wait(1))
        step = self.send(hold=True)
        self.assertEqual(self.provider.poll(), [])
        self.assertEqual(self.provider.poll_messages(), [])
        self.assertEqual(self.provider.repeat_messages(), [])
        self.assertFalse(self.provider.status()['current_focus_available'])
        self.assertFalse(self.provider.publication_ready.is_set())
        step.release.set()
        self.assertTrue(self.provider.publication_ready.wait(1))
        message = self.message()
        self.assertEqual(message.text, 'Continue')
        self.assertEqual(message.lease.scope, 'current_menu')
        self.assertTrue(self.provider.message_is_current(message))

    def test_absent_root_clears_old_message_and_wakes_for_new_game_input(self):
        self._check_no_menu_root_clears_and_wakes(None, 'registered_target_root_absent')

    def test_cockpit_root_observation_clears_old_message_and_wakes_for_new_game_input(self):
        reason = 'registered_cockpit_roots_without_menu'
        self._check_no_menu_root_clears_and_wakes(reason, reason)

    def _check_no_menu_root_clears_and_wakes(self, empty_reason, status_reason):
        from elite_access.input_observation import InputEpochGate

        gate = InputEpochGate(CONTEXT, self.host.owner, clock_ns=self.clock)
        gate.bind()
        gate.foreground(True, neutral=True)
        self.clock.advance(1)
        self.start(input_gate=gate)
        self.provider.NO_REGISTERED_MENU_RETRY = 30
        original = self.accept()
        self.reader.menu_root_absent = True
        self.reader.empty_reason = empty_reason
        self.send(outcome='clear')
        self.wait_for(lambda: self.provider.status()['reason'] == status_reason)
        before = self.reader.prepare_count
        self.assertEqual(self.reader.verify_count, 2)
        self.assertFalse(self.provider.message_is_current(original))
        self.assertFalse(self.provider.status()['current_focus_available'])
        self.assertEqual(self.provider.repeat_messages(), [])
        self.assertEqual(self.reader.prepare_count, before)
        self.reader.menu_root_absent = False
        gate.event(40, True)
        gate.event(40, False)
        self.clock.advance(1)
        self.send(prepared('Exit', 'B'))
        self.assertEqual(self.message().text, 'Exit')
        self.assertEqual(self.reader.prepare_count, before + 1)

    def test_factory_bind_prepare_verify_and_close_keep_one_worker_owner(self):
        main = threading.get_ident()
        self.start()
        self.accept()
        self.finish()
        tids = {tid for _name, tid in self.reader.calls}
        self.assertEqual(tids, {self.factories[0][0]})
        self.assertNotIn(main, tids)
        self.assertEqual(len(self.factories), 1)
        self.assertTrue(self.provider.stop().complete)
        self.assertTrue(self.host.running)
        self.assertTrue(self.host.retained)

    def test_poll_is_not_delivery_ack_and_identical_fence_replaces_unsent_message(self):
        self.start()
        first = self.accept()
        next_step = self.send()
        self.assertTrue(next_step.returned.wait(1))
        second = self.message()
        self.assertIsNot(first, second)
        self.assertEqual(first.text, second.text)
        self.assertEqual(first.key, second.key)
        self.provider.message_started(second)
        self.assertFalse(self.provider.message_is_current(first))
        self.assertTrue(self.provider.message_is_current(second))
        third = self.send()
        self.assertTrue(third.returned.wait(1))
        self.wait_for(lambda: self.provider._observations.current().certificate.observation_seq >= 3)
        self.assertEqual(self.provider.poll_messages(), [])

    def test_verified_only_poll_can_take_a_non_home_message_once(self):
        self.start()
        session = replace(prepared('Join Group'), scope='supported_session_action')
        self.assertTrue(self.send(session).returned.wait(1))
        self.assertTrue(self.provider.publication_ready.wait(1))
        message, = self.provider.poll_messages(verified_only=True)
        self.assertEqual(message.text, 'Join Group')
        self.assertTrue(self.provider.message_is_current(message))
        self.assertEqual(self.provider.poll_messages(), [])

    def test_exact_message_identity_rejects_clone_serialization_and_forged_ack(self):
        self.start()
        original = self.accept()
        for fake in (replace(original), original.to_dict(), object()):
            self.assertFalse(self.provider.message_is_current(fake))
            self.provider.message_started(fake)
        self.send()
        replacement = self.message()
        self.assertIsNot(replacement, original)
        self.provider.message_started(replacement)
        self.assertTrue(self.provider.message_is_current(replacement))

    def test_delayed_leading_mark_after_nine_identical_fences_retains_original_lease(self):
        self.start()
        original = self.accept()
        expiry = original.lease.expires_at
        successors = []
        for _ in range(9):
            successors.append(self.accept())
        self.assertTrue(self.provider.message_is_current(original))
        self.assertEqual(original.lease.expires_at, expiry)
        self.provider.message_started(original)
        self.assertTrue(self.provider.message_is_current(original))
        self.assertTrue(all(not self.provider.message_is_current(item) for item in successors))
        step = self.send()
        self.assertTrue(step.returned.wait(1))
        self.wait_for(lambda: self.provider._observations.current().certificate.observation_seq >= 11)
        self.assertEqual(self.provider.poll_messages(), [])

    def test_focus_or_owner_change_revokes_old_exact_message_even_when_text_matches(self):
        self.start()
        old = self.accept()
        for change in (prepared(control='B'), prepared(binding='new-owner'), prepared(context='new-screen')):
            self.provider.message_started(old)
            new = self.accept(change)
            self.assertEqual(new.text, old.text)
            self.assertFalse(self.provider.message_is_current(old))
            self.assertTrue(self.provider.message_is_current(new))
            old = new

    def test_gap_unknown_and_raw_diagnostic_invalidate_old_speech_without_fallback(self):
        self.start()
        old = self.accept()
        self.provider.message_started(old)
        for outcome in ('error', 'clear', 'raw'):
            step = self.send(outcome=outcome)
            self.assertTrue(step.returned.wait(1))
            self.wait_for(lambda: not self.provider.message_is_current(old))
            self.assertEqual(self.provider.repeat_messages(), [])
            self.assertEqual(self.provider.poll_messages(), [])
            self.assertEqual(self.provider.poll(), [])
            fresh = self.send()
            self.assertTrue(fresh.returned.wait(1))
            self.wait_for(lambda: self.reader.verify_count > fresh.call_index)
            self.assertTrue(self.provider.status()['current_focus_available'])
            self.assertEqual(self.provider.poll_messages(), [])
            self.assertFalse(self.provider.message_is_current(old))
            repeated = self.provider.repeat_messages()[0]
            self.assertNotEqual(repeated.key, old.key)
            self.assertTrue(self.provider.message_is_current(repeated))
            old = repeated

    def test_same_content_after_gap_is_quiet_only_after_fresh_fence_and_never_revives_old_lease(self):
        self.start()
        old = self.accept()
        self.provider.message_started(old)
        gap = self.send(outcome='error')
        self.assertTrue(gap.returned.wait(1))
        self.wait_for(lambda: not self.provider.message_is_current(old))
        fresh = self.send(hold=True)
        self.assertFalse(self.provider.status()['current_focus_available'])
        self.assertEqual(self.provider.poll_messages(), [])
        self.assertEqual(self.provider.repeat_messages(), [])
        self.provider.message_started(old)  # A delayed old mark cannot restore it.
        self.assertFalse(self.provider.message_is_current(old))
        fresh.release.set()
        self.assertTrue(fresh.returned.wait(1))
        self.wait_for(lambda: self.reader.verify_count > fresh.call_index)
        self.assertTrue(self.provider.status()['current_focus_available'])
        self.assertEqual(self.provider.poll_messages(), [])
        self.assertFalse(self.provider.message_is_current(old))
        repeated = self.provider.repeat_messages()[0]
        self.assertIsNot(repeated, old)
        self.assertIsNot(repeated.lease, old.lease)
        self.assertTrue(self.provider.message_is_current(repeated))

    def test_gap_with_new_content_binding_or_context_is_announced(self):
        self.start()
        old = self.accept()
        self.provider.message_started(old)
        for changed in (prepared('Options'), prepared('Options', binding='changed-owner'),
                        prepared('Options', context='different-screen')):
            gap = self.send(outcome='error')
            self.assertTrue(gap.returned.wait(1))
            self.wait_for(lambda: not self.provider.message_is_current(old))
            new = self.accept(changed)
            self.assertEqual(new.text, 'Options')
            self.assertFalse(self.provider.message_is_current(old))
            self.assertTrue(self.provider.message_is_current(new))
            self.provider.message_started(new)
            old = new

    def test_poll_without_actual_start_or_forged_mark_does_not_suppress_after_gap(self):
        self.start()
        old = self.accept()
        self.provider.message_started(replace(old))
        gap = self.send(outcome='clear')
        self.assertTrue(gap.returned.wait(1))
        self.wait_for(lambda: not self.provider.message_is_current(old))
        new = self.accept()
        self.assertEqual(new.text, old.text)
        self.assertTrue(self.provider.message_is_current(new))
        self.assertFalse(self.provider.message_is_current(old))

    def test_verified_completed_utterance_stays_suppressed_after_identical_fresh_gap_recovery(self):
        self.start()
        old = self.accept()
        self.provider.message_started(old)
        self.provider.message_finished(old, {'outcome':'completed','status_code':0}, True)
        gap = self.send(outcome='error')
        self.assertTrue(gap.returned.wait(1))
        self.wait_for(lambda: not self.provider.message_is_current(old))
        fresh = self.send()
        self.assertTrue(fresh.returned.wait(1))
        self.wait_for(lambda: self.reader.verify_count > fresh.call_index)
        self.assertEqual(self.provider.poll_messages(), [])
        self.assertFalse(self.provider.message_is_current(old))
        repeated = self.provider.repeat_messages()[0]
        self.assertTrue(self.provider.message_is_current(repeated))
        self.assertIsNot(repeated, old)

    def test_completed_without_leading_mark_suppresses_only_exact_current_normal_message(self):
        self.start()
        old = self.accept()
        completed = {'outcome': 'completed', 'status_code': 0,
                     'start_mark_received': False, 'sync_returned': True}
        self.provider.message_finished(replace(old), completed, True)
        self.send()
        current = self.message()
        self.assertTrue(self.provider.message_is_current(current))
        self.provider.message_finished(current, completed, True)
        self.assertFalse(self.provider.message_is_current(current))
        fresh = self.send()
        self.assertTrue(fresh.returned.wait(1))
        self.wait_for(lambda: self.reader.verify_count > fresh.call_index)
        self.assertEqual(self.provider.poll_messages(), [])
        self.assertTrue(self.provider.message_is_current(self.provider.repeat_messages()[0]))

    def test_no_mark_invalid_completion_repeat_and_stale_objects_do_not_suppress(self):
        self.start()
        current = self.accept()
        completed = {'outcome': 'completed', 'status_code': 0, 'start_mark_received': False}
        repeated = self.provider.repeat_messages()[0]
        self.provider.message_finished(repeated, completed, True)
        self.send()
        current = self.message()
        for result, verified in ((completed, False),
                ({**completed, 'status_code': 1223}, True),
                ({**completed, 'status_code': False}, True),
                ({'outcome': 'completed'}, True)):
            with self.subTest(result=result, verified=verified):
                self.provider.message_finished(current, result, verified)
                self.send()
                current = self.message()
                self.assertTrue(self.provider.message_is_current(current))
        old = current
        changed = prepared('New B', 'B')
        current = self.accept(changed)
        self.provider.message_finished(old, completed, True)
        self.send(changed)
        self.assertEqual(self.message().text, 'New B')

    def test_cancelled_or_unverified_finish_retries_only_after_new_fence_with_new_message(self):
        self.start()
        old = self.accept()
        cases = [({'outcome':'cancelled','status_code':1223}, True),
                 ({'outcome':'completed','status_code':0}, False),
                 ({'outcome':'unverified'}, True)]
        for result, cleanup in cases:
            with self.subTest(result=result, cleanup=cleanup):
                self.provider.message_started(old)
                # Cancellation need not be caused by an observation gap: an
                # external NVDA cancellation can occur while the fence is fresh.
                self.provider.message_finished(old, result, cleanup)
                self.assertFalse(self.provider.message_is_current(old))
                self.assertEqual(self.provider.poll_messages(), [])
                fresh = self.send(hold=True)
                self.assertEqual(self.provider.poll_messages(), [])
                fresh.release.set()
                self.assertTrue(fresh.returned.wait(1))
                retry = self.message()
                self.assertEqual(retry.text, old.text)
                self.assertIsNot(retry, old)
                self.assertIsNot(retry.lease, old.lease)
                self.assertFalse(self.provider.message_is_current(old))
                self.assertTrue(self.provider.message_is_current(retry))
                old = retry

    def test_old_or_cloned_finish_cannot_clear_or_complete_new_started_utterance(self):
        self.start()
        old = self.accept()
        self.provider.message_started(old)
        changed = prepared('Options', control='B')
        new = self.accept(changed)
        self.provider.message_started(new)
        for stale in (old, replace(new)):
            for result, cleanup in (({'outcome':'cancelled'}, True),
                                    ({'outcome':'completed'}, True),
                                    ({'outcome':'unverified'}, False)):
                self.provider.message_finished(stale, result, cleanup)
        fresh = self.send(changed)
        self.assertTrue(fresh.returned.wait(1))
        self.wait_for(lambda: self.reader.verify_count > fresh.call_index)
        self.assertEqual(self.provider.poll_messages(), [])
        self.assertTrue(self.provider.message_is_current(new))
        # Only the exact new message's own unverified finish releases suppression.
        self.provider.message_finished(new, {'outcome':'cancelled'}, True)
        retry = self.accept(changed)
        self.assertIsNot(retry, new)
        self.assertTrue(self.provider.message_is_current(retry))

    def test_old_utterance_lease_is_immutable_even_with_new_identical_fences(self):
        self.start()
        old = self.accept()
        self.provider.message_started(old)
        original_expiry = old.lease.expires_at
        # Each outstanding fence remains within its 1.5 s span. Advancing one
        # blocked fence by 9 s would test a gap, not immutable utterance expiry.
        for seq in range(2, 14):
            step = self.send(hold=True)
            self.clock.advance(900_000_000)
            step.release.set()
            self.assertTrue(step.returned.wait(1))
            self.wait_for(lambda: self.provider._observations.current().certificate.observation_seq >= seq)
            if seq <= 12:
                self.assertTrue(self.provider.message_is_current(old))
        self.assertFalse(self.provider.message_is_current(old))
        self.assertEqual(old.lease.expires_at, original_expiry)

    def test_post_fence_delay_consumes_freshness_and_never_restarts_message_age(self):
        self.start()
        step = self.send(after_complete=lambda reader: self.clock.advance(1_500_000_001))
        self.assertTrue(step.returned.wait(1))
        self.wait_for(lambda: self.provider.status()['reason'] in
            ('partial_current_focus', 'current_focus_unverified'))
        self.assertEqual(self.provider.poll_messages(), [])
        self.assertEqual(self.provider.repeat_messages(), [])

    def test_prepared_projection_must_match_the_content_and_fingerprints_just_certified(self):
        self.start()
        for changed in (prepared('Unverified different text'), prepared(binding='unverified-binding'),
                        prepared(context='unverified-screen')):
            step = self.send(after_complete=lambda reader, changed=changed:
                setattr(reader, 'prepared', changed))
            self.assertTrue(step.returned.wait(1))
            # A previous rejection may already have the same reason. Wait for
            # the next worker iteration so each changed readback is assessed.
            self.wait_for(lambda: self.reader.verify_count > step.call_index)
            self.assertEqual(self.provider.poll_messages(), [])
            self.assertEqual(self.provider.repeat_messages(), [])

    def test_current_validation_age_closes_gap_before_long_utterance_ttl(self):
        self.start()
        old = self.accept()
        self.provider.message_started(old)
        self.clock.advance(1_500_000_001)
        self.assertFalse(self.provider.message_is_current(old))
        self.assertFalse(self.provider.status()['current_focus_available'])
        self.assertEqual(self.provider.repeat_messages(), [])
        self.assertEqual(self.provider.poll_messages(), [])

    def test_new_provider_context_cannot_reuse_old_message_or_old_issuer(self):
        self.start()
        old = self.accept()
        self.provider.message_started(old)
        old_provider = self.provider
        self.finish()
        self.assertFalse(old_provider.message_is_current(old))
        self.stop_event = threading.Event()
        self.reader = ControlledReader(self.clock)
        next_context = replace(CONTEXT, generation=2)
        self.host.context = next_context
        self.start(context=next_context)
        new = self.accept()
        self.assertEqual(new.text, old.text)
        self.assertNotEqual(new.key, old.key)
        self.assertEqual(new.lease.epoch, 2)
        self.assertFalse(self.provider.message_is_current(old))
        self.assertFalse(old_provider.message_is_current(new))
        self.assertIsNot(self.reader.observations, old_provider._observations)

    def test_replacing_unpolled_focus_records_new_revision_but_not_same_revision_refresh(self):
        self.start()
        for content in (prepared('A', 'A'), prepared('B', 'B'), prepared('B', 'B')):
            step = self.send(content)
            self.assertTrue(step.returned.wait(1))
            self.wait_for(lambda: self.reader.verify_count > step.call_index)
        message = self.message()
        records = [r['observation'] for r in self.provider.drain_records()
                   if r['kind'] == 'current_menu_verified']
        self.assertEqual([r['content']['label'] for r in records], ['A', 'B'])
        self.assertEqual(message.text, 'B')
        self.assertEqual(message.lease.revision, records[-1]['certificate']['speech_revision'])

    def test_explicit_repeat_has_new_identity_but_does_not_ack_normal_pending(self):
        self.start()
        pending = self.accept()
        repeated = self.provider.repeat_messages()[0]
        self.assertIsNot(repeated, pending)
        self.assertNotEqual(repeated.key, pending.key)
        self.assertTrue(self.provider.message_is_current(repeated))
        self.provider.message_started(repeated)
        self.send()
        self.assertEqual(self.message().text, pending.text)

    def test_repeat_between_validation_and_publication_never_borrows_new_lease_for_old_text(self):
        self.start()
        self.accept()
        changes = (
            prepared('New B', 'B'),
            replace(prepared('New B', 'B'), context_fingerprint='d' * 64),
            replace(prepared('New B', 'B'), context_fingerprint='d' * 64,
                    binding_fingerprint='e' * 64),
        )
        for changed in changes:
            with self.subTest(changed=changed):
                entered, release = threading.Event(), threading.Event()
                publish = self.provider._publish_current
                old_prepared = self.provider._prepared

                def delayed(current, candidate):
                    entered.set()
                    if not release.wait(2):
                        raise AssertionError('publication_test_barrier_timed_out')
                    return publish(current, candidate)

                with patch.object(self.provider, '_publish_current', side_effect=delayed):
                    try:
                        self.send(changed)
                        self.assertTrue(entered.wait(1))
                        current = self.provider._observations.current()
                        self.assertEqual(current.content, changed.content)
                        self.assertIs(self.provider._prepared, old_prepared)
                        self.assertEqual(self.provider.repeat_messages(), [])
                        self.assertFalse(self.provider.status()['current_focus_available'])
                        with self.assertRaisesRegex(RuntimeError, 'certificate_content_disagrees'):
                            self.provider._make_message(current, old_prepared, repeat=True)
                    finally:
                        release.set()
                    message = self.message()
                    self.assertTrue(self.provider.message_is_current(message))
                    self.assertEqual(message.text, module.focus_text(changed))
                    self.assertEqual(self.provider.repeat_messages()[0].text, message.text)

    def test_stop_during_fence_revokes_output_before_worker_cleanup(self):
        self.start()
        old = self.accept()
        step = self.send(hold=True)
        self.reader.allow_close.clear()
        proof = self.provider.stop()
        self.assertFalse(proof.complete)
        self.assertEqual(proof.detail, 'worker_still_running')
        self.assertFalse(self.provider.message_is_current(old))
        self.assertEqual(self.provider.repeat_messages(), [])
        self.assertEqual(self.provider.poll_messages(), [])
        self.assertTrue(self.reader.close_entered.wait(1))
        self.assertTrue(self.provider.status()['worker_alive'])
        self.assertTrue(self.host.running)
        self.assertEqual(len(self.factories), 1)
        with self.assertRaises(RuntimeError):
            self.provider.start(CONTEXT, owned_handle=self.host.owner, stop=threading.Event())
        step.release.set()
        self.reader.allow_close.set()
        self.wait_for(lambda: not self.provider.status()['worker_alive'])
        self.assertTrue(self.provider.stop().complete)

    def test_host_stop_event_during_prepare_cleans_reader_and_never_emits(self):
        self.reader.block_prepare = threading.Event()
        self.start()
        self.assertTrue(self.reader.prepared_event.wait(1))
        self.stop_event.set()
        self.wait_for(lambda: not self.provider.status()['worker_alive'])
        self.assertEqual(self.provider.poll_messages(), [])
        self.assertTrue(self.provider.stop().complete)
        self.assertGreater(self.reader.close_count, 0)

    def test_close_pending_and_exception_retry_the_same_reader_on_same_worker(self):
        self.reader.close_results.put(PENDING)
        self.reader.close_results.put(OSError('synthetic-close-failure'))
        self.reader.close_results.put(CLOSED)
        self.start()
        self.accept()
        proof = self.provider.stop()
        self.assertFalse(proof.complete)
        self.wait_for(lambda: not self.provider.status()['worker_alive'])
        self.assertEqual(self.reader.close_count, 3)
        self.assertEqual(len({tid for name, tid in self.reader.calls if name == 'close'}), 1)
        self.assertTrue(self.provider.stop().complete)
        self.assertTrue(self.host.running)

    def test_invalid_close_proofs_never_escape_retry_loop_or_certify_readonly_cleanup(self):
        self.reader.close_results.put(PENDING)
        self.reader.close_results.put({'complete': True})
        self.reader.close_results.put(ProviderStopProof(instrumentation_used=True,
            restoration_verified=True, recovery_required=False, detail='wrong_instrumented_contract'))
        self.reader.close_results.put(CLOSED)
        self.start()
        self.accept()
        self.provider.stop()
        self.wait_for(lambda: not self.provider.status()['worker_alive'])
        self.assertEqual(self.reader.close_count, 4)
        self.assertEqual(self.provider.stop(), CLOSED)
        self.assertTrue(self.host.running)

    def test_changed_or_unverified_host_during_next_fence_revokes_previous_message(self):
        self.start()
        old = self.accept()
        self.host.owner_token = 'different-owner'
        step = self.send()
        self.assertTrue(step.returned.wait(1))
        self.wait_for(lambda: not self.provider.message_is_current(old))
        self.assertEqual(self.provider.repeat_messages(), [])

    def test_initial_host_proof_must_be_exact_context_object_and_live_retained_owner(self):
        self.host.context = replace(CONTEXT)
        self.start()
        self.wait_for(lambda: not self.provider.status()['worker_alive'])
        self.assertEqual(self.factories, [])
        self.assertFalse(self.provider.status()['current_focus_available'])
        self.assertTrue(self.provider.stop().complete)

    def test_dead_or_unretained_host_never_opens_reader(self):
        self.host.running = False
        self.start()
        self.wait_for(lambda: not self.provider.status()['worker_alive'])
        self.assertEqual(self.factories, [])
        self.host.running, self.host.retained = True, False
        self.start()
        self.wait_for(lambda: not self.provider.status()['worker_alive'])
        self.assertEqual(self.factories, [])
        self.assertEqual(self.provider.poll_messages(), [])

    def test_manifest_loader_failure_never_opens_reader_or_emits_old_diagnostics(self):
        def broken(_project):
            raise ValueError('invalid_manifest')
        self.start(pins_loader=broken)
        self.wait_for(lambda: not self.provider.status()['worker_alive'])
        self.assertEqual(self.factories, [])
        self.assertEqual(self.provider.poll(), [])
        self.assertEqual(self.provider.poll_messages(), [])
        self.assertEqual(self.provider.status()['reason'], 'current_reader_unavailable')
        self.assertTrue(self.provider.stop().complete)

    def test_missing_source_pin_is_rejected_before_reader_factory(self):
        self.pins.sources.pop('native/current_menu_content.py')
        self.start()
        self.wait_for(lambda: not self.provider.status()['worker_alive'])
        self.assertEqual(self.factories, [])
        self.assertEqual(self.provider.poll_messages(), [])

    def test_status_keeps_partial_scope_and_unknown_semantics(self):
        self.start()
        self.accept()
        state = self.provider.status()
        self.assertTrue(state['current_focus_available'])
        self.assertTrue(state['partial_text_output'])
        self.assertFalse(state['ready'])
        self.assertFalse(state['product_eligible'])
        self.assertFalse(state['full_menu_semantics_verified'])
        self.assertTrue({'global_modal_state','physical_lifetime','enabled','visible'} <= set(state['unknown_fields']))
        records = self.provider.drain_records()
        self.assertTrue(any(r['kind'] == 'current_menu_verified' for r in records))
        self.assertFalse(any(r.get('product_eligible') is True for r in records))

    def test_nonempty_preview_and_caption_records_survive_real_trace_and_replay(self):
        self.start()
        cases = (
            ('supported_session_list', 'preview_title', 'Pilot Assessment (Tutorial)\r'),
            ('local_settings_choice_list', 'caption', '설정 변경을 적용하시겠습니까?'),
        )
        with tempfile.TemporaryDirectory() as directory:
            written = []
            with TraceStore(directory, CONTEXT.build_id, CONTEXT.session_id) as store:
                trace_path = store.path
                for scope, name, text in cases:
                    with self.subTest(context=name):
                        value = replace(prepared(binding=name), scope=scope,
                                        context_texts=((name, text),))
                        self.accept(value)
                        records = self.provider.drain_records()
                        verified = [record for record in records if record['kind'] == 'current_menu_verified']
                        self.assertEqual(len(verified), 1)
                        # Use the same unmodified payload path as ProductWorker.poll.
                        # A mocked writer or a json.dumps/loads repair would hide
                        # non-JSON tuple values before the real protocol checks.
                        for record in records:
                            written.append(store.append('system', record['kind'], record))
                        self.assertEqual(verified[0]['context_texts'], [[name, text]])
                self.assertEqual(store.query(limit=100), written)
            restored = replay(trace_path, strict=True)
            self.assertTrue(restored.complete)
            self.assertEqual(restored.diagnostics, [])
            self.assertEqual(restored.records, written)
            verified = [record['payload'] for record in restored.records
                        if record['kind'] == 'current_menu_verified']
            self.assertEqual([record['context_texts'] for record in verified],
                             [[[name, text]] for _scope, name, text in cases])


class CurrentMenuFocusCueTests(unittest.TestCase):
    fixture = CurrentMenuProviderTests
    setUp, start, finish = fixture.setUp, fixture.start, fixture.finish
    wait_for, send, message, accept = fixture.wait_for, fixture.send, fixture.message, fixture.accept

    def start_with_focus_cue(self, *, take_initial=True):
        gate = InputEpochGate(CONTEXT, self.host.owner, clock_ns=self.clock)
        gate.bind()
        gate.foreground(True, neutral=True)
        self.clock.advance(1)
        self.focus_word = b'\x01' * 8
        self.focus_sampled = threading.Event()
        sequence = iter(range(1, 1000, 4))
        program = object()

        def sample(control, *, host_check):
            self.reader.touch('focus_sample')
            control.check()
            host_check()
            command = next(sequence)
            word = self.focus_word
            stamp = time.perf_counter_ns()
            self.focus_sampled.set()
            return (SimpleNamespace(scope='supported_home', program=program, previous_sample=word, sample=word,
                                    packet_id=command, native_end_command=command + 3,
                                    first_started_perf_counter_ns=stamp, last_returned_perf_counter_ns=stamp),
                    'a' * 32, 1)

        self.reader.focus_cue_ready = True
        self.reader.sample_focus_cue = sample
        self.start(input_gate=gate, focus_cue=True)
        if take_initial:
            self.assertEqual(self.accept().text, 'Continue')
        else:
            self.assertTrue(self.send().returned.wait(1))
        self.assertTrue(self.focus_sampled.wait(1))
        return gate

    def next_cue(self):
        found = [record for record in self.provider.drain_records()
                 if record['kind'] == 'current_menu_focus_change_observed']
        return found[0] if found else None

    def test_idle_focus_edge_wakes_current_check_before_its_periodic_deadline(self):
        with patch.object(module.CurrentMenuProvider, 'HOME_IDLE_POLL_SECONDS', 8):
            self.start_with_focus_cue(take_initial=False)
            self.clock.advance(1000)
            self.focus_word = b'\x02' * 8
            step = Step(prepared('Social', 'B'), hold=True)
            self.reader.steps.put(step)
            self.assertTrue(step.entered.wait(1))
            cue = self.wait_for(self.next_cue)
            self.assertFalse(cue['keys_held'])
            self.assertLess(cue['previous_packet_id'], cue['native_packet_id'])
            self.assertLessEqual(cue['earliest_perf_counter_ns'], cue['observed_by_perf_counter_ns'])
            self.assertEqual(self.provider.poll_messages(), [])
            step.release.set()
            self.assertEqual(self.message().text, 'Social')
            self.assertEqual(self.reader.prepare_count, 1)

    def test_held_key_cue_only_records_the_edge_until_fresh_release_verification(self):
        gate = self.start_with_focus_cue()
        self.clock.advance(1000)
        gate.event(0x27, True)
        self.focus_word = b'\x02' * 8
        cue = self.wait_for(self.next_cue)
        self.assertTrue(cue['keys_held'])
        self.assertEqual(cue['input_epoch'], gate.status()['epoch'])
        self.assertEqual(self.reader.verify_count, 1)
        self.assertEqual(self.provider.poll_messages(), [])
        gate.event(0x27, False)
        self.clock.advance(1000)
        self.assertEqual(self.accept(prepared('Social', 'B')).text, 'Social')
        self.assertEqual(self.reader.prepare_count, 1)


class CurrentMenuManifestTests(unittest.TestCase):
    def test_fixed_manifest_shape_scope_hashes_and_paths_are_checked_without_process(self):
        base = {'schema':1,'scope':'read_only_current_menu_observation','build_id':'a'*64,
                'collector_sha256':'b'*64,'sources':{'native/current_menu_reader.py':'c'*64}}
        variants = [[], {**base,'schema':True}, {**base,'scope':'read_only_menu_diagnostics'},
            {**base,'collector_sha256':'not-a-hash'}, {**base,'sources':{'../escape.py':'c'*64}},
            {**base,'extra':True}]
        with tempfile.TemporaryDirectory() as temp, patch('subprocess.Popen',side_effect=AssertionError('process_forbidden')):
            project = Path(temp)
            (project/'config').mkdir()
            path = project/'config/current-menu-observation-pins.json'
            for value in variants:
                path.write_text(json.dumps(value),encoding='utf-8')
                with self.subTest(value=value),self.assertRaises((ValueError,TypeError)):
                    module.load_current_menu_pins(project)
            path.write_text(json.dumps(base),encoding='utf-8')
            pins = module.load_current_menu_pins(project)
            self.assertEqual(pins.build_id,base['build_id'])
            self.assertEqual(dict(pins.sources),base['sources'])
            path.write_text('x'*131073,encoding='utf-8')
            with self.assertRaises(ValueError):module.load_current_menu_pins(project)


class PublicationMarkersTests(unittest.TestCase):
    fixture = CurrentMenuProviderTests
    setUp, start, finish = fixture.setUp, fixture.start, fixture.finish
    wait_for, send, message = fixture.wait_for, fixture.send, fixture.message

    @staticmethod
    def timing(reader, **overrides):
        request = reader.observations._request
        completed = request._readback.completed_ns
        reader.last_verify_stage_timing = {
            'clock': 'worker_monotonic_ns', 'reader_artifact_id': 'a' * 32,
            'capture_sequence': 1, 'fence_sequence': reader.verify_count,
            'observation_seq': request.ticket.observation_seq,
            'cold_native_end_return_ns': None, 'cold_compile_return_ns': completed - 3,
            'prepare_return_ns': completed - 2, 'verify_entry_ns': completed - 1,
            'readback_completed_ns': completed,
            **overrides,
        }

    def test_only_matching_certificate_markers_attach_to_publication(self):
        self.start()
        self.send(after_complete=self.timing)
        message = self.message()
        self.assertTrue(self.provider.message_is_current(message))
        record, = [row for row in self.provider.drain_records() if row['kind'] == 'current_menu_verified']
        cert, marks = record['observation']['certificate'], record['stage_timing']
        self.assertEqual(cert['observation_seq'], marks['observation_seq'])
        self.assertEqual(cert['completed_ns'], marks['readback_completed_ns'])
        self.assertLessEqual(cert['completed_ns'], marks['validation_return_ns'])
        self.assertLessEqual(marks['validation_return_ns'], marks['pending_publication_ns'])
        self.assertIsInstance(record['pending_publication_perf_counter_ns'], int)

        self.send(prepared('Changed', 'Changed'),
                  after_complete=lambda reader: self.timing(reader, observation_seq=1))
        message = self.message()
        self.assertEqual(message.text, 'Changed')
        record, = [row for row in self.provider.drain_records() if row['kind'] == 'current_menu_verified']
        self.assertNotIn('stage_timing', record)

    def test_matching_certificate_drops_malformed_optional_data_without_dropping_speech(self):
        self.start()
        for field, bad_value in (
                ('extra', object()), ('verify_entry_ns', object()),
                ('cold_compile_return_ns', float('nan')), ('capture_sequence', True),
                ('fence_sequence', 0), ('reader_artifact_id', '../' + 'a' * 29),
                ('clock', ['worker_monotonic_ns'])):
            with self.subTest(field=field):
                self.send(prepared(field, field),
                          after_complete=lambda reader: self.timing(reader, **{field: bad_value}))
                message = self.message()
                self.assertEqual(message.text, field)
                self.assertTrue(self.provider.message_is_current(message))
                record, = [row for row in self.provider.drain_records() if row['kind'] == 'current_menu_verified']
                self.assertNotIn('stage_timing', record)
                json.dumps(record, allow_nan=False)


if __name__ == '__main__':
    unittest.main()
