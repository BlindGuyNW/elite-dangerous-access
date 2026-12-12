"""Invented Home memory and completed JSONL shapes; no game/process access."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from native.test_help_menu_probe import HelpMemory
from native.test_menu_discovery import record_fixture
from native.late_text_probe import read_late_text_batch
from native.menu_watch_probe import SavedReads, WatchReads
from native.home_discovery import (ARTIFACT_NAMES, BUILD_ID, FIELD_TYPES, HomeDiscoveryPacket, Limits,
                            discover_home, main, save_artifacts)


class HomeMemory(HelpMemory):
    def __init__(self, count=6):
        # The base supplies byte allocators and the invented M→root shell only.
        # All Home owners, catalogs, offsets and rows are newly constructed here.
        super().__init__(1)
        self.panel_t = self.make_traits('components.panels::Home', [('navigation', 3, 0x2c0)])
        self.nav_t = self.make_traits('core.components::VDataPane', [('_rendererContainer', 3, 0x2b0),
            ('_mostRecentlyFocusedChild', 3, 0x2c8), ('_isFocused', 5, 0x2a0), ('_isChildFocused', 5, 0x2a1)])
        self.box_t = self.make_traits('core.components::Box', [('_content', 3, 0x2d0),
            ('_mostRecentlyFocusedChild', 3, 0x2d8), ('_isFocused', 5, 0x2b0), ('_isChildFocused', 5, 0x2b1)])
        self.panel_info = self.attach(self.panel_d, self.panel_t)
        self.nav_info = self.attach(self.menu_d, self.nav_t)
        self.box_info = self.attach(self.renderer_d, self.box_t)
        self.rows_inner_d = self.node()
        self.rows_inner_info = self.attach(self.rows_inner_d, self.basic_t)
        self.link(self.panel_info, 0x2c0, self.nav_info)
        self.link(self.nav_info, 0x2b0, self.box_info)
        self.link(self.box_info, 0x2d0, self.rows_inner_info)
        self.pack(int(self.nav_info['as3'], 0) + 0x2a0, '<2B', 0, 1)
        self.pack(int(self.box_info['as3'], 0) + 0x2b0, '<2B', 0, 1)
        self.pack(int(self.nav_info['as3'], 0) + 0x2c8, '<Q', int(self.box_info['as3'], 0))
        self.set_children(self.renderer_d, [self.rows_inner_d])
        # Both Home row classes use different offsets, neither matching the game.
        self.row_offsets = []
        self.home_traits = []
        for name, start, skin_offset in (('components::GlowingHomeButtonLarge', 0x230, 0x280),
                                        ('components.itemRenderers::HomeButton', 0x250, 0x2a0)):
            offsets = {'_enabled': start + 1, '_focusable': start + 2, '_isFocused': start,
                       '_selectable': start + 3, '_toggled': start + 4, '_disabledState': start + 8}
            fields = [(key, 6 if kind == 'int32' else 5, offsets[key]) for key, kind in FIELD_TYPES.items()]
            fields.append(('_skin', 3, skin_offset))
            self.home_traits.append(self.make_traits(name, fields))
            self.row_offsets.append({**offsets, '_skin': skin_offset})
        self.home_skin_t = self.make_traits('skins::GlowingHomeButtonSkin', [('labelField', 3, 0x2c0)])
        self.rows, self.skins, self.label_instances, self.label_nodes, self.buffers, self.decorations = [], [], [], [], [], []
        self.values_offsets = []
        labels = ('Continue', 'Social', 'Game Extras', 'Options', 'Help and Info', 'Exit')
        for i in range(count):
            d, skin_d, padding, label_d, decoration = self.node(), self.node(), self.node(), self.node(kind='text'), self.node()
            which = min(i, 1)
            row, skin = self.attach(d, self.home_traits[which]), self.attach(skin_d, self.home_skin_t)
            label = self.attach(label_d, self.basic_t, text=True)
            offsets = self.row_offsets[which]
            self.link(row, offsets['_skin'], skin)
            self.link(skin, 0x2c0, label)
            for name, kind in FIELD_TYPES.items():
                value = 0 if name in ('_isFocused', '_toggled', '_disabledState') else 1
                self.pack(int(row['as3'], 0) + offsets[name], '<i' if kind == 'int32' else '<B', value)
            self.set_children(d, [skin_d])
            self.set_children(skin_d, [padding, decoration])
            self.set_children(padding, [label_d])
            self.pack(decoration, '<Q', self.module_base + 0xdeadbeef)
            self.buffers.append(self.set_text(label_d, labels[i] if i < len(labels) else f'Extra {i}'))
            self.rows.append(row)
            self.skins.append(skin)
            self.label_nodes.append(label_d)
            self.label_instances.append(label)
            self.decorations.append(decoration)
            self.values_offsets.append(offsets)
        self.set_children(self.rows_inner_d, [int(row['display'], 0) for row in self.rows])
        if count:
            self.set_home_focus(0)
        self.plan = None
        self.catalogs.clear()
        self.command_id, self.requests, self.counts = 0, [], {}

    def set_home_focus(self, index):
        for i, row in enumerate(self.rows):
            self.pack(int(row['as3'], 0) + self.values_offsets[i]['_isFocused'], '<B', int(i == index))
        self.pack(int(self.box_info['as3'], 0) + 0x2d8, '<Q', int(self.rows[index]['as3'], 0))

    def capture_home(self, **kwargs):
        return discover_home(self, activity=self.activity, game=self.game, session_id='fixture-home', **kwargs)

    def field_row(self, traits, name):
        import struct
        array, count = struct.unpack_from('<2Q', self.data, traits + 0x38)
        for index in range(count):
            row = array + index * 64
            node = struct.unpack_from('<Q', self.data, row)[0]
            pointer = struct.unpack_from('<Q', self.data, node)[0]
            size = struct.unpack_from('<I', self.data, node + 32)[0]
            if bytes(self.data[pointer:pointer + size]).decode('utf-8') == name:
                return row
        raise AssertionError(name)


class HomeDiscoveryTests(unittest.TestCase):
    def collect_home_text(self, memory, *, focused_text_only):
        limits = Limits(max_requests=3000, max_seconds=15)
        memory.begin(limits.max_requests, int(limits.max_seconds * 1000))
        io = WatchReads(memory, limits)
        io.pending_late_texts, io.pending_text_validators = [], []
        packet = HomeDiscoveryPacket(io, memory.module_base)
        result = packet.collect_current_chain(packet.menu.chain(memory.activity), defer_text=True,
                                              focused_text_only=focused_text_only)
        io.recheck()
        pending = io.pending_late_texts
        observations = read_late_text_batch([(graph, item) for graph, item, _, _ in pending], io=io)
        for (_, _, target, field), observation in zip(pending, observations, strict=True):
            target[field] = observation['text']
            target[field + '_state'] = 'observed_text_pending_native_end'
        for validate in io.pending_text_validators:
            validate()
        self.assertTrue(memory.end()['validated'])
        return result, packet.artifacts['home-summary.json']['controls']

    def test_focused_home_text_preserves_all_owned_rows_and_current_label(self):
        full, full_rows = self.collect_home_text(HomeMemory(), focused_text_only=False)
        memory = HomeMemory()
        focused, rows = self.collect_home_text(memory, focused_text_only=True)
        self.assertEqual(focused['focused_candidate']['label'], full['focused_candidate']['label'])
        self.assertEqual([row['values'] for row in rows], [row['values'] for row in full_rows])
        self.assertEqual([row['as3'] for row in rows], [row['as3'] for row in full_rows])
        self.assertEqual([row['label'] for row in rows], ['Continue'] + [None] * 5)
        self.assertTrue(all(buffer not in memory.counts for buffer in memory.buffers[1:]))

    def test_focused_home_text_still_rejects_a_second_focused_row(self):
        memory = HomeMemory()
        second = int(memory.rows[1]['as3'], 0)
        memory.pack(second + memory.values_offsets[1]['_isFocused'], '<B', 1)
        with self.assertRaisesRegex(ValueError, 'home_current_focus_chain_and_unique_row_disagree'):
            self.collect_home_text(memory, focused_text_only=True)

    def assert_unknown(self, result):
        self.assertFalse(result['complete'], result)
        self.assertIsNone(result['focused_candidate'])
        self.assertIsNone(result['focused_leaf_candidate'])
        for artifact in result['artifacts'].values():
            self.assertFalse(artifact['complete'])
            self.assertFalse(artifact['product_eligible'])
            self.assertIsNone(artifact['focused_candidate'])
            self.assertIsNone(artifact['focused_leaf_candidate'])

    def test_fresh_dynamic_metadata_direct_labels_and_separate_plan_contract(self):
        memory = HomeMemory()
        result = memory.capture_home()
        self.assertTrue(result['complete'], result.get('error'))
        self.assertEqual(result['status'], 'supported_home')
        self.assertEqual(result['plan_format'], 'home_direct_reference_plan')
        self.assertFalse(result['legacy_watch_plan_compatible'])
        self.assertEqual(result['focused_candidate']['label'], 'Continue')
        home = result['artifacts']['home-summary.json']
        self.assertEqual([row['label'] for row in home['controls']],
                         ['Continue', 'Social', 'Game Extras', 'Options', 'Help and Info', 'Exit'])
        self.assertEqual(home['controls'][0]['fields']['_isFocused']['offset'], '0x230')
        self.assertEqual(home['controls'][1]['fields']['_isFocused']['offset'], '0x250')
        self.assertLessEqual(result['request_count'], 3000)
        self.assertFalse(any(address in memory.decorations for address, *_ in memory.requests))
        for key in ('product_eligible', 'active_view_verified', 'modal_order_verified',
                    'atomic_snapshot', 'aba_excluded', 'logical_order_verified', 'controls_usable'):
            self.assertFalse(result[key], key)
        self.assertIsNone(result['generation'])

    def test_display_permutations_never_assign_logical_indices_and_focus_is_current_a_b_a(self):
        memory = HomeMemory()
        for order in ((5, 4, 3, 2, 1, 0), (2, 5, 1, 0, 4, 3)):
            memory.set_children(memory.rows_inner_d, [int(memory.rows[i]['display'], 0) for i in order])
            for index in (0, 4, 0):
                memory.set_home_focus(index)
                result = memory.capture_home()
                self.assertTrue(result['complete'], result.get('error'))
                selected = result['focused_candidate']
                self.assertEqual(selected['as3'], memory.rows[index]['as3'])
                self.assertEqual(selected['display_child_index'], order.index(index))
                self.assertIsNone(selected['index_zero_based'])
                self.assertIsNone(selected['position'])

    def test_current_count_not_fixed_to_six_and_unknown_row_class_is_rejected(self):
        for count in (1, 5, 7):
            memory = HomeMemory(count)
            result = memory.capture_home()
            self.assertTrue(result['complete'], result.get('error'))
            self.assertEqual(result['current_renderer_count'], count)
        memory = HomeMemory()
        memory.pack(memory.home_traits[1] + 0xe0, '<Q', memory.string('OtherButton'))
        self.assert_unknown(memory.capture_home())

    def test_complete_used_metadata_and_independent_current_memberships_are_exported(self):
        result = HomeMemory().capture_home()
        self.assertTrue(result['complete'], result.get('error'))
        catalog = result['artifacts']['catalogs.json']
        rows = {row['row_address']: row for c in catalog['catalogs'].values()
                for container in c['containers'] for row in container['slots']}
        names = {binding['name'] for binding in catalog['used_bindings']}
        self.assertTrue({'content', 'viewContainer', '_content', 'navigation', '_rendererContainer',
                         '_mostRecentlyFocusedChild', '_skin', 'labelField', *FIELD_TYPES} <= names)
        for binding in catalog['used_bindings']:
            self.assertEqual(binding['raw_hex'], rows[binding['row_address']]['raw_hex'])
            self.assertEqual(binding['name'], rows[binding['row_address']]['name'])
            self.assertTrue(binding['instances'])
        memberships = result['artifacts']['home-summary.json']['display_memberships']
        self.assertGreater(len(memberships), 20)
        for member in memberships:
            offset = int(member['child_slot'], 0) - int(member['parent_child_array'], 0)
            self.assertEqual(offset % 16, 0)
            self.assertLess(offset // 16, member['parent_child_count'])

    def test_current_focus_scope_leaf_and_rows_must_agree(self):
        for mode in ('nav_focus', 'box_focus', 'old_box', 'old_leaf', 'duplicate', 'none', 'tagged'):
            memory = HomeMemory()
            if mode == 'nav_focus':
                memory.pack(int(memory.nav_info['as3'], 0) + 0x2a1, '<B', 0)
            elif mode == 'box_focus':
                memory.pack(int(memory.box_info['as3'], 0) + 0x2b1, '<B', 0)
            elif mode == 'old_box':
                memory.pack(int(memory.nav_info['as3'], 0) + 0x2c8, '<Q', int(memory.rows_inner_info['as3'], 0))
            elif mode in ('old_leaf', 'tagged'):
                pointer = int(memory.rows[1 if mode == 'old_leaf' else 0]['as3'], 0)
                memory.pack(int(memory.box_info['as3'], 0) + 0x2d8, '<Q', pointer | (2 if mode == 'tagged' else 0))
            else:
                index = 1 if mode == 'duplicate' else 0
                memory.pack(int(memory.rows[index]['as3'], 0) + memory.values_offsets[index]['_isFocused'],
                            '<B', 1 if mode == 'duplicate' else 0)
            self.assert_unknown(memory.capture_home())

    def test_changed_view_parent_membership_skin_and_hidden_ancestor_are_rejected(self):
        for mode in ('view', 'parent', 'member', 'skin', 'label_bridge', 'hidden', 'closing', 'activity'):
            memory = HomeMemory()
            if mode == 'view':
                memory.set_children(memory.inner_d, [memory.node()])
            elif mode == 'parent':
                memory.pack(int(memory.rows[0]['display'], 0) + 0x38, '<Q', memory.menu_d)
            elif mode == 'member':
                memory.set_children(memory.root_padding, [memory.node()])
            elif mode == 'skin':
                memory.pack(int(memory.rows[0]['as3'], 0) + memory.values_offsets[0]['_skin'],
                            '<Q', int(memory.skins[1]['as3'], 0))
            elif mode == 'label_bridge':
                memory.pack(memory.label_nodes[0] + 0x148 + 24, '<Q', memory.label_nodes[1])
            elif mode == 'hidden':
                memory.pack(memory.root_padding + 0x6a, '<H', 0)
            elif mode == 'closing':
                memory.pack(int(memory.root_info['as3'], 0) + 0x189, '<B', 1)
            else:
                memory.pack(memory.activity, '<Q', memory.module_base + 0xdeadbeef)
            self.assert_unknown(memory.capture_home())

    def test_fresh_metadata_missing_ambiguous_wrong_kind_and_noncanonical_boolean_fail(self):
        for mode in ('missing', 'ambiguous', 'kind', 'boolean'):
            memory = HomeMemory()
            row = memory.field_row(memory.nav_t, '_rendererContainer')
            if mode == 'missing':
                memory.pack(row, '<Q', memory.string('unknownReference'))
            elif mode == 'ambiguous':
                other = memory.field_row(memory.nav_t, '_mostRecentlyFocusedChild')
                memory.data[other:other + 64] = memory.data[row:row + 64]
            elif mode == 'kind':
                memory.pack(row + 16, '<I', 6 << 6)
            else:
                memory.pack(int(memory.rows[2]['as3'], 0) + memory.values_offsets[2]['_selectable'], '<B', 2)
            self.assert_unknown(memory.capture_home())

    def test_current_label_recheck_native_end_and_final_deadline_discard_nested_candidates(self):
        for mode in ('text', 'binding', 'end', 'late'):
            memory = HomeMemory()
            if mode == 'end':
                memory.end_failure = True
            elif mode == 'late':
                original, clock = memory.end, [0.0]
                def late():
                    value = original()
                    clock[0] = 16.0
                    return value
                memory.end = late
                with patch('native.home_discovery.time.monotonic', side_effect=lambda: clock[0]):
                    result = memory.capture_home()
                self.assert_unknown(result)
                continue
            else:
                address = memory.buffers[0] if mode == 'text' else memory.field_row(memory.home_skin_t, 'labelField')
                def change(where, size, count):
                    if where == address and count == 2:
                        memory.data[where] ^= 1
                memory.on_read = change
            self.assert_unknown(memory.capture_home())

    def test_empty_duplicate_oversized_or_excessive_scope_are_bounded(self):
        for mode in ('empty', 'duplicate', 'count', 'nodes', 'requests'):
            memory, events = HomeMemory(), []
            if mode == 'empty':
                memory.set_children(memory.rows_inner_d, [])
            elif mode == 'duplicate':
                memory.set_children(memory.rows_inner_d, [int(memory.rows[0]['display'], 0)] * 2)
            elif mode == 'count':
                memory.pack(memory.rows_inner_d + 0xe0, '<Q', 33)
            limits = Limits(max_requests=64 if mode == 'requests' else 3000, max_seconds=15,
                            max_nodes=8 if mode == 'nodes' else 192)
            result = memory.capture_home(limits=limits, emit=events.append)
            self.assert_unknown(result)
            if mode == 'requests':
                failed = [event for event in events if event['event'] == 'failed']
                self.assertEqual(failed[-1]['error'], 'request_budget_exceeded')
                self.assertIn('request', failed[-1])
        for limits in (Limits(max_requests=3001, max_seconds=15), Limits(max_requests=3000, max_seconds=16)):
            with self.assertRaises(ValueError):
                HomeMemory().capture_home(limits=limits)

    def test_unsupported_help_view_completes_native_packet_but_no_home_candidate(self):
        memory = HomeMemory()
        memory.pack(memory.panel_t + 0xe0, '<Q', memory.string('HMenuPanel'))
        result = memory.capture_home()
        self.assert_unknown(result)
        self.assertEqual(result['status'], 'unsupported_view')
        self.assertTrue(result['native_packet_end']['validated'])

    def test_complete_single_folder_contains_valid_original_pending_stream_and_metadata(self):
        memory = HomeMemory()
        records = record_fixture(memory)
        result = memory.capture_home()
        self.assertTrue(result['complete'], result.get('error'))
        self.assertTrue(any(row['kind'] == 'native_pending_sample' for row in records))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            raw = output / 'reads.jsonl'
            raw.write_text(''.join(json.dumps(row) + '\n' for row in records), encoding='utf-8')
            (output / 'requests.jsonl').write_text('', encoding='utf-8')
            save_artifacts(output, result, {'scope': 'fixture'})
            parsed = SavedReads([json.loads(line) for line in raw.read_text().splitlines()], memory.game, BUILD_ID)
            self.assertEqual(parsed.get(memory.root, 8), bytes(memory.data[memory.root:memory.root + 8]))
            for name in ARTIFACT_NAMES:
                artifact = json.loads((output / name).read_text(encoding='utf-8'))
                self.assertTrue(artifact['complete'])
                self.assertEqual(artifact['raw_file'], 'reads.jsonl')
                self.assertFalse(artifact['legacy_watch_plan_compatible'])
            self.assertEqual(json.loads((output / 'home-summary.json').read_text())['focused_candidate']['label'], 'Continue')

    def test_failed_output_and_coordinator_after_failure_never_retain_candidates(self):
        memory = HomeMemory()
        result = memory.capture_home()
        self.assertTrue(result['complete'])
        result.update({'complete': False, 'status': 'failed', 'error': {'message': 'coordinator_changed'}})
        with tempfile.TemporaryDirectory() as directory:
            save_artifacts(Path(directory), result, {})
            self.assert_unknown(result)
            for name in ARTIFACT_NAMES:
                value = json.loads((Path(directory) / name).read_text())
                self.assertFalse(value['complete'])
                self.assertIsNone(value['focused_candidate'])
                self.assertIsNone(value['focused_leaf_candidate'])

    def test_cli_rejects_stale_coordinator_before_opening_any_collector(self):
        with tempfile.TemporaryDirectory() as directory:
            session = Path(directory)
            state = {'session_directory': str(session), 'session_id': 'fixture-home', 'launch_token': 'a' * 32,
                'build_id': BUILD_ID, 'game': HomeMemory().game,
                'runner': {'pid': 99, 'creation': 100, 'path': str(Path(__file__).resolve())}}
            with patch('native.home_discovery.require_current_state', side_effect=[(state, None, {}), ValueError('coordinator_stopped')]), \
                 patch('native.home_discovery.BatchWatchSession') as collector, patch('builtins.print'):
                code = main(['--state', str(session / 'state.json'), '--activity', '0x10000',
                             '--collector', str(session / 'collector.exe'), '--output', str(session / 'new')])
            self.assertEqual(code, 2)
            collector.assert_not_called()
            result = json.loads((session / 'new/summary.json').read_text())
            self.assertFalse(result['complete'])
            self.assertIsNone(result['focused_candidate'])

    def test_cli_final_coordinator_failure_clears_a_completed_native_candidate(self):
        memory = HomeMemory()
        memory.digest = 'f' * 64
        class FixtureContext:
            def __enter__(self):
                return memory
            def __exit__(self, *_):
                return False
        with tempfile.TemporaryDirectory() as directory:
            session = Path(directory)
            state = {'session_directory': str(session), 'session_id': 'fixture-home', 'launch_token': 'a' * 32,
                'build_id': BUILD_ID, 'game': memory.game,
                'runner': {'pid': 99, 'creation': 100, 'path': str(Path(__file__).resolve())}}
            with patch('native.home_discovery.require_current_state', side_effect=[
                    (state, None, {}), (state, None, {}), ValueError('coordinator_stopped_after_packet')]), \
                 patch('native.home_discovery.BatchWatchSession', return_value=FixtureContext()), patch('builtins.print'):
                code = main(['--state', str(session / 'state.json'), '--activity', hex(memory.activity),
                             '--collector', str(session / 'collector.exe'), '--output', str(session / 'new')])
            self.assertEqual(code, 2)
            for name in ('summary.json', *ARTIFACT_NAMES):
                value = json.loads((session / 'new' / name).read_text())
                self.assertTrue(value['native_packet_end']['validated'])
                self.assertFalse(value['complete'])
                self.assertIsNone(value['focused_candidate'])
                self.assertIsNone(value['focused_leaf_candidate'])


if __name__ == '__main__':
    unittest.main()
