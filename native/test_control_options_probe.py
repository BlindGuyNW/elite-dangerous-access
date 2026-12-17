"""Invented ControlOptions bytes only; no collector, game, input or NVDA.

The fixture borrows memory-building helpers, never process-running test cases.
Field offsets, text, heap addresses and renderer indices are invented here.
"""
from contextlib import contextmanager, redirect_stdout
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import native.control_options_probe as module
from native.control_options_probe import BUILD_ID, Limits, OWNER_VTABLE, SUBOBJECTS, probe_options
from native.test_current_menu_probe import MemoryFixture
from native.test_help_menu_probe import HelpMemory, VECTOR_OBJECT_VTABLE, VECTOR_STORAGE_VTABLE
from native.test_menu_watch_probe import WatchMemory


class OptionsMemory(MemoryFixture):
    begin, end = WatchMemory.begin, WatchMemory.end
    make_traits, attach, link = HelpMemory.make_traits, HelpMemory.attach, HelpMemory.link

    def __init__(self, *, leaf_class='frontend.components::ComboBoxItemRenderer', leaf_child_slot=False):
        super().__init__(labels=())
        self.names = {}
        self.game = {'pid': 417, 'creation': 863, 'path': str(Path(__file__).resolve())}
        self.build_id, self.packet_id, self.end_failure = BUILD_ID, None, False
        self.digest = 'fixture-not-an-executable'
        self.pack(self.activity, '<Q', self.module_base + OWNER_VTABLE)
        for offset, vt in SUBOBJECTS.items():
            self.pack(self.activity + offset, '<Q', self.module_base + vt)
        self.pack(self.stage, '<Q', self.module_base + 0x04ea1958)
        self.root_t = self.make_traits('OptionScreen2App', [('content', 3, 0x320),
            ('isOpen', 5, 0x315), ('isClosing', 5, 0x316)])
        self.scope_t = self.make_traits('fixture::SettingsScope', [('_isFocused', 5, 0x2a0),
            ('_isChildFocused', 5, 0x2a1), ('_mostRecentlyFocusedChild', 3, 0x2b8)])
        self.list_t = self.make_traits('frontend.components::OptionList', [('_isFocused', 5, 0x2c0),
            ('_isChildFocused', 5, 0x2c1), ('_enabled', 5, 0x2c2), ('_focusedIndex', 6, 0x2d4),
            ('_itemRendererContainer', 3, 0x300), ('_visibleItemRenderers', 3, 0x318)])
        fields = [('_isFocused', 5, 0x2e1), ('_enabled', 5, 0x2e2), ('_skin', 3, 0x2f8)]
        if leaf_child_slot:
            fields.append(('_isChildFocused', 5, 0x2e3))
        self.leaf_t = self.make_traits(leaf_class, fields)
        self.skin_t = self.make_traits('fixture::PaletteSkin', [('nativeTextField', 3, 0x338)])
        self.basic_t = self.make_traits('fixture::DisplayObject', [])
        self.root_info = self.attach(self.root, self.root_t)
        self.content_d, self.list_d, self.renderer_d = [self.node() for _ in range(3)]
        self.content = self.attach(self.content_d, self.scope_t)
        self.list_info = self.attach(self.list_d, self.list_t)
        self.renderer = self.attach(self.renderer_d, self.basic_t)
        self.link(self.root_info, 0x320, self.content)
        self.link(self.content, 0x2b8, self.list_info)
        self.link(self.list_info, 0x300, self.renderer)
        self.pack(self.s(self.root_info) + 0x315, '<2B', 1, 0)
        self.pack(self.s(self.content) + 0x2a0, '<2B', 0, 1)
        self.pack(self.s(self.list_info) + 0x2c0, '<3B', 0, 1, 1)
        self.set_children(self.root, [self.content_d])
        self.set_children(self.content_d, [self.list_d])
        self.set_children(self.list_d, [self.renderer_d])
        self.rows, self.leaves, self.skins, self.labels, self.buffers = [], [], [], [], []
        self.texts = ['Fixture palette alpha', 'Invented mapping \u03b2', 'Test choice seven']
        for index, text in enumerate(self.texts):
            row_d, leaf_d, skin_d, padding = [self.node() for _ in range(4)]
            text_d = self.node(kind='text')
            row = self.attach(row_d, self.scope_t)
            leaf = self.attach(leaf_d, self.leaf_t)
            skin = self.attach(skin_d, self.skin_t)
            label = self.attach(text_d, self.basic_t, text=True)
            self.link(row, 0x2b8, leaf)
            self.link(leaf, 0x2f8, skin)
            self.link(skin, 0x338, label)
            self.pack(self.s(row) + 0x2a0, '<2B', 0, int(index == 1))
            self.pack(self.s(leaf) + 0x2e1, '<2B', int(index == 1), 1)
            if leaf_child_slot:
                self.pack(self.s(leaf) + 0x2e3, '<B', 0)
            self.set_children(row_d, [leaf_d])
            self.set_children(leaf_d, [skin_d])
            self.set_children(skin_d, [padding])
            self.set_children(padding, [text_d])
            self.buffers.append(self.set_text(text_d, text))
            self.rows.append(row); self.leaves.append(leaf); self.skins.append(skin); self.labels.append(label)
        # Rendering order deliberately differs from the OptionList index.
        self.set_children(self.renderer_d, [int(row['display'], 0) for row in reversed(self.rows)])
        self.vector = self.alloc(0x78)
        self.pack(self.vector, '<Q', self.module_base + VECTOR_OBJECT_VTABLE)
        self.pack(self.vector + 0x40, '<Q', self.module_base + VECTOR_STORAGE_VTABLE)
        self.pack(self.s(self.list_info) + 0x318, '<Q', self.vector)
        self.vector_data = self.alloc(32 * len(self.rows))
        self.pack(self.vector + 0x58, '<3Q', self.vector_data, len(self.rows), len(self.rows))
        for index, row in enumerate(self.rows):
            self.pack(self.vector_data + index * 32, '<II3Q', 0xc, 0x47, 0, self.s(row), 0)
        self.set_index(1)
        self.command_id, self.requests, self.counts = 0, [], {}

    @staticmethod
    def s(item):
        return int(item['as3'], 0)

    def set_index(self, index):
        self.pack(self.s(self.list_info) + 0x2d4, '<i', index)
        for i, (row, leaf) in enumerate(zip(self.rows, self.leaves)):
            self.pack(self.s(row) + 0x2a1, '<B', int(i == index))
            self.pack(self.s(leaf) + 0x2e1, '<B', int(i == index))

    def capture(self, **kwargs):
        arguments = dict(activity=self.activity, game=self.game, session_id='invented-options',
                         path=('content',), follow_focus=True, tail=('_skin', 'nativeTextField'))
        arguments.update(kwargs)
        return probe_options(self, **arguments)


class ControlOptionsTests(unittest.TestCase):
    def assert_rejected(self, result, message=None):
        self.assertFalse(result['complete'], result)
        self.assertIsNone(result.get('focused_leaf_candidate'))
        self.assertFalse(result['product_eligible'])
        for key in ('chain', 'nodes', 'current', 'catalogs', 'focused_summary'):
            self.assertNotIn(key, result)
        if message:
            self.assertIn(message, result['error']['message'])

    def test_current_vector_focus_skin_and_utf16_label_share_one_packet(self):
        memory = OptionsMemory()
        result = memory.capture()
        self.assertTrue(result['complete'], result.get('error'))
        self.assertEqual(result['focused_leaf_candidate']['as3'], memory.leaves[1]['as3'])
        self.assertEqual(result['nodes'][-1]['text'], 'Invented mapping \u03b2')
        self.assertEqual(result['nodes'][-1]['via'], 'nativeTextField')
        vector = next(node['logical_renderer_vector'] for node in result['nodes'] if 'logical_renderer_vector' in node)
        self.assertEqual([item['display_child_index'] for item in vector['elements']], [2, 1, 0])
        self.assertTrue(result['packet_end']['validated'])
        self.assertFalse(result['product_eligible'])
        self.assertFalse(result['active_view_verified'])
        self.assertFalse(result['modal_order_verified'])
        self.assertFalse(result['atomic_snapshot'])
        self.assertEqual(result['object_lifetime'], 'unproven')
        self.assertTrue(all(address < len(memory.data) for address, *_ in memory.requests))

    def test_focus_and_text_are_read_again_across_a_b_a(self):
        memory = OptionsMemory()
        for index in (0, 2, 0):
            memory.set_index(index)
            result = memory.capture()
            self.assertTrue(result['complete'], result.get('error'))
            self.assertEqual(result['focused_leaf_candidate']['as3'], memory.leaves[index]['as3'])
            self.assertEqual(result['nodes'][-1]['text'], memory.texts[index])

    def test_each_owner_subobject_must_match_current_build(self):
        for offset in SUBOBJECTS:
            memory = OptionsMemory()
            memory.pack(memory.activity + offset, '<Q', memory.module_base + 0x7777)
            self.assert_rejected(memory.capture(), 'subobject_vtable_mismatch')
        memory = OptionsMemory()
        memory.pack(memory.activity, '<Q', memory.module_base + 0x7777)
        self.assert_rejected(memory.capture(), 'object_vtable_mismatch')

    def test_root_class_and_open_flags_are_required(self):
        for mode in ('class', 'closed', 'closing', 'noncanonical'):
            memory = OptionsMemory()
            if mode == 'class':
                memory.pack(memory.root_t + 0xe0, '<Q', memory.string('UnrelatedScreen'))
            else:
                memory.pack(memory.s(memory.root_info) + (0x316 if mode == 'closing' else 0x315),
                            '<B', {'closed': 0, 'closing': 1, 'noncanonical': 3}[mode])
            self.assert_rejected(memory.capture())

    def test_owner_and_movie_stage_backlinks_are_required(self):
        for slot in ('movie', 'root', 'resource', 'stage_type'):
            memory = OptionsMemory()
            address = {'movie': memory.script_root + 0x10, 'root': memory.root + 0x38,
                       'resource': memory.wrapper + 0x28, 'stage_type': memory.stage}[slot]
            memory.pack(address, '<Q', 0)
            self.assert_rejected(memory.capture())

    def test_parent_membership_hidden_skin_and_text_bridge_are_required(self):
        for mode in ('parent', 'membership', 'hidden', 'bridge', 'field_type'):
            memory = OptionsMemory()
            label = memory.labels[1]
            if mode == 'parent':
                memory.pack(int(label['display'], 0) + 0x38, '<Q', memory.root)
            elif mode == 'membership':
                memory.set_children(memory.content_d, [])
            elif mode == 'hidden':
                memory.pack(int(memory.skins[1]['display'], 0) + 0x6a, '<H', 0)
            elif mode == 'bridge':
                memory.pack(int(label['display'], 0) + 0x148, '<Q', memory.module_base + 0x7777)
            else:
                rows = struct.unpack_from('<Q', memory.data, memory.skin_t + 0x38)[0]
                memory.pack(rows + 16, '<I', 6 << 6)
            self.assert_rejected(memory.capture())

    def test_vector_type_flags_duplicate_and_display_mismatch_are_rejected(self):
        for mode in ('type', 'weak', 'null', 'duplicate', 'missing_display'):
            memory = OptionsMemory()
            if mode == 'type':
                memory.pack(memory.vector, '<Q', memory.module_base + 0x7777)
            elif mode == 'weak':
                memory.pack(memory.vector_data + 32, '<I', 0x20c)
            elif mode == 'null':
                memory.pack(memory.vector_data + 32 + 16, '<Q', 0)
            elif mode == 'duplicate':
                memory.pack(memory.vector_data + 32 + 16, '<Q', memory.s(memory.rows[0]))
            else:
                memory.set_children(memory.renderer_d, [int(row['display'], 0) for row in memory.rows[:2]])
            self.assert_rejected(memory.capture())

    def test_index_null_child_and_noncanonical_focus_are_rejected(self):
        for mode in ('negative', 'past_end', 'null_child', 'no_focus', 'bad_boolean'):
            memory = OptionsMemory()
            if mode in ('negative', 'past_end'):
                memory.pack(memory.s(memory.list_info) + 0x2d4, '<i', -1 if mode == 'negative' else 3)
            elif mode == 'null_child':
                memory.pack(memory.s(memory.rows[1]) + 0x2b8, '<Q', 0)
            else:
                memory.pack(memory.s(memory.leaves[1]) + 0x2e1, '<B', 0 if mode == 'no_focus' else 2)
            self.assert_rejected(memory.capture())

    def test_missing_child_focus_is_only_allowed_for_exact_observed_leaf_classes(self):
        for name in ('frontend.components::ComboBoxItemRenderer', 'frontend.components::MenuListButton',
                     'frontend.components::SliderItemRenderer'):
            with self.subTest(name=name):
                memory = OptionsMemory(leaf_class=name)
                result = memory.capture()
                self.assertTrue(result['complete'], result.get('error'))
                self.assertEqual(result['focused_leaf_candidate']['as3'], memory.leaves[1]['as3'])
                self.assertEqual(result['nodes'][-1]['text'], memory.texts[1])
                self.assertTrue(result['packet_end']['validated'])
                self.assertFalse(result['product_eligible'])
                self.assertFalse(result['active_view_verified'])
        for name in ('fixture::UnknownLeaf', 'fixture::MenuListButton',
                     'frontend.components::MenuListButtonExtra', 'frontend.components::menulistbutton'):
            with self.subTest(name=name):
                self.assert_rejected(OptionsMemory(leaf_class=name).capture(), 'focus_scope_unknown')
        explicit = OptionsMemory(leaf_class='fixture::ExplicitLeaf', leaf_child_slot=True)
        self.assertTrue(explicit.capture()['complete'])
        contradictory = OptionsMemory(leaf_child_slot=True)
        contradictory.pack(contradictory.s(contradictory.leaves[1]) + 0x2e3, '<B', 1)
        self.assert_rejected(contradictory.capture(), 'focus_scope_unknown')

    def test_menu_list_button_missing_child_slot_never_overrides_ambiguous_or_contradictory_metadata(self):
        for mode in ('child_true', 'child_unsupported', 'child_ambiguous', 'focus_ambiguous', 'no_focus', 'bad_focus'):
            with self.subTest(mode=mode):
                memory = OptionsMemory(leaf_class='frontend.components::MenuListButton')
                fields = [('_isFocused', 5, 0x2e1), ('_enabled', 5, 0x2e2), ('_skin', 3, 0x2f8)]
                if mode in ('child_true', 'child_ambiguous'):
                    fields.append(('_isChildFocused', 5, 0x2e3))
                if mode == 'child_ambiguous':
                    fields.append(('_isChildFocused', 5, 0x2e4))
                if mode == 'child_unsupported':
                    fields.append(('_isChildFocused', 3, 0x2e8))
                if mode == 'focus_ambiguous':
                    fields.append(('_isFocused', 5, 0x2e4))
                leaf = memory.s(memory.leaves[1])
                traits = memory.make_traits('frontend.components::MenuListButton', fields)
                memory.pack(leaf + 0x28, '<Q', traits)
                memory.pack(leaf + 0x2e3, '<2B', 1, 1)
                if mode in ('no_focus', 'bad_focus'):
                    memory.pack(leaf + 0x2e1, '<B', 0 if mode == 'no_focus' else 2)
                self.assert_rejected(memory.capture())

    def test_menu_list_button_candidate_requires_final_recheck_and_native_end(self):
        memory = OptionsMemory(leaf_class='frontend.components::MenuListButton')
        address = memory.s(memory.leaves[1]) + 0x2e1
        def change(where, size, count):
            if where == address and count == 2:
                memory.data[where] = 0
        memory.on_read = change
        self.assert_rejected(memory.capture(), 'packet_value_changed')
        memory = OptionsMemory(leaf_class='frontend.components::MenuListButton')
        memory.end_failure = True
        self.assert_rejected(memory.capture(), 'packet_mapping_changed')

    def test_duplicate_named_focus_metadata_is_not_a_unique_focus_proof(self):
        memory = OptionsMemory()
        ambiguous = memory.make_traits('frontend.components::ComboBoxItemRenderer', [
            ('_isFocused', 5, 0x2e1), ('_isFocused', 5, 0x2e4), ('_skin', 3, 0x2f8)])
        leaf = memory.s(memory.leaves[1])
        memory.pack(leaf + 0x28, '<Q', ambiguous)
        memory.pack(leaf + 0x2e4, '<B', 1)
        self.assert_rejected(memory.capture(), 'focus_scope_unknown')

    def test_focus_cycle_or_non_descendant_reference_cannot_escape_scope(self):
        memory = OptionsMemory()
        memory.pack(memory.s(memory.rows[1]) + 0x2b8, '<Q', memory.s(memory.content))
        self.assert_rejected(memory.capture())
        memory = OptionsMemory()
        memory.pack(memory.s(memory.content) + 0x2b8, '<Q', memory.s(memory.content))
        self.assert_rejected(memory.capture(), 'focus_cycle')

    def test_used_focus_label_and_binding_changes_fail_final_recheck(self):
        for mode in ('focus', 'text', 'binding'):
            memory = OptionsMemory()
            if mode == 'focus':
                address = memory.s(memory.leaves[1]) + 0x2e1
            elif mode == 'text':
                address = memory.buffers[1]
            else:
                address = struct.unpack_from('<Q', memory.data, memory.skin_t + 0x38)[0]
            def change(where, size, count):
                if where == address and count == 2:
                    memory.data[where] ^= 1
            memory.on_read = change
            self.assert_rejected(memory.capture())

    def test_native_end_failure_and_late_end_discard_all_candidates(self):
        memory = OptionsMemory()
        memory.end_failure = True
        self.assert_rejected(memory.capture(), 'packet_mapping_changed')
        memory = OptionsMemory()
        clock, original = [0.0], memory.end
        def late():
            result = original(); clock[0] = 16.0; return result
        memory.end = late
        with patch.object(module.time, 'monotonic', side_effect=lambda: clock[0]):
            self.assert_rejected(memory.capture(), 'packet_deadline')

    def test_final_owner_change_after_recheck_is_rejected(self):
        memory = OptionsMemory()
        original, count = memory.object_fields, [0]
        def mutate(address, vt, fields):
            if address == memory.activity:
                count[0] += 1
                if count[0] == 3:
                    memory.pack(memory.activity + 0x79, '<B', 0)
            return original(address, vt, fields)
        memory.object_fields = mutate
        self.assert_rejected(memory.capture(), 'packet_object_changed')
        self.assertEqual(count[0], 3)

    def test_wrong_process_build_and_excessive_path_limits_are_rejected(self):
        memory = OptionsMemory()
        self.assert_rejected(memory.capture(game={**memory.game, 'creation': 999}), 'identity_or_build_mismatch')
        memory = OptionsMemory(); memory.build_id = 'different'
        self.assert_rejected(memory.capture(), 'identity_or_build_mismatch')
        with self.assertRaisesRegex(ValueError, 'limits_exceed_contract'):
            OptionsMemory().capture(path=['content'] * 17)
        with self.assertRaisesRegex(ValueError, 'limits_exceed_contract'):
            OptionsMemory().capture(limits=Limits(max_requests=8001, max_seconds=15))
        self.assert_rejected(OptionsMemory().capture(limits=Limits(max_requests=64, max_seconds=15)))

    def test_owner_flag_is_raw_evidence_not_activation_proof(self):
        memory = OptionsMemory()
        memory.pack(memory.activity + 0x79, '<B', 0)
        result = memory.capture()
        self.assertTrue(result['complete'], result.get('error'))
        self.assertEqual(result['chain']['owner_flag_79_raw'], '00')
        self.assertFalse(result['active_view_verified'])
        self.assertFalse(result['product_eligible'])

    def test_summary_requires_the_unmodified_current_focus_path(self):
        for changes in ({'path': ()}, {'follow_focus': False}, {'tail': ('_skin',)}):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, 'summary_requires'):
                OptionsMemory().capture(**{'focused_summary': True, 'tail': (), **changes})

    def test_invalidation_discards_focused_summary_and_keeps_request_metadata(self):
        value = {'complete': True, 'focused_leaf_candidate': 'old', 'focused_summary': {'label': 'old'},
                 'chain': {}, 'nodes': [], 'current': {}, 'catalogs': {}, 'path': ['content'],
                 'follow_focus': True, 'tail': [], 'focused_summary_requested': True,
                 'product_eligible': False}
        module.invalidate(value)
        self.assert_rejected(value)
        self.assertEqual(value['path'], ['content'])
        self.assertIs(value['follow_focus'], True)
        self.assertEqual(value['tail'], [])

    def test_cli_late_coordinator_change_invalidates_successful_inner_packet(self):
        memory = OptionsMemory()
        state = {'session_id': 'fixture-owned', 'launch_token': 'a' * 32, 'build_id': BUILD_ID,
                 'runner': {'pid': 400, 'creation': 500, 'path': str(Path(__file__).resolve().with_name('invented-runner.exe'))},
                 'game': memory.game}
        changed = {**state, 'launch_token': 'b' * 32}
        calls = [(state, b'fixture', {}), (state, b'fixture', {}), (changed, b'changed', {})]
        @contextmanager
        def fake_collector(*args, **kwargs):
            yield memory
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'result'
            with patch.object(module, 'require_current_state', side_effect=calls), \
                 patch.object(module, 'BatchWatchSession', side_effect=fake_collector) as collector, \
                 redirect_stdout(io.StringIO()):
                code = module.main(['--state', 'unused-state.json', '--owner', hex(memory.activity),
                    '--collector', 'never-started.exe', '--output', str(output), '--path', 'content',
                    '--follow-focus', '--tail', '_skin', '--tail', 'nativeTextField'])
            self.assertEqual(code, 2)
            collector.assert_called_once()
            saved = json.loads((output / 'summary.json').read_text('utf-8'))
            self.assert_rejected(saved, 'coordinator_changed_during_read')


if __name__ == '__main__':
    unittest.main()
