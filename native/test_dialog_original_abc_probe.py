"""Packet integration using invented owned-memory fixtures only."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

from native.test_dialog_menu_probe import DialogMemory
from native.dialog_original_abc_probe import BUILD_ID, probe_original, main, link_original_timeline_focus


def proof(read, *, build_id, module_base, as3, as3_owner_slot, expected_display):
    backlink = struct.unpack('<Q', read(as3 + 0x88, 8, as3_owner_slot, as3, 0x90))[0]
    if backlink != expected_display:
        raise ValueError('fixture_current_owner_mismatch')
    return {'behavior_mapping_verified': False, 'product_eligible': False,
            'methods': {'focusOff': {'runtime_wordcode': {'unmaterialized': True}}}}


def positive_proof(read, **args):
    proof(read, **args)
    as3, slot = args['as3'], args['as3_owner_slot']
    traits = struct.unpack('<Q', read(as3 + 0x28, 8, slot, as3, 0x90))[0]
    return {'behavior_mapping_verified': True, 'product_eligible': False, 'traits': traits,
            'class': {'qualified_name': 'components::DialogButton'},
            'methods': {'focusOn': {'labels': ['focus', 'focusDisabled']},
                        'focusOff': {'labels': ['idle', 'disabled']}}}


class OriginalABCProbeTests(unittest.TestCase):
    def fixture(self):
        fixture = DialogMemory()
        fixture.add_timelines()
        fixture.set_dialog_focus(None)
        return fixture

    def capture(self, fixture, **options):
        with patch('native.dialog_original_abc_probe.read_dialog_original_focus', side_effect=proof):
            return probe_original(fixture, owner=fixture.owner, game=fixture.game,
                                  session_id='synthetic', **options)

    def test_initial_null_handler_remains_unknown_after_complete_decoding(self):
        fixture = self.fixture()
        result = self.capture(fixture)
        self.assertTrue(result['complete'], result.get('error'))
        self.assertEqual(result['focus_handler']['focused_item'], '0x0')
        self.assertIsNone(result['focused_candidate'])
        self.assertFalse(result['behavior_mapping_verified'])
        self.assertFalse(result['product_eligible'])
        self.assertEqual(len(result['original_focus_methods']), 1)

    def test_end_or_ownership_failure_does_not_leak_partial_bytecode(self):
        for kind in ('end', 'owner'):
            fixture = self.fixture()
            if kind == 'end':
                fixture.end_failure = True
            else:
                fixture.pack(fixture.owner, '<Q', 0)
            result = self.capture(fixture)
            self.assertFalse(result['complete'])
            self.assertNotIn('original_focus_methods', result)
            self.assertNotIn('controls', result)

    def test_bytecode_failure_discards_packet(self):
        fixture = self.fixture()
        with patch('native.dialog_original_abc_probe.read_dialog_original_focus',
                   side_effect=ValueError('unsupported_original_opcode')):
            result = probe_original(fixture, owner=fixture.owner, game=fixture.game, session_id='synthetic')
        self.assertFalse(result['complete'])
        self.assertNotIn('controls', result)

    def test_changed_current_frame_is_rejected_at_uncached_recheck(self):
        fixture = self.fixture()
        target = int(fixture.dialog_rows[0]['display'], 0) + 0x110
        def change(address, size, count):
            if address == target and count == 2:
                fixture.pack(target + 12, '<I', 9)
        fixture.on_read = change
        result = self.capture(fixture)
        self.assertFalse(result['complete'])
        self.assertNotIn('original_focus_methods', result)

    def test_late_coordinator_failure_discards_nested_proofs(self):
        fixture = self.fixture()
        fixture.digest = 'fixture-only'
        state = dict(game=fixture.game, runner=fixture.game, session_id='synthetic',
                     launch_token='one', build_id=BUILD_ID)
        with tempfile.TemporaryDirectory() as directory, \
                patch('native.dialog_original_abc_probe.require_current_state', side_effect=[
                    (state, None, {}), (state, None, {}), ({**state, 'launch_token': 'two'}, None, {})]), \
                patch('native.dialog_original_abc_probe.BatchWatchSession') as factory, \
                patch('native.dialog_original_abc_probe.read_dialog_original_focus', side_effect=proof), \
                patch('builtins.print'):
            factory.return_value.__enter__.return_value = fixture
            output = Path(directory) / 'fixture-output'
            result_code = main(['--state', 'fixture-state', '--owner', hex(fixture.owner),
                               '--collector', 'fixture-collector', '--output', str(output)])
            result = json.loads((output / 'summary.json').read_text(encoding='utf-8'))
        self.assertEqual(result_code, 2)
        self.assertFalse(result['complete'])
        self.assertNotIn('controls', result)
        self.assertNotIn('original_focus_methods', result)

    def test_initial_null_can_join_only_the_current_verified_timeline(self):
        fixture = self.fixture()
        with patch('native.dialog_original_abc_probe.read_dialog_original_focus', side_effect=positive_proof):
            result = probe_original(fixture, owner=fixture.owner, game=fixture.game,
                                    session_id='synthetic', include_verified_focus=True)
        self.assertTrue(result['complete'], result.get('error'))
        self.assertEqual(result['focused_candidate']['as3'], fixture.dialog_rows[0]['as3'])
        self.assertEqual(result['focus_source'], 'verified_original_abc_timeline')
        self.assertEqual([c['focused'] for c in result['original_timeline_control_states']], [True, False])
        self.assertTrue(result['behavior_mapping_verified'])
        self.assertFalse(result['product_eligible'])
        self.assertFalse(result['global_activity_verified'])
        self.assertFalse(result['modal_order_verified'])

    def test_handler_contradiction_and_end_failure_never_return_a_candidate(self):
        for change in ('handler', 'end'):
            fixture = self.fixture()
            if change == 'handler':
                fixture.set_dialog_focus(1)
            else:
                fixture.end_failure = True
            with patch('native.dialog_original_abc_probe.read_dialog_original_focus', side_effect=positive_proof):
                result = probe_original(fixture, owner=fixture.owner, game=fixture.game,
                                        session_id='synthetic', include_verified_focus=True)
            self.assertFalse(result['complete'])
            self.assertIsNone(result['focused_candidate'])
            self.assertNotIn('original_focus_methods', result)

    def test_absent_or_multiple_focus_and_unknown_state_do_not_guess(self):
        fixture = self.fixture()
        with patch('native.dialog_original_abc_probe.read_dialog_original_focus', side_effect=positive_proof):
            result = probe_original(fixture, owner=fixture.owner, game=fixture.game,
                                    session_id='synthetic', include_verified_focus=True)
        controls, proofs = result['controls'], result['original_focus_methods']
        for states in (('idle', 'idle'), ('focus', 'focus'), ('focus', 'select'), ('focus', None)):
            for control, state in zip(controls, states):
                control['timeline']['current_label'] = state
            current, state, _, _ = link_original_timeline_focus(controls, None, proofs)
            self.assertIsNone(current)
            self.assertTrue(state.startswith('unknown_'))

    def test_unverified_or_different_traits_proof_stays_unknown(self):
        fixture = self.fixture()
        with patch('native.dialog_original_abc_probe.read_dialog_original_focus', side_effect=positive_proof):
            result = probe_original(fixture, owner=fixture.owner, game=fixture.game,
                                    session_id='synthetic', include_verified_focus=True)
        proof_value = next(iter(result['original_focus_methods'].values()))
        proof_value['traits'] += 16
        current, state, _, _ = link_original_timeline_focus(result['controls'], None, result['original_focus_methods'])
        self.assertIsNone(current)
        self.assertEqual(state, 'unknown_original_behavior_proof')


if __name__ == '__main__':
    unittest.main()
