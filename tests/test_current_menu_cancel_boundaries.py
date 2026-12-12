"""Cancellation diagnostics preserve input and immutable lease precedence."""
from dataclasses import replace
from pathlib import Path
import unittest
from elite_access import current_menu_provider, speech_output
from elite_access.input_observation import InputEpochGate
import test_current_menu_provider as provider_fixture
from test_speech_output import FakeTransport, message
ROOT = Path(__file__).resolve().parents[1]

class ReviewTests(unittest.TestCase):
    setUp = provider_fixture.CurrentMenuProviderTests.setUp
    start = provider_fixture.CurrentMenuProviderTests.start
    finish = provider_fixture.CurrentMenuProviderTests.finish
    send = provider_fixture.CurrentMenuProviderTests.send
    accept = provider_fixture.CurrentMenuProviderTests.accept
    message = provider_fixture.CurrentMenuProviderTests.message
    wait_for = provider_fixture.CurrentMenuProviderTests.wait_for

    def age_records(self):
        return [r for r in self.provider.drain_records()
                if r['kind'] == 'current_menu_speech_age_rejected']

    def test_expired_original_lease_not_mislabeled_with_new_certificate(self):
        self.start()
        original = self.accept()
        first = self.provider._observations.current().certificate
        self.clock.advance(first.expires_ns - self.clock() - 1_000_000_000)
        step = self.send()
        self.assertTrue(step.returned.wait(1))
        latest = self.wait_for(lambda: (c := self.provider._observations.current().certificate)
                               and c.observation_seq > first.observation_seq and c)
        self.assertTrue(self.provider.message_is_current(original))
        self.clock.advance(first.expires_ns - self.clock())
        self.assertLess(self.clock() - latest.completed_ns, self.provider.MAX_CURRENT_AGE_NS)
        self.assertFalse(self.provider.message_is_current(original))
        self.assertEqual(self.age_records(), [])

    def test_input_epoch_takes_precedence_over_age_rejection(self):
        gate = InputEpochGate(provider_fixture.CONTEXT, self.host.owner, clock_ns=self.clock)
        gate.bind()
        gate.foreground(True, neutral=True)
        self.clock.advance(1)
        self.provider = current_menu_provider.CurrentMenuProvider(ROOT, host_check=self.host,
            _reader_factory=lambda *_: self.reader, _pins_loader=lambda _: self.pins)
        self.provider.bind_input_gate(gate)
        self.provider.start(provider_fixture.CONTEXT, owned_handle=self.host.owner, stop=self.stop_event)
        item = self.accept()
        certificate = self.provider._observations.current().certificate
        self.clock.advance(certificate.completed_ns + self.provider.MAX_CURRENT_AGE_NS + 1 - self.clock())
        gate.event(39, True)
        gate.event(39, False)
        self.assertFalse(self.provider.message_is_current(item))
        records = self.provider.drain_records()
        self.assertEqual(len([r for r in records if r['kind'] == 'current_menu_input_epoch']), 2)
        self.assertFalse(any(r['kind'] == 'current_menu_speech_age_rejected' for r in records))

    def test_host_stop_takes_precedence_over_age_rejection(self):
        self.start()
        item = self.accept()
        self.clock.advance(self.provider.MAX_CURRENT_AGE_NS + 1)
        self.stop_event.set()
        self.assertFalse(self.provider.message_is_current(item))
        self.assertEqual(self.age_records(), [])

    def queue(self, *, auto_start):
        transport = FakeTransport(auto_start=auto_start)
        output = speech_output.ProductSpeechQueue(transport, is_current=lambda _: True)
        self.addCleanup(output.stop, 1)
        self.addCleanup(transport.release_all)
        return output, transport

    def test_higher_priority_remains_first_reason_even_when_stop_follows_before_mark(self):
        output, transport = self.queue(auto_start=False)
        native = message('opaque-key')
        item = replace(native, lease=replace(native.lease, scope='current_menu'), text='private test text')
        self.assertEqual(output.enqueue([item])['accepted'], 1)
        call = transport.call()
        self.assertEqual(output.enqueue([message('priority', priority=100, native=False)])['accepted'], 1)
        output.stop(0)
        self.assertEqual(transport.cancellations, [])
        decision, = [r for r in output.drain_results() if r['kind'] == 'speech_cancel_requested']
        self.assertEqual(decision['reason'], 'higher_priority')
        self.assertEqual(decision['token'], call.token)
        self.assertIs(decision['start_mark_received'], False)
        self.assertIs(decision['authority'], False)
        self.assertEqual(set(decision), {'kind', 'key', 'token', 'reason', 'lease_issued_at',
            'start_mark_received', 'authority', 'event_observed_at', 'event_observed_monotonic_ns'})
        self.assertNotIn(item.text, repr(decision))
        call.start()
        self.assertTrue(call.returned.wait(1))
        self.wait_for(lambda: output.status()['active_key'] is None)
        self.assertEqual(transport.cancellations, [call.token])
        self.assertFalse(any(r['kind'] == 'speech_cancel_requested' for r in output.drain_results()))

    def test_stop_still_cancels_non_menu_speech_without_new_menu_record(self):
        output, transport = self.queue(auto_start=True)
        self.assertEqual(output.enqueue([message('ordinary', native=False)])['accepted'], 1)
        call = transport.call()
        self.wait_for(lambda: output.status()['start_mark_received'])
        output.stop(1)
        self.assertTrue(call.returned.is_set())
        self.assertEqual(transport.cancellations, [call.token])
        self.assertFalse(any(r['kind'] == 'speech_cancel_requested' for r in output.drain_results()))


