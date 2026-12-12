"""Current named-binding byte fixtures only; no process or output transport."""
import copy
import struct
from types import SimpleNamespace
import unittest

from native.test_control_options_probe import OptionsMemory
from native.control_options_probe import ControlOptionsPacket
from native.control_options_semantics import (
    BINDING_BUTTON, COMBO, OPTION_ROW, SLIDER, read_focused_control,
)
from native.control_options_semantics import _join_checked_paths
from native.current_menu_probe import Limits
from native.menu_watch_probe import WatchReads
from elite_access.native_client import NativeReadError


class SemanticMemory(OptionsMemory):
    """Three invented rows with metadata offsets unrelated to game captures."""
    def __init__(self):
        super().__init__()
        self.row_t = self.make_traits(OPTION_ROW, [('_isFocused', 5, 0x280),
            ('_isChildFocused', 5, 0x281), ('_enabled', 5, 0x282), ('_focusable', 5, 0x283),
            ('_mostRecentlyFocusedChild', 3, 0x290), ('_skin', 3, 0x298)])
        leaf_fields = [('_isFocused', 5, 0x2b0), ('_enabled', 5, 0x2b1),
                       ('_selectable', 5, 0x2b2), ('_focusable', 5, 0x2b3), ('_skin', 3, 0x2c8)]
        self.combo_t = self.make_traits(COMBO, leaf_fields)
        self.button_t = self.make_traits(BINDING_BUTTON, leaf_fields)
        self.caption_skin_t = self.make_traits('frontend.skins::AbstractOptionItemSkin', [('label', 3, 0x320)])
        self.label_t = self.make_traits('core.components::Label', [('_skin', 3, 0x348)])
        self.area_skin_t = self.make_traits('elite.skins::TextAreaSkin', [('textField', 3, 0x368)])
        self.combo_skin_t = self.make_traits('frontend.skins::OptionComboBoxSkin', [('labelField', 3, 0x328)])
        self.button_skin_t = self.make_traits('frontend.skins::MenuListButtonSkin',
                                           [('labelField', 3, 0x330), ('bindingIconField', 3, 0x348)])
        self.captions = ['Invented palette', 'Sample navigation group', 'Move the test marker']
        self.caption_skins, self.caption_labels, self.area_skins = [], [], []
        self.caption_texts, self.caption_buffers = [], []
        for index, row in enumerate(self.rows):
            self.set_traits(row, self.row_t)
            self.pack(self.s(row) + 0x280, '<4B', 0, 0, 1, 1)
            skin_d, label_d, area_d, text_d = self.node(), self.node(), self.node(), self.node(kind='text')
            skin = self.attach(skin_d, self.caption_skin_t)
            label = self.attach(label_d, self.label_t)
            area = self.attach(area_d, self.area_skin_t)
            text = self.attach(text_d, self.basic_t, text=True)
            self.link(row, 0x298, skin)
            self.link(skin, 0x320, label)
            self.link(label, 0x348, area)
            self.link(area, 0x368, text)
            self.set_children(skin_d, [label_d])
            self.set_children(label_d, [area_d])
            self.set_children(area_d, [text_d])
            self.caption_buffers.append(self.set_text(text_d, self.captions[index]))
            self.caption_skins.append(skin); self.caption_labels.append(label)
            self.area_skins.append(area); self.caption_texts.append(text)
            if index == 1:
                self.set_children(int(row['display'], 0), [skin_d])
                continue
            leaf = self.leaves[index]
            self.set_traits(leaf, self.combo_t if index == 0 else self.button_t)
            self.pack(self.s(leaf) + 0x2b0, '<4B', 0, 1, 1, 1)
            self.link(row, 0x290, leaf)
            self.link(leaf, 0x2c8, self.skins[index])
            self.set_traits(self.skins[index], self.combo_skin_t if index == 0 else self.button_skin_t)
            self.link(self.skins[index], 0x328 if index == 0 else 0x348, self.labels[index])
            self.buffers[index] = self.set_text(int(self.labels[index]['display'], 0),
                                               'Copper & Ivory' if index == 0 else '[K]')
            self.set_children(int(row['display'], 0), [skin_d, int(leaf['display'], 0)])
        self.decoy_d = self.node(kind='text')
        self.decoy = self.attach(self.decoy_d, self.basic_t, text=True)
        self.decoy_buffer = self.set_text(self.decoy_d, '')
        self.link(self.skins[2], 0x330, self.decoy)
        skin_d = int(self.skins[2]['display'], 0)
        self.set_children(skin_d, [int(self.labels[2]['display'], 0), self.decoy_d])
        scope_fields = [('_isFocused', 5, 0x2a0), ('_isChildFocused', 5, 0x2a1),
                        ('_mostRecentlyFocusedChild', 3, 0x2b8)]
        self.squeeze_t = self.make_traits('core.components::HSqueezePane',
            scope_fields + [('_rendererContainer', 3, 0x338)])
        self.box_t = self.make_traits('core.components::Box',
            scope_fields + [('_content', 3, 0x358)])
        squeeze_d, box_d, content_d, peer_d = [self.node() for _ in range(4)]
        self.squeeze = self.attach(squeeze_d, self.squeeze_t)
        self.binding_box = self.attach(box_d, self.box_t)
        self.binding_content = self.attach(content_d, self.basic_t)
        self.binding_peer = self.attach(peer_d, self.button_t)
        for item in (self.squeeze, self.binding_box):
            self.pack(self.s(item) + 0x2a0, '<2B', 0, 1)
        self.pack(self.s(self.binding_peer) + 0x2b0, '<4B', 0, 1, 1, 1)
        self.link(self.rows[2], 0x290, self.squeeze)
        self.link(self.squeeze, 0x2b8, self.binding_box)
        self.link(self.squeeze, 0x338, self.binding_box)
        self.link(self.binding_box, 0x2b8, self.leaves[2])
        self.link(self.binding_box, 0x358, self.binding_content)
        self.set_children(int(self.rows[2]['display'], 0),
                          [int(self.caption_skins[2]['display'], 0), squeeze_d])
        self.set_children(squeeze_d, [box_d])
        self.set_children(box_d, [content_d])
        self.set_children(content_d, [int(self.leaves[2]['display'], 0), peer_d])
        self.select(0)
        self.command_id, self.requests, self.counts = 0, [], {}

    def set_traits(self, item, traits):
        self.pack(self.s(item) + 0x28, '<Q', traits)
        item['traits'] = hex(traits)

    def select(self, index):
        self.pack(self.s(self.list_info) + 0x2d4, '<i', index)
        for i, row in enumerate(self.rows):
            self.pack(self.s(row) + 0x280, '<2B', int(i == index == 1), int(i == index and i != 1))
            if i != 1:
                self.pack(self.s(self.leaves[i]) + 0x2b0, '<B', int(i == index))

    def extend_parent_link(self, parent, child, count):
        array, size = struct.unpack_from('<2Q', self.data, parent + 0xd8)
        children = [struct.unpack_from('<Q', self.data, array + index * 16)[0] for index in range(size)]
        self.assert_child_once = children.count(child)
        assert self.assert_child_once == 1
        padding = [self.node() for _ in range(count)]
        self.set_children(parent, [padding[0] if address == child else address for address in children])
        for index, node in enumerate(padding):
            self.set_children(node, [padding[index + 1] if index + 1 < len(padding) else child])

    def gather(self, *, after_collect=None, after_summary=None):
        limits = Limits(max_requests=8000, max_seconds=15)
        self.begin(limits.max_requests, 15000)
        io = WatchReads(self, limits, lambda record: None)
        packet = ControlOptionsPacket(io, self.module_base)
        collected = packet.collect_path(self.activity, ['content'], follow_focus=True)
        if after_collect:
            after_collect(packet, collected)
        summary = read_focused_control(packet, collected)
        if after_summary:
            after_summary(packet, collected, summary)
        # This fixture deliberately models the outer caller's mandatory gates.
        # read_focused_control itself cannot certify these future operations.
        io.recheck()
        if packet.menu.chain(self.activity) != collected['chain']:
            raise ValueError('fixture_final_owner_changed')
        end = self.end()
        if end.get('validated') is not True:
            raise ValueError('fixture_native_end_not_validated')
        return summary, packet, collected


class ControlOptionsSemanticTests(unittest.TestCase):
    def test_current_slider_caption_and_focus_do_not_reuse_a_choice_display_value(self):
        memory = SemanticMemory()
        slider_traits = memory.make_traits(SLIDER, [('_isFocused', 5, 0x2b0), ('_enabled', 5, 0x2b1),
            ('_selectable', 5, 0x2b2), ('_focusable', 5, 0x2b3), ('_skin', 3, 0x2c8)])
        memory.set_traits(memory.leaves[0], slider_traits)
        result, _, _ = memory.gather()
        self.assertEqual(result['native_class'], SLIDER)
        self.assertEqual(result['role_candidate'], 'slider')
        self.assertEqual(result['label'], 'Invented palette')
        self.assertIs(result['focused'], True)
        self.assertIsNone(result['value'])
        self.assertEqual(result['value_state'], 'unknown')
        self.assertIsNone(result['value_source'])
        self.assertFalse(result['product_eligible'])

    def test_long_root_path_joins_checked_segments_without_relaxing_each_depth_limit(self):
        memory = SemanticMemory()
        memory.extend_parent_link(memory.root, memory.content_d, 11)
        memory.extend_parent_link(int(memory.rows[0]['display'], 0), int(memory.leaves[0]['display'], 0), 12)
        result, packet, _ = memory.gather()
        full_path = result['value_source']['display_path_to_root']
        self.assertGreater(len(full_path), packet.io.limits.max_depth)
        self.assertEqual(len(full_path), len(set(full_path)))
        self.assertEqual(full_path[0], memory.labels[0]['display'])
        self.assertEqual(full_path[-1], hex(memory.root))
        self.assertIn(memory.rows[0]['display'], full_path)
        self.assertIn(memory.leaves[0]['display'], full_path)
        self.assertEqual(result['value'], 'Copper & Ivory')
        self.assertEqual(result['value_source']['parent_path_validation'],
                         'joined_checked_parent_membership_segments')
        # The existing per-segment parent budget remains a hard limit.
        memory = SemanticMemory()
        memory.extend_parent_link(int(memory.rows[0]['display'], 0), int(memory.leaves[0]['display'], 0), 25)
        with self.assertRaisesRegex(ValueError, 'display_parent_cycle_or_depth_exceeded'):
            memory.gather()

    def test_composed_parent_path_rejects_cycles_changed_junctions_and_hidden_nodes(self):
        packet = SimpleNamespace(io=SimpleNamespace(limits=SimpleNamespace(max_nodes=8)))
        def node(address, parent, visible=True):
            return {'address': address, 'parent': parent, 'vtable_rva': 7,
                    'own_visible': visible, 'bridge_index': 2}
        a, b, c, root = node(10, 20), node(20, 30), node(30, 40), node(40, 0)
        self.assertEqual(_join_checked_paths(packet, [a, b], [b, c, root]), [a, b, c, root])
        cases = [([a, b], [b, node(30, 10), node(10, 40), root]),
                 ([a, b], [node(20, 99), c, root]),
                 ([a, b], [b, node(30, 40, False), root]),
                 ([a, b], [b, node(30, 99), root]),
                 ([a, b], [c, root])]
        for lower, upper in cases:
            with self.subTest(lower=lower, upper=upper), self.assertRaises(ValueError):
                _join_checked_paths(packet, lower, upper)

    def test_composed_path_also_keeps_the_packet_total_node_budget(self):
        packet = SimpleNamespace(io=SimpleNamespace(limits=SimpleNamespace(max_nodes=3)))
        def node(address, parent):
            return {'address': address, 'parent': parent, 'vtable_rva': 7,
                    'own_visible': True, 'bridge_index': 2}
        a, b, c, root = node(10, 20), node(20, 30), node(30, 40), node(40, 0)
        with self.assertRaisesRegex(ValueError, 'joined_parent_path_node_budget_exceeded'):
            _join_checked_paths(packet, [a, b], [b, c, root])

    def test_three_classes_join_current_caption_value_and_logical_position(self):
        memory = SemanticMemory()
        for index, role, value in ((0, 'choice', 'Copper & Ivory'),
                                   (1, 'group', None), (2, 'key_binding', '[K]')):
            memory.select(index)
            result, _, _ = memory.gather()
            self.assertEqual((result['label'], result['role_candidate'], result['value']),
                             (memory.captions[index], role, value))
            self.assertEqual((result['index_zero_based'], result['position'], result['count']),
                             (index, index + 1, 3))
            self.assertEqual(result['logical_renderer_vector']['elements'][index]['display_child_index'], 2 - index)
            self.assertTrue(result['focused'])
            self.assertTrue(result['enabled'])
            self.assertIs(result['selectable'], None if index == 1 else True)
            self.assertIsNone(result['expanded'])
            self.assertEqual(result['expanded_state'], 'unknown')
            self.assertEqual(result['status'], 'pending_packet_validation')
            for key in ('product_eligible', 'active_view_verified', 'modal_order_verified',
                        'controls_usable', 'atomic_snapshot', 'aba_excluded'):
                self.assertFalse(result[key])
            for key in ('caller_native_end_required', 'caller_dependency_recheck_required',
                        'caller_owner_recheck_required', 'caller_coordinator_recheck_required'):
                self.assertTrue(result[key])

    def test_aba_uses_current_row_text_instead_of_prior_leaf_or_display_order(self):
        memory = SemanticMemory()
        for index in (2, 0, 2):
            memory.select(index)
            value = '[Q]' if index == 2 else 'Indigo setting'
            memory.set_text(int(memory.labels[index]['display'], 0), value)
            result, _, _ = memory.gather()
            self.assertEqual(result['label'], memory.captions[index])
            self.assertEqual(result['value'], value)

    def test_binding_uses_binding_icon_field_and_never_empty_or_decoy_label_field(self):
        memory = SemanticMemory(); memory.select(2)
        memory.decoy_buffer = memory.set_text(memory.decoy_d, 'Unrelated caption')
        result, _, _ = memory.gather()
        self.assertEqual(result['value'], '[K]')
        self.assertEqual(result['value_source']['named_path'][-1]['via'], 'bindingIconField')
        self.assertFalse(any(address <= memory.decoy_buffer < address + size
                             for address, size, *_ in memory.requests))

    def test_binding_scope_checks_all_current_peers_without_assigning_slot_order(self):
        memory = SemanticMemory(); memory.select(2)
        memory.set_children(int(memory.binding_content['display'], 0),
                            [int(memory.binding_peer['display'], 0), int(memory.leaves[2]['display'], 0)])
        result, _, _ = memory.gather()
        scope = result['binding_focus_scope']
        self.assertEqual([peer['fields']['_isFocused']['value'] for peer in scope['buttons']], [False, True])
        self.assertEqual(scope['focused_as3'], memory.leaves[2]['as3'])
        self.assertTrue(scope['unique_local_focus_verified'])
        self.assertFalse(scope['slot_order_verified'])
        self.assertFalse(scope['global_focus_verified'])
        self.assertIsNone(scope['primary_or_secondary'])

    def test_two_focused_binding_buttons_in_same_current_row_are_rejected(self):
        memory = SemanticMemory(); memory.select(2)
        memory.pack(memory.s(memory.binding_peer) + 0x2b0, '<B', 1)
        with self.assertRaisesRegex(ValueError, 'binding_renderer_unique_focus_disagrees'):
            memory.gather()

    def test_original_direct_row_two_focus_reproduction_is_rejected(self):
        memory = SemanticMemory(); memory.select(2)
        memory.link(memory.rows[2], 0x290, memory.leaves[2])
        memory.pack(memory.s(memory.binding_peer) + 0x2b0, '<B', 1)
        memory.set_children(int(memory.rows[2]['display'], 0), [
            int(memory.caption_skins[2]['display'], 0), int(memory.leaves[2]['display'], 0),
            int(memory.binding_peer['display'], 0)])
        with self.assertRaisesRegex(ValueError, 'binding_renderer_scope_unsupported'):
            memory.gather()

    def test_probe_discards_summary_on_peer_contradiction_or_packet_end_failure(self):
        from native.control_options_probe import probe_options
        for failure in ('two_focus', 'end'):
            memory = SemanticMemory(); memory.select(2)
            if failure == 'two_focus':
                memory.pack(memory.s(memory.binding_peer) + 0x2b0, '<B', 1)
            else:
                memory.end_failure = True
            result = probe_options(memory, activity=memory.activity, game=memory.game,
                session_id='pure-fixture', path=['content'], follow_focus=True, focused_summary=True)
            with self.subTest(failure=failure):
                self.assertFalse(result['complete'])
                self.assertIsNone(result['focused_leaf_candidate'])
                self.assertNotIn('focused_summary', result)
                self.assertFalse(result['product_eligible'])

    def test_unknown_hidden_or_unfocused_peer_metadata_is_not_skipped(self):
        for kind in ('class', 'hidden', 'parent', 'indirect_parent', 'noncanonical', 'missing_focus', 'ambiguous_focus', 'child_focus'):
            memory = SemanticMemory(); memory.select(2)
            if kind == 'class':
                memory.set_traits(memory.binding_peer, memory.basic_t)
            elif kind == 'hidden':
                memory.pack(int(memory.binding_peer['display'], 0) + 0x6a, '<H', 0)
            elif kind == 'parent':
                memory.pack(int(memory.binding_peer['display'], 0) + 0x38, '<Q', memory.root)
            elif kind == 'indirect_parent':
                middle = memory.node()
                memory.set_children(middle, [int(memory.binding_peer['display'], 0)])
                memory.pack(middle + 0x38, '<Q', int(memory.binding_content['display'], 0))
            elif kind == 'noncanonical':
                memory.pack(memory.s(memory.binding_peer) + 0x2b0, '<B', 2)
            else:
                fields = [] if kind == 'missing_focus' else [('_isFocused', 5, 0x2b0)]
                if kind == 'ambiguous_focus':
                    fields.append(('_isFocused', 5, 0x2b4))
                if kind == 'child_focus':
                    fields.append(('_isChildFocused', 5, 0x2b4))
                    memory.pack(memory.s(memory.binding_peer) + 0x2b4, '<B', 1)
                memory.set_traits(memory.binding_peer, memory.make_traits(BINDING_BUTTON, fields))
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                memory.gather()

    def test_binding_scope_requires_named_current_renderer_and_complete_membership(self):
        for kind in ('renderer', 'content', 'self_content', 'duplicate', 'empty', 'too_many', 'unsupported_route'):
            memory = SemanticMemory(); memory.select(2)
            content_d = int(memory.binding_content['display'], 0)
            if kind == 'renderer':
                memory.link(memory.squeeze, 0x338, memory.rows[0])
            elif kind == 'content':
                memory.link(memory.binding_box, 0x358, memory.renderer)
            elif kind == 'self_content':
                memory.link(memory.binding_box, 0x358, memory.binding_box)
            elif kind == 'duplicate':
                memory.set_children(content_d, [int(memory.leaves[2]['display'], 0)] * 2)
            elif kind == 'empty':
                memory.set_children(content_d, [])
            elif kind == 'too_many':
                memory.set_children(content_d, [int(memory.leaves[2]['display'], 0)] + [memory.node() for _ in range(16)])
            else:
                memory.link(memory.rows[2], 0x290, memory.leaves[2])
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                memory.gather()

    def test_final_binding_peer_changes_discard_pending_summary(self):
        for kind in ('focus', 'traits', 'membership', 'renderer_owner', 'end'):
            memory = SemanticMemory(); memory.select(2)
            def change(packet, collected, summary):
                if kind == 'end':
                    memory.end_failure = True
                    return
                address = {'focus': memory.s(memory.binding_peer) + 0x2b0,
                           'traits': memory.s(memory.binding_peer) + 0x28,
                           'membership': int(memory.binding_content['display'], 0) + 0xd8,
                           'renderer_owner': memory.s(memory.squeeze) + 0x338}[kind]
                memory.data[address] ^= 1
            with self.subTest(kind=kind), self.assertRaises((ValueError, NativeReadError)):
                memory.gather(after_summary=change)

    def test_empty_binding_text_is_observed_empty_never_guessed_unbound_or_substituted(self):
        memory = SemanticMemory(); memory.select(2)
        memory.set_text(int(memory.labels[2]['display'], 0), '')
        memory.set_text(memory.decoy_d, 'Not the binding')
        result, _, _ = memory.gather()
        self.assertEqual(result['value'], '')
        self.assertEqual(result['value_state'], 'observed_empty_text')

    def test_group_only_uses_own_row_caption_and_keeps_value_and_expansion_unknown(self):
        memory = SemanticMemory(); memory.select(1)
        result, _, _ = memory.gather()
        self.assertEqual(result['row']['as3'], result['leaf']['as3'])
        self.assertIsNone(result['value_source'])
        self.assertIsNone(result['value'])
        self.assertEqual(result['value_state'], 'unknown')
        self.assertIsNone(result['selectable'])
        self.assertEqual(result['fields']['_selectable']['reason'], 'metadata_field_absent')

    def test_enabled_and_selectable_are_distinct_native_values(self):
        memory = SemanticMemory()
        memory.pack(memory.s(memory.leaves[0]) + 0x2b1, '<2B', 0, 1)
        result, _, _ = memory.gather()
        self.assertFalse(result['enabled']); self.assertTrue(result['selectable'])
        memory = SemanticMemory()
        memory.pack(memory.s(memory.leaves[0]) + 0x2b1, '<2B', 1, 0)
        result, _, _ = memory.gather()
        self.assertTrue(result['enabled']); self.assertFalse(result['selectable'])

    def test_current_packet_registry_and_identity_are_required(self):
        for kind in ('absent', 'traits', 'display'):
            memory = SemanticMemory()
            def change(packet, collected):
                s = memory.s(memory.leaves[0])
                if kind == 'absent':
                    packet.instances.pop(s)
                else:
                    packet.instances[s] = {**packet.instances[s], kind: memory.s(memory.rows[1])}
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, 'instance_not_from_current_packet'):
                memory.gather(after_collect=change)

    def test_tail_snapshot_cannot_be_reinterpreted_as_a_current_focus_collection(self):
        memory = SemanticMemory()
        def change(packet, collected):
            collected['current'] = dict(collected['nodes'][0])
        with self.assertRaisesRegex(ValueError, 'current_is_not_focus_leaf'):
            memory.gather(after_collect=change)

    def test_unique_row_focus_cannot_disagree_with_current_list_index(self):
        for mode in ('extra_child_focus', 'extra_own_focus', 'both'):
            memory = SemanticMemory()
            if mode == 'extra_child_focus':
                memory.pack(memory.s(memory.rows[2]) + 0x281, '<B', 1)
            elif mode == 'extra_own_focus':
                memory.pack(memory.s(memory.rows[1]) + 0x280, '<B', 1)
            else:
                memory.pack(memory.s(memory.rows[0]) + 0x280, '<B', 1)
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                memory.gather()

    def test_vector_row_duplicate_or_foreign_display_membership_is_rejected(self):
        memory = SemanticMemory()
        memory.pack(memory.vector_data + 32 + 16, '<Q', memory.s(memory.rows[0]))
        with self.assertRaisesRegex(ValueError, 'duplicate_instance'):
            memory.gather()
        memory = SemanticMemory()
        memory.set_children(memory.renderer_d, [int(row['display'], 0) for row in memory.rows[1:]])
        with self.assertRaises(ValueError):
            memory.gather()

    def test_current_row_class_is_exact_even_for_nonfocused_rows(self):
        memory = SemanticMemory()
        other = memory.make_traits('fixture::OtherRow', [('_isFocused', 5, 0x280), ('_isChildFocused', 5, 0x281)])
        memory.set_traits(memory.rows[2], other)
        with self.assertRaisesRegex(ValueError, 'current_class_not_expected_help_type'):
            memory.gather()

    def test_caption_owner_classes_and_ancestors_are_all_required(self):
        for kind in ('row_skin', 'label', 'text_area', 'hidden', 'parent'):
            memory = SemanticMemory()
            if kind in ('row_skin', 'label', 'text_area'):
                traits = {'row_skin': memory.caption_skin_t, 'label': memory.label_t,
                          'text_area': memory.area_skin_t}[kind]
                memory.pack(traits + 0xe0, '<Q', memory.string('UnverifiedSkin'))
            elif kind == 'hidden':
                memory.pack(int(memory.area_skins[0]['display'], 0) + 0x6a, '<H', 0)
            else:
                memory.pack(int(memory.caption_texts[0]['display'], 0) + 0x38, '<Q', memory.root)
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                memory.gather()

    def test_empty_or_embedded_nul_caption_is_not_a_usable_row_label(self):
        for text in ('', '   ', 'Name\0other'):
            memory = SemanticMemory()
            memory.set_text(int(memory.caption_texts[0]['display'], 0), text)
            with self.subTest(text=text), self.assertRaises(ValueError):
                memory.gather()

    def test_value_skin_class_and_native_text_bridge_are_required(self):
        for kind in ('combo_skin', 'binding_skin', 'text_bridge'):
            memory = SemanticMemory()
            if kind == 'combo_skin':
                memory.pack(memory.combo_skin_t + 0xe0, '<Q', memory.string('WrongComboSkin'))
            elif kind == 'binding_skin':
                memory.select(2)
                memory.pack(memory.button_skin_t + 0xe0, '<Q', memory.string('WrongButtonSkin'))
            else:
                memory.pack(memory.s(memory.labels[0]), '<Q', memory.module_base + 0x04e15b00)
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                memory.gather()

    def test_unsupported_leaf_with_valid_focus_is_not_guessed_from_its_skin(self):
        memory = SemanticMemory()
        unsupported = memory.make_traits('fixture::UncataloguedControl', [
            ('_isFocused', 5, 0x2b0), ('_isChildFocused', 5, 0x2b4),
            ('_enabled', 5, 0x2b1), ('_skin', 3, 0x2c8)])
        memory.set_traits(memory.leaves[0], unsupported)
        memory.pack(memory.s(memory.leaves[0]) + 0x2b4, '<B', 0)
        with self.assertRaisesRegex(ValueError, 'leaf_class_unsupported'):
            memory.gather()

    def test_duplicate_binding_name_is_not_resolved_by_first_match(self):
        memory = SemanticMemory(); memory.select(2)
        ambiguous = memory.make_traits('frontend.skins::MenuListButtonSkin', [
            ('bindingIconField', 3, 0x348), ('bindingIconField', 3, 0x358)])
        memory.set_traits(memory.skins[2], ambiguous)
        memory.link(memory.skins[2], 0x358, memory.decoy)
        with self.assertRaises(ValueError):
            memory.gather()

    def test_tampered_class_build_or_missing_row_in_path_is_rejected(self):
        for kind in ('build', 'row'):
            memory = SemanticMemory()
            def change(packet, collected):
                if kind == 'build':
                    collected['nodes'][-1]['class'] = copy.deepcopy(collected['nodes'][-1]['class'])
                    collected['nodes'][-1]['class']['build_id'] = 'f' * 64
                else:
                    collected['nodes'] = [node for node in collected['nodes']
                                          if node.get('via') != '_visibleItemRenderers[_focusedIndex]']
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                memory.gather(after_collect=change)

    def test_snapshot_class_values_and_vector_metadata_must_still_match(self):
        for kind in ('class', 'values', 'vector'):
            memory = SemanticMemory()
            def change(packet, collected):
                if kind == 'class':
                    collected['nodes'][-1]['class'] = copy.deepcopy(collected['nodes'][-1]['class'])
                    collected['nodes'][-1]['class']['qualified_name'] = BINDING_BUTTON
                elif kind == 'values':
                    collected['nodes'][-1]['values']['_enabled'] = False
                else:
                    node = next(n for n in collected['nodes'] if 'logical_renderer_vector' in n)
                    node['logical_renderer_vector'] = {**node['logical_renderer_vector'], 'count': 99}
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                memory.gather(after_collect=change)

    def test_final_dependency_changes_or_native_end_failure_discard_pending_summary(self):
        for kind in ('caption', 'value', 'focus', 'owner', 'end'):
            memory = SemanticMemory()
            def change(packet, collected, summary):
                if kind == 'end':
                    memory.end_failure = True
                else:
                    address = {'caption': memory.caption_buffers[0], 'value': memory.buffers[0],
                               'focus': memory.s(memory.leaves[0]) + 0x2b0,
                               'owner': memory.s(memory.rows[0]) + 0x298}[kind]
                    memory.data[address] ^= 1
            with self.subTest(kind=kind), self.assertRaises(NativeReadError if kind == 'end' else ValueError):
                memory.gather(after_summary=change)


if __name__ == '__main__':
    unittest.main()
