"""Invented dropdown byte fixtures; no game, processes, input, or NVDA."""
import copy
import inspect
import struct
import unittest
from unittest.mock import patch

from native.test_control_options_probe import OptionsMemory
from native.test_help_menu_probe import VECTOR_OBJECT_VTABLE, VECTOR_STORAGE_VTABLE
from native import control_options_dropdown as module
from native.control_options_probe import ControlOptionsPacket
from native.current_menu_probe import BUILD_ID, Limits
from native.menu_watch_probe import WatchReads


class DropdownMemory(OptionsMemory):
    """Invented offsets, separate popup branch, and reversed display ordering."""
    button_fields = [('_isFocused', 5, 0x2a0), ('_enabled', 5, 0x2a1),
        ('_focusable', 5, 0x2a2), ('_selectable', 5, 0x2a3), ('_toggled', 5, 0x2a4),
        ('_disabledState', 6, 0x2a8), ('_parentFocusElement', 3, 0x2c0), ('_skin', 3, 0x2d8)]

    def __init__(self, count=4):
        super().__init__()
        self.button_t = self.make_traits(module.BUTTON_CLASS, self.button_fields)
        self.menu_t = self.make_traits(module.MENU_CLASS, [('_isFocused', 5, 0x288),
            ('_isChildFocused', 5, 0x289), ('_enabled', 5, 0x28a), ('_focusable', 5, 0x28b),
            ('_filteredItemsInvalid', 5, 0x28c), ('_focusedIndex', 6, 0x2a8),
            ('_parentFocusElement', 3, 0x2c0), ('_itemRendererContainer', 3, 0x2d0),
            ('_visibleItemRenderers', 3, 0x2e8)])
        self.combo_t = self.make_traits(module.COMBO_CLASS, [('_menuVisible', 5, 0x290),
            ('_isFocused', 5, 0x291), ('_enabled', 5, 0x292), ('_focusable', 5, 0x293),
            ('_selectable', 5, 0x294), ('_selectedIndex', 6, 0x2b0), ('_skin', 3, 0x2c8),
            ('_parentFocusElement', 3, 0x2e8)])
        self.combo_skin_t = self.make_traits(module.COMBO_SKIN_CLASS,
            [('labelField', 3, 0x328), ('_vMenu', 3, 0x338), ('_comboBoxItemRenderer', 3, 0x350)])
        self.button_skin_t = self.make_traits(module.BUTTON_SKIN_CLASS,
            [('labelField', 3, 0x338), ('_button', 3, 0x350)])
        self.combo_d, self.combo_skin_d, self.popup_d, self.menu_d, self.menu_renderer_d = [self.node() for _ in range(5)]
        self.combo = self.attach(self.combo_d, self.combo_t)
        self.combo_skin = self.attach(self.combo_skin_d, self.combo_skin_t)
        self.menu_info = self.attach(self.menu_d, self.menu_t)
        self.menu_renderer = self.attach(self.menu_renderer_d, self.basic_t)
        self.combo_label_d = self.node(kind='text')
        self.combo_label = self.attach(self.combo_label_d, self.basic_t, text=True)
        self.displayed_buffer = self.set_text(self.combo_label_d, 'Cobalt setting')
        self.link(self.combo, 0x2c8, self.combo_skin)
        self.link(self.combo_skin, 0x328, self.combo_label)
        self.link(self.combo_skin, 0x338, self.menu_info)
        self.link(self.combo_skin, 0x350, self.combo)
        self.link(self.menu_info, 0x2c0, self.combo)
        self.link(self.menu_info, 0x2d0, self.menu_renderer)
        self.pack(self.s(self.combo) + 0x290, '<5B', 1, 0, 1, 1, 1)
        self.pack(self.s(self.combo) + 0x2b0, '<i', 2)
        self.pack(self.s(self.menu_info) + 0x288, '<5B', 0, 1, 1, 1, 0)
        self.set_children(self.root, [self.content_d, self.popup_d])
        self.set_children(self.content_d, [self.combo_d])
        self.set_children(self.combo_d, [self.combo_skin_d])
        self.set_children(self.combo_skin_d, [self.combo_label_d])
        # Named focus parents and display ancestry must independently agree.
        self.caption_parents = []
        child = self.combo
        child_offset = 0x2e8
        for qualified in module.CAPTION_PARENTS:
            t = self.make_traits(qualified, [('_parentFocusElement', 3, 0x2c0),
                ('_isFocused', 5, 0x2a0), ('_isChildFocused', 5, 0x2a1), ('_skin', 3, 0x2c8)])
            d = self.node()
            parent = self.attach(d, t)
            self.link(child, child_offset, parent)
            self.pack(self.s(parent) + 0x2a0, '<2B', 0, 1)
            self.set_children(d, [int(child['display'], 0)])
            self.caption_parents.append(parent)
            child, child_offset = parent, 0x2c0
        self.set_children(self.content_d, [int(child['display'], 0)])
        self.caption_row = child
        self.caption_skin_t = self.make_traits('frontend.skins::AbstractOptionItemSkin', [('label', 3, 0x310)])
        self.caption_label_t = self.make_traits('core.components::Label', [('_skin', 3, 0x318)])
        self.caption_area_t = self.make_traits('elite.skins::TextAreaSkin', [('textField', 3, 0x330)])
        self.caption_skin_d, self.caption_label_d, self.caption_area_d = [self.node() for _ in range(3)]
        self.caption_text_d = self.node(kind='text')
        self.caption_skin = self.attach(self.caption_skin_d, self.caption_skin_t)
        self.caption_label = self.attach(self.caption_label_d, self.caption_label_t)
        self.caption_area = self.attach(self.caption_area_d, self.caption_area_t)
        self.caption_text = self.attach(self.caption_text_d, self.basic_t, text=True)
        self.link(self.caption_row, 0x2c8, self.caption_skin)
        self.link(self.caption_skin, 0x310, self.caption_label)
        self.link(self.caption_label, 0x318, self.caption_area)
        self.link(self.caption_area, 0x330, self.caption_text)
        self.set_children(int(self.caption_row['display'], 0),
                          [int(self.caption_parents[-2]['display'], 0), self.caption_skin_d])
        self.set_children(self.caption_skin_d, [self.caption_label_d])
        self.set_children(self.caption_label_d, [self.caption_area_d])
        self.set_children(self.caption_area_d, [self.caption_text_d])
        self.caption_buffer = self.set_text(self.caption_text_d, 'Invented colour presets')
        self.set_children(self.popup_d, [self.menu_d])
        self.set_children(self.menu_d, [self.menu_renderer_d])
        self.dropdown_rows, self.dropdown_skins, self.dropdown_labels = [], [], []
        self.dropdown_buffers = []
        self.dropdown_texts = [f'Invented option {i + 1}' for i in range(count)]
        for text in self.dropdown_texts:
            row_d, skin_d, text_d = self.node(), self.node(), self.node(kind='text')
            row = self.attach(row_d, self.button_t)
            skin = self.attach(skin_d, self.button_skin_t)
            label = self.attach(text_d, self.basic_t, text=True)
            self.link(row, 0x2c0, self.menu_info)
            self.link(row, 0x2d8, skin)
            self.link(skin, 0x338, label)
            self.link(skin, 0x350, row)
            self.pack(self.s(row) + 0x2a0, '<5B', 0, 1, 1, 1, 0)
            self.pack(self.s(row) + 0x2a8, '<i', 0)
            self.set_children(row_d, [skin_d])
            self.set_children(skin_d, [text_d])
            self.dropdown_buffers.append(self.set_text(text_d, text))
            self.dropdown_rows.append(row); self.dropdown_skins.append(skin); self.dropdown_labels.append(label)
        self.set_children(self.menu_renderer_d, [int(row['display'], 0) for row in reversed(self.dropdown_rows)])
        self.dropdown_vector = self.alloc(0x78)
        self.pack(self.dropdown_vector, '<Q', self.module_base + VECTOR_OBJECT_VTABLE)
        self.pack(self.dropdown_vector + 0x40, '<Q', self.module_base + VECTOR_STORAGE_VTABLE)
        self.pack(self.s(self.menu_info) + 0x2e8, '<Q', self.dropdown_vector)
        self.dropdown_vector_data = self.alloc(max(count * 32, 1))
        self.pack(self.dropdown_vector + 0x58, '<3Q', self.dropdown_vector_data, count, count)
        for index, row in enumerate(self.dropdown_rows):
            self.pack(self.dropdown_vector_data + 32 * index, '<II3Q', 0xc, 0x73, 0, self.s(row), 0)
        self.focus_owner_slot = self.alloc(8)
        self.focus_index = 0
        if count:
            self.focus(min(2, count - 1))
        self.command_id, self.requests, self.counts = 0, [], {}

    def focus(self, index):
        self.focus_index = index
        self.pack(self.s(self.menu_info) + 0x2a8, '<i', index)
        self.pack(self.focus_owner_slot, '<Q', self.s(self.dropdown_rows[index]))
        for i, row in enumerate(self.dropdown_rows):
            self.pack(self.s(row) + 0x2a0, '<B', int(i == index))

    def set_traits(self, item, traits):
        self.pack(self.s(item) + 0x28, '<Q', traits)
        item['traits'] = hex(traits)

    def gather(self, *, before=None, after=None, **kwargs):
        limits = Limits(max_requests=10000, max_seconds=15)
        self.begin(limits.max_requests, 15000)
        io = WatchReads(self, limits, lambda record: None)
        packet = ControlOptionsPacket(io, self.module_base)
        chain = packet.menu.chain(self.activity)
        root = packet.from_display(int(chain['root'], 0), int(chain['root_owner_slot'], 0),
                                   wanted_class=module.ROOT_CLASS)
        s = struct.unpack_from('<Q', self.data, self.focus_owner_slot)[0]
        item = packet.instance(s, self.focus_owner_slot, wanted_class=module.BUTTON_CLASS)
        focus = {**packet.describe(item), 'root': packet.describe(root),
            'source': 'current_named_FocusManager_reference', 'strong_reference_verified': True,
            'display_bridge_roundtrip_verified': True, 'same_current_root_membership_verified': True}
        if before:
            before(packet, chain, focus)
        result = module.read_focused_dropdown(packet, chain, focus, **kwargs)
        if after:
            after(packet, result)
        io.recheck()
        if packet.menu.chain(self.activity) != chain:
            raise ValueError('fixture_final_chain_changed')
        if self.end().get('validated') is not True:
            raise ValueError('fixture_packet_end_failed')
        return result


class DropdownTests(unittest.TestCase):
    def test_deferred_display_value_keeps_only_current_field_not_old_body_or_focus_label(self):
        memory = DropdownMemory()
        captured = {}
        def inspect_pending(packet, result):
            captured['requests'] = list(packet.io.saved)
            self.assertEqual(result['displayed_value_state'], 'pending_late_text')
            self.assertIsNone(result['displayed_value'])
            self.assertEqual(result['displayed_value_source']['text_field']['as3'], memory.combo_label['as3'])
            self.assertNotEqual(result['focused_option']['label'], 'Cobalt setting')
        result = memory.gather(defer_displayed_value=True, after=inspect_pending)
        self.assertFalse(result['product_eligible'])
        self.assertFalse(any(address <= memory.displayed_buffer < address + size
                             for address, size, *_ in captured['requests']))

    def test_current_named_list_text_and_selection_are_separate_pending_evidence(self):
        memory = DropdownMemory()
        result = memory.gather()
        self.assertEqual([row['label'] for row in result['options']], memory.dropdown_texts)
        self.assertEqual(result['focused_index_zero_based'], 2)
        self.assertEqual(result['focused_option']['instance']['as3'], memory.dropdown_rows[2]['as3'])
        self.assertEqual(result['selected_index_raw'], 2)
        self.assertEqual(result['displayed_value'], 'Cobalt setting')
        self.assertIsNone(result['expanded'])
        self.assertTrue(result['linked_visible_menu_present'])
        self.assertEqual(result['label'], 'Invented colour presets')
        self.assertTrue(result['label_source']['logical_parent_display_membership_verified'])
        self.assertEqual(result['status'], 'pending_packet_validation')
        self.assertEqual(result['position_scope'], 'current_visibleItemRenderers_vector')
        for key in ('selected_option_index_zero_based', 'persisted_setting_value', 'total_count',
                    'visible_in_game', 'activation_available', 'generation'):
            self.assertIsNone(result[key])
        for key in ('product_eligible', 'selection_to_visible_vector_verified', 'persisted_setting_verified',
                    'full_list_extent_verified', 'global_focus_verified', 'active_view_verified',
                    'modal_order_verified', 'atomic_snapshot', 'aba_excluded'):
            self.assertIs(result[key], False)
        for key in ('caller_native_end_required', 'caller_dependency_recheck_required',
                    'caller_owner_recheck_required', 'caller_coordinator_recheck_required'):
            self.assertIs(result[key], True)

    def test_focus_a_b_a_does_not_change_or_invent_committed_selection(self):
        memory = DropdownMemory()
        for index in (1, 3, 1):
            memory.focus(index)
            result = memory.gather()
            self.assertEqual(result['focused_option']['label'], memory.dropdown_texts[index])
            self.assertEqual(result['selected_index_raw'], 2)
            self.assertEqual(result['displayed_value'], 'Cobalt setting')
            self.assertIsNone(result['focused_option']['selected'])

    def test_popup_and_combo_need_same_root_not_a_fabricated_display_parent(self):
        memory = DropdownMemory()
        result = memory.gather()
        path = result['focused_option']['label_source']['display_path_to_root']
        self.assertIn(hex(memory.popup_d), path)
        self.assertNotIn(hex(memory.combo_d), path)
        self.assertIn(hex(memory.combo_d), result['displayed_value_source']['display_path_to_root'])
        self.assertEqual(list(inspect.signature(module.read_focused_dropdown).parameters)[:3], ['packet', 'chain', 'focus'])

    def test_vector_order_is_not_reversed_display_child_order(self):
        memory = DropdownMemory()
        result = memory.gather()
        self.assertEqual([r['display_child_index'] for r in result['logical_renderer_vector']['elements']], [3, 2, 1, 0])
        self.assertEqual([r['index_zero_based'] for r in result['options']], [0, 1, 2, 3])

    def test_row_count_is_current_bounded_not_fixed_four(self):
        for count in (1, 2, 7):
            result = DropdownMemory(count).gather()
            self.assertEqual(result['count'], count)
            self.assertIsNone(result['total_count'])
        with self.assertRaisesRegex(ValueError, 'count_or_focus_index'):
            DropdownMemory().gather(max_rows=3)

    def test_current_combo_index_is_not_assumed_to_index_visible_vector(self):
        for index in (-1, 17):
            memory = DropdownMemory()
            memory.pack(memory.s(memory.combo) + 0x2b0, '<i', index)
            result = memory.gather()
            self.assertEqual(result['selected_index_raw'], index)
            self.assertIsNone(result['selected_option_index_zero_based'])
        memory.pack(memory.s(memory.combo) + 0x2b0, '<i', -2)
        with self.assertRaisesRegex(ValueError, 'selected_index_invalid'):
            memory.gather()

    def test_all_rows_must_have_one_focus_and_match_named_focus(self):
        for mode in ('two', 'none', 'named'):
            with self.subTest(mode=mode):
                memory = DropdownMemory()
                if mode == 'two': memory.pack(memory.s(memory.dropdown_rows[0]) + 0x2a0, '<B', 1)
                if mode == 'none': memory.pack(memory.s(memory.dropdown_rows[2]) + 0x2a0, '<B', 0)
                if mode == 'named': memory.pack(memory.focus_owner_slot, '<Q', memory.s(memory.dropdown_rows[0]))
                with self.assertRaisesRegex(ValueError, 'unique_focus_and_named_visible_renderer|reference_identity_mismatch'):
                    memory.gather()

    def test_materialized_focus_is_independent_of_unproven_menu_index(self):
        memory = DropdownMemory(count=6)
        memory.focus(5)
        memory.pack(memory.s(memory.menu_info) + 0x2a8, '<i', 8)
        result = memory.gather()
        self.assertEqual(result['focused_option']['label'], 'Invented option 6')
        self.assertEqual(result['focused_index_zero_based'], 5)
        self.assertEqual((result['position'], result['count']), (6, 6))
        self.assertEqual(result['menu_focus_index_raw'], 8)
        self.assertEqual(result['position_scope'], 'current_visibleItemRenderers_vector')
        self.assertFalse(result['menu_focus_index_semantics_verified'])
        self.assertFalse(result['menu_index_to_visible_vector_verified'])
        self.assertFalse(result['full_list_extent_verified'])
        self.assertIsNone(result['total_count'])
        self.assertFalse(result['product_eligible'])

    def test_current_named_focus_outside_materialized_rows_is_rejected(self):
        memory = DropdownMemory()
        memory.pack(memory.dropdown_vector_data + 2 * 32 + 16, '<Q', memory.s(memory.dropdown_rows[1]))
        with self.assertRaises(ValueError):
            memory.gather()

    def test_current_root_open_and_menu_child_scope_are_required(self):
        for owner, offset, value in (('root_info', 0x316, 1), ('combo', 0x291, 1), ('menu_info', 0x288, 1),
                                    ('menu_info', 0x289, 0), ('menu_info', 0x28c, 1)):
            with self.subTest(owner=owner, offset=offset):
                memory = DropdownMemory()
                memory.pack(memory.s(getattr(memory, owner)) + offset, '<B', value)
                with self.assertRaises(ValueError): memory.gather()

    def test_menu_visible_is_raw_not_an_inferred_open_or_closed_state(self):
        # Reproduces the false-valued named field observed in the first failed
        # diagnostic, without presenting that unfinished packet as validation.
        for value in (0, 1):
            memory = DropdownMemory()
            memory.pack(memory.s(memory.combo) + 0x290, '<B', value)
            result = memory.gather()
            self.assertEqual(result['combo_fields']['_menuVisible']['value'], bool(value))
            self.assertEqual(result['combo_fields']['_menuVisible']['semantic_meaning'], 'unknown_not_equated_to_expansion')
            self.assertIsNone(result['expanded'])
            self.assertTrue(result['linked_visible_menu_present'])
        memory.pack(memory.s(memory.combo) + 0x290, '<B', 2)
        with self.assertRaisesRegex(ValueError, 'noncanonical_boolean'): memory.gather()

    def test_caption_uses_all_current_named_parent_classes_and_visible_membership(self):
        memory = DropdownMemory()
        result = memory.gather()
        source = result['label_source']
        self.assertEqual([v['class']['qualified_name'] for v in source['logical_owner_path'][1:]], list(module.CAPTION_PARENTS))
        self.assertEqual(source['caption_owner']['as3'], memory.caption_row['as3'])
        for position in range(4):
            with self.subTest(position=position):
                memory = DropdownMemory()
                memory.set_traits(memory.caption_parents[position], memory.make_traits('fixture::LookalikeParent', []))
                with self.assertRaises(ValueError): memory.gather()
        memory = DropdownMemory()
        memory.pack(int(memory.caption_parents[1]['display'], 0) + 0x6a, '<H', 0)
        with self.assertRaises(ValueError): memory.gather()

    def test_caption_cannot_follow_a_same_class_foreign_parent_or_stale_focus_scope(self):
        memory = DropdownMemory()
        foreign_d = memory.node()
        foreign = memory.attach(foreign_d, int(memory.caption_parents[0]['traits'], 0))
        memory.set_children(memory.content_d, [int(memory.caption_row['display'], 0), foreign_d])
        memory.link(memory.combo, 0x2e8, foreign)
        with self.assertRaises(ValueError): memory.gather()
        memory = DropdownMemory()
        memory.pack(memory.s(memory.caption_parents[2]) + 0x2a1, '<B', 0)
        with self.assertRaisesRegex(ValueError, 'caption_parent_child_focus_scope'): memory.gather()

    def test_caption_text_has_its_own_type_and_native_text_evidence(self):
        for mode in ('wrong_skin', 'wrong_label', 'empty', 'nul', 'parent'):
            with self.subTest(mode=mode):
                memory = DropdownMemory()
                if mode == 'wrong_skin': memory.set_traits(memory.caption_skin, memory.combo_skin_t)
                if mode == 'wrong_label': memory.set_traits(memory.caption_label, memory.basic_t)
                if mode in ('empty', 'nul'): memory.set_text(memory.caption_text_d, '' if mode == 'empty' else 'a\0b')
                if mode == 'parent': memory.pack(memory.caption_text_d + 0x38, '<Q', memory.popup_d)
                with self.assertRaises(ValueError): memory.gather()

    def test_exact_classes_and_reciprocal_references_are_not_name_guesses(self):
        for target in ('menu_info', 'combo', 'combo_skin', 'button', 'button_skin'):
            with self.subTest(target=target):
                memory = DropdownMemory()
                item = memory.dropdown_rows[0] if target == 'button' else (
                    memory.dropdown_skins[0] if target == 'button_skin' else getattr(memory, target))
                original = memory.names[int(item['traits'], 0)]
                memory.set_traits(item, memory.make_traits(original + 'Other', []))
                with self.assertRaises(ValueError): memory.gather()
        for owner, offset, other in (('combo_skin', 0x338, 'combo'), ('combo_skin', 0x350, 'menu_info')):
            memory = DropdownMemory(); memory.link(getattr(memory, owner), offset, getattr(memory, other))
            with self.assertRaises(ValueError): memory.gather()
        memory = DropdownMemory()
        memory.link(memory.dropdown_skins[0], 0x350, memory.dropdown_rows[1])
        with self.assertRaisesRegex(ValueError, 'reference_identity_mismatch'): memory.gather()

    def test_nonfocused_rows_are_not_skipped_and_must_belong_to_current_menu(self):
        memory = DropdownMemory()
        memory.link(memory.dropdown_rows[0], 0x2c0, memory.combo)
        with self.assertRaises(ValueError): memory.gather()
        memory = DropdownMemory()
        memory.pack(int(memory.dropdown_rows[0]['display'], 0) + 0x38, '<Q', memory.combo_d)
        with self.assertRaises(ValueError): memory.gather()

    def test_ambiguous_or_wrong_kind_current_binding_is_rejected(self):
        for extra in ([('_skin', 3, 0x310)], [('_isChildFocused', 6, 0x310)],
                      [('_isChildFocused', 5, 0x310), ('_isChildFocused', 5, 0x311)]):
            memory = DropdownMemory()
            memory.set_traits(memory.dropdown_rows[0], memory.make_traits(module.BUTTON_CLASS, self._fields() + extra))
            with self.assertRaises(ValueError): memory.gather()
        memory = DropdownMemory()
        fields = [(n, 6 if n == '_isFocused' else k, off) for n, k, off in self._fields()]
        memory.set_traits(memory.dropdown_rows[0], memory.make_traits(module.BUTTON_CLASS, fields))
        with self.assertRaises(ValueError): memory.gather()

    @staticmethod
    def _fields():
        return list(DropdownMemory.button_fields)

    def test_canonical_boolean_and_present_child_focus_cannot_be_ignored(self):
        memory = DropdownMemory()
        memory.pack(memory.s(memory.dropdown_rows[0]) + 0x2a1, '<B', 2)
        with self.assertRaisesRegex(ValueError, 'noncanonical_boolean'): memory.gather()
        memory = DropdownMemory()
        memory.set_traits(memory.dropdown_rows[0], memory.make_traits(module.BUTTON_CLASS,
            self._fields() + [('_isChildFocused', 5, 0x310)]))
        memory.pack(memory.s(memory.dropdown_rows[0]) + 0x310, '<B', 1)
        with self.assertRaisesRegex(ValueError, 'leaf_has_child_focus'): memory.gather()

    def test_text_and_label_ancestors_use_current_native_textfield(self):
        for mode in ('empty', 'nul', 'hidden', 'bridge', 'foreign_parent'):
            with self.subTest(mode=mode):
                memory = DropdownMemory()
                d = int(memory.dropdown_labels[0]['display'], 0)
                if mode in ('empty', 'nul'): memory.set_text(d, '' if mode == 'empty' else 'a\0b')
                if mode == 'hidden': memory.pack(int(memory.dropdown_skins[0]['display'], 0) + 0x6a, '<H', 0)
                if mode == 'bridge': memory.pack(d + 0x148 + 0x18, '<Q', memory.combo_d)
                if mode == 'foreign_parent': memory.set_children(memory.combo_d, [d])
                with self.assertRaises(ValueError): memory.gather()
        memory = DropdownMemory(); memory.set_text(memory.combo_label_d, '')
        self.assertEqual(memory.gather()['displayed_value'], '')

    def test_invalid_vector_values_types_membership_and_counts_fail_closed(self):
        for mode in ('duplicate', 'weak', 'type', 'foreign', 'wide_count', 'too_many'):
            with self.subTest(mode=mode):
                memory = DropdownMemory()
                if mode == 'duplicate': memory.pack(memory.dropdown_vector_data + 16, '<Q', memory.s(memory.dropdown_rows[1]))
                if mode == 'weak': memory.pack(memory.dropdown_vector_data, '<I', 0x20c)
                if mode == 'type': memory.pack(memory.dropdown_vector + 0x40, '<Q', memory.module_base + 7)
                if mode == 'foreign': memory.pack(memory.dropdown_vector_data + 16, '<Q', memory.s(memory.leaves[0]))
                if mode == 'wide_count': memory.pack(memory.dropdown_vector + 0x60, '<Q', 0x100000004)
                if mode == 'too_many': memory.pack(memory.dropdown_vector + 0x60, '<Q', 33)
                with self.assertRaises(ValueError): memory.gather()

    def test_explicit_hidden_display_remainder_is_separate_from_visible_vector(self):
        memory = DropdownMemory()
        extra = memory.node(visible=False)
        memory.set_children(memory.menu_renderer_d, [extra] + [int(row['display'], 0) for row in memory.dropdown_rows])
        result = memory.gather()
        self.assertEqual(len(result['logical_renderer_vector']['excluded_hidden_display_children']), 1)
        memory.pack(extra + 0x6a, '<H', 0x4000)
        with self.assertRaisesRegex(ValueError, 'unlisted_child_not_verified_hidden'): memory.gather()

    def test_missing_source_proof_changed_root_or_build_is_not_a_named_current_focus(self):
        for mutate in (lambda f: f.update(source='saved_snapshot'),
                       lambda f: f.update(strong_reference_verified=False),
                       lambda f: f['class'].update(build_id='other'),
                       lambda f: f['root'].update(display='0x10000')):
            memory = DropdownMemory()
            with self.assertRaises(ValueError):
                memory.gather(before=lambda p, c, f: mutate(f))

    def test_reads_limits_and_last_callback_deadline_are_enforced(self):
        with self.assertRaisesRegex(ValueError, 'budget_exceeded'):
            DropdownMemory().gather(max_reads=1)
        for kwargs in ({'max_rows': 33}, {'max_reads': True}, {'max_seconds': float('nan')}):
            with self.assertRaisesRegex(ValueError, 'limits_invalid'): DropdownMemory().gather(**kwargs)
        clock = [0.0]
        original = module._text_path
        def late(*args, **kwargs):
            value = original(*args, **kwargs)
            if len(args[3]) == 1:
                clock[0] = 4.0  # Last helper read finishes after the helper limit.
            return value
        with patch.object(module.time, 'monotonic', side_effect=lambda: clock[0]), patch.object(module, '_text_path', side_effect=late):
            with self.assertRaisesRegex(ValueError, 'budget_exceeded'): DropdownMemory().gather()

    def test_changed_dependency_owner_and_failed_end_discard_pending_candidate(self):
        for mode in ('text', 'focus', 'menu_owner', 'end'):
            with self.subTest(mode=mode):
                memory = DropdownMemory()
                def change(packet, result):
                    if mode == 'text': memory.data[memory.dropdown_buffers[0]] ^= 1
                    if mode == 'focus': memory.pack(memory.s(memory.dropdown_rows[0]) + 0x2a0, '<B', 1)
                    if mode == 'menu_owner': memory.pack(memory.s(memory.combo_skin) + 0x338, '<Q', memory.s(memory.combo))
                    if mode == 'end': memory.end_failure = True
                with self.assertRaises(Exception): memory.gather(after=change)


if __name__ == '__main__':
    unittest.main()
