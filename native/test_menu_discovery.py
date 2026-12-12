"""Fresh metadata discovery on invented memory; no live process access."""
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from native.test_help_menu_probe import HelpMemory
from native.menu_discovery import ARTIFACT_NAMES, BUILD_ID, Limits, discover, save_artifacts
from native.help_menu_probe import load_plan as load_help_plan, probe as help_probe

LEGACY = Path(__file__).resolve().parents[1] / 'runtime/sessions/20261103T131046Z-f65b045f'


def run(memory, **kwargs):
    return discover(memory, activity=memory.activity, game=memory.game,
                    session_id='fixture-help', **kwargs)


def record_fixture(memory):
    """Produce the real JSONL protocol shape, explicitly from synthetic bytes."""
    common = {'pid': memory.game['pid'], 'creation_filetime': str(memory.game['creation']), 'build_id': BUILD_ID}
    def record(kind, payload):
        records.append({'schema': 1, 'source': 'native', 'kind': kind,
                        'observed_at': datetime.now(timezone.utc).isoformat(), 'payload': payload})
    records = []
    record('native_identity', {'pid': memory.game['pid'], 'creation_filetime': str(memory.game['creation']),
                              'image_sha256': BUILD_ID, 'module_base': hex(memory.module_base)})
    record('native_server_ready', {'packet_protocol': 1})
    begin, read, obj, end = memory.begin, memory.read, memory.object_fields, memory.end
    def pending():
        return {**common, 'command_id': memory.command_id, 'packet_id': memory.packet_id,
                'pending': True, 'validated': False, 'mapping_validation': 'packet_observed_pages_ranges_end_pending_v3',
                'atomic_snapshot': False, 'object_lifetime': 'unproven', 'runtime_semantics': None}
    def start(max_commands, max_elapsed_ms):
        result = begin(max_commands, max_elapsed_ms)
        record('native_packet_started', {**pending(), 'max_commands': max_commands, 'max_elapsed_ms': max_elapsed_ms})
        return result
    def sample(address, size, slot, owner, span):
        raw = read(address, size, slot, owner, span)
        record('native_pending_sample', {**pending(), 'address': hex(address), 'size': size,
            'owner_address': hex(slot), 'expected_owner': hex(owner), 'owner_anchor_checked': True,
            'double_read_equal': True, 'bytes_hex': raw.hex()})
        return raw
    def object_fields(address, vt, fields):
        value = obj(address, vt, fields)
        record('native_pending_object_snapshot', {**pending(), 'object_address': hex(address),
            'vtable_rva': hex(vt), 'vtable_checked_per_field': True, 'owner_proven': False,
            'fields': [{'offset': hex(offset), 'size': size, 'first_hex': raw.hex(), 'second_hex': raw.hex(),
                        'stable': True, 'error': None} for (offset, size), raw in value.items()]})
        return value
    def finish():
        packet_id, last = memory.packet_id, memory.command_id
        result = end()
        p = {**common, 'command_id': memory.command_id, 'packet_id': packet_id, 'commands': last - packet_id,
            'first_command_id': packet_id + 1, 'last_command_id': last, 'validated': True, 'pending': False,
            'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3', 'anchor_validation': 'per_request_and_end',
            'identity_and_file_verified_at_end': True, 'atomic_snapshot': False, 'aba_excluded': False}
        record('native_packet_finished', p)
        return p
    memory.begin, memory.read, memory.object_fields, memory.end = start, sample, object_fields, finish
    return records


class DiscoveryTests(unittest.TestCase):
    def test_fresh_name_storage_metadata_without_old_plan_or_offsets(self):
        memory = HelpMemory()
        memory.plan = None
        memory.catalogs.clear()  # Only current bytes remain available to discovery.
        result = run(memory)
        self.assertTrue(result['complete'], result.get('error'))
        self.assertEqual(result['status'], 'supported_help')
        self.assertEqual(result['current_renderer_count'], 4)
        self.assertLessEqual(result['request_count'], 3000)
        renderer = result['artifacts']['renderer-summary.json']
        self.assertEqual([x['label'] for x in renderer['controls']],
                         ['Report Issue', 'Frontier Support', 'Stuck Recovery', 'Resync local data'])
        self.assertEqual(renderer['controls'][0]['fields']['_isFocused']['offset'], '0x234')
        self.assertNotEqual(renderer['controls'][0]['fields']['_isFocused']['offset'], '0xbb')
        self.assertFalse(any(address in memory.decorations for address, *_ in memory.requests))
        self.assertFalse(result['product_eligible'])
        self.assertFalse(result['modal_order_verified'])
        self.assertFalse(result['atomic_snapshot'])
        self.assertIsNone(result['generation'])

    def test_single_folder_outputs_load_directly_as_help_plan_and_probe(self):
        memory = HelpMemory(3)
        records = record_fixture(memory)
        result = run(memory)
        self.assertTrue(result['complete'], result.get('error'))
        with tempfile.TemporaryDirectory() as directory:
            session = Path(directory)
            output = session / 'discovery'
            output.mkdir()
            (output / 'reads.jsonl').write_text(''.join(json.dumps(x) + '\n' for x in records), encoding='utf-8')
            (output / 'requests.jsonl').write_text('', encoding='utf-8')
            save_artifacts(output, result, {})
            self.assertTrue(all((output / name).is_file() for name in ARTIFACT_NAMES))
            state = {'session_directory': str(session), 'game': memory.game, 'session_id': 'fixture-help', 'launch_token': 'a' * 32}
            plan = load_help_plan(output / 'panel-summary.json', output / 'renderer-summary.json',
                output / 'skin-summary.json', [output / 'catalogs.json'], state, max_age=300)
            checked = help_probe(memory, plan)
            self.assertTrue(checked['packet_consistent'], checked.get('error'))
            self.assertEqual(checked['focused_candidate']['label'], 'Report Issue')
            self.assertEqual(checked['current_renderer_count'], 3)

    def test_reentry_render_order_does_not_replace_logical_vector_order(self):
        memory = HelpMemory()
        memory.set_children(memory.renderer_d, [int(row['display'], 0) for row in reversed(memory.rows)])
        result = run(memory)
        self.assertTrue(result['complete'], result.get('error'))
        renderer = result['artifacts']['renderer-summary.json']
        self.assertEqual([row['display_child_index'] for row in renderer['controls']], [3, 2, 1, 0])
        self.assertEqual(renderer['focused_index_zero_based'], 0)
        self.assertEqual(renderer['controls'][0]['label'], 'Report Issue')
        self.assertEqual(renderer['focused_leaf_candidate'], memory.rows[0]['as3'])
        self.assertTrue(renderer['logical_renderer_vector']['current_display_membership_verified'])

    def test_unsupported_vector_or_display_membership_produces_no_complete_artifact(self):
        for mode in ('weak', 'membership', 'type'):
            memory = HelpMemory()
            if mode == 'weak':
                memory.pack(memory.vector_data, '<I', 0x20c)
            elif mode == 'membership':
                memory.set_children(memory.renderer_d, [int(row['display'], 0) for row in memory.rows[:3]])
            else:
                field = next(row for row in memory.catalogs[memory.menu_t]['containers'][0]['slots']
                             if row['name'] == '_visibleItemRenderers')
                memory.pack(int(field['row_address'], 0) + 16, '<I', 6 << 6)
            result = run(memory)
            self.assertFalse(result['complete'], mode)
            self.assertIsNone(result['focused_candidate'])
            for artifact in result['artifacts'].values():
                self.assertFalse(artifact['complete'])
                self.assertIsNone(artifact['focused_leaf_candidate'])

    @unittest.skipUnless((LEGACY / 'help-renderer-catalog-01/summary.json').is_file(), 'closed local fourth-session evidence is unavailable')
    def test_required_shapes_match_completed_real_artifacts_without_replaying_memory(self):
        result = run(HelpMemory())
        pairs = {
            'panel-summary.json': ('current-panel-help-01', ('chain', 'root_app', 'content', 'view_container', 'inner', 'panels')),
            'renderer-summary.json': ('help-renderer-catalog-01', ('nodes', 'controls', 'catalogs', 'control_catalogs', 'discovered_nodes')),
            'skin-summary.json': ('help-skin-labels-report-issue-legacy-01', ('chain', 'controls', 'catalogs')),
        }
        for name, (old_folder, keys) in pairs.items():
            old = json.loads((LEGACY / old_folder / 'summary.json').read_text(encoding='utf-8'))
            self.assertTrue(old['complete'])
            fresh = result['artifacts'][name]
            for key in keys:
                self.assertIn(key, fresh)
                self.assertIs(type(fresh[key]), type(old[key]), (name, key))
        control = result['artifacts']['renderer-summary.json']['controls'][0]
        self.assertTrue({'display', 'owner_slot', 'as3', 'as3_owner_slot', 'traits', 'class', 'fields'} <= control.keys())
        label = result['artifacts']['skin-summary.json']['controls'][0]['texts'][0]
        self.assertTrue({'field', 'as3', 'display', 'bridge_vtable_rva', 'text', 'own_visible'} <= label.keys())

    def test_home_is_explicit_unsupported_with_completed_native_packet(self):
        memory = HelpMemory()
        memory.pack(memory.panel_t + 0xe0, '<Q', memory.string('Home'))
        result = run(memory)
        self.assertFalse(result['complete'])
        self.assertEqual(result['status'], 'unsupported_view')
        self.assertEqual(result['view_class'], 'components.panels::Home')
        self.assertTrue(result['native_packet_end']['validated'])
        self.assertIsNone(result['focused_candidate'])
        self.assertNotIn('controls', result['artifacts']['renderer-summary.json'])

    def test_hidden_display_remainder_is_not_a_logical_row_but_visible_remainder_is_rejected(self):
        for visible in (False, True):
            memory = HelpMemory()
            extra = memory.node(visible=visible)
            memory.set_children(memory.renderer_d, [int(row['display'], 0) for row in memory.rows] + [extra])
            result = run(memory)
            if visible:
                self.assertFalse(result['complete'])
                self.assertEqual(result['error']['message'], 'hmenu_unlisted_child_not_verified_hidden')
            else:
                self.assertTrue(result['complete'], result.get('error'))
                renderer = result['artifacts']['renderer-summary.json']
                self.assertEqual(renderer['current_renderer_count'], 4)
                self.assertEqual(len(renderer['controls']), 4)
                self.assertEqual(renderer['logical_renderer_vector']['excluded_hidden_display_children'][0]['display'], hex(extra))

    def test_thin_panel_preserves_logical_order_and_requires_current_unique_focus(self):
        memory = HelpMemory()
        memory.pack(memory.panel_t + 0xe0, '<Q', memory.string('HMenuPanelThin'))
        memory.set_children(memory.renderer_d, [int(row['display'], 0) for row in reversed(memory.rows)])
        result = run(memory)
        self.assertTrue(result['complete'], result.get('error'))
        self.assertEqual(result['status'], 'supported_options')
        controls = result['artifacts']['renderer-summary.json']['controls']
        self.assertEqual([row['display_child_index'] for row in controls], [3, 2, 1, 0])
        self.assertEqual(controls[0]['label'], 'Report Issue')
        self.assertIsNone(controls[0]['description'])
        self.assertFalse(result['product_eligible'])
        memory.pack(int(memory.rows[1]['as3'], 0) + 0x234, '<B', 1)
        rejected = run(memory)
        self.assertFalse(rejected['complete'])
        self.assertIsNone(rejected['focused_candidate'])

    def test_unknown_view_and_multiple_panels_do_not_select_an_arbitrary_one(self):
        memory = HelpMemory()
        memory.set_children(memory.inner_d, [memory.panel_d, memory.node()])
        result = run(memory)
        self.assertFalse(result['complete'])
        self.assertEqual(result['error']['message'], 'discovery_current_panel_not_unique')

    def test_missing_ambiguous_or_wrong_storage_named_binding_is_rejected(self):
        for mode in ('missing', 'ambiguous', 'wrong_type'):
            memory = HelpMemory()
            catalog = memory.catalogs[memory.root_t]
            group = catalog['containers'][0]
            fields = group['slots']
            content = next(x for x in fields if x['name'] == 'content')
            row = int(content['row_address'], 0)
            if mode == 'missing':
                memory.pack(row, '<Q', memory.string('differentField'))
            elif mode == 'ambiguous':
                second = int(next(x for x in fields if x['name'] == 'isOpen')['row_address'], 0)
                memory.data[second:second + 64] = memory.data[row:row + 64]
            else:
                memory.pack(row + 16, '<I', 6 << 6)
            result = run(memory)
            self.assertFalse(result['complete'], mode)
            self.assertIsNone(result['focused_candidate'])

    def test_current_focus_index_parent_and_label_contracts_are_required(self):
        for mode in ('focus', 'index', 'parent', 'label'):
            memory = HelpMemory()
            if mode == 'focus':
                memory.pack(int(memory.rows[1]['as3'], 0) + 0x234, '<B', 1)
            elif mode == 'index':
                memory.set_index(4, flags=False)
            elif mode == 'parent':
                memory.set_children(memory.root_padding, [memory.node()])
            else:
                memory.pack(memory.label_nodes[0] + 0x148 + 24, '<Q', memory.label_nodes[1])
            result = run(memory)
            self.assertFalse(result['complete'], mode)
            self.assertIsNone(result['focused_candidate'])

    def test_limits_and_unstable_end_never_mark_outputs_complete(self):
        for mode in ('requests', 'end', 'late'):
            memory = HelpMemory()
            if mode == 'requests':
                result = run(memory, limits=Limits(max_requests=64, max_seconds=15))
            elif mode == 'end':
                memory.end_failure = True
                result = run(memory)
            else:
                clock, original = [0.0], memory.end
                def late():
                    value = original()
                    clock[0] = 16.0
                    return value
                memory.end = late
                with patch('native.menu_discovery.time.monotonic', side_effect=lambda: clock[0]):
                    result = run(memory)
            self.assertFalse(result['complete'], mode)
            self.assertEqual(result['status'], 'failed')
            for artifact in result['artifacts'].values():
                self.assertFalse(artifact['complete'])
                self.assertFalse(artifact['product_eligible'])
                self.assertIsNone(artifact['focused_leaf_candidate'])
                self.assertIsNone(artifact['focused_candidate'])
            with tempfile.TemporaryDirectory() as directory:
                save_artifacts(Path(directory), result, {})
                for name in ARTIFACT_NAMES:
                    value = json.loads((Path(directory) / name).read_text())
                    self.assertFalse(value['complete'])
                    self.assertFalse(value['product_eligible'])
                    self.assertIsNone(value['focused_leaf_candidate'])

    def test_hard_limits_cannot_be_increased_and_failed_request_tuple_is_saved(self):
        memory = HelpMemory()
        with self.assertRaises(ValueError):
            run(memory, limits=Limits(max_requests=3001))
        events = []
        result = run(memory, limits=Limits(max_requests=64, max_seconds=15), emit=events.append)
        self.assertFalse(result['complete'])
        failed = [x for x in events if x['event'] == 'failed']
        self.assertEqual(failed[-1]['error'], 'request_budget_exceeded')
        self.assertIn('collector_command_id_expected', failed[-1])


if __name__ == '__main__':
    unittest.main()
