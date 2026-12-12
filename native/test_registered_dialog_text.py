"""Read-only fixtures for the registered DialogBoxApp text diagnostic."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from native import registered_ui_probe as probe
from native.test_dialog_menu_probe import DialogMemory


class RegisteredDialogMemory(DialogMemory):
    def __init__(self):
        super().__init__()
        self.add_button_ownership()
        self.pack(self.stage, '<Q', self.module_base + 0x04df3478)
        self.text_changes_at_recheck = False
        self.root_changes_at_finish = False
        self.end_override = {}
        self.ended = 0
        self.target_reads = 0
        self.body_text_bytes = self.set_text(self.body_leaf, 'Fixture body')

    def begin(self, *args):
        self.command_id = 0
        return super().begin(*args)

    def end(self):
        self.ended += 1
        count = self.command_id - 1
        packet_id = self.packet_id
        end = super().end()
        return {**end, 'packet_id': packet_id, 'commands': count,
                'identity_and_file_verified_at_end': True,
                'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3',
                **self.end_override}

    def read(self, address, size, slot, owner, span):
        if getattr(self, 'text_changes_at_recheck', False) and address == self.body_text_bytes:
            self.target_reads += 1
            if self.target_reads == 2:
                self.data[address] ^= 1
        return super().read(address, size, slot, owner, span)

    def capture_registered(self, **kwargs):
        components = [{'manager': hex(self.ui_manager), 'component': hex(self.ui_component),
                       'manager_owner_slot': hex(self.resource + 0x100)}]
        requests = []

        def record(row):
            requests.append(row)
            if (self.root_changes_at_finish and row['phase'] == 'final_owner_chain'
                    and row['event'] == 'attempt'):
                self.pack(self.stage + 0x110, '<Q', self.box_d)

        with patch.object(probe, 'read_ui_scheduler_components', return_value={'components': components}), \
                patch.object(probe, 'current_details', side_effect=AssertionError('must not read focus')):
            result = probe.probe_registered_ui(self, game=self.game, session_id='fixture', emit=record, **kwargs)
        return result, requests


class RegisteredDialogTextTests(unittest.TestCase):
    def test_owned_movie_and_real_title_wrapper_body_and_native_end(self):
        m = RegisteredDialogMemory()
        # The diagnostic neither uses the old native Resync owner nor button focus.
        m.pack(m.owner, '<Q', 0)
        m.pack(int(m.box['as3'], 0) + 0x1d8, '<Q', 0)
        result, requests = m.capture_registered(dialog_text=True)
        self.assertTrue(result['complete'], result.get('error'))
        observed = result['dialog_text_research']
        self.assertIs(observed['native_end_verified'], True)
        self.assertIs(observed['product_eligible'], False)
        self.assertIsNone(observed['current_focus'])
        self.assertEqual(observed['registered_dialog_count'], 1)
        observation = observed['observation']
        self.assertIs(observation['chain'], result['candidates'][0]['chain'])
        self.assertEqual(observation['title'], {'display': hex(m.title_leaf), 'text': 'Fixture confirmation'})
        self.assertEqual(observation['body'], {'display': hex(m.body_leaf), 'text': 'Fixture body'})
        self.assertEqual(observation['dialog_binding']['value'], m.box['as3'])
        text_requests = [r for r in requests if r['event'] == 'attempt' and r['kind'] == 'read'
                         and r['request'][0] == m.body_text_bytes]
        self.assertEqual([r['phase'] for r in text_requests],
                         ['current_registered_dialog_text', 'end_recheck'])

    def test_default_skips_text_and_empty_owned_body_is_distinct_from_absence(self):
        m = RegisteredDialogMemory()
        baseline, _ = m.capture_registered()
        self.assertTrue(baseline['complete'])
        self.assertNotIn('dialog_text_research', baseline)
        m.set_text(m.body_leaf, '')
        result, _ = m.capture_registered(dialog_text=True)
        self.assertTrue(result['complete'], result.get('error'))
        self.assertEqual(result['dialog_text_research']['observation']['body']['text'], '')
        legacy = m.capture_dialog()
        self.assertFalse(legacy['complete'])
        self.assertEqual(legacy['error']['message'], 'dialog_primary_text_empty_or_embedded_nul')

    def test_registration_gate_never_falls_back_to_a_non_input_dialog(self):
        for mask in (False, True):
            with self.subTest(mask=mask):
                m = RegisteredDialogMemory()
                if mask:
                    m.pack(m.resource + 0x478, '<B', 0)
                else:
                    m.pack(m.resource + 0xe0, '<Q', 0)
                    m.pack(m.ui_group + 0x3c, '<I', 0)
                result, requests = m.capture_registered(dialog_text=True)
                self.assertTrue(result['complete'], result.get('error'))
                self.assertEqual(result['candidate_count'], 0)
                self.assertEqual(result['dialog_text_research']['state'], 'registered_dialog_absent')
                self.assertIsNone(result['dialog_text_research']['observation'])
                self.assertFalse(any(r['phase'] == 'current_registered_dialog_text' for r in requests))

    def test_two_registered_dialogs_never_choose_one(self):
        m = RegisteredDialogMemory()
        node = struct.unpack_from('<Q', m.data, m.ui_group + 0x28)[0]
        second_resource, second_node = m.alloc(0x488), m.alloc(24)
        m.data[second_resource:second_resource + 0x488] = m.data[m.resource:m.resource + 0x488]
        sentinel = m.ui_group + 0x28
        m.pack(node, '<Q', second_node)
        m.pack(second_node, '<3Q', sentinel, node, second_resource)
        m.pack(m.ui_group + 0x30, '<Q', second_node)
        m.pack(m.ui_group + 0x3c, '<I', 2)
        result, _ = m.capture_registered(dialog_text=True)
        self.assertTrue(result['complete'], result.get('error'))
        self.assertEqual(result['candidate_count'], 2)
        self.assertEqual(result['dialog_text_research']['state'], 'registered_dialog_not_unique')
        self.assertIsNone(result['dialog_text_research']['observation'])

    def test_hidden_wrong_membership_closing_and_multiple_text_nodes_fail_closed(self):
        for reason in ('hidden', 'membership', 'closing', 'duplicate_text'):
            with self.subTest(reason=reason):
                m = RegisteredDialogMemory()
                if reason == 'hidden':
                    m.pack(m.title_leaf + 0x6a, '<H', 0)
                elif reason == 'membership':
                    m.set_children(m.box_d, [m.body_leaf])
                elif reason == 'closing':
                    m.pack(int(m.app['as3'], 0) + 0x1b1, '<B', 1)
                else:
                    leaf = m.node(kind='text')
                    m.set_children(m.title_wrapper, [m.title_leaf, leaf])
                    m.set_text(leaf, 'Another title')
                result, _ = m.capture_registered(dialog_text=True)
                self.assertFalse(result['complete'])
                self.assertNotIn('dialog_text_research', result)
                self.assertNotIn('candidates', result)
                self.assertEqual(m.ended, 0)

    def test_text_drift_final_chain_and_bad_end_all_remove_text(self):
        for field, value in (('text_changes_at_recheck', True), ('root_changes_at_finish', True),
                             ('end_override', {'packet_id': 2}), ('end_override', {'validated': False}),
                             ('end_override', {'commands': 0}),
                             ('end_override', {'identity_and_file_verified_at_end': False})):
            with self.subTest(field=field, value=value):
                m = RegisteredDialogMemory()
                setattr(m, field, value)
                result, _ = m.capture_registered(dialog_text=True)
                self.assertFalse(result['complete'])
                self.assertNotIn('dialog_text_research', result)
                self.assertNotIn('candidates', result)

    def test_standalone_options_reject_before_packet_open(self):
        m = RegisteredDialogMemory()
        for options in ({'dialog_text': 1}, {'dialog_text': True, 'details': True},
                        {'dialog_text': True, 'world_activity': True},
                        {'dialog_text': True, 'read_fence_sink': lambda _: None}):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, 'options_invalid'):
                m.capture_registered(**options)
            self.assertIsNone(m.packet_id)

    def test_cli_research_only_and_late_coordinator_or_source_failure(self):
        m = RegisteredDialogMemory()
        completed, _ = m.capture_registered(dialog_text=True)
        root = Path(__file__).resolve().parents[1]
        for failure in ('product', 'sources', 'coordinator'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as temporary:
                output = Path(temporary) / 'capture'
                state = {'session_id': 'fixture', 'game': m.game,
                         'mode': 'product' if failure == 'product' else 'research'}
                changes = [(state, None, {})] * 3
                changes.append(({**state, 'mode': 'product'}, None, {}))
                context = MagicMock()
                context.__enter__.return_value.digest = 'fixture-only'
                closure = [{'source': 'one'}, {'source': 'two' if failure == 'sources' else 'one'}]
                with patch.object(probe, 'ROOT', root), patch.object(probe, 'state_key', return_value='fixture'), \
                        patch.object(probe, 'require_current_state', side_effect=changes), \
                        patch.object(probe, 'ModuleWatchSession', return_value=context) as open_session, \
                        patch.object(probe, '_dialog_text_source_closure', side_effect=closure), \
                        patch.object(probe, 'probe_registered_ui', return_value=dict(completed)) as collect, \
                        redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    args = ['--state', 'state.json', '--collector', 'fixture.exe', '--output', str(output), '--dialog-text']
                    if failure == 'product':
                        with self.assertRaises(SystemExit):
                            probe.main(args)
                        open_session.assert_not_called()
                        continue
                    self.assertEqual(probe.main(args), 2)
                    self.assertIs(collect.call_args.kwargs['dialog_text'], True)
                    saved = json.loads((output / 'summary.json').read_text(encoding='utf-8'))
                    self.assertNotIn('dialog_text_research', saved)
                    self.assertIn('source_closure_changed' if failure == 'sources' else 'coordinator_changed',
                                  saved['error']['message'])


if __name__ == '__main__':
    unittest.main()
