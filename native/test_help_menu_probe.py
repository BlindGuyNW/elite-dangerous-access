"""Invented Help scene; no live game, screenshot, input or NVDA access."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import struct
import unittest
from unittest.mock import patch

from native.test_current_menu_probe import MemoryFixture
from native.test_menu_watch_probe import WatchMemory
from native.help_menu_probe import (BUILD_ID, HelpPlan, Limits, MenuPacket, TEXT_BRIDGE_VTABLE,
    TEXT_INSTANCE_VTABLE, VECTOR_OBJECT_VTABLE, VECTOR_STORAGE_VTABLE, VT, WatchReads, probe)
from native.as3_catalog import catalog_slots


class HelpMemory(MemoryFixture):
    begin = WatchMemory.begin
    end = WatchMemory.end

    def __init__(self, count=4):
        super().__init__()
        self.game = {'pid': 12, 'creation': 34, 'path': str(Path(__file__).resolve())}
        self.build_id, self.packet_id, self.end_failure = BUILD_ID, None, False
        self.catalogs, self.names = {}, {}
        self.root_t = self.make_traits('MainMenuApp', [('content', 3, 0x1a0), ('isOpen', 5, 0x188), ('isClosing', 5, 0x189)])
        self.content_t = self.make_traits('components::Content', [('viewContainer', 3, 0x1b0)])
        self.view_t = self.make_traits('core.components::VBox', [('_content', 3, 0x1c0)])
        self.basic_t = self.make_traits('fixture::MovieClip', [])
        self.panel_t = self.make_traits('components.panels::HMenuPanel', [('menu', 3, 0x260)])
        self.menu_t = self.make_traits('core.components::HMenu', [('_isFocused', 5, 0x230),
            ('_isChildFocused', 5, 0x231), ('_focusedIndex', 6, 0x240), ('_itemRendererContainer', 3, 0x250),
            ('_enabled', 5, 0x232), ('_visibleItemRenderers', 3, 0x268)])
        self.row_t = self.make_traits('components::HMenuGlowButton', [('_isFocused', 5, 0x234),
            ('_enabled', 5, 0x235), ('_selectable', 5, 0x236), ('_skin', 3, 0x258)])
        self.skin_t = self.make_traits('skins::HMenuGlowButtonSkin', [('labelField', 3, 0x240)])
        self.root_info = self.attach(self.root, self.root_t)
        self.content_d, self.view_d, self.inner_d, self.panel_d, self.menu_d, self.renderer_d = [self.node() for _ in range(6)]
        self.content_info = self.attach(self.content_d, self.content_t)
        self.view_info = self.attach(self.view_d, self.view_t)
        self.inner_info = self.attach(self.inner_d, self.basic_t)
        self.panel_info = self.attach(self.panel_d, self.panel_t)
        self.menu_info = self.attach(self.menu_d, self.menu_t)
        self.renderer_info = self.attach(self.renderer_d, self.basic_t)
        self.link(self.root_info, 0x1a0, self.content_info)
        self.link(self.content_info, 0x1b0, self.view_info)
        self.link(self.view_info, 0x1c0, self.inner_info)
        self.link(self.panel_info, 0x260, self.menu_info)
        self.link(self.menu_info, 0x250, self.renderer_info)
        self.pack(int(self.root_info['as3'], 0) + 0x188, '<2B', 1, 0)
        self.pack(int(self.menu_info['as3'], 0) + 0x230, '<3B', 0, 1, 1)
        self.root_padding, self.menu_padding = self.node(), self.node()
        self.set_children(self.root, [self.root_padding])
        self.set_children(self.root_padding, [self.content_d])
        self.set_children(self.content_d, [self.view_d])
        self.set_children(self.view_d, [self.inner_d])
        self.set_children(self.inner_d, [self.panel_d])
        self.set_children(self.panel_d, [self.menu_d])
        self.set_children(self.menu_d, [self.menu_padding])
        self.set_children(self.menu_padding, [self.renderer_d])
        self.rows, self.skins, self.label_nodes, self.label_instances, self.buffers, self.decorations = [], [], [], [], [], []
        labels = ['Report Issue', 'Frontier Support', 'Stuck Recovery', 'Resync local data', 'Additional help']
        for i in range(count):
            d, skin_d, padding, label_d, decoration = self.node(), self.node(), self.node(), self.node(kind='text'), self.node()
            row, skin = self.attach(d, self.row_t), self.attach(skin_d, self.skin_t)
            label = self.attach(label_d, self.basic_t, text=True)
            self.link(row, 0x258, skin)
            self.link(skin, 0x240, label)
            self.pack(int(row['as3'], 0) + 0x234, '<3B', int(i == 0), 1, 1)
            self.set_children(d, [skin_d])
            self.set_children(skin_d, [decoration, padding])
            self.set_children(padding, [label_d])
            # Deliberately unreadable as a semantic node. Only its array pointer
            # may be inspected; a decorative subtree walk would fail this test.
            self.pack(decoration, '<Q', self.module_base + 0xdeadbeef)
            self.buffers.append(self.set_text(label_d, labels[i]))
            self.rows.append(row)
            self.skins.append(skin)
            self.label_nodes.append(label_d)
            self.label_instances.append(label)
            self.decorations.append(decoration)
        self.set_children(self.renderer_d, [int(row['display'], 0) for row in self.rows])
        self.vector = self.alloc(0x78)
        self.pack(self.vector, '<Q', self.module_base + VECTOR_OBJECT_VTABLE)
        self.pack(self.vector + 0x40, '<Q', self.module_base + VECTOR_STORAGE_VTABLE)
        self.pack(int(self.menu_info['as3'], 0) + 0x268, '<Q', self.vector)
        self.set_logical_rows(self.rows)
        self.set_index(0)
        # Metadata catalogs use the same read contract; no game/process exists.
        for item in (self.root_info, self.content_info, self.view_info, self.panel_info,
                     self.menu_info, *self.rows, *self.skins):
            t = int(item['traits'], 0)
            if t not in self.catalogs:
                self.catalogs[t] = catalog_slots(self.read, build_id=BUILD_ID,
                    instance=int(item['as3'], 0), instance_owner_slot=int(item['owner_slot'], 0), traits=t)
        chain = MenuPacket(WatchReads(self, Limits()), self.module_base, []).chain(self.activity)
        now = datetime.now(timezone.utc).isoformat()
        common = {'game': self.game, 'session_id': 'fixture-help', 'build_id': BUILD_ID,
                  'complete': True, 'product_eligible': False, 'finished_at': now}
        panel = {**common, 'chain': chain, 'root_app': self.root_info,
            'content': self.content_info, 'view_container': self.view_info,
            'inner': self.inner_info, 'panels': [self.panel_info]}
        renderer = {**common, 'nodes': [self.panel_info, self.menu_info], 'controls': self.rows,
            'discovered_nodes': [{'path': [], 'address': self.renderer_d,
                                  'owner_slot': int(self.renderer_info['as3'], 0) + 0x88}],
            'catalogs': {hex(t): c for t, c in self.catalogs.items()}}
        skins = {**common, 'chain': chain, 'controls': [{'skin_traits': hex(self.skin_t)}]}
        self.plan = HelpPlan(panel, renderer, skins, [], self.game, 'fixture-help', self.module_base)
        self.command_id, self.requests, self.counts = 0, [], {}

    def make_traits(self, qualified, fields):
        t, namespace = self.alloc(0x100), self.alloc(0x40)
        uri, name = qualified.rsplit('::', 1) if '::' in qualified else ('', qualified)
        self.pack(t, '<Q', self.module_base + 0x04eaa590)
        self.pack(t + 0xd8, '<2Q', namespace, self.string(name))
        self.pack(namespace + 0x38, '<Q', self.string(uri))
        array = self.alloc(max(64 * len(fields), 1))
        self.pack(t + 0x28, '<4Q', 0, 0, array, len(fields))
        for index, (field, kind, offset) in enumerate(fields):
            self.pack(array + 64 * index, '<QqIi', self.string(field), -1, kind << 6, offset)
        self.names[t] = qualified
        return t

    def attach(self, d, traits, text=False):
        s, index = self.alloc(0x400), 0x52 if text else 0x50
        self.pack(d + 0x6d, '<B', index)
        interface = d + index * 4
        self.pack(interface, '<4Q', self.module_base + (TEXT_BRIDGE_VTABLE if text else VT['movieclip_bridge']), s, 0, d)
        self.pack(s, '<Q', self.module_base + (TEXT_INSTANCE_VTABLE if text else 0x04ec3fe0))
        self.pack(s + 0x28, '<Q', traits)
        self.pack(s + 0x88, '<Q', d)
        return {'as3': hex(s), 'owner_slot': hex(interface + 8), 'traits': hex(traits), 'display': hex(d),
                'class': {'qualified_name': self.names[traits]}}

    def link(self, parent, offset, child):
        slot = int(parent['as3'], 0) + offset
        self.pack(slot, '<Q', int(child['as3'], 0))
        child['owner_slot'] = hex(slot)

    def set_index(self, index, flags=True):
        self.pack(int(self.menu_info['as3'], 0) + 0x240, '<i', index)
        if flags:
            for i, row in enumerate(self.rows):
                self.pack(int(row['as3'], 0) + 0x234, '<B', int(i == index))

    def set_logical_rows(self, rows):
        self.vector_data = self.alloc(max(32 * len(rows), 1))
        self.pack(self.vector + 0x58, '<3Q', self.vector_data, len(rows), len(rows))
        for index, row in enumerate(rows):
            # The upper dword is opaque Value metadata, not a pointer or kind.
            self.pack(self.vector_data + 32 * index, '<II3Q', 0xc, 0x2f, 0, int(row['as3'], 0), 0)

    def capture(self, **kwargs):
        return probe(self, self.plan, **kwargs)


class HelpProbeTests(unittest.TestCase):
    def test_direct_current_scope_focus_and_labels_skip_decorative_objects(self):
        memory = HelpMemory()
        result = memory.capture()
        self.assertTrue(result['packet_consistent'], result.get('error'))
        self.assertEqual(result['current_renderer_count'], 4)
        self.assertEqual([row['label'] for row in result['controls']],
                         ['Report Issue', 'Frontier Support', 'Stuck Recovery', 'Resync local data'])
        self.assertEqual(result['focused_candidate']['label'], 'Report Issue')
        self.assertTrue(result['current_root_view_links_verified'])
        self.assertFalse(result['product_eligible'])
        self.assertFalse(result['active_view_verified'])
        self.assertFalse(result['modal_order_verified'])
        self.assertFalse(result['aba_excluded'])
        self.assertIsNone(result['generation'])
        self.assertFalse(any(address in memory.decorations for address, *_ in memory.requests))

    def test_runtime_count_is_not_a_fixed_four_row_assumption(self):
        for count in (1, 3, 5):
            memory = HelpMemory(count)
            result = memory.capture()
            self.assertTrue(result['packet_consistent'], result.get('error'))
            self.assertEqual(result['current_renderer_count'], count)
        memory = HelpMemory(5)
        # The same metadata plan supports a smaller current unique child list.
        memory.set_children(memory.renderer_d, [int(row['display'], 0) for row in memory.rows[:3]])
        memory.set_logical_rows(memory.rows[:3])
        result = memory.capture()
        self.assertTrue(result['packet_consistent'], result.get('error'))
        self.assertEqual(result['current_renderer_count'], 3)

    def test_index_and_focus_a_b_a_are_read_currently(self):
        memory = HelpMemory()
        labels = []
        for index in (0, 1, 0):
            memory.set_index(index)
            result = memory.capture()
            self.assertTrue(result['packet_consistent'], result.get('error'))
            labels.append(result['focused_candidate']['label'])
        self.assertEqual(labels, ['Report Issue', 'Frontier Support', 'Report Issue'])

    def test_logical_order_survives_reversed_and_permuted_display_children(self):
        for order in ((3, 2, 1, 0), (2, 0, 3, 1)):
            memory = HelpMemory()
            memory.set_children(memory.renderer_d, [int(memory.rows[i]['display'], 0) for i in order])
            for focused in (0, 1, 0):
                memory.set_index(focused)
                result = memory.capture()
                self.assertTrue(result['packet_consistent'], result.get('error'))
                self.assertEqual(result['focused_candidate']['index_zero_based'], focused)
                self.assertEqual(result['focused_candidate']['display_child_index'], order.index(focused))
                self.assertEqual(result['controls'][0]['label'], 'Report Issue')
                self.assertEqual(result['logical_renderer_vector']['order_source'],
                                 'current_visible_item_renderers_vector')

    def test_vector_type_value_count_uniqueness_and_independent_display_membership(self):
        for mode in ('vtable', 'storage_vtable', 'zero', 'too_many', 'high_length', 'unaligned_data',
                     'weak', 'wrong_kind', 'tagged', 'null', 'duplicate', 'nonmember', 'count'):
            memory = HelpMemory()
            if mode == 'vtable':
                memory.pack(memory.vector, '<Q', memory.module_base + 0x04df97a0)
            elif mode == 'storage_vtable':
                memory.pack(memory.vector + 0x40, '<Q', memory.module_base + 0x04df97a0)
            elif mode in ('zero', 'too_many', 'high_length'):
                memory.pack(memory.vector + 0x60, '<Q', {'zero': 0, 'too_many': 33, 'high_length': 2**32 + 4}[mode])
            elif mode == 'unaligned_data':
                memory.pack(memory.vector + 0x58, '<Q', memory.vector_data + 1)
            elif mode in ('weak', 'wrong_kind'):
                memory.pack(memory.vector_data, '<I', 0x20c if mode == 'weak' else 0xb)
            elif mode in ('tagged', 'null', 'duplicate'):
                value = {'tagged': int(memory.rows[0]['as3'], 0) | 2, 'null': 0,
                         'duplicate': int(memory.rows[1]['as3'], 0)}[mode]
                memory.pack(memory.vector_data + 0x10, '<Q', value)
            elif mode == 'nonmember':
                extra = memory.attach(memory.node(), memory.row_t)
                memory.pack(memory.vector_data + 0x10, '<Q', int(extra['as3'], 0))
            else:
                memory.set_children(memory.renderer_d, [int(row['display'], 0) for row in memory.rows[:3]])
            result = memory.capture()
            self.assertFalse(result['packet_consistent'], mode)
            self.assertIsNone(result['focused_candidate'], mode)

    def test_vector_binding_and_all_used_bytes_are_rechecked(self):
        for mode in ('binding', 'owner', 'payload', 'flags', 'length'):
            memory = HelpMemory()
            if mode == 'binding':
                field = next(row for row in memory.catalogs[memory.menu_t]['containers'][0]['slots']
                             if row['name'] == '_visibleItemRenderers')
                memory.pack(int(field['row_address'], 0) + 16, '<I', 6 << 6)
            else:
                address = {'owner': int(memory.menu_info['as3'], 0) + 0x268,
                           'payload': memory.vector_data, 'flags': memory.vector_data,
                           'length': memory.vector + 0x58}[mode]
                def change(where, size, count):
                    if where == address and count == 2:
                        offset = {'owner': 0, 'payload': 0x10, 'flags': 0, 'length': 8}[mode]
                        memory.data[where + offset] ^= 1
                memory.on_read = change
            result = memory.capture()
            self.assertFalse(result['packet_consistent'], mode)
            self.assertIsNone(result['focused_candidate'], mode)

    def test_label_text_is_current_not_old_source_or_screen_capitalization(self):
        memory = HelpMemory()
        memory.data[memory.buffers[0]:memory.buffers[0] + 24] = 'Current Text'.encode('utf-16-le')
        result = memory.capture()
        self.assertTrue(result['packet_consistent'], result.get('error'))
        self.assertEqual(result['focused_candidate']['label'], 'Current Text')

    def test_old_help_panel_under_changed_current_view_is_rejected(self):
        for mode in ('panel', 'view', 'closing', 'parent_membership'):
            memory = HelpMemory()
            if mode == 'panel':
                memory.set_children(memory.inner_d, [memory.node()])
            elif mode == 'view':
                memory.pack(int(memory.content_info['as3'], 0) + 0x1b0, '<Q', int(memory.inner_info['as3'], 0))
            elif mode == 'closing':
                memory.pack(int(memory.root_info['as3'], 0) + 0x189, '<B', 1)
            else:
                memory.set_children(memory.root_padding, [memory.node()])
            result = memory.capture()
            self.assertFalse(result['packet_consistent'], mode)
            self.assertIsNone(result['focused_candidate'])

    def test_duplicate_panel_or_renderer_and_invalid_count_are_unknown(self):
        for mode in ('panels', 'renderers', 'empty', 'too_many'):
            memory = HelpMemory()
            if mode == 'panels':
                memory.set_children(memory.inner_d, [memory.panel_d, memory.node()])
            elif mode == 'renderers':
                row = int(memory.rows[0]['display'], 0)
                memory.set_children(memory.renderer_d, [row, row])
            elif mode == 'empty':
                memory.set_children(memory.renderer_d, [])
            else:
                memory.pack(memory.renderer_d + 0xe0, '<Q', 33)
            result = memory.capture()
            self.assertFalse(result['packet_consistent'], mode)
            self.assertIsNone(result['focused_candidate'])

    def test_index_out_of_range_nonunique_or_disagreeing_focus_is_rejected(self):
        for mode in ('negative', 'range', 'disagree', 'duplicate', 'none', 'child_false'):
            memory = HelpMemory()
            if mode == 'negative':
                memory.set_index(-1, flags=False)
            elif mode == 'range':
                memory.set_index(4, flags=False)
            elif mode == 'disagree':
                memory.set_index(1, flags=False)
            elif mode == 'duplicate':
                memory.pack(int(memory.rows[1]['as3'], 0) + 0x234, '<B', 1)
            elif mode == 'none':
                memory.pack(int(memory.rows[0]['as3'], 0) + 0x234, '<B', 0)
            else:
                memory.pack(int(memory.menu_info['as3'], 0) + 0x231, '<B', 0)
            result = memory.capture()
            self.assertFalse(result['packet_consistent'], mode)
            self.assertIsNone(result['focused_candidate'])

    def test_used_name_type_offset_and_traits_are_rechecked(self):
        for mode in ('name', 'type', 'offset', 'traits'):
            memory = HelpMemory()
            group = memory.catalogs[memory.row_t]['containers'][0]
            field = next(x for x in group['slots'] if x['name'] == '_skin')
            row = int(field['row_address'], 0)
            if mode == 'name':
                node = struct.unpack_from('<Q', memory.data, row)[0]
                pointer = struct.unpack_from('<Q', memory.data, node)[0]
                memory.data[pointer] = ord('!')
            elif mode == 'type':
                memory.pack(row + 16, '<I', 6 << 6)
            elif mode == 'offset':
                memory.pack(row + 20, '<i', 0x260)
            else:
                memory.pack(int(memory.rows[0]['as3'], 0) + 0x28, '<Q', memory.skin_t)
            result = memory.capture()
            self.assertFalse(result['packet_consistent'], mode)
            self.assertIsNone(result['focused_candidate'])

    def test_boolean_values_are_canonical_even_for_enabled_and_selectable(self):
        for offset in (0x234, 0x235, 0x236):
            memory = HelpMemory()
            memory.pack(int(memory.rows[0]['as3'], 0) + offset, '<B', 2)
            result = memory.capture()
            self.assertFalse(result['packet_consistent'])
            self.assertEqual(result['error']['message'], 'help_noncanonical_boolean')

    def test_wrong_skin_label_parent_bridge_and_hidden_ancestor_are_rejected(self):
        for mode in ('skin', 'parent', 'member', 'bridge', 'hidden', 'tagged'):
            memory = HelpMemory()
            if mode == 'skin':
                memory.pack(int(memory.rows[0]['as3'], 0) + 0x258, '<Q', int(memory.skins[1]['as3'], 0))
            elif mode == 'parent':
                memory.pack(memory.label_nodes[0] + 0x38, '<Q', memory.menu_d)
            elif mode == 'member':
                parent = struct.unpack_from('<Q', memory.data, memory.label_nodes[0] + 0x38)[0]
                memory.set_children(parent, [memory.node()])
            elif mode == 'bridge':
                memory.pack(memory.label_nodes[0] + 0x148 + 24, '<Q', memory.label_nodes[1])
            elif mode == 'hidden':
                memory.pack(memory.root_padding + 0x6a, '<H', 0)
            else:
                memory.pack(int(memory.skins[0]['as3'], 0) + 0x240, '<Q', int(memory.label_instances[0]['as3'], 0) | 2)
            result = memory.capture()
            self.assertFalse(result['packet_consistent'], mode)
            self.assertIsNone(result['focused_candidate'])

    def test_text_change_on_recheck_and_native_end_failure_discard_candidate(self):
        for mode in ('text', 'end'):
            memory = HelpMemory()
            if mode == 'end':
                memory.end_failure = True
            else:
                def change(address, size, count):
                    if address == memory.buffers[0] and count == 2:
                        memory.data[address] ^= 1
                memory.on_read = change
            result = memory.capture()
            self.assertFalse(result['packet_consistent'], mode)
            self.assertIsNone(result['focused_candidate'])

    def test_wrong_process_expiry_and_late_final_response_are_not_accepted(self):
        memory = HelpMemory()
        memory.game = {**memory.game, 'creation': 35}
        self.assertFalse(memory.capture()['packet_consistent'])
        memory = HelpMemory()
        memory.plan.finished = datetime.now(timezone.utc) - timedelta(seconds=301)
        result = memory.capture()
        self.assertFalse(result['packet_consistent'])
        self.assertEqual(result['request_count'], 0)
        memory, clock = HelpMemory(), [0.0]
        memory.plan.monotonic_origin = 0
        original = memory.end
        def late():
            result = original()
            clock[0] = 2
            return result
        memory.end = late
        with patch('native.help_menu_probe.time.monotonic', side_effect=lambda: clock[0]):
            result = memory.capture(limits=Limits(max_seconds=1))
        self.assertFalse(result['packet_consistent'])
        self.assertEqual(result['error']['message'], 'help_deadline_exceeded_after_packet_end')

    def test_request_attempts_keep_exact_tuple_and_source_incomplete_is_rejected(self):
        memory, events = HelpMemory(), []
        memory.pack(memory.panel_d + 0x38, '<Q', 0)
        result = memory.capture(emit=events.append)
        self.assertFalse(result['packet_consistent'])
        self.assertTrue(any(x['kind'] == 'read' and len(x['request']) == 5 for x in events if x['event'] == 'attempt'))
        memory = HelpMemory()
        memory.plan.renderers['complete'] = False
        with self.assertRaises(ValueError):
            memory.plan.__post_init__()


if __name__ == '__main__':
    unittest.main()
