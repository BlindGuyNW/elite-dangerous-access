"""Pure fake-clock/fake-verifier tests. No process, file, GUI or NVDA access."""
from dataclasses import FrozenInstanceError, replace
import json
import threading
import unittest
from unittest.mock import patch

from elite_access.observation_context import (
    ContextIdentity, CurrentContent, FenceReadback, FenceRejected,
    FreshnessLease, ObservationContext, ReviewedSource,
)


class Clock:
    def __init__(self):
        self.value = 1000
        self.failure = None

    def __call__(self):
        if self.failure is not None:
            raise self.failure
        return self.value

    def advance(self, value):
        self.value += value


class ObservationContextTests(unittest.TestCase):
    def setUp(self):
        forbidden = patch('subprocess.Popen', side_effect=AssertionError('process_forbidden'))
        forbidden.start()
        self.addCleanup(forbidden.stop)
        self.clock = Clock()
        self.channel = object()
        self.identity = ContextIdentity('a' * 64, 'synthetic-session', 'synthetic-run')
        self.source = ReviewedSource('synthetic-producer', 'b' * 64, 'c' * 64, 'synthetic-focus')
        self.content = CurrentContent('screen-A', 'control-A', role='button', label='Continue',
                                      focused=True, enabled=None, visible=None)
        self.calls = []
        self.callback = self.normal
        self.context = self.make_context()

    def make_context(self, **kwargs):
        return ObservationContext(kwargs.pop('context', self.identity),
            kwargs.pop('source', self.source), channel=kwargs.pop('channel', self.channel),
            verify_fence=kwargs.pop('verify_fence', self.dispatch),
            clock_ns=kwargs.pop('clock_ns', self.clock), ttl_ns=kwargs.pop('ttl_ns', 100),
            max_fence_span_ns=kwargs.pop('max_fence_span_ns', 20), **kwargs)

    def dispatch(self, request):
        self.calls.append(request)
        return self.callback(request)

    def normal(self, request):
        self.clock.advance(5)
        return request.complete(self.content, context_fingerprint='d' * 64,
                                binding_fingerprint='e' * 64)

    def validate(self):
        ticket = self.context.begin_observation(channel=self.channel)
        return self.context.validate(ticket, channel=self.channel)

    def good(self):
        result = self.validate()
        self.assertEqual(result.outcome, 'current', result)
        self.assertTrue(result.accepted)
        self.assertFalse(result.invalidated)
        return result.current

    def test_validated_endpoint_keeps_unknown_and_never_claims_product_or_lifetime(self):
        current = self.good()
        self.assertIsNone(current.content.enabled)
        self.assertIsNone(current.content.visible)
        self.assertIs(current.certificate.context, self.identity)
        self.assertIs(current.certificate.source, self.source)
        self.assertEqual(current.certificate.span_ns, 5)
        self.assertEqual(current.certificate.completed_ns, 1005)
        self.assertEqual(current.certificate.expires_ns, 1105)
        self.assertTrue(self.context.lease_is_current(current.lease))
        state = self.context.status()
        self.assertEqual(state['context_epoch_scope'], 'host_observation_context')
        self.assertIsNone(state['object_lifetime_generation'])
        self.assertFalse(state['atomic_snapshot'])
        self.assertFalse(state['product_eligible'])

    def test_trace_serialization_is_metadata_and_cannot_be_reused_as_authority(self):
        current = self.good()
        decoded = json.loads(json.dumps(current.to_record()))
        self.assertIsNone(decoded['content']['enabled'])
        self.assertIsNone(decoded['content']['visible'])
        self.assertEqual(decoded['certificate']['clock'], 'issuer_local_monotonic_ns')
        self.assertEqual(decoded['certificate']['fence_span_ns'], 5)
        self.assertFalse(decoded['certificate']['product_eligible'])
        self.assertFalse(self.context.lease_is_current(decoded))
        self.assertFalse(self.context.validate(decoded, channel=self.channel).accepted)
        self.assertIs(self.context.current(), current)

    def test_host_channel_callback_and_explicit_time_bounds_are_required(self):
        for channel in (True, False, None, 'verified', {'verified': True}, 1):
            with self.subTest(channel=channel), self.assertRaises(ValueError):
                self.make_context(channel=channel)
        for ttl, span in ((0, 1), (100, 0), (20, 21), (True, 1), (100, False), (1.0, 1)):
            with self.subTest(ttl=ttl, span=span), self.assertRaises(ValueError):
                self.make_context(ttl_ns=ttl, max_fence_span_ns=span)
        with self.assertRaises(ValueError):
            self.make_context(verify_fence=True)
        with self.assertRaises(ValueError):
            self.make_context(context={'build_id': 'a' * 64})
        with self.assertRaises(ValueError):
            self.make_context(source={'producer_verified': True})

    def test_identity_and_source_hashes_are_consistency_checks(self):
        with self.assertRaises(ValueError):
            ContextIdentity('A' * 64, 'session', 'run')
        with self.assertRaises(ValueError):
            ContextIdentity('a' * 64, '', 'run')
        with self.assertRaises(ValueError):
            ReviewedSource('producer', 'b' * 64, 'not-a-hash', 'binding')

    def test_untrusted_channel_cannot_create_clear_or_stop_current_evidence(self):
        current = self.good()
        before = self.context.status()
        wrong = object()
        with self.assertRaises(PermissionError):
            self.context.begin_observation(channel=wrong)
        with self.assertRaises(PermissionError):
            self.context.invalidate('observation_gap', channel=wrong)
        with self.assertRaises(PermissionError):
            self.context.stop(channel=wrong)
        result = self.context.validate({'verified': True}, channel=wrong)
        self.assertFalse(result.invalidated)
        self.assertEqual(self.context.status(), before)
        self.assertIs(self.context.current(), current)
        self.assertEqual(len(self.calls), 1)

    def test_raw_ticket_and_copied_ticket_cannot_run_verifier(self):
        current = self.good()
        ticket = self.context.begin_observation(channel=self.channel)
        for fake in ({'context_epoch': ticket.context_epoch, 'observation_seq': ticket.observation_seq},
                     replace(ticket), current.certificate, True):
            with self.subTest(fake=type(fake).__name__):
                result = self.context.validate(fake, channel=self.channel)
                self.assertEqual(result.reason, 'ticket_retired')
                self.assertFalse(result.invalidated)
        self.assertEqual(len(self.calls), 1)
        self.assertIs(self.context.current(), current)
        self.assertTrue(self.context.validate(ticket, channel=self.channel).accepted)

    def test_ticket_cannot_cross_instances_or_be_used_twice(self):
        ticket = self.context.begin_observation(channel=self.channel)
        other = self.make_context()
        self.assertFalse(other.validate(ticket, channel=self.channel).accepted)
        self.assertTrue(self.context.validate(ticket, channel=self.channel).accepted)
        self.assertFalse(self.context.validate(ticket, channel=self.channel).accepted)
        self.assertEqual(len(self.calls), 1)

    def test_json_boolean_or_old_diagnostic_callback_result_does_not_certify(self):
        for fake in (True, {'verified': True, 'native_end': True},
                     {'kind': 'captured', 'product_eligible': False, 'content': {'label': 'Continue'}}, None):
            with self.subTest(fake=fake):
                current = self.good()
                self.callback = lambda request, fake=fake: fake
                result = self.validate()
                self.assertEqual(result.reason, 'readback_unverified')
                self.assertTrue(result.invalidated)
                self.assertIsNone(self.context.current())
                self.assertFalse(self.context.lease_is_current(current.lease))
                self.callback = self.normal

    def test_copied_readback_and_cached_previous_readback_are_rejected(self):
        def copied(request):
            return replace(self.normal(request))
        self.callback = copied
        self.assertEqual(self.validate().reason, 'readback_unverified')
        saved = []
        def save(request):
            result = self.normal(request)
            saved.append(result)
            return result
        self.callback = save
        old = self.good()
        self.callback = lambda request: saved[0]
        result = self.validate()
        self.assertEqual(result.reason, 'readback_unverified')
        self.assertFalse(self.context.lease_is_current(old.lease))

    def test_readback_construction_and_return_without_request_completion_are_untrusted(self):
        def forged(request):
            return FenceReadback(self.content, 'd' * 64, 'e' * 64, 'f' * 64,
                                  None, self.clock.value, request)
        self.callback = forged
        self.assertEqual(self.validate().reason, 'readback_unverified')

    def test_request_and_public_policy_are_immutable_during_verification(self):
        def verify(request):
            with self.assertRaises(FrozenInstanceError):
                request.started_ns = 10**20
            with self.assertRaises(FrozenInstanceError):
                request.ticket = replace(request.ticket)
            with self.assertRaises(AttributeError):
                self.context.max_fence_span_ns = 10**20
            with self.assertRaises(AttributeError):
                self.context.context = replace(self.identity, run_id='changed')
            return self.normal(request)
        self.callback = verify
        self.good()

    def test_long_discovery_before_fence_does_not_consume_fence_span_or_set_ttl_origin(self):
        ticket = self.context.begin_observation(channel=self.channel)
        self.clock.advance(10_000)
        result = self.context.validate(ticket, channel=self.channel)
        self.assertTrue(result.accepted)
        cert = result.current.certificate
        self.assertEqual((cert.started_ns, cert.completed_ns, cert.expires_ns), (11000, 11005, 11105))
        self.assertEqual(cert.span_ns, 5)

    def test_delay_after_validation_uses_remaining_ttl_not_callback_return(self):
        def delayed(request):
            readback = self.normal(request)
            self.clock.advance(90)  # For example host bookkeeping, not a fresh read.
            return readback
        self.callback = delayed
        current = self.good()
        self.assertEqual(current.certificate.completed_ns, 1005)
        self.assertEqual(current.certificate.expires_ns, 1105)
        self.clock.advance(10)
        self.assertIsNone(self.context.current())
        self.assertFalse(self.context.lease_is_current(current.lease))

    def test_enclosing_final_reads_count_toward_fence_span(self):
        ticket = self.context.begin_observation(channel=self.channel, start_verification=True)
        self.clock.advance(12)
        result = self.context.validate(ticket, channel=self.channel)
        self.assertTrue(result.accepted)
        cert = result.current.certificate
        self.assertEqual((cert.started_ns, cert.completed_ns, cert.span_ns), (1000, 1017, 17))

    def test_expired_enclosing_final_reads_do_not_start_a_verifier(self):
        self.good()
        ticket = self.context.begin_observation(channel=self.channel, start_verification=True)
        self.clock.advance(21)
        result = self.context.validate(ticket, channel=self.channel)
        self.assertFalse(result.accepted)
        self.assertEqual(result.reason, 'fence_span_exceeded')
        self.assertIsNone(self.context.current())
        self.assertEqual(len(self.calls), 1)

    def test_completion_that_arrives_after_ttl_invalidates_instead_of_refreshing(self):
        old = self.good()
        def delayed(request):
            readback = self.normal(request)
            self.clock.advance(100)
            return readback
        self.callback = delayed
        result = self.validate()
        self.assertEqual(result.reason, 'fence_expired_before_accept')
        self.assertTrue(result.invalidated)
        self.assertFalse(self.context.lease_is_current(old.lease))

    def test_span_limit_is_inclusive_but_over_budget_completion_is_rejected(self):
        def exact(request):
            self.clock.advance(20)
            return request.complete(self.content, context_fingerprint='d' * 64,
                                    binding_fingerprint='e' * 64)
        self.callback = exact
        self.good()
        self.callback = lambda request: (self.clock.advance(1), exact(request))[1]
        result = self.validate()
        self.assertEqual(result.reason, 'fence_span_exceeded')
        self.assertTrue(result.invalidated)
        self.assertIsNone(self.context.current())

    def test_cooperative_check_detects_over_budget_before_completion(self):
        self.good()
        def check(request):
            self.clock.advance(20)
            request.check()
            self.clock.advance(1)
            request.check()
            self.fail('deadline was ignored')
        self.callback = check
        self.assertEqual(self.validate().reason, 'fence_span_exceeded')

    def test_reading_or_beginning_an_attempt_does_not_refresh_current(self):
        current = self.good()
        revision = current.certificate.speech_revision
        self.clock.advance(99)
        ticket = self.context.begin_observation(channel=self.channel)
        self.assertIs(self.context.current(), current)
        self.assertEqual(self.context.status()['speech_revision'], revision)
        self.clock.advance(1)
        self.assertIsNone(self.context.current())
        self.assertEqual(self.context.status()['reason'], 'expired')
        self.assertEqual(self.context.status()['context_epoch'], ticket.context_epoch)
        self.assertTrue(self.context.validate(ticket, channel=self.channel).accepted)

    def test_expiry_during_a_real_fence_does_not_claim_object_destruction(self):
        old = self.good()
        self.clock.advance(99)
        epoch = old.certificate.context_epoch
        def verify(request):
            self.clock.advance(1)
            self.assertIsNone(self.context.current())
            self.assertEqual(self.context.status()['context_epoch'], epoch)
            return request.complete(self.content, context_fingerprint='d' * 64,
                                    binding_fingerprint='e' * 64)
        self.callback = verify
        new = self.good()
        self.assertEqual(new.certificate.context_epoch, epoch)
        self.assertFalse(self.context.lease_is_current(old.lease))
        self.assertTrue(self.context.lease_is_current(new.lease))

    def test_identical_new_fence_retains_speech_revision_but_old_lease_deadline_is_fixed(self):
        old = self.good()
        original_expiry = old.lease.expires_ns
        self.clock.advance(50)
        new = self.good()
        self.assertGreater(new.certificate.observation_seq, old.certificate.observation_seq)
        self.assertEqual(new.certificate.speech_revision, old.certificate.speech_revision)
        self.assertTrue(self.context.lease_is_current(old.lease))
        self.assertGreater(new.lease.expires_ns, original_expiry)
        self.assertEqual(old.lease.expires_ns, original_expiry)
        self.clock.value = original_expiry
        self.assertFalse(self.context.lease_is_current(old.lease))
        self.assertTrue(self.context.lease_is_current(new.lease))

    def test_reconstructed_or_extended_lease_cannot_be_authenticated(self):
        current = self.good()
        lease = current.lease
        with self.assertRaises(FrozenInstanceError):
            current.certificate.expires_ns += 10000
        with self.assertRaises(FrozenInstanceError):
            lease.expires_ns = 10000
        fake_cert = replace(current.certificate, expires_ns=10**20)
        for fake in (replace(lease), FreshnessLease(fake_cert), {'expires_ns': 10**20}, True):
            with self.subTest(fake=type(fake).__name__):
                self.assertFalse(self.context.lease_is_current(fake))
        other = self.make_context()
        other_ticket = other.begin_observation(channel=self.channel)
        self.assertTrue(other.validate(other_ticket, channel=self.channel).accepted)
        self.assertFalse(other.lease_is_current(lease))

    def test_same_label_different_control_or_binding_retires_old_speech(self):
        old = self.good()
        self.content = replace(self.content, control_id='control-B')
        new = self.good()
        self.assertEqual(new.content.label, old.content.label)
        self.assertNotEqual(new.certificate.content_digest, old.certificate.content_digest)
        self.assertFalse(self.context.lease_is_current(old.lease))
        def rebound(request):
            return request.complete(self.content, context_fingerprint='d' * 64,
                                    binding_fingerprint='f' * 64)
        self.callback = rebound
        rebound_current = self.good()
        self.assertEqual(rebound_current.certificate.content_digest, new.certificate.content_digest)
        self.assertGreater(rebound_current.certificate.speech_revision, new.certificate.speech_revision)
        self.assertFalse(self.context.lease_is_current(new.lease))

    def test_context_fingerprint_change_retires_epoch_even_with_identical_text(self):
        old = self.good()
        def moved(request):
            return request.complete(self.content, context_fingerprint='f' * 64,
                                    binding_fingerprint='e' * 64)
        self.callback = moved
        new = self.good()
        self.assertEqual(new.content, old.content)
        self.assertGreater(new.certificate.context_epoch, old.certificate.context_epoch)
        self.assertFalse(self.context.lease_is_current(old.lease))
        self.assertIsNone(self.context.status()['object_lifetime_generation'])

    def test_explicit_gap_retires_outstanding_ticket_without_calling_verifier(self):
        old = self.good()
        ticket = self.context.begin_observation(channel=self.channel)
        self.context.invalidate('observation_gap', channel=self.channel)
        result = self.context.validate(ticket, channel=self.channel)
        self.assertEqual(result.reason, 'ticket_retired')
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(self.context.lease_is_current(old.lease))

    def test_latest_attempt_wins_and_late_success_cannot_replace_newer_state(self):
        nested = []
        def verify(request):
            readback = self.normal(request)
            if request.ticket.observation_seq == 1:
                self.content = replace(self.content, control_id='control-B', label='Back')
                nested.append(self.validate())
            return readback
        self.callback = verify
        result = self.validate()
        self.assertEqual(result.reason, 'ticket_retired')
        self.assertFalse(result.invalidated)
        self.assertTrue(nested[0].accepted)
        self.assertEqual(self.context.current().content.label, 'Back')

    def test_new_attempt_cannot_hide_an_authenticated_clear_or_changed_readback(self):
        for change in ('clear', 'unknown', 'content', 'binding', 'context'):
            with self.subTest(change=change):
                self.context = self.make_context(); self.callback = self.normal
                old = self.good(); pending = []
                def verify(request):
                    if change in ('clear', 'unknown'):
                        value = request.clear('focus_cleared' if change == 'clear' else 'focus_unknown')
                    else:
                        value = request.complete(
                            replace(self.content, label='Back') if change == 'content' else self.content,
                            context_fingerprint=('f' if change == 'context' else 'd') * 64,
                            binding_fingerprint=('f' if change == 'binding' else 'e') * 64)
                    pending.append(self.context.begin_observation(channel=self.channel))
                    return value
                self.callback = verify
                result = self.validate()
                self.assertFalse(result.accepted)
                self.assertTrue(result.invalidated)
                self.assertIsNone(self.context.current())
                self.assertFalse(self.context.lease_is_current(old.lease))
                self.assertEqual(self.context.validate(pending[0], channel=self.channel).reason, 'ticket_retired')

    def test_late_clear_cannot_invalidate_a_newer_accepted_current_state(self):
        self.good(); nested = []
        def verify(request):
            if request.ticket.observation_seq == 2:
                value = request.clear('focus_cleared')
                self.callback = self.normal
                nested.append(self.validate())
                return value
            return self.normal(request)
        self.callback = verify
        result = self.validate()
        self.assertEqual(result.reason, 'ticket_retired')
        self.assertFalse(result.invalidated)
        self.assertTrue(nested[0].accepted)
        self.assertIs(self.context.current(), nested[0].current)

    def test_superseded_identical_fence_neither_refreshes_nor_revokes_old_lease(self):
        old = self.good()
        def verify(request):
            value = self.normal(request)
            self.context.begin_observation(channel=self.channel)
            return value
        self.callback = verify
        result = self.validate()
        self.assertEqual(result.reason, 'ticket_retired')
        self.assertFalse(result.invalidated)
        self.assertIs(self.context.current(), old)
        self.assertTrue(self.context.lease_is_current(old.lease))

    def test_new_attempt_cannot_hide_already_observed_deadline_failure(self):
        old = self.good()
        def verify(request):
            self.clock.advance(21)
            try:
                request.check()
            except Exception:
                self.context.begin_observation(channel=self.channel)
                raise
            self.fail('deadline failure missing')
        self.callback = verify
        result = self.validate()
        self.assertEqual(result.reason, 'fence_span_exceeded')
        self.assertTrue(result.invalidated)
        self.assertFalse(self.context.lease_is_current(old.lease))

    def test_late_verifier_failure_does_not_clear_newer_state(self):
        def verify(request):
            if request.ticket.observation_seq == 1:
                self.assertTrue(self.validate().accepted)
                raise FenceRejected('dependency_changed')
            return self.normal(request)
        self.callback = verify
        result = self.validate()
        self.assertEqual(result.reason, 'ticket_retired')
        self.assertFalse(result.invalidated)
        self.assertIsNotNone(self.context.current())
        self.assertIsNone(self.context.status()['reason'])

    def test_newer_attempt_alone_cannot_hide_authenticated_failure_of_old_evidence(self):
        old = self.good()
        pending = []
        def verify(request):
            pending.append(self.context.begin_observation(channel=self.channel))
            raise FenceRejected('dependency_changed')
        self.callback = verify
        result = self.validate()
        self.assertEqual(result.reason, 'dependency_changed')
        self.assertTrue(result.invalidated)
        self.assertFalse(self.context.lease_is_current(old.lease))
        self.assertFalse(self.context.validate(pending[0], channel=self.channel).accepted)

    def test_newer_attempt_alone_cannot_hide_malformed_old_callback_result(self):
        old = self.good()
        def verify(request):
            self.context.begin_observation(channel=self.channel)
            return {'verified': True}
        self.callback = verify
        result = self.validate()
        self.assertEqual(result.reason, 'readback_unverified')
        self.assertTrue(result.invalidated)
        self.assertFalse(self.context.lease_is_current(old.lease))

    def test_stop_during_callback_rejects_completed_result_and_cannot_restart_instance(self):
        old = self.good()
        def verify(request):
            readback = self.normal(request)
            self.context.stop(channel=self.channel)
            return readback
        self.callback = verify
        result = self.validate()
        self.assertEqual(result.reason, 'ticket_retired')
        self.assertFalse(self.context.lease_is_current(old.lease))
        self.assertEqual(self.context.status()['reason'], 'stopped')
        with self.assertRaises(RuntimeError):
            self.context.begin_observation(channel=self.channel)
        before = self.context.status()
        self.context.stop(channel=self.channel)
        self.assertEqual(self.context.status(), before)

    def test_stop_can_revoke_while_noncooperative_verifier_is_still_blocked(self):
        old = self.good()
        entered, release = threading.Event(), threading.Event()
        results = []
        def blocked(request):
            entered.set()
            if not release.wait(2):
                raise TimeoutError('synthetic verifier release missing')
            return self.normal(request)
        self.callback = blocked
        thread = threading.Thread(target=lambda: results.append(self.validate()))
        thread.start()
        try:
            self.assertTrue(entered.wait(1))
            self.context.stop(channel=self.channel)
            self.assertTrue(thread.is_alive())  # This module does not kill the worker.
            self.assertFalse(self.context.lease_is_current(old.lease))
        finally:
            release.set()
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(results[0].reason, 'ticket_retired')
        self.assertEqual(self.context.status()['reason'], 'stopped')

    def test_trusted_focus_clear_and_unknown_revoke_old_state_and_leases(self):
        for reason in ('focus_cleared', 'focus_unknown'):
            with self.subTest(reason=reason):
                old = self.good()
                self.callback = lambda request, reason=reason: request.clear(reason)
                result = self.validate()
                self.assertEqual(result.outcome, 'cleared')
                self.assertTrue(result.accepted)
                self.assertTrue(result.invalidated)
                self.assertIsNone(self.context.current())
                self.assertFalse(self.context.lease_is_current(old.lease))
                self.assertEqual(self.context.status()['reason'], reason)
                self.callback = self.normal

    def test_callback_failure_after_completion_is_not_promoted_to_success(self):
        old = self.good()
        def verify(request):
            self.normal(request)
            raise RuntimeError('untrusted private error text must not become a state reason')
        self.callback = verify
        result = self.validate()
        self.assertEqual(result.reason, 'verifier_failed')
        self.assertTrue(result.invalidated)
        self.assertFalse(self.context.lease_is_current(old.lease))

    def test_explicit_verifier_failure_retains_only_fixed_reason_code(self):
        self.good()
        def verify(request):
            raise FenceRejected('native_end_failed')
        self.callback = verify
        self.assertEqual(self.validate().reason, 'native_end_failed')
        with self.assertRaises(ValueError):
            FenceRejected('any message may not be a code')
        with self.assertRaises(ValueError):
            self.context.invalidate('any message', channel=self.channel)

    def test_baseexception_clears_evidence_before_it_propagates(self):
        old = self.good()
        def interrupted(request):
            raise KeyboardInterrupt()
        self.callback = interrupted
        with self.assertRaises(KeyboardInterrupt):
            self.validate()
        self.assertFalse(self.context.lease_is_current(old.lease))
        self.assertEqual(self.context.status()['reason'], 'verifier_failed')

    def test_saved_request_cannot_mint_after_callback_return(self):
        self.callback = lambda request: None
        self.assertEqual(self.validate().reason, 'readback_unverified')
        saved = self.calls[-1]
        with self.assertRaises(Exception):
            saved.complete(self.content, context_fingerprint='d' * 64, binding_fingerprint='e' * 64)
        self.assertIsNone(self.context.current())

    def test_multiple_completion_attempts_are_rejected_not_silently_replaced(self):
        def twice(request):
            self.normal(request)
            return self.normal(request)
        self.callback = twice
        self.assertEqual(self.validate().reason, 'fence_already_completed')
        self.assertIsNone(self.context.current())

    def test_clock_failure_or_reversal_revokes_and_poison_context(self):
        for value in (-1, 0, True, 1005.0, '1005'):
            with self.subTest(value=value):
                self.clock = Clock()
                self.context = self.make_context()
                old = self.good()
                self.clock.value = value
                self.assertFalse(self.context.lease_is_current(old.lease))
                self.assertEqual(self.context.status()['reason'], 'clock_invalid')
                self.assertFalse(self.context.status()['active'])
                self.clock.value = 10000
                self.assertIsNone(self.context.current())

    def test_clock_failure_inside_fence_cannot_leave_last_state_current(self):
        old = self.good()
        def verify(request):
            self.clock.failure = OSError('clock unavailable')
            return self.normal(request)
        self.callback = verify
        result = self.validate()
        self.assertEqual(result.reason, 'clock_invalid')
        self.assertTrue(result.invalidated)
        self.assertFalse(self.context.lease_is_current(old.lease))

    def test_clock_failure_before_begin_and_after_complete_both_fail_closed(self):
        self.good()
        self.clock.failure = OSError('clock unavailable')
        with self.assertRaisesRegex(RuntimeError, 'clock_invalid'):
            self.context.begin_observation(channel=self.channel)
        self.assertIsNone(self.context.current())
        self.clock = Clock()
        self.context = self.make_context()
        def reversed_after_complete(request):
            readback = self.normal(request)
            self.clock.value = 0
            return readback
        self.callback = reversed_after_complete
        result = self.validate()
        self.assertEqual(result.reason, 'clock_invalid')
        self.assertFalse(self.context.status()['active'])

    def test_bad_channel_and_bad_lease_do_not_even_consume_clock(self):
        self.good()
        self.clock.failure = AssertionError('untrusted input must not read clock')
        result = self.context.validate({'verified': True}, channel=object())
        self.assertEqual(result.reason, 'channel_mismatch')
        self.assertFalse(self.context.lease_is_current({'expires_ns': 10**20}))
        self.clock.failure = None
        self.assertTrue(self.context.status()['active'])

    def test_content_is_frozen_bounded_typed_and_preserves_visible_position_scope(self):
        content = replace(self.content, position=6, count=6, position_scope='current_visible')
        self.assertEqual(content.count, 6)
        self.assertEqual(content.position_scope, 'current_visible')
        with self.assertRaises(FrozenInstanceError):
            content.enabled = True
        cases = ({'enabled': 1}, {'visible': 'true'}, {'value': float('nan')},
                 {'value': float('inf')}, {'value': {}}, {'value': 1 << 64},
                 {'label': 'x' * 4097}, {'position': 1}, {'count': 6},
                 {'position': True, 'position_scope': 'current_visible'},
                 {'position': 7, 'count': 6, 'position_scope': 'current_visible'})
        for changes in cases:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.content, **changes)

    def test_all_speech_relevant_content_changes_revise_digest(self):
        changes = ({'screen_id': 'screen-B'}, {'control_id': 'control-B'}, {'role': 'listitem'},
                   {'label': 'CONTINUE'}, {'value': 0.25}, {'focused': False}, {'selected': True},
                   {'enabled': False}, {'visible': True},
                   {'position': 1, 'count': 6, 'position_scope': 'current_visible'})
        baseline = self.content
        old = self.good()
        for change in changes:
            with self.subTest(change=change):
                self.content = replace(baseline, **change)
                new = self.good()
                self.assertNotEqual(old.certificate.content_digest, new.certificate.content_digest)
                self.assertFalse(self.context.lease_is_current(old.lease))
                old = new


if __name__ == '__main__':
    unittest.main()
