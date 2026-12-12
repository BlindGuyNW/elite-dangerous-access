"""Invented fresh cases. The separate strict replay tests the real cold compiler."""
from dataclasses import replace
from unittest.mock import patch
import unittest

from native.fixtures.current_focus_children_test_fixture import move
from native.current_literal_projection import _ISSUER, _LiteralSelectedProjectionProgram
from native.current_options_local_enabled import _ISSUER as LOCAL_ISSUER, _OptionsLocalSource
from native.fixtures.current_selected_projection_test_fixture import literal_fixture, observe
from native.current_literal_projection import refresh_literal_selected_projection


class OptionsFocusRefreshTests(unittest.TestCase):
    def setUp(self):
        self.s, self.context, self.cap, self.peer, help_program = literal_fixture()
        runtime_program = help_program._runtime_program
        descriptor = runtime_program._descriptor
        descriptor._cold_prepared = replace(descriptor._cold_prepared, scope='supported_options',
            content=replace(descriptor._cold_prepared.content, local_enabled=True))
        keys = tuple(
            ((r.as3+0xb9, 1, r.stable_owner_slot, r.as3, 0xba),
             (r.as3+0xb9, 1, r.named_owner_slot, r.as3, 0xba))
            for r in descriptor._rows)
        self.source = _OptionsLocalSource(LOCAL_ISSUER, descriptor, keys, (1, 1, 0xb9, b'invented'))
        # Do not fake a cold lookup in this fixture. The trusted synthetic
        # descriptor is supplied with invented keys for fresh-path tests.
        with patch('native.current_options_local_enabled.compile_local_source', return_value=self.source):
            self.program = _LiteralSelectedProjectionProgram(_ISSUER, runtime_program, self.cap)
        for i, pair in enumerate(keys):
            self.peer.put(pair[0][0], bytes([int(i==0)]))
        self.events = []
        self.calls = []
        self.stopped = False
        self.timer = patch('time.monotonic', side_effect=lambda: self.s.now)
        self.timer.start()
        self.addCleanup(self.timer.stop)
        self.process = patch('subprocess.Popen', side_effect=AssertionError('process_forbidden'))
        self.process.start()
        self.addCleanup(self.process.stop)

    def refresh(self, **kw):
        def callback(prepared, binding):
            self.calls.append((prepared, binding))
        return refresh_literal_selected_projection(
            self.program, self.s, self.context, source_gate=kw.pop('source_gate', lambda stage: True),
            host_gate=kw.pop('host_gate', lambda stage: True), stop=lambda: self.stopped,
            on_prepared=kw.pop('on_prepared', callback), clock=lambda: self.s.now, emit=self.events.append, **kw)

    def moved(self):
        move(self.s, self.cap._original, index=2)

    def test_new_false_from_same_packet_uses_both_owners_forward_then_reverse(self):
        self.moved()
        ticket = self.refresh()
        pair = ticket.take()
        local = ticket._attempt._local_sample
        self.assertIs(local.io, ticket._attempt.io)
        self.assertEqual(local.packet, ticket._attempt.end['packet_id'])
        self.assertEqual(self.peer.ends, 1)
        self.assertEqual(pair.prepared.content.label, 'F2')
        self.assertIs(pair.prepared.content.local_enabled, False)
        self.assertIsNone(pair.prepared.content.enabled)
        self.assertIs(pair.binding._local_enabled, False)
        self.assertEqual(self.source.keys[2], local.keys)
        forward = [(r['phase'], tuple(r['request'])) for r in self.events if r.get('event')=='attempt' and
            r['phase'] in ('selected_local_enabled', 'late_selected_local_enabled')]
        self.assertEqual(forward, [
            ('selected_local_enabled', self.source.keys[2][0]),
            ('selected_local_enabled', self.source.keys[2][1]),
            ('late_selected_local_enabled', self.source.keys[2][1]),
            ('late_selected_local_enabled', self.source.keys[2][0])])
        self.assertEqual(local.io.count, ticket._attempt.end['commands'])

    def test_noncanonical_selected_field_rejects_before_end_or_callback(self):
        self.moved()
        self.peer.put(self.source.keys[2][0][0], b'\x02')
        with self.assertRaisesRegex(Exception, 'executor_incomplete') as caught:
            self.refresh()
        self.assertIn('current_boolean_or_owner_alias_disagrees', caught.exception.record['error']['message'])
        self.assertFalse(self.calls)
        self.assertEqual(self.peer.ends, 0)
        self.assertTrue(self.program._retired)

    def test_late_boolean_change_does_not_publish(self):
        self.moved()
        original = self.peer.write
        trigger = 'read ' + ' '.join(map(str,self.source.keys[2][1]))
        found = 0
        def wire(text):
            nonlocal found
            if trigger in text.splitlines():
                found += 1
                if found == 2:
                    self.peer.put(self.source.keys[2][0][0], b'\1')
            return original(text)
        self.peer.write = wire
        with self.assertRaisesRegex(Exception, 'executor_incomplete') as caught:
            self.refresh()
        self.assertIn('packet_value_changed', caught.exception.record['error']['message'])
        self.assertEqual(caught.exception.record['error']['phase'], 'late_children_focus_binding')
        self.assertEqual(found, 2)
        self.assertFalse(self.calls)
        self.assertEqual(self.peer.ends, 0)

    def test_mutated_private_source_is_rejected(self):
        self.source.keys = tuple(reversed(self.source.keys))
        with self.assertRaisesRegex(Exception, 'source_definition_changed'):
            self.refresh()
        self.assertEqual(self.peer.ends, 0)

    def test_one_current_certificate_has_new_local_boolean_and_no_ordinary_enabled(self):
        self.moved()
        def verify(request):
            def callback(prepared, binding):
                return request.complete(prepared.content, context_fingerprint=prepared.context_fingerprint,
                    binding_fingerprint=prepared.binding_fingerprint)
            return self.refresh(request=request, on_prepared=callback).take().readback
        result, _ = observe(self, verify)
        self.assertTrue(result.accepted, result)
        self.assertIs(result.current.content.local_enabled, False)
        self.assertIsNone(result.current.content.enabled)

    def test_mutated_sample_after_callback_rejects_take(self):
        self.moved()
        ticket = self.refresh()
        object.__setattr__(ticket._attempt._local_sample, 'raw', b'\1')
        with self.assertRaisesRegex(Exception, 'local_sample_definition_changed'):
            ticket.take()
        self.assertTrue(self.program._retired)

    def test_missing_local_proof_after_callback_rejects_take(self):
        self.moved()
        ticket = self.refresh()
        ticket._attempt._local_sample = ticket._attempt._local_state = None
        with self.assertRaisesRegex(Exception, 'local_sample_identity_changed'):
            ticket.take()
        self.assertTrue(self.program._retired)

    def test_invalid_native_end_cannot_publish(self):
        self.moved()
        def before(word, args):
            if word == 'end':
                self.peer.q(self.source.keys[2][0][2], self.source.keys[2][0][3]+8)
        self.peer.before = before
        with self.assertRaisesRegex(Exception, 'executor_incomplete'):
            self.refresh()
        self.assertEqual(self.peer.ends, 1)
        self.assertFalse(self.calls)

    def test_source_gate_after_successful_packet_cannot_publish(self):
        self.moved()
        with self.assertRaisesRegex(Exception, 'source_gate_after'):
            self.refresh(source_gate=lambda stage: stage=='before')
        self.assertEqual(self.peer.ends, 1)
        self.assertTrue(self.program._retired)


if __name__ == '__main__':
    unittest.main()
