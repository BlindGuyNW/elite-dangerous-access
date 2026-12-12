"""Invented SessionPanel ownership and visible Vector; no process access."""
from copy import deepcopy
import struct
import unittest

from native.test_current_menu_content import Fixture
from native.test_help_menu_probe import HelpMemory
from native.current_menu_content import CurrentMenuUnsupported, VISIBLE_SCOPE
from native.current_menu_probe import Limits, number
from native.home_discovery import HomeDiscoveryPacket
from native.late_text_probe import read_late_text
from native.menu_watch_probe import WatchReads
from native.session_panel_semantics import SESSION_LIST, SESSION_PANEL, SESSION_ROW, SESSION_SKIN, read_session_list


class SessionPanelMemory(HelpMemory):
    def __init__(self):
        super().__init__(2)
        panel_traits = self.make_traits(SESSION_PANEL, [('list', 3, 0x288), ('rightHandSubHeading', 3, 0x290)])
        list_traits = self.make_traits(SESSION_LIST, [('_itemRendererContainer', 3, 0x250),
            ('_visibleItemRenderers', 3, 0x268), ('_isFocused', 5, 0x230),
            ('_isChildFocused', 5, 0x231), ('_focusedIndex', 6, 0x240)])
        row_traits = self.make_traits(SESSION_ROW, [('_isFocused', 5, 0x234), ('_skin', 3, 0x258),
                                                  ('_parentFocusElement', 3, 0x270)])
        skin_traits = self.make_traits(SESSION_SKIN, [('labelField', 3, 0x240)])
        self.panel_info = self.attach(self.panel_d, panel_traits)
        self.link(self.panel_info, 0x288, self.menu_info)
        self.set_traits(self.menu_info, list_traits)
        structural_traits = self.alloc(0x100)
        self.pack(structural_traits, '<Q', self.module_base + 0x4e15a88)
        self.set_traits(self.renderer_info, structural_traits)
        self.pack(number(self.renderer_info['as3']), '<Q', self.module_base + 0x4e15998)
        for index, row in enumerate(self.rows):
            self.set_traits(row, row_traits)
            self.link(row, 0x270, self.menu_info)
            self.set_traits(self.skins[index], skin_traits)
            self.set_text(self.label_nodes[index], ('First session', 'Second session')[index])
        label_traits = self.make_traits('core.components::Label', [('_skin', 3, 0x258)])
        preview_skin_traits = self.make_traits('elite.skins::TextAreaSkin', [('textField', 3, 0x240)])
        self.preview_label_d, self.preview_skin_d, self.preview_text_d = self.node(), self.node(), self.node(kind='text')
        self.preview_label = self.attach(self.preview_label_d, label_traits)
        self.preview_skin = self.attach(self.preview_skin_d, preview_skin_traits)
        self.preview_text = self.attach(self.preview_text_d, self.basic_t, text=True)
        self.link(self.panel_info, 0x290, self.preview_label)
        self.link(self.preview_label, 0x258, self.preview_skin)
        self.link(self.preview_skin, 0x240, self.preview_text)
        # Invented namespace objects for the three explicitly checked SlotInfo rows.
        for traits, index, kind, uri in ((panel_traits, 1, 0, ''),
                                         (label_traits, 0, 1, 'core.components:UIComponent'),
                                         (preview_skin_traits, 0, 0, '')):
            row_array = struct.unpack_from('<Q', self.data, traits + 0x38)[0]
            namespace = self.alloc(0x40)
            self.pack(namespace, '<Q', self.module_base + 0x04df93e0)
            self.pack(namespace + 0x28, '<B', kind)
            self.pack(namespace + 0x38, '<Q', self.string(uri))
            self.pack(row_array + index * 64 + 24, '<Q', namespace)

        self.set_children(self.panel_d, [self.menu_d, self.preview_label_d])
        self.set_children(self.preview_label_d, [self.preview_skin_d])
        self.set_children(self.preview_skin_d, [self.preview_text_d])
        self.set_text(self.preview_text_d, 'Pilot Assessment (Tutorial)\r')

    def set_traits(self, item, traits):
        self.pack(number(item['as3']) + 0x28, '<Q', traits)
        item['traits'] = hex(traits)

    def collect(self, index=0, *, named=None, focused_text_only=False):
        self.set_index(index)
        limits = Limits(max_requests=12000, max_seconds=20)
        self.begin(limits.max_requests, 20000)
        reads = WatchReads(self, limits)
        reads.pending_late_texts, reads.pending_text_validators = [], []
        packet = HomeDiscoveryPacket(reads, self.module_base)
        chain = {'root': hex(self.root), 'root_owner_slot': hex(self.stage + 0x110)}
        discovered = packet.collect_current_chain(chain, defer_text=True)
        assert discovered['view_class'] == SESSION_PANEL
        options = {'_focused_text_only': True} if focused_text_only else {}
        result = read_session_list(packet, chain, self.rows[index] if named is None else named, **options)
        return result, reads

    def complete(self, index=0):
        result, reads = self.collect(index)
        assert all(row['label'] is None for row in result['controls'])
        finish_texts(self, reads)
        return result


def finish_texts(memory, reads):
    reads.recheck()
    for packet, item, row, field in reads.pending_late_texts:
        late = read_late_text(packet, item, io=reads)
        row[field] = late['text']
        row[field + '_state'] = 'observed_text_pending_native_end'
        row[field + '_late_observation'] = late
    for validate in reads.pending_text_validators:
        validate()
    assert memory.end()['validated']


def projection_fixture(memory, result, reads):
    """Use the actual byte reader's output with an invented outer host envelope."""
    artifacts = reads.pending_late_texts[0][0].artifacts
    finish_texts(memory, reads)
    fixture = Fixture()
    fixture.root = deepcopy(result['root'])
    fixture.chain.update(root=fixture.root['display'], root_owner_slot=result['chain']['root_owner_slot'])
    fixture.candidate.update(root=deepcopy(fixture.root), chain=deepcopy(fixture.chain))
    fixture.details['input_route']['chain'] = deepcopy(fixture.chain)
    fixture.report['module_base'] = hex(memory.module_base)
    artifacts['home-summary.json']['chain'] = deepcopy(fixture.chain)
    result['chain'] = deepcopy(fixture.chain)
    fixture.details.update(menu_state=result['status'], menu=result, artifacts=artifacts,
                           named_and_content_focus_agree=True)
    selected = result['focused_candidate']
    fixture.focus(selected)
    label_path = selected['label_to_root']
    fixture.details['focus_input_scope']['focus_display_path'] = label_path[label_path.index(selected['display']):]
    fixture.input_route_gate()
    return fixture


def shift_renderer_child_slots(menu):
    for record in [*menu['controls'], *menu['logical_renderer_vector']['elements']]:
        record['display_owner_slot'] = hex(number(record['display_owner_slot']) + 0x1000)


class SessionPanelSemanticsTests(unittest.TestCase):
    def test_current_label_and_independent_preview_keep_list_proof(self):
        for index, preview in ((0, 'First session\r'), (1, 'First session\r'), (1, 'Second session\r')):
            with self.subTest(index=index, preview=preview):
                full_memory = SessionPanelMemory()
                full_memory.set_text(full_memory.preview_text_d, preview)
                full, full_reads = full_memory.collect(index)
                baseline = projection_fixture(full_memory, full, full_reads).prepare(
                    expected_module_base=full_memory.module_base)

                memory = SessionPanelMemory()
                memory.set_text(memory.preview_text_d, preview)
                result, reads = memory.collect(index, focused_text_only=True)
                self.assertEqual([(row is result['focused_candidate'], field)
                                  for _, _, row, field in reads.pending_late_texts],
                                 [(True, 'label'), (False, 'title')])
                actual = projection_fixture(memory, result, reads).prepare(
                    expected_module_base=memory.module_base)
                self.assertEqual(actual, baseline)
                self.assertEqual(actual.context_texts, (('preview_title', preview),))
                self.assertIsNone(actual.content.selected)
                self.assertEqual(result['renderer_row_memberships'], full['renderer_row_memberships'])
                self.assertEqual(result['logical_renderer_vector'], full['logical_renderer_vector'])
                self.assertEqual([row['fields'] for row in result['controls']],
                                 [row['fields'] for row in full['controls']])
                self.assertIsNone(result['controls'][1 - index]['label'])
                self.assertLess(reads.count, full_reads.count)

    def test_current_label_path_rechecks_sibling_focus(self):
        memory = SessionPanelMemory()
        _, reads = memory.collect(0, focused_text_only=True)
        memory.pack(number(memory.rows[1]['as3']) + 0x234, '<B', 1)
        with self.assertRaisesRegex(ValueError, 'packet_value_changed'):
            finish_texts(memory, reads)

    def test_current_vector_labels_and_focus_follow_same_panel_across_reads(self):
        memory = SessionPanelMemory()
        # Physical child order does not become a logical row index.
        memory.set_children(memory.renderer_d, [number(row['display']) for row in reversed(memory.rows)])
        for index, label in enumerate(('First session', 'Second session')):
            with self.subTest(index=index):
                result = memory.complete(index)
                self.assertEqual([row['label'] for row in result['controls']], ['First session', 'Second session'])
                self.assertEqual([row['display_child_index'] for row in result['controls']], [1, 0])
                self.assertEqual(result['focused_candidate']['label'], label)
                self.assertEqual(result['logical_renderer_vector']['count'], 2)
                self.assertIsNone(result['renderer']['class'])
                self.assertFalse(result['product_eligible'])

    def test_wrong_list_owner_renderer_type_or_logical_rows_are_rejected(self):
        for case, error in (('list_owner', 'current_class_not_expected_help_type'),
                            ('renderer_type', 'session_list_renderer_native_type_unsupported'),
                            ('vector', 'hmenu_renderer_vector_duplicate_instance'),
                            ('child_focus', 'session_list_child_focus_unverified')):
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, error):
                memory = SessionPanelMemory()
                if case == 'list_owner':
                    memory.link(memory.panel_info, 0x288, memory.rows[0])
                elif case == 'renderer_type':
                    memory.pack(number(memory.renderer_info['as3']), '<Q', memory.module_base + 0x4e15b00)
                elif case == 'vector':
                    memory.set_logical_rows([memory.rows[0], memory.rows[0]])
                else:
                    memory.pack(number(memory.menu_info['as3']) + 0x231, '<B', 0)
                memory.collect()

    def test_competing_display_child_or_named_focus_disagreement_is_rejected(self):
        memory = SessionPanelMemory()
        with self.assertRaisesRegex(ValueError, 'session_list_named_and_indexed_focus_disagree'):
            memory.collect(named=memory.rows[1])
        memory = SessionPanelMemory()
        memory.set_children(memory.renderer_d, [*(number(row['display']) for row in memory.rows), memory.node()])
        with self.assertRaisesRegex(ValueError, 'hmenu_unlisted_child_not_verified_hidden'):
            memory.collect()

    def test_list_projection_preserves_visible_scope_and_rejects_mixed_proof(self):
        memory = SessionPanelMemory()
        result, reads = memory.collect(1)
        fixture = projection_fixture(memory, result, reads)
        prepared = fixture.prepare(expected_module_base=memory.module_base)
        self.assertEqual(prepared.content.label, 'Second session')
        self.assertEqual((prepared.content.position, prepared.content.count), (2, 2))
        self.assertEqual(prepared.content.position_scope, VISIBLE_SCOPE)
        self.assertIsNone(prepared.content.selected)
        self.assertIsNone(prepared.content.enabled)
        mutations = {
            'invented_renderer_class': lambda m: m['renderer'].update({'class': {}}),
            'unknown_renderer_vtable': lambda m: m['renderer'].update(instance_vtable_rva='0x4e15b00'),
            'renderer_owner': lambda m: m['renderer'].update(owner_slot='0xdead0000'),
            'native_display_bridge': lambda m: m['renderer'].update(display_bridge_roundtrip_verified=False),
            'wrong_list': lambda m: m['list_binding'].update(value=m['renderer']['as3']),
            'noncanonical_focus': lambda m: m['list']['fields']['_isChildFocused'].update(value=1),
            'index_mismatch': lambda m: m['list']['fields']['_focusedIndex'].update(value=0),
            'vector_owner': lambda m: m['logical_renderer_vector'].update(owner_slot='0xdead0000'),
            'weak_vector_value': lambda m: m['logical_renderer_vector']['elements'][1].update(flags='0x20c'),
            'unowned_vector_value': lambda m: m['logical_renderer_vector']['elements'][1].update(value_address='0x11110000'),
            'different_display_owner': lambda m: m['logical_renderer_vector']['elements'][1].update(display_owner_slot='0x11110000'),
            'incorrect_display_array': lambda m: (m['logical_renderer_vector']['elements'][1].update(
                display_owner_slot='0x11110000'), m['controls'][1].update(display_owner_slot='0x11110000')),
            'relocated_display_array': shift_renderer_child_slots,
            'missing_renderer_row_memberships': lambda m: m.pop('renderer_row_memberships'),
            'wrong_membership_parent': lambda m: m['renderer_row_memberships'][1].update(parent=m['list']['display']),
            'mixed_focus_parent': lambda m: m['focused_row_parent'].update(owner_slot='0xdead0000'),
            'nonunique_panel': lambda m: m['panel_membership'].update(parent_child_count=2),
            'missing_late_proof': lambda m: m['focused_candidate'].pop('label_late_observation'),
        }
        for case, mutate in mutations.items():
            fixture.details['menu'] = deepcopy(result)
            mutate(fixture.details['menu'])
            with self.subTest(case=case), self.assertRaises(CurrentMenuUnsupported):
                fixture.prepare(expected_module_base=memory.module_base)

    def test_actions_project_owned_current_button_without_list_position(self):
        from native.test_session_panel_actions import ActionMemory
        for back in (False, True):
            with self.subTest(back=back):
                memory = ActionMemory(back=back)
                result, reads = memory.action()
                fixture = projection_fixture(memory, result, reads)
                projected = fixture.prepare(expected_module_base=memory.module_base)
                self.assertEqual(projected.content.label, 'Cancel' if back else 'Old tutorial label')
                self.assertEqual(projected.content.role, 'button')
                self.assertIsNone(projected.content.position)
                self.assertIsNone(projected.content.selected)
                fixture.details['menu']['list']['fields']['_isChildFocused']['value'] = True
                with self.assertRaisesRegex(CurrentMenuUnsupported, 'session_branch_focus_disagrees'):
                    fixture.prepare(expected_module_base=memory.module_base)
