"""Invented collector only; test freshness placement and owned cleanup gates."""
from contextlib import contextmanager
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from elite_access.menu_acquisition import CaptureControl, AcquisitionCancelled, AcquisitionError, AcquisitionNotReady
from elite_access.native_client import NativeReadError
from elite_access.observation_context import (
    ObservationContext, ContextIdentity, ReviewedSource, CurrentContent, FenceRejected,
)
from elite_access.product_provider import ProductContext
from native.current_menu_reader import CurrentMenuReader, _CurrentMenuSession, current_source_paths
from native.menu_watch_probe import PacketAnchorChanged
from native.registered_ui_acquisition import required_source_paths


BUILD = 'a' * 64


class MenuReadInterruptionTests(unittest.TestCase):
    def test_superseded_input_drains_dispatched_window_and_stops_the_next_read(self):
        control = CaptureControl(threading.Event(), threading.Event(), time.monotonic() + 10)
        recorded = []
        superseded = False

        def guard():
            if superseded:
                raise FenceRejected('input_changed_before_packet')

        @contextmanager
        def pipeline_reads(keys):
            recorded.append(('dispatch', keys))
            yield True
            recorded.append(('drained', keys))

        raw = SimpleNamespace(pipeline_reads=pipeline_reads,
                              read=lambda key: recorded.append(('read', key)),
                              end_retry=lambda: recorded.append(('end',)))
        reader = _CurrentMenuSession(raw, control)
        with reader.interruptible_reads(guard):
            with reader.pipeline_reads(('first', 'second')):
                reader.read('first')
                superseded = True
                reader.read('second')
            with self.assertRaises(FenceRejected):
                reader.read('third')
            with self.assertRaises(FenceRejected):
                with reader.pipeline_reads(('third', 'fourth')):
                    self.fail('obsolete input dispatched another batch')
            reader.end_retry()
        reader.read('next-verification')
        self.assertEqual(recorded, [('dispatch', ('first', 'second')), ('read', 'first'),
                                    ('read', 'second'), ('drained', ('first', 'second')),
                                    ('end',), ('read', 'next-verification')])


class Session:
    def __init__(self):
        self.digest = 'b' * 64
        self.packet_id = None
        self.connection_failed = self.closed = False
        self.child = object()
        self.reader_thread = None
        self.module_base = 0x100000
        self.close_count = 0
        self.keep_child = False
        self.raw_log_scopes = 0

    def __enter__(self):
        return self

    @contextmanager
    def _buffer_pending_raw_log(self):
        self.raw_log_scopes += 1
        yield

    def close(self):
        self.close_count += 1
        self.closed = True
        if not self.keep_child:
            self.child = None


class Plan:
    def __init__(self, guarded):
        self.guarded = guarded
        self.retired = False
        self.checks = 0
        self.complete = True
        self.baseline_packet_id = 1

    def retire(self):
        self.retired = True

    def check(self, guarded, *, max_seconds, emit):
        if self.retired or guarded is not self.guarded:
            raise ValueError('invented_plan_retired_or_wrong_reader')
        self.checks += 1
        emit({'event': 'invented_fresh_native_end', 'sequence': self.checks})
        return {'complete': self.complete, 'checked_bytes': 16, 'expected_bytes': 16}


class Reader(CurrentMenuReader):
    def __init__(self, project):
        super().__init__(project, SimpleNamespace(build_id=BUILD, collector_sha256='b' * 64))
        self.sessions, self.plans = [], []
        self.pin_calls = 0
        self.after_pins = lambda count: None
        self.convert_error = None
        self.discovery_complete = True
        self.empty_capture = None
        self.prepared_value = SimpleNamespace(content=CurrentContent('screen', 'button', label='Cancel',
            role='button', focused=True, enabled=None), context_fingerprint='c' * 64,
            binding_fingerprint='d' * 64, scope='supported_home')

    def _verify_pins(self, control):
        control.check()
        self.pin_calls += 1
        self.after_pins(self.pin_calls)
        return {'collector_sha256': 'b' * 64, 'source_sha256': {'fixture': 'e' * 64}}

    def _new_session(self, context, path, control):
        value = Session(); self.sessions.append(value)
        return value

    def _load_module(self, name):
        if name == 'native.registered_ui_probe':
            return SimpleNamespace(BUILD_ID=BUILD, Limits=lambda **kwargs: kwargs,
                                   probe_registered_ui=self._invented_probe)
        if name == 'native.current_menu_content':
            return SimpleNamespace(prepare_current_menu=self._convert)
        raise AssertionError('unexpected module ' + name)

    def _convert(self, result, *, context, expected_module_base):
        if self.convert_error:
            raise self.convert_error
        assert context is self.context and expected_module_base == self.session.module_base
        return self.prepared_value

    def _invented_probe(self, guarded, **kwargs):
        kwargs['emit']({'event': 'invented_discovery'})
        if self.empty_capture is not None:
            return self.empty_capture
        result = {'complete': self.discovery_complete, 'product_eligible': False}
        if self.discovery_complete:
            plan = Plan(guarded); self.plans.append(plan)
            try:
                kwargs['_current_projection_cold_sink'](SimpleNamespace(session=guarded), result, plan)
                kwargs['read_fence_sink'](plan)
            except BaseException:
                plan.retire()
                raise
        return result


class ReaderTests(unittest.TestCase):
    def setUp(self):
        p = patch('subprocess.Popen', side_effect=AssertionError('no_process_allowed'))
        p.start(); self.addCleanup(p.stop)
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.reader = Reader(self.project)
        self.addCleanup(self.reader.close)
        self.context = ProductContext(BUILD, 'fixture', 1, 9, 99, 'C:/fixture/game.exe')
        self.control = CaptureControl(threading.Event(), threading.Event(), time.monotonic() + 60)
        self.host = Mock()
        self.channel = object()
        self.clock = 1_000_000_000
        self.observation = ObservationContext(ContextIdentity(BUILD, 'fixture', 'run'),
            ReviewedSource('fixture', 'e' * 64, 'f' * 64, 'current'), channel=self.channel,
            verify_fence=lambda request: self.reader.verify(request, self.control, host_check=self.host),
            clock_ns=lambda: self.clock, ttl_ns=500_000_000, max_fence_span_ns=400_000_000)
        self.reader.bind_observation_context(self.observation)

    def prepare(self):
        return self.reader.prepare(self.context, self.control, host_check=self.host)

    def test_failed_focus_cue_retires_poisoned_plan_for_regular_rediscovery(self):
        self.prepare()
        native = self.reader.session
        old_plan = self.reader.plan
        self.reader._home_read_program = object()

        def failed(program, guarded):
            native.connection_failed = True
            native.packet_id = 4
            raise NativeReadError('owner_anchor_mismatch')

        self.reader._focus_cue_reader = failed
        self.assertTrue(self.reader.focus_cue_ready)
        with self.assertRaises(NativeReadError):
            self.reader.sample_focus_cue(self.control, host_check=self.host)
        self.assertTrue(old_plan.retired)
        self.assertIsNone(self.reader.prepared)
        self.assertFalse(self.reader.focus_cue_ready)
        self.prepare()
        self.assertEqual(native.close_count, 1)
        self.assertIsNot(self.reader.session, native)

    def verify(self):
        return self.observation.validate(self.observation.begin_observation(channel=self.channel),
                                         channel=self.channel)

    def prepare_with_final_recheck(self, *, scope='supported_home'):
        self.reader.prepared_value.scope = scope
        self.reader._begin_final_recheck = lambda: self.observation.begin_observation(
            channel=self.channel, start_verification=True)
        original_probe = self.reader._invented_probe

        def cold_probe(guarded, **options):
            options['_start_current_menu_final_recheck'](scope)
            self.clock += 50_000_000
            guarded.cold_end_return_ns = self.clock
            result = original_probe(guarded, **options)
            self.reader.plans[-1].baseline_packet_id = 2
            result['packet_end'] = {'packet_id': 2, 'pending': False, 'validated': True,
                                    'identity_and_file_verified_at_end': True}
            return result

        self.reader._invented_probe = cold_probe
        diagnostic_clock = patch('native.current_menu_reader._diagnostic_monotonic_ns', lambda: self.clock)
        diagnostic_clock.start()
        self.addCleanup(diagnostic_clock.stop)
        self.prepare()
        return self.reader.final_recheck_ticket

    def test_home_final_recheck_is_used_once_without_requesting_another_packet(self):
        ticket = self.prepare_with_final_recheck()
        self.assertIsNone(self.observation.current())
        result = self.observation.validate(ticket, channel=self.channel)
        self.assertTrue(result.accepted, result)
        self.assertEqual(result.current.certificate.span_ns, 50_000_000)
        self.assertEqual(self.reader.plan.checks, 0)
        self.assertIsNone(self.reader.final_recheck_ticket)
        self.assertEqual(self.reader.last_verify_stage_timing['verification_route'], 'home_cold_final_recheck')
        self.assertTrue(self.verify().accepted)
        self.assertEqual(self.reader.plan.checks, 1)

    def test_training_first_item_can_use_the_current_cold_packet_final_reads(self):
        ticket = self.prepare_with_final_recheck(scope='supported_session_action')
        result = self.observation.validate(ticket, channel=self.channel)
        self.assertTrue(result.accepted, result)
        self.assertEqual(result.current.certificate.span_ns, 50_000_000)
        self.assertEqual(self.reader.plan.checks, 0)
        self.assertEqual(self.reader.last_verify_stage_timing['verification_route'], 'menu_cold_final_recheck')
        self.assertTrue(self.verify().accepted)
        self.assertEqual(self.reader.plan.checks, 1)

    def test_superseded_card_keeps_enrollment_for_the_next_current_focus(self):
        baseline = self.prepare()
        baseline.scope = 'supported_help'
        program = SimpleNamespace(baseline=baseline)
        self.reader._hmenu_read_program = program
        selected = SimpleNamespace(content=CurrentContent('screen', 'other', label='Solo Play', focused=True),
            context_fingerprint=baseline.context_fingerprint, binding_fingerprint='f' * 64)
        with patch('native.current_hmenu_read.read_current_hmenu', side_effect=[
                FenceRejected('hmenu_input_superseded'),
                (selected, {'kind': 'verified_current_hmenu_roster', 'complete': True})]):
            skipped = self.verify()
            self.assertFalse(skipped.accepted)
            self.assertEqual(skipped.reason, 'hmenu_input_superseded')
            self.assertIs(self.reader._hmenu_read_program, program)
            result = self.verify()
        self.assertTrue(result.accepted)
        self.assertIs(result.current.content, selected.content)
        self.assertEqual(self.reader.plan.checks, 0)

    def test_home_roster_completes_one_fence_for_a_different_row(self):
        baseline = self.prepare()
        program = SimpleNamespace(baseline=baseline)
        self.reader._home_read_program = program
        selected = SimpleNamespace(content=CurrentContent('screen', 'other', label='Social', focused=True),
            context_fingerprint=baseline.context_fingerprint, binding_fingerprint='f' * 64)

        def read_selected(program_arg, session, *, guard, emit):
            self.assertIs(program_arg, program)
            self.assertIs(session, self.reader.guarded)
            guard()
            self.clock += 40_000_000
            return selected, {'kind': 'verified_current_home_roster', 'complete': True}

        with patch('native.current_home_read.read_current_home', side_effect=read_selected):
            result = self.verify()
        self.assertTrue(result.accepted, result)
        self.assertEqual(result.current.content.label, 'Social')
        self.assertEqual(result.current.certificate.span_ns, 40_000_000)
        self.assertIs(self.reader.prepared, selected)
        self.assertEqual(self.reader.plan.checks, 0)
        record = json.loads((self.reader.output / 'fence-000001-result.json').read_text(encoding='utf-8'))
        self.assertEqual(record['content_digest'], result.current.certificate.content_digest)
        self.assertEqual(record['observation_seq'], result.current.certificate.observation_seq)

    def test_home_roster_retries_discarded_packet_in_same_reader(self):
        baseline = self.prepare()
        program = SimpleNamespace(baseline=baseline)
        self.reader._home_read_program = program
        selected = SimpleNamespace(content=CurrentContent('screen', 'other', label='Social', focused=True),
            context_fingerprint=baseline.context_fingerprint, binding_fingerprint='f' * 64)
        attempts = []

        def read_selected(program_arg, session, *, guard, emit):
            attempts.append((program_arg, session))
            guard()
            self.clock += 40_000_000
            if len(attempts) == 1:
                raise PacketAnchorChanged(17)
            return selected, {'kind': 'verified_current_home_roster', 'complete': True}

        with patch('native.current_home_read.read_current_home', side_effect=read_selected):
            result = self.verify()
        self.assertTrue(result.accepted, result)
        self.assertEqual(result.current.content.label, 'Social')
        self.assertEqual(attempts, [(program, self.reader.guarded)] * 2)
        self.assertEqual(self.reader.plan.checks, 0)
        record = json.loads((self.reader.output / 'fence-000001-result.json').read_text(encoding='utf-8'))
        self.assertTrue(record['retried_after_anchor_change'])
        event = json.loads((self.reader.output / 'fence-000001-requests.jsonl').read_text(encoding='utf-8'))
        self.assertEqual(event, {'event': 'packet_discarded', 'packet_id': 17,
                                 'reason': 'packet_anchor_changed_at_end'})

    def test_home_roster_discards_without_retry_when_input_supersedes_it(self):
        baseline = self.prepare()
        program = SimpleNamespace(baseline=baseline)
        self.reader._home_read_program = program
        new_input = False

        def check_input():
            if new_input:
                raise FenceRejected('input_changed_before_packet')

        def discard(*args, **kwargs):
            nonlocal new_input
            new_input = True
            raise PacketAnchorChanged(17)

        control = self.control
        self.control = CaptureControl(control.cancel, control.host_cancel, control.deadline,
                                      before_packet=check_input)
        with patch('native.current_home_read.read_current_home', side_effect=discard) as read:
            result = self.verify()
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, 'input_changed_before_packet')
        self.assertIsNone(self.observation.current())
        self.assertEqual(read.call_count, 1)
        self.assertIs(self.reader._home_read_program, program)

    def test_shadow_input_change_does_not_retire_the_current_home_plan(self):
        baseline = self.prepare()
        program = SimpleNamespace(baseline=baseline)
        plan = self.reader.plan
        self.reader._home_read_program = program
        self.reader._short_home_shadow = True
        control = self.control
        self.control = CaptureControl(control.cancel, control.host_cancel, control.deadline, input_epoch=1)
        with patch('native.current_home_read.read_short_home_candidate',
                   side_effect=FenceRejected('input_changed_before_packet')), \
                patch('native.current_home_read.read_current_home') as refresh:
            skipped = self.verify()
            refresh.assert_not_called()
        self.assertEqual(skipped.reason, 'input_changed_before_packet')
        self.assertIsNone(self.observation.current())
        self.assertIs(self.reader._home_read_program, program)
        self.assertIs(self.reader.plan, plan)
        self.assertFalse(plan.retired)
        self.assertIsNone(self.reader.session.packet_id)

        self.control = CaptureControl(control.cancel, control.host_cancel, control.deadline, input_epoch=2)
        with patch('native.current_home_read.read_short_home_candidate', return_value={
                'label': baseline.content.label, 'binding_fingerprint': baseline.binding_fingerprint}), \
                patch('native.current_home_read.read_current_home', return_value=(
                    baseline, {'request_count': 1, 'packet_end': {}})):
            result = self.verify()
        self.assertTrue(result.accepted)
        self.assertIs(result.current.content, baseline.content)
        self.assertEqual(plan.checks, 0)

    def test_home_final_recheck_cannot_publish_across_a_new_input_epoch(self):
        ticket = self.prepare_with_final_recheck()
        ordinary = self.control
        self.control = CaptureControl(ordinary.cancel, ordinary.host_cancel, ordinary.deadline,
            before_packet=Mock(side_effect=FenceRejected('input_changed_before_packet')))
        result = self.observation.validate(ticket, channel=self.channel)
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, 'input_changed_before_packet')
        self.assertIsNone(self.observation.current())
        self.assertIsNone(self.reader.final_recheck_ticket)
        self.assertEqual(self.reader.plan.checks, 0)
        self.assertIsNone(self.reader.last_verify_stage_timing)

    def test_home_revisit_must_revalidate_the_original_plan(self):
        self.prepare()
        first, session = self.reader.plan, self.reader.session
        key = (0x100010, 8, 0x200000, 0x100000, 64)
        first_value, second_value = (b'\x00\x10\x01\0\0\0\0\0', b'\x00\x20\x01\0\0\0\0\0')
        first._home_focus_read = (key, first_value)
        self.assertTrue(self.verify().accepted)
        check = self.reader._check_plain

        def changed_to(value):
            return {'complete': False, 'rejected_focus_packet_end': {'validated': True},
                    'home_focus_value': value.hex()}

        self.reader._check_plain = lambda *args: changed_to(second_value)
        self.assertFalse(self.verify().accepted)
        self.assertIsNone(self.observation.current())
        self.assertFalse(first.retired)
        self.reader.prepared_value = SimpleNamespace(content=CurrentContent('screen', 'continue', label='Continue',
            role='button', focused=True, enabled=None), context_fingerprint='c' * 64,
            binding_fingerprint='e' * 64, scope='supported_home')
        self.prepare()
        second = self.reader.plan
        second._home_focus_read = (key, second_value)
        self.assertIs(self.reader.session, session)
        self.reader._check_plain = check
        self.assertEqual(self.verify().current.content.label, 'Continue')

        def return_to_first(*args):
            if self.reader.plan is second:
                return changed_to(first_value)
            self.assertIs(self.reader.plan, first)
            self.assertEqual(self.observation.current().content.label, 'Continue')
            return check(*args)

        self.reader._check_plain = return_to_first
        result = self.verify()
        self.assertTrue(result.accepted)
        self.assertEqual(result.current.content.label, 'Cancel')
        self.assertEqual(first.checks, 2)
        self.assertEqual(self.reader.last_verify_stage_timing['capture_sequence'], 1)
        last_fence = self.reader.last_verify_stage_timing['fence_sequence']
        report = json.loads((self.reader.output / f'fence-{last_fence:06d}-result.json').read_bytes())
        self.assertTrue(report['home_plan_reused'])

        second.complete = False
        self.reader._check_plain = lambda *args: changed_to(second_value) if self.reader.plan is first else check(*args)
        self.assertFalse(self.verify().accepted)
        self.assertEqual(second.checks, 2)
        self.assertIsNone(self.observation.current())
        self.assertTrue(second.retired)
        self.assertTrue(self.reader.close().complete)
        self.assertTrue(first.retired)

    def test_superseded_before_begin_keeps_idle_collector_for_the_next_attempt(self):
        self.prepare()
        old, session = self.reader.plan, self.reader.session
        ordinary = self.control

        def superseded():
            self.assertIsNone(session.packet_id)
            raise AcquisitionCancelled('fixture_input_epoch_changed')

        self.control = CaptureControl(ordinary.cancel, ordinary.host_cancel, ordinary.deadline,
                                      before_packet=superseded)
        with self.assertRaisesRegex(AcquisitionCancelled, 'fixture_input_epoch_changed'):
            self.prepare()
        self.assertTrue(old.retired)
        self.assertEqual(session.close_count, 0)
        self.assertIsNone(self.reader.plan)
        self.assertEqual(len(self.reader.plans), 1)
        self.control = ordinary
        self.prepare()
        self.assertIs(self.reader.session, session)
        self.assertIsNot(self.reader.plan, old)

    def test_superseded_cold_capture_settles_without_publishing_or_reopening(self):
        for anchor_changed in (False, True):
            with self.subTest(anchor_changed=anchor_changed):
                self.prepare()
                probe, ordinary = self.reader._invented_probe, self.control
                session = self.reader.session
                session.module_greeting = {'packet_end_retry': True}
                superseded = False

                def check_input():
                    if superseded:
                        raise AcquisitionCancelled('fixture_cold_input_changed')

                def finish():
                    self.assertEqual(session.packet_id, 17)
                    session.packet_id = None
                    if anchor_changed:
                        raise PacketAnchorChanged(17)
                    return {'packet_id': 17, 'validated': True, 'pending': False}

                def changed(guarded, **options):
                    nonlocal superseded
                    self.assertIs(guarded._session, session)
                    session.packet_id = 17
                    superseded = True
                    try:
                        options['_current_checkpoint']()
                    except AcquisitionCancelled as error:
                        return {'complete': False, 'packet_start': {
                            'packet_id': 17, 'pending': True, 'validated': False},
                            'error': {'type': type(error).__name__, 'message': str(error)}}
                    self.fail('obsolete input was not rejected in the active packet')

                session.end_retry = Mock(side_effect=finish)
                self.reader._invented_probe = changed
                self.control = CaptureControl(ordinary.cancel, ordinary.host_cancel, ordinary.deadline,
                                              before_packet=check_input)
                with self.assertRaisesRegex(AcquisitionCancelled, 'fixture_cold_input_changed'):
                    self.prepare()
                session.end_retry.assert_called_once()
                self.assertIsNone(session.packet_id)
                self.assertEqual(session.close_count, 0)
                self.assertIsNone(self.reader.prepared)
                self.assertIsNone(self.reader.plan)
                raw = self.reader.output / f'capture-{self.reader.capture_sequence:06d}-raw.json'
                result = json.loads(raw.read_bytes())
                self.assertIs(result['complete'], False)
                self.assertNotIn('packet_end', result)
                state = result['rejected_packet_cleanup']['state']
                self.assertEqual(state, 'discarded' if anchor_changed else 'ended')

                self.reader._invented_probe, self.control = probe, ordinary
                self.prepare()
                self.assertIs(self.reader.session, session)

    def test_superseded_home_fence_keeps_the_idle_plan_without_current_output(self):
        self.prepare()
        self.assertTrue(self.verify().accepted)
        plan, session = self.reader.plan, self.reader.session
        ordinary = self.control

        def superseded():
            raise FenceRejected('input_changed_before_packet')

        self.control = CaptureControl(ordinary.cancel, ordinary.host_cancel, ordinary.deadline,
                                      before_packet=superseded)
        pin_calls = self.reader.pin_calls
        self.assertEqual(self.verify().reason, 'input_changed_before_packet')
        self.assertEqual(self.reader.pin_calls, pin_calls)
        self.assertIsNone(self.observation.current())
        self.assertIs(self.reader.plan, plan)
        self.assertFalse(plan.retired)
        self.assertEqual(plan.checks, 1)
        self.control = ordinary
        self.assertTrue(self.verify().accepted)
        self.assertIs(self.reader.session, session)

    def test_superseded_home_packet_keeps_the_plan_after_its_validated_end(self):
        self.prepare()
        self.assertTrue(self.verify().accepted)
        plan, session = self.reader.plan, self.reader.session
        end = {'validated': True, 'pending': False, 'identity_and_file_verified_at_end': True}
        normal_check = self.reader._check_plain

        def abandon(*args):
            return {'complete': False, 'plan_retired': False, 'superseded_home_packet_end': end}

        self.reader._check_plain = abandon
        result = self.verify()
        self.assertEqual(result.reason, 'home_input_superseded')
        self.assertIsNone(self.observation.current())
        self.assertIs(self.reader.plan, plan)
        self.assertIs(self.reader.session, session)
        self.assertFalse(plan.retired)
        self.assertIsNone(self.reader.last_verify_stage_timing)
        self.reader._check_plain = normal_check
        self.assertTrue(self.verify().accepted)

    def test_superseded_home_packet_drops_the_plan_if_the_connection_failed(self):
        self.prepare()
        plan = self.reader.plan
        self.reader.session.connection_failed = True
        self.reader._check_plain = lambda *args: {'complete': False, 'plan_retired': False,
            'superseded_home_packet_end': {'validated': True, 'pending': False,
                                           'identity_and_file_verified_at_end': True}}
        self.assertEqual(self.verify().reason, 'native_end_failed')
        self.assertIsNone(self.reader.plan)
        self.assertTrue(plan.retired)

    def test_prepare_is_not_current_and_fences_reuse_only_same_owned_reader(self):
        value = self.prepare()
        self.assertIsNone(self.observation.current())
        first = self.verify(); self.assertTrue(first.accepted)
        self.assertEqual(first.current.content, value.content)
        self.assertIsNone(first.current.content.enabled)
        self.clock += 100_000_000
        second = self.verify(); self.assertTrue(second.accepted)
        self.assertEqual(first.current.certificate.speech_revision, second.current.certificate.speech_revision)
        self.assertEqual(len(self.reader.sessions), 1)
        self.assertEqual(self.reader.plans[0].checks, 2)

    def test_slow_post_fence_bookkeeping_consumes_original_expiry(self):
        self.prepare()
        self.reader.after_pins = lambda count: setattr(self, 'clock', self.clock + 600_000_000) if count == 4 else None
        value = self.verify()
        self.assertFalse(value.accepted)
        self.assertEqual(value.reason, 'fence_expired_before_accept')
        self.assertIsNone(self.observation.current())

    def test_post_fence_pin_failure_cannot_publish_minted_readback(self):
        self.prepare()
        def pins(count):
            if count == 4:
                raise AcquisitionNotReady('invented_source_changed')
        self.reader.after_pins = pins
        value = self.verify()
        self.assertFalse(value.accepted)
        self.assertIsNone(self.reader.prepared)
        self.assertTrue(self.reader.plans[0].retired)
        self.assertIsNone(self.observation.current())

    def test_post_fence_host_failure_retires_old_evidence(self):
        self.prepare(); first = self.verify(); self.assertTrue(first.accepted)
        self.host.side_effect = [None, RuntimeError('invented_host_changed')]
        second = self.verify()
        self.assertFalse(second.accepted)
        self.assertFalse(self.observation.lease_is_current(first.current.lease))
        self.assertTrue(self.reader.plans[0].retired)

    def test_failed_fence_discards_plan_and_requires_new_preparation(self):
        self.prepare(); self.reader.plan.complete = False
        value = self.verify(); self.assertFalse(value.accepted)
        self.assertEqual(value.reason, 'dependency_changed')
        self.assertIsNone(self.reader.plan)
        self.assertTrue(self.reader.plans[0].retired)
        self.assertEqual(self.verify().reason, 'current_state_unverified')

    def test_failed_replacement_never_keeps_old_success(self):
        self.prepare(); old = self.reader.plan
        self.reader.convert_error = ValueError('invented_unknown_control')
        with self.assertRaisesRegex(ValueError, 'unknown_control'):
            self.prepare()
        self.assertTrue(old.retired)
        self.assertTrue(self.reader.plans[-1].retired)
        self.assertIsNone(self.reader.prepared)

    def test_empty_capture_retires_old_plan_and_requires_its_own_native_end(self):
        self.prepare()
        old = self.reader.plan
        session = self.reader.session
        end = {'packet_id': 2, 'pending': False, 'validated': True,
               'identity_and_file_verified_at_end': True,
               'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3'}
        self.reader.empty_capture = {'complete': True, 'state': 'no_registered_target_root',
            'candidate_count': 0, 'candidates': [],
            'packet_start': {'packet_id': 2, 'pending': True, 'validated': False}, 'packet_end': end}
        self.assertIsNone(self.prepare())
        self.assertTrue(old.retired)
        self.assertIsNone(self.reader.prepared)
        self.assertEqual(self.reader.empty_reason, 'registered_target_root_absent')
        self.assertIs(self.reader.session, session)
        self.assertEqual(self.verify().reason, 'current_state_unverified')
        for replacement in (None, {**end, 'packet_id': 3}, {**end, 'identity_and_file_verified_at_end': False}):
            with self.subTest(end=replacement):
                self.reader.empty_capture['packet_end'] = replacement
                with self.assertRaisesRegex(AcquisitionError, 'empty_capture_end_unverified'):
                    self.prepare()
                self.assertIsNone(self.reader.prepared)

    def test_completed_cockpit_registration_clears_menu_until_a_new_capture(self):
        from native.registered_ui import BUILD_ID, COCKPIT_ONLY_REGISTRATION

        self.prepare()
        old = self.reader.plan
        session = self.reader.session
        candidates = [
            {'root_class': root, 'state': 'unsupported_root_class',
             'target_mask_and_gate_pass': True, 'product_eligible': False,
             'chain': {'source_scope': 'registered_ui_button_group_resource', 'product_eligible': False}}
            for root in ('ChatWindowApp', 'Elite4CockpitServicesPanelApp')
        ]
        end = {'packet_id': 7242, 'command_id': 7798, 'commands': 555,
               'first_command_id': 7243, 'last_command_id': 7797, 'validated': True, 'pending': False,
               'identity_and_file_verified_at_end': True,
               'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3'}
        capture = {'kind': 'addressless_registered_ui_research', 'build_id': BUILD_ID, 'complete': True,
                   'product_eligible': False, 'state': COCKPIT_ONLY_REGISTRATION, 'candidate_count': 2,
                   'candidates': candidates, 'packet_end': end, 'request_count': 555,
                   'packet_start': {'packet_id': 7242, 'command_id': 7242, 'pending': True, 'validated': False}}
        self.reader.empty_capture = capture
        self.assertIsNone(self.prepare())
        self.assertEqual(self.reader.empty_reason, COCKPIT_ONLY_REGISTRATION)
        self.assertIs(self.reader.session, session)
        self.assertTrue(old.retired)
        self.assertIsNone(self.reader.prepared)
        self.assertEqual(self.verify().reason, 'current_state_unverified')

        for root in ('MainMenuApp', 'OptionScreen2App', 'DialogBoxApp', 'UnknownApp'):
            with self.subTest(root=root):
                self.reader.empty_capture = {**capture, 'candidates': [
                    {**candidates[0], 'root_class': root}, candidates[1]]}
                with self.assertRaisesRegex(AcquisitionError, 'complete_unique_capture_required'):
                    self.prepare()
        for changes in ({'candidate_count': 1}, {'candidates': [candidates[0]] * 2},
                        {'candidates': [{**candidates[0], 'chain': {}}, candidates[1]]}):
            with self.subTest(changes=changes):
                self.reader.empty_capture = {**capture, **changes}
                with self.assertRaisesRegex(AcquisitionError, 'complete_unique_capture_required'):
                    self.prepare()
        for broken in (None, {**end, 'packet_id': 7243}, {**end, 'commands': 544},
                       {**end, 'last_command_id': 7796}, {**end, 'command_id': 7797},
                       {**end, 'identity_and_file_verified_at_end': False}):
            with self.subTest(end=broken):
                self.reader.empty_capture = {**capture, 'packet_end': broken}
                with self.assertRaisesRegex(AcquisitionError, 'empty_capture_end_unverified'):
                    self.prepare()
                self.assertIsNone(self.reader.prepared)

        self.reader.empty_capture = None
        self.assertIs(self.prepare(), self.reader.prepared_value)
        self.assertIs(self.reader.session, session)
        self.assertIsNone(self.reader.empty_reason)

    def test_verified_home_without_focus_retires_the_plan_and_reuses_the_session(self):
        self.prepare()
        old, session = self.reader.plan, self.reader.session
        focus = {'state': 'current_focus_null', 'current_focus': None, 'all_dependencies_rechecked': True,
                 'reference': {'raw_hex': '0000000000000000'}}
        navigation = {'values': {'_isFocused': False, '_isChildFocused': False}}
        menu = {'status': 'home_no_named_focus', 'view_class': 'components.panels::Home',
                'native_end_verified': True, 'focused_candidate': None, 'navigation_focus': navigation}
        details = {'menu_state': 'home_no_named_focus', 'named_and_content_focus_agree': False,
                   'named_focus': focus, 'menu': menu}
        candidate = {'root_class': 'MainMenuApp', 'target_mask_and_gate_pass': True, 'details': details}
        end = {'packet_id': 2, 'command_id': 7, 'pending': False, 'validated': True, 'commands': 4,
               'first_command_id': 3, 'last_command_id': 6, 'identity_and_file_verified_at_end': True,
               'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3'}
        captured = {'complete': True, 'state': 'registered_home_no_named_focus', 'request_count': 4,
                    'candidate_count': 1, 'candidates': [candidate], 'packet_end': end,
                    'packet_start': {'packet_id': 2, 'command_id': 2, 'pending': True, 'validated': False}}
        self.reader.empty_capture = captured

        self.assertIsNone(self.prepare())
        self.assertEqual(self.reader.empty_reason, 'home_no_named_focus')
        self.assertIs(self.reader.session, session)
        self.assertTrue(old.retired)
        self.assertIsNone(self.reader.plan)
        self.assertIsNone(self.reader.prepared)
        self.assertEqual(self.verify().reason, 'current_state_unverified')

        for parent, key, replacement in ((captured, 'candidates', [candidate, candidate]),
                (focus, 'all_dependencies_rechecked', False), (navigation, 'values', {'_isFocused': False}),
                (menu, 'native_end_verified', False), (end, 'last_command_id', 5), (captured, 'request_count', 5)):
            with self.subTest(key=key, replacement=replacement):
                previous = parent[key]
                parent[key] = replacement
                try:
                    with self.assertRaises(AcquisitionError):
                        self.prepare()
                    self.assertIsNone(self.reader.empty_reason)
                    self.assertIsNone(self.reader.prepared)
                finally:
                    parent[key] = previous

    def test_context_copy_and_restart_cannot_reuse_reader(self):
        self.prepare()
        copied = ProductContext(**self.context.__dict__)
        with self.assertRaisesRegex(AcquisitionError, 'context_changed'):
            self.reader.prepare(copied, self.control, host_check=self.host)
        self.assertTrue(self.reader.plans[0].retired)

    def test_native_failed_packet_is_closed_before_new_collector(self):
        self.prepare(); old = self.reader.session
        old.packet_id = 2
        self.prepare()
        self.assertTrue(old.closed); self.assertEqual(old.close_count, 1)
        self.assertIsNot(old, self.reader.session)

    def test_pending_collector_cleanup_does_not_open_replacement(self):
        self.prepare(); old = self.reader.session
        old.packet_id = 2; old.keep_child = True
        with self.assertRaisesRegex(AcquisitionError, 'cleanup_pending'):
            self.prepare()
        self.assertIs(old, self.reader.session)
        self.assertEqual(len(self.reader.sessions), 1)
        old.keep_child = False

    def test_wrong_thread_cannot_read_or_close_the_collector(self):
        self.prepare(); errors = []
        def other():
            try: self.reader.close()
            except Exception as error: errors.append(str(error))
        t = threading.Thread(target=other); t.start(); t.join()
        self.assertEqual(errors, ['read_only_backend_wrong_cleanup_thread'])
        self.assertFalse(self.reader.session.closed)

    def test_other_issuer_cannot_reuse_prepared_values_even_with_same_identity(self):
        self.prepare()
        other_channel = object()
        other = ObservationContext(self.observation.context, self.observation.source,
            channel=other_channel,
            verify_fence=lambda request: self.reader.verify(request, self.control, host_check=self.host),
            clock_ns=lambda: self.clock, ttl_ns=500_000_000, max_fence_span_ns=400_000_000)
        value = other.validate(other.begin_observation(channel=other_channel), channel=other_channel)
        self.assertFalse(value.accepted)
        self.assertEqual(value.reason, 'context_changed')
        self.assertTrue(self.reader.plans[0].retired)
        self.assertEqual(self.reader.plans[0].checks, 0)

    def test_request_expired_before_reader_entry_retires_preparation(self):
        self.prepare()
        original = self.observation._verify
        def late(request):
            self.clock += 500_000_000
            return original(request)
        self.observation._verify = late
        value = self.verify()
        self.assertFalse(value.accepted)
        self.assertTrue(self.reader.plans[0].retired)
        self.assertEqual(self.reader.plans[0].checks, 0)

    def test_current_source_closure_requires_explicit_local_entrypoints(self):
        for name in ('native/registered_ui_acquisition.py', 'native/registered_ui_probe.py',
                     'native/module_watch.py', 'src/elite_access/menu_acquisition.py'):
            path = self.project / name; path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('# fixture\n', encoding='utf-8')
        with self.assertRaisesRegex(AcquisitionNotReady, 'source_entrypoint_missing'):
            current_source_paths(self.project)
        for entry in ('os', 'native...bad', 'native/path'):
            with self.assertRaisesRegex(ValueError, 'entrypoints_invalid'):
                required_source_paths(self.project, entrypoints=(entry,))


if __name__ == '__main__':
    unittest.main()
