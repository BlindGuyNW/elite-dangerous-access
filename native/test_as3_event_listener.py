"""Invented callback-owned listener tables; no process or VM access."""
import struct
import unittest
from unittest.mock import patch

from native.as3_event_listener import (BUILD_ID, INSTANCE, PARENT_TRAITS,
                                        read_event_listener_storage)
from native.test_ui_input_bound_receiver import BoundMemory


class ListenerMemory(BoundMemory):
    def __init__(self):
        super().__init__()
        self.pack(self.s, '<Q', self.base + INSTANCE)
        parent = self.alloc(0x40)
        self.pack(parent, '<Q', self.base + PARENT_TRAITS)
        self.pack(self.t + 0xb0, '<Q', parent)
        self.pack(self.t + 0xe0, '<Q', self.text('InputManager'))
        namespace = struct.unpack_from('<Q', self.data, self.t + 0xd8)[0]
        self.pack(namespace + 0x38, '<Q', self.text('core.input'))
        self.storage = self.alloc(24)
        self.pack(self.s + 0x40, '<2Q', self.vm, self.storage)
        self.table = self.alloc(16 + 8 * 24)
        self.pack(self.storage + 8, '<Q', self.table)
        self.pack(self.table, '<2Q', 2, 7)
        for index in range(8):
            self.pack(self.table + 16 + 24 * index, '<q', -2)
        self.arrays, self.event_nodes = [], []
        for index, link, event, priorities in ((1, 3, 'buttonDown', (100, -5)),
                                                (3, -1, 'buttonUp', (10,))):
            node = self.text(event)
            self.pack(node + 0x1c, '<I', 1 if index == 1 else 9)
            array = self.alloc(24)
            data = self.alloc(40 * len(priorities))
            self.pack(array, '<3Q', data, len(priorities), len(priorities))
            for item, priority in enumerate(priorities):
                self.pack(data + item * 40, '<i', priority)
                self.pack(data + item * 40 + 8, '<I', 0xe if item == 0 else 0x20e)
                self.pack(data + item * 40 + 24, '<Q', self.s)
            self.pack(self.table + 16 + 24 * index, '<qQQ', link, node, array)
            self.arrays.append((array, data))
            self.event_nodes.append(node)
        self.target = {'receiver': hex(self.s), 'traits': hex(self.t),
            'tagged_payload': hex(self.s + 2), 'payload_owner_slot': hex(self.cb + 0x30),
            'object_vtable_rva': hex(INSTANCE), 'registered_receiver_metadata_verified': True,
            'class': {'qualified_name': 'core.input::InputManager'}}

    def inspect_listeners(self, **options):
        return read_event_listener_storage(self.read, self.object_read,
            build_id=BUILD_ID, module_base=self.base, target=self.target, **options)


class ListenerTests(unittest.TestCase):
    def test_current_traits_proof_reads_owned_type_and_parent_fields(self):
        memory = ListenerMemory()
        full = memory.inspect_listeners()
        self.assertIn((memory.t, 0xb8, memory.s + 0x28, memory.t, 0xb8), memory.calls)
        memory.pack(memory.t + 0x20, '<B', 1)
        memory.calls.clear()
        current = memory.inspect_listeners(_receiver_type_fields_only=True)
        for address in (memory.t, memory.t + 0xb0):
            self.assertIn((address, 8, memory.s + 0x28, memory.t, 0xf0), memory.calls)
        self.assertNotIn((memory.t, 0xb8, memory.s + 0x28, memory.t, 0xb8), memory.calls)
        for key in ('prefix_hex', 'class', 'storage', 'tables', 'total_listeners'):
            self.assertEqual(current[key], full[key])
        memory.pack(memory.t + 0xb0, '<Q', memory.alloc(8))
        with self.assertRaisesRegex(ValueError, 'listener_native_parent_type'):
            memory.inspect_listeners(_receiver_type_fields_only=True)

    def test_collision_chain_names_priority_and_raw_weak_value(self):
        memory = ListenerMemory()
        result = memory.inspect_listeners()
        events = result['tables']['noncapture']['events']
        self.assertEqual([entry['event']['name'] for entry in events], ['buttonDown', 'buttonUp'])
        self.assertEqual([row['priority'] for row in events[0]['listeners']['listeners']], [100, -5])
        self.assertTrue(events[0]['listeners']['listeners'][1]['weak_flag_raw'])
        self.assertFalse(result['actual_event_delivery_verified'])
        self.assertFalse(result['product_eligible'])
        self.assertEqual(result['total_listeners'], 3)
        self.assertTrue(result['caller_packet_end_required'])

    def test_capture_storage_and_delegate_are_separate_observations(self):
        memory = ListenerMemory()
        memory.pack(memory.storage, '<Q', memory.table)
        memory.pack(memory.storage + 8, '<Q', 0)
        memory.pack(memory.s + 0x58, '<Q', memory.c)
        result = memory.inspect_listeners()
        self.assertEqual(len(result['tables']['capture']['events']), 2)
        self.assertEqual(result['tables']['noncapture']['state'], 'null_table')
        self.assertTrue(result['dispatch_delegation_present'])
        self.assertIsNone(result['delegated_target_semantics'])

    def test_null_storage_does_not_prove_input_disabled(self):
        memory = ListenerMemory()
        memory.pack(memory.s + 0x48, '<Q', 0)
        result = memory.inspect_listeners()
        self.assertEqual(result['tables'], {})
        self.assertFalse(result['current_input_exclusivity_verified'])

    def test_corrupt_table_count_mask_link_chain_and_duplicate_rejected(self):
        for change in ('count', 'capacity', 'link', 'cycle', 'empty_link', 'wrong_home', 'duplicate_node', 'duplicate_name'):
            memory = ListenerMemory()
            first, second = memory.table + 40, memory.table + 88
            if change == 'count': memory.pack(memory.table, '<Q', 1)
            elif change == 'capacity': memory.pack(memory.table + 8, '<Q', 127)
            elif change == 'link': memory.pack(first, '<q', 8)
            elif change == 'cycle': memory.pack(second, '<q', 1)
            elif change == 'empty_link': memory.pack(first, '<q', 2)
            elif change == 'wrong_home': memory.pack(memory.event_nodes[1] + 0x1c, '<I', 4)
            elif change == 'duplicate_node': memory.pack(second + 8, '<Q', memory.event_nodes[0])
            else:
                new = memory.text('buttonDown')
                memory.pack(new + 0x1c, '<I', 9)
                memory.pack(second + 8, '<Q', new)
            with self.subTest(change=change), self.assertRaises(ValueError):
                memory.inspect_listeners()

    def test_array_bounds_priority_and_event_string_rejected(self):
        for change in ('count', 'order', 'string', 'pointer'):
            memory = ListenerMemory()
            array, data = memory.arrays[0]
            if change == 'count': memory.pack(array + 8, '<Q', 65)
            elif change == 'order': memory.pack(data + 40, '<i', 101)
            elif change == 'string': memory.pack(memory.event_nodes[0] + 32, '<I', 257)
            else: memory.pack(array, '<Q', data + 1)
            with self.subTest(change=change), self.assertRaises(ValueError):
                memory.inspect_listeners()

    def test_current_owner_native_type_parent_and_class_required(self):
        for change in ('owner', 'type', 'traits', 'parent', 'class'):
            memory = ListenerMemory()
            if change == 'owner': memory.pack(memory.cb + 0x30, '<Q', memory.s + 0x12)
            elif change == 'type': memory.pack(memory.s, '<Q', memory.base + INSTANCE + 8)
            elif change == 'traits': memory.pack(memory.s + 0x28, '<Q', memory.t + 8)
            elif change == 'parent': memory.pack(memory.t + 0xb0, '<Q', memory.t)
            else: memory.pack(memory.t + 0xe0, '<Q', memory.text('Other'))
            with self.subTest(change=change), self.assertRaises(ValueError):
                memory.inspect_listeners()

    def test_read_limit_late_read_and_overlapping_change_rejected(self):
        memory = ListenerMemory()
        with self.assertRaisesRegex(ValueError, 'read_or_byte_limit'):
            memory.inspect_listeners(max_reads=1)
        memory, tick = ListenerMemory(), [0.0]
        def late(*args):
            raw = memory.read(*args)
            tick[0] = 4.0
            return raw
        with patch('native.as3_event_listener.time.monotonic', side_effect=lambda: tick[0]), \
                self.assertRaisesRegex(ValueError, 'time_limit'):
            read_event_listener_storage(late, memory.object_read, build_id=BUILD_ID,
                module_base=memory.base, target=memory.target)
        memory = ListenerMemory()
        def changed_object(*args):
            snap = memory.object_read(*args)
            snap[(0x28, 8)] = struct.pack('<Q', memory.t + 8)
            return snap
        with self.assertRaisesRegex(ValueError, 'traits_mismatch'):
            read_event_listener_storage(memory.read, changed_object, build_id=BUILD_ID,
                module_base=memory.base, target=memory.target)


if __name__ == '__main__':
    unittest.main()
