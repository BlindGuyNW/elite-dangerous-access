"""Invented settings dialog bytes only; no process, input, NVDA or VM calls."""
import copy
import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from native import settings_dialog_semantics as module
from native.control_options_probe import ControlOptionsPacket
from native.current_menu_probe import BUILD_ID, Limits
from native.late_text_probe import read_late_text
from native.menu_watch_probe import WatchReads
from native.test_control_options_probe import OptionsMemory
from native.test_help_menu_probe import VECTOR_OBJECT_VTABLE, VECTOR_STORAGE_VTABLE
from elite_access.native_client import NativeReadError


class SettingsDialogMemory(OptionsMemory):
    """Fresh named owners, arbitrary metadata offsets, reversed display order."""
    BUTTON_FIELDS = [('_isFocused', 5, 0x250), ('_enabled', 5, 0x251),
        ('_focusable', 5, 0x252), ('_selectable', 5, 0x253), ('_toggled', 5, 0x254),
        ('_disabledState', 6, 0x258), ('_parentFocusElement', 3, 0x280), ('_skin', 3, 0x298)]

    def __init__(self, count=2):
        super().__init__()
        self.content_t = self.make_traits(module.CONTENT_CLASS, [('dialogBox', 3, 0x2d0)])
        self.set_traits(self.content, self.content_t)
        self.dialog_t = self.make_traits(module.DIALOG_CLASS, [('_isFocused', 5, 0x268),
            ('_enabled', 5, 0x269), ('_focusable', 5, 0x26a), ('_skin', 3, 0x2f0)])
        self.dialog_skin_t = self.make_traits(module.DIALOG_SKIN_CLASS,
            [('_dialogBox', 3, 0x2d0), ('_component', 3, 0x2e0), ('buttons', 3, 0x300),
             ('title', 3, 0x318), ('dialog', 3, 0x330)])
        self.menu_t = self.make_traits(module.MENU_CLASS, [('_isFocused', 5, 0x240),
            ('_isChildFocused', 5, 0x241), ('_enabled', 5, 0x242), ('_focusable', 5, 0x243),
            ('_filteredItemsInvalid', 5, 0x244), ('_focusedIndex', 6, 0x24c),
            ('_itemRendererContainer', 3, 0x270), ('_visibleItemRenderers', 3, 0x288)])
        self.button_t = self.make_traits(module.BUTTON_CLASS, self.BUTTON_FIELDS)
        self.button_skin_t = self.make_traits(module.BUTTON_SKIN_CLASS,
            [('_component', 3, 0x2c0), ('_button', 3, 0x2d0), ('labelField', 3, 0x2e8)])
        self.label_t = self.make_traits(module.LABEL_CLASS, [('_skin', 3, 0x2f0)])
        self.area_t = self.make_traits(module.TEXT_SKIN_CLASS,
            [('_component', 3, 0x2c0), ('_textArea', 3, 0x2d0), ('textField', 3, 0x2e8)])
        self.dialog_d, self.dialog_skin_d, self.menu_d, self.menu_renderer_d = [self.node() for _ in range(4)]
        self.dialog = self.attach(self.dialog_d, self.dialog_t)
        self.dialog_skin = self.attach(self.dialog_skin_d, self.dialog_skin_t)
        self.menu_info = self.attach(self.menu_d, self.menu_t)
        self.menu_renderer = self.attach(self.menu_renderer_d, self.basic_t)
        self.link(self.content, 0x2d0, self.dialog)
        self.link(self.dialog, 0x2f0, self.dialog_skin)
        self.link(self.dialog_skin, 0x2d0, self.dialog)
        self.link(self.dialog_skin, 0x2e0, self.dialog)
        self.link(self.dialog_skin, 0x300, self.menu_info)
        self.link(self.menu_info, 0x270, self.menu_renderer)
        self.pack(self.s(self.dialog) + 0x268, '<3B', 0, 1, 1)
        self.pack(self.s(self.menu_info) + 0x240, '<5B', 0, 1, 1, 1, 0)
        self.pack(self.s(self.menu_info) + 0x24c, '<i', 0)
        self.set_children(self.content_d, [self.dialog_d])
        self.set_children(self.dialog_d, [self.dialog_skin_d])
        self.set_children(self.menu_d, [self.menu_renderer_d])
        self.title, self.body = self.make_label('Invented decision?', 'An invented setting changed.')
        self.link(self.dialog_skin, 0x318, self.title['label'])
        self.link(self.dialog_skin, 0x330, self.body['label'])
        self.set_children(self.dialog_skin_d,
            [self.title['label_d'], self.body['label_d'], self.menu_d])
        self.buttons, self.button_skins, self.button_texts, self.button_buffers = [], [], [], []
        for index in range(count):
            d, skin_d, text_d = self.node(), self.node(), self.node(kind='text')
            button = self.attach(d, self.button_t)
            skin = self.attach(skin_d, self.button_skin_t)
            text = self.attach(text_d, self.basic_t, text=True)
            self.link(button, 0x280, self.menu_info)
            self.link(button, 0x298, skin)
            self.link(skin, 0x2c0, button)
            self.link(skin, 0x2d0, button)
            self.link(skin, 0x2e8, text)
            self.pack(self.s(button) + 0x250, '<5B', int(index == 0), 1, 1, 1, 0)
            self.pack(self.s(button) + 0x258, '<i', 0)
            self.set_children(d, [skin_d])
            self.set_children(skin_d, [text_d])
            self.button_buffers.append(self.set_text(text_d, f'Invented action {index+1}'))
            self.buttons.append(button); self.button_skins.append(skin); self.button_texts.append(text)
        self.set_children(self.menu_renderer_d, [int(item['display'], 0) for item in reversed(self.buttons)])
        self.button_vector, self.button_vector_data = self.alloc(0x78), self.alloc(max(1, count*32))
        self.pack(self.button_vector, '<Q', self.module_base + VECTOR_OBJECT_VTABLE)
        self.pack(self.button_vector + 0x40, '<Q', self.module_base + VECTOR_STORAGE_VTABLE)
        self.pack(self.s(self.menu_info) + 0x288, '<Q', self.button_vector)
        self.pack(self.button_vector + 0x58, '<3Q', self.button_vector_data, count, count)
        for index, item in enumerate(self.buttons):
            self.pack(self.button_vector_data + index*32, '<II3Q', 0xc, 0x61, 0, self.s(item), 0)
        self.focus_owner_slot = self.alloc(8)
        self.focus_index = 0
        if count:
            self.focus(0)
        self.command_id, self.requests, self.counts = 0, [], {}

    def set_traits(self, item, traits):
        self.pack(self.s(item) + 0x28, '<Q', traits)
        item['traits'] = hex(traits)

    def make_label(self, *texts):
        result = []
        for value in texts:
            d, area_d, text_d = self.node(), self.node(), self.node(kind='text')
            label, area = self.attach(d, self.label_t), self.attach(area_d, self.area_t)
            text = self.attach(text_d, self.basic_t, text=True)
            self.link(label, 0x2f0, area)
            self.link(area, 0x2c0, label); self.link(area, 0x2d0, label)
            self.link(area, 0x2e8, text)
            self.set_children(d, [area_d]); self.set_children(area_d, [text_d])
            result.append({'label': label, 'label_d': d, 'area': area,
                'text': text, 'text_d': text_d, 'buffer': self.set_text(text_d, value)})
        return result

    def focus(self, index):
        self.focus_index = index
        self.pack(self.focus_owner_slot, '<Q', self.s(self.buttons[index]))
        self.pack(self.s(self.menu_info) + 0x24c, '<i', index)
        for i, item in enumerate(self.buttons):
            self.pack(self.s(item) + 0x250, '<B', int(i == index))

    def gather(self, *, before=None, metadata=None, late=None, **kwargs):
        limits = Limits(max_requests=12000, max_seconds=15)
        self.begin(limits.max_requests, 15000)
        io = WatchReads(self, limits, lambda record: None)
        packet = ControlOptionsPacket(io, self.module_base)
        chain = packet.menu.chain(self.activity)
        root = packet.from_display(int(chain['root'], 0), int(chain['root_owner_slot'], 0),
                                   wanted_class=module.ROOT_CLASS)
        selected = struct.unpack_from('<Q', self.data, self.focus_owner_slot)[0]
        item = packet.instance(selected, self.focus_owner_slot, wanted_class=module.BUTTON_CLASS)
        named = {**packet.describe(item), 'root': packet.describe(root),
            'source': 'current_named_FocusManager_reference', 'strong_reference_verified': True,
            'display_bridge_roundtrip_verified': True, 'same_current_root_membership_verified': True}
        if before:
            before(packet, chain, named)
        result, pending = module.read_settings_dialog(packet, chain, named, **kwargs)
        if metadata:
            metadata(packet, result, pending)
        io.recheck()
        for p, current, target, field in pending:
            observed = read_late_text(p, current, io=io)
            target[field] = observed['text']
            target[field+'_state'] = 'observed_text_pending_native_end'
            target[field+'_late_observation'] = observed
        if late:
            late(result)
        module.validate_settings_dialog_text(result)
        io.phase = 'fixture_final_owner'
        if packet.menu.chain(self.activity) != chain:
            raise ValueError('fixture_final_owner_changed')
        if self.end().get('validated') is not True:
            raise ValueError('fixture_native_end_failed')
        return result


class SettingsDialogTests(unittest.TestCase):
    def test_named_root_dialog_menu_buttons_and_all_late_texts_join(self):
        memory = SettingsDialogMemory()
        result = memory.gather()
        self.assertEqual(result['title'], 'Invented decision?')
        self.assertEqual(result['body'], 'An invented setting changed.')
        self.assertEqual([b['label'] for b in result['buttons']], ['Invented action 1', 'Invented action 2'])
        self.assertEqual(result['focused_button']['label'], 'Invented action 1')
        self.assertTrue(result['text_validation_complete'])
        self.assertTrue(result['all_helper_dependencies_rechecked'])
        self.assertEqual(result['dialog']['class']['qualified_name'], module.DIALOG_CLASS)
        self.assertEqual(result['menu']['class']['qualified_name'], module.MENU_CLASS)
        json.dumps(result)
        for name in ('complete', 'product_eligible', 'global_focus_verified', 'active_input_owner_verified',
                     'input_delivery_verified', 'modal_order_verified', 'atomic_snapshot', 'aba_excluded'):
            self.assertIs(result[name], False)
        self.assertIsNone(result['activation_available'])
        self.assertEqual(result['object_lifetime'], 'unproven')

    def test_metadata_never_reads_text_bodies_and_late_plan_is_separate_json_safe(self):
        memory = SettingsDialogMemory()
        def inspect(packet, result, pending):
            self.assertIsNone(result['title']); self.assertIsNone(result['body'])
            self.assertTrue(all(b['label'] is None for b in result['buttons']))
            self.assertEqual(len(pending), len(memory.buttons)+2)
            self.assertEqual(packet.io.phase, 'discovery')
            json.dumps(result)
            buffers = [memory.title['buffer'], memory.body['buffer'], *memory.button_buffers]
            self.assertFalse(any(a <= b < a+n for a,n,*_ in memory.requests for b in buffers))
            for fresh, item, _target, _field in pending:
                self.assertIs(fresh.io, packet.io)
                self.assertIs(fresh.menu.io, packet.io)
                self.assertEqual(fresh.instances[item['as3']], item)
        memory.gather(metadata=inspect)

    def test_current_a_b_a_focus_and_reversed_display_order(self):
        memory = SettingsDialogMemory()
        for index in (0, 1, 0):
            memory.focus(index)
            result = memory.gather()
            self.assertEqual(result['focused_button']['label'], f'Invented action {index+1}')
            self.assertEqual([e['display_child_index'] for e in result['logical_renderer_vector']['elements']], [1, 0])
            self.assertTrue(result['named_focus_and_owned_button_agree'])

    def test_count_is_current_and_index_is_not_assumed_to_be_visible_vector_index(self):
        for count in (1, 3, 5):
            memory = SettingsDialogMemory(count)
            memory.focus(count-1)
            memory.pack(memory.s(memory.menu_info) + 0x24c, '<i', 13)
            result = memory.gather()
            self.assertEqual((result['count'], result['position']), (count, count))
            self.assertEqual(result['menu_focus_index_raw'], 13)
            self.assertEqual(result['position_scope'], 'current_visibleItemRenderers_vector')
            self.assertIsNone(result['total_count'])
            self.assertFalse(result['full_list_extent_verified'])
            self.assertFalse(result['menu_index_to_visible_vector_verified'])
        with self.assertRaisesRegex(ValueError, 'vector_count_limit'):
            SettingsDialogMemory(3).gather(max_rows=2)

    def test_raw_unavailable_looking_fields_do_not_become_activation_permission(self):
        memory = SettingsDialogMemory()
        memory.pack(memory.s(memory.buttons[0])+0x251, '<3B', 0, 0, 0)
        memory.pack(memory.s(memory.buttons[0])+0x258, '<i', 9)
        row = memory.gather()['focused_button']
        self.assertFalse(row['raw_enabled']); self.assertFalse(row['raw_selectable'])
        self.assertIsNone(row['activation_available'])
        self.assertEqual(row['fields']['_disabledState']['value'], 9)

    def test_wrong_root_class_focus_provenance_and_named_identity_are_rejected(self):
        for mode in ('root', 'class', 'source', 'weak', 'identity'):
            memory = SettingsDialogMemory()
            def change(packet, chain, focus):
                if mode == 'root': focus['root']['as3'] = hex(memory.s(memory.content))
                if mode == 'class': focus['class']['qualified_name'] = 'frontend.components::MenuListButton'
                if mode == 'source': focus['source'] = 'saved_capture'
                if mode == 'weak': focus['strong_reference_verified'] = False
                if mode == 'identity': focus['display'] = memory.buttons[1]['display']
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                memory.gather(before=change)

    def test_dialog_and_skin_owner_backlinks_must_be_current_and_equal(self):
        for item_name, offset, replacement in (
            ('content', 0x2d0, 'buttons'), ('dialog_skin', 0x2d0, 'content'),
            ('dialog_skin', 0x2e0, 'content'), ('dialog_skin', 0x300, 'dialog')):
            memory = SettingsDialogMemory()
            target = memory.buttons[0] if replacement == 'buttons' else getattr(memory, replacement)
            memory.link(getattr(memory, item_name), offset, target)
            with self.subTest(item=item_name, offset=offset), self.assertRaises(ValueError):
                memory.gather()

    def test_current_named_button_menu_and_each_row_menu_must_match_owned_menu(self):
        for index in (0, 1):
            memory = SettingsDialogMemory()
            other = memory.attach(memory.node(), memory.menu_t)
            memory.link(memory.buttons[index], 0x280, other)
            with self.subTest(index=index), self.assertRaises(ValueError): memory.gather()

    def test_all_rows_require_exactly_one_focus_equal_to_named_focus(self):
        for bits in ((1,1), (0,0), (0,1)):
            memory = SettingsDialogMemory()
            for row, bit in zip(memory.buttons, bits): memory.pack(memory.s(row)+0x250, '<B', bit)
            with self.subTest(bits=bits), self.assertRaisesRegex(ValueError, 'unique_button_focus'):
                memory.gather()

    def test_noncanonical_duplicate_and_nonboolean_focus_metadata_fail(self):
        memory = SettingsDialogMemory()
        memory.pack(memory.s(memory.buttons[1])+0x250, '<B', 2)
        with self.assertRaisesRegex(ValueError, 'noncanonical_boolean'): memory.gather()
        for mode in ('duplicate', 'wrong_type', 'child_focus'):
            memory = SettingsDialogMemory()
            fields = list(memory.BUTTON_FIELDS)
            if mode == 'duplicate': fields.append(('_isFocused', 5, 0x251))
            if mode == 'wrong_type': fields[1] = ('_enabled', 6, 0x251)
            if mode == 'child_focus': fields.append(('_isChildFocused', 5, 0x260))
            traits = memory.make_traits(module.BUTTON_CLASS, fields)
            for button in memory.buttons:
                memory.set_traits(button, traits)
                if mode == 'child_focus': memory.pack(memory.s(button)+0x260, '<B', 1)
            with self.subTest(mode=mode), self.assertRaises(ValueError): memory.gather()

    def test_hidden_detached_or_wrong_root_membership_is_not_fallback(self):
        for mode in ('hidden_dialog', 'hidden_peer', 'detached', 'root_stage'):
            memory = SettingsDialogMemory()
            if mode == 'hidden_dialog': memory.pack(memory.dialog_d+0x6a, '<H', 0)
            if mode == 'hidden_peer': memory.pack(int(memory.buttons[1]['display'],0)+0x6a, '<H', 0)
            if mode == 'detached': memory.pack(memory.dialog_d+0x38, '<Q', 0)
            if mode == 'root_stage': memory.pack(memory.root+0x38, '<Q', memory.content_d)
            with self.subTest(mode=mode), self.assertRaises(ValueError): memory.gather()

    def test_current_vector_weak_duplicate_unlisted_and_parent_changes_reject(self):
        for mode in ('weak', 'duplicate', 'unlisted', 'parent', 'wrong_type'):
            memory = SettingsDialogMemory()
            if mode == 'weak': memory.pack(memory.button_vector_data, '<I', 0x20c)
            if mode == 'duplicate': memory.pack(memory.button_vector_data+48, '<Q', memory.s(memory.buttons[0]))
            if mode == 'unlisted': memory.set_children(memory.menu_renderer_d,
                [int(b['display'],0) for b in memory.buttons]+[memory.node()])
            if mode == 'parent': memory.pack(int(memory.buttons[1]['display'],0)+0x38, '<Q', memory.menu_d)
            if mode == 'wrong_type': memory.pack(memory.button_vector, '<Q', memory.module_base+0x04df97a0)
            with self.subTest(mode=mode), self.assertRaises(ValueError): memory.gather()

    def test_menu_scope_and_root_closing_reject(self):
        for owner, offset, raw in (('root_info',0x316,1), ('dialog',0x268,1),
                                  ('menu_info',0x240,1), ('menu_info',0x241,0), ('menu_info',0x244,1)):
            memory = SettingsDialogMemory(); memory.pack(memory.s(getattr(memory,owner))+offset,'<B',raw)
            with self.subTest(owner=owner,offset=offset), self.assertRaises(ValueError): memory.gather()

    def test_button_and_text_skin_backlinks_and_native_text_type_are_required(self):
        for mode in ('button_owner', 'button_component', 'text_owner', 'text_component', 'text_vtable'):
            memory = SettingsDialogMemory()
            if mode == 'button_owner': memory.link(memory.button_skins[0],0x2d0,memory.buttons[1])
            if mode == 'button_component': memory.link(memory.button_skins[0],0x2c0,memory.buttons[1])
            if mode == 'text_owner': memory.link(memory.title['area'],0x2d0,memory.body['label'])
            if mode == 'text_component': memory.link(memory.title['area'],0x2c0,memory.body['label'])
            if mode == 'text_vtable': memory.pack(memory.title['text_d'],'<Q',memory.module_base+0x04def008)
            with self.subTest(mode=mode), self.assertRaises(ValueError): memory.gather()

    def test_title_and_body_aliases_cannot_invent_two_distinct_text_roles(self):
        memory = SettingsDialogMemory()
        memory.link(memory.dialog_skin, 0x330, memory.title['label'])
        with self.assertRaisesRegex(ValueError,'distinct_text_roles_share_current_textfield'):
            memory.gather()

    def test_helper_recheck_and_outer_recheck_reject_changed_fields(self):
        memory = SettingsDialogMemory()
        address = memory.s(memory.buttons[1])+0x253
        def mutate(a,n,count):
            if a==address and count==2: memory.pack(a,'<B',0)
        memory.on_read = mutate
        with self.assertRaisesRegex(ValueError, 'packet_value_changed|dependency_bytes_changed'): memory.gather()
        memory = SettingsDialogMemory()
        def after(packet,result,pending): memory.pack(memory.s(memory.buttons[1])+0x253,'<B',0)
        with self.assertRaisesRegex(ValueError, 'packet_value_changed'): memory.gather(metadata=after)

    def test_current_late_text_may_be_new_but_changed_late_bytes_or_empty_text_fail(self):
        memory = SettingsDialogMemory()
        def replace(packet,result,pending): memory.set_text(memory.title['text_d'],'New current title')
        self.assertEqual(memory.gather(metadata=replace)['title'],'New current title')
        for which in ('title','body','button'):
            memory = SettingsDialogMemory()
            display = int(memory.button_texts[0]['display'],0) if which=='button' else getattr(memory,which)['text_d']
            memory.set_text(display,'')
            with self.subTest(which=which), self.assertRaisesRegex(ValueError, 'late_text_missing_invalid'):
                memory.gather()
        memory = SettingsDialogMemory()
        buffer = memory.title['buffer']
        def mutate(a,n,count):
            if a==buffer and count==2: memory.data[a] ^= 1
        memory.on_read = mutate
        with self.assertRaisesRegex(ValueError,'packet_value_changed|late_text'): memory.gather()

    def test_late_validation_rejects_missing_wrong_packet_or_changed_text_identity(self):
        for mode in ('missing','packet','identity','text','recheck','label'):
            memory = SettingsDialogMemory()
            def change(result):
                obs=result['title_late_observation']
                if mode=='missing': result.pop('body_late_observation')
                if mode=='packet': obs['native_packet_id'] += 1
                if mode=='identity': obs['instance']['display']='0x10000'
                if mode=='text': result['title']='Invented old title'
                if mode=='recheck': obs['dependency_rechecks_complete']=False
                if mode=='label': result['focused_button']=copy.deepcopy(result['focused_button']);result['focused_button']['label']='Old label'
            with self.subTest(mode=mode), self.assertRaises(ValueError): memory.gather(late=change)

    def test_no_ready_result_survives_unvalidated_outer_end(self):
        memory = SettingsDialogMemory(); memory.end_failure=True
        with self.assertRaisesRegex(NativeReadError,'packet_mapping_changed'): memory.gather()

    def test_own_read_budget_time_after_return_and_phase_restoration(self):
        memory = SettingsDialogMemory()
        with self.assertRaisesRegex(ValueError,'read_budget_exceeded'): memory.gather(max_reads=1)
        for value in (0,True,33):
            with self.subTest(max_rows=value), self.assertRaises(ValueError): SettingsDialogMemory().gather(max_rows=value)
        clock=[0.]
        def slow(*args): clock[0]=4.;return b'x'
        with patch.object(module.time,'monotonic',side_effect=lambda:clock[0]):
            reader=module._Reads(SimpleNamespace(read=slow),10,3)
            with self.assertRaisesRegex(ValueError,'time_budget_exceeded'):
                reader.read(0x10000,1,0x20000,0x10000,1)
        memory = SettingsDialogMemory()
        def before(packet,chain,named):
            self.io=packet.io
            self.io.phase='caller_phase'
            memory.pack(memory.s(memory.root_info)+0x316,'<B',1)
        with self.assertRaises(ValueError): memory.gather(before=before)
        self.assertEqual(self.io.phase,'caller_phase')


if __name__ == '__main__':
    unittest.main()
