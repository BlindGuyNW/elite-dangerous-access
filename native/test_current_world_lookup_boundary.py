"""Current lookup owner, first virtual slot and raw-prefix boundaries."""
import hashlib
import struct
import unittest

from native import current_world_activity as module
from native.test_current_world_activity import Memory


class LookupMemory(Memory):
    def __init__(self, lookup_target=0x210000):
        super().__init__()
        self.service_route(target=module.CONTEXT_RESULT_SLOT20)
        self.returned = self.alloc(0x140)
        self.lookup = self.alloc(8)
        self.lookup_table = 0x5204000
        self.lookup_target = lookup_target
        self.slot = self.returned + 0x138
        self.pack(self.context + 8, '<Q', self.returned)
        self.pack(self.returned, '<Q', self.module_base + module.CONTEXT_RESULT_TABLE)
        self.pack(self.slot, '<Q', self.lookup)
        self.pack(self.lookup, '<Q', self.module_base + self.lookup_table)
        self.modules[module.CONTEXT_RESULT_TABLE + 0x20] = struct.pack(
            '<Q', self.module_base + module.CONTEXT_RESULT_SLOT20)
        self.modules[module.CONTEXT_RESULT_SLOT20] = bytes.fromhex('488b8138010000c3') + bytes(16)
        self.modules[self.lookup_table] = struct.pack('<Q', self.module_base + lookup_target)
        self.prefix = bytes(range(min(24, module.TEXT_END - lookup_target)))
        self.modules[lookup_target] = self.prefix


class WorldLookupBoundaryTests(unittest.TestCase):
    def test_exact_leaf_reads_owned_pointer_then_slot_zero_only(self):
        for published in (False, True):
            with self.subTest(published=published):
                m = LookupMemory()
                result = m.collect(published=published)
                route = result['context_boundary']
                self.assertEqual(route['state'], 'leaf_result_lookup_slot0_requires_review')
                self.assertEqual(route['lookup_object_owner_slot'], hex(m.slot))
                self.assertEqual(route['lookup_object_pointer'], hex(m.lookup))
                self.assertEqual(route['lookup_object_vtable_rva'], hex(m.lookup_table))
                self.assertEqual(route['lookup_slot0_target_rva'], hex(m.lookup_target))
                self.assertEqual(route['lookup_slot0_prefix_size'], 24)
                self.assertEqual(route['lookup_slot0_prefix_hex'], m.prefix.hex())
                self.assertEqual(route['lookup_slot0_prefix_sha256'], hashlib.sha256(m.prefix).hexdigest())
                self.assertGreaterEqual(m.requests.count((m.slot, 8, m.context + 8, m.returned, 0x140)), 2)
                self.assertEqual([r for r in m.requests if r[3] == m.lookup],
                                 [(m.lookup, 8, m.slot, m.lookup, 8)] * 2)
                self.assertFalse(route['method_execution_observed'])
                self.assertFalse(route['actual_service_resolution_observed'])
                self.assertIsNone(result['current_world'])
                self.assertFalse(result['product_eligible'])

    def test_other_table_or_slot20_target_never_reads_field(self):
        for change in ('vtable', 'target'):
            with self.subTest(change=change):
                m = LookupMemory()
                if change == 'vtable':
                    m.pack(m.returned, '<Q', m.module_base + m.returned_vt)
                else:
                    target = 0x200000
                    m.modules[module.CONTEXT_RESULT_TABLE + 0x20] = struct.pack('<Q', m.module_base + target)
                    m.modules[target] = m.modules[module.CONTEXT_RESULT_SLOT20]
                route = m.collect()['context_boundary']
                self.assertEqual(route['state'], 'leaf_result_slot20_requires_review')
                self.assertFalse(any(row[0] == m.slot for row in m.requests))

    def test_changed_field_offset_or_return_instruction_fails_before_lookup(self):
        for offset in (3, 7):
            with self.subTest(offset=offset):
                m = LookupMemory()
                code = bytearray(m.modules[module.CONTEXT_RESULT_SLOT20])
                code[offset] ^= 1
                m.modules[module.CONTEXT_RESULT_SLOT20] = bytes(code)
                with self.assertRaisesRegex(ValueError, 'reviewed_leaf_result_slot20_instruction_changed'):
                    m.collect()
                self.assertFalse(any(row[0] == m.slot for row in m.requests))

    def test_null_alias_and_unaligned_do_not_follow_pointer(self):
        m = LookupMemory()
        m.pack(m.slot, '<Q', 0)
        route = m.collect()['context_boundary']
        self.assertEqual(route['state'], 'leaf_result_lookup_pointer_null')
        self.assertNotIn('lookup_slot0_target_rva', route)
        for target in ('parent', 'context', 'returned', 'unaligned'):
            with self.subTest(target=target):
                m = LookupMemory()
                pointer = m.lookup + 1 if target == 'unaligned' else getattr(m, target)
                m.pack(m.slot, '<Q', pointer)
                with self.assertRaisesRegex(ValueError, 'leaf_result_lookup_object_alias|invalid_pointer'):
                    m.collect()
                self.assertFalse(any(row[2] == m.slot for row in m.requests))

    def test_foreign_table_and_target_stay_unresolved(self):
        for change in ('table', 'target'):
            with self.subTest(change=change):
                m = LookupMemory()
                if change == 'table':
                    m.pack(m.lookup, '<Q', m.module_base + m.lookup_target)
                    state = 'leaf_result_lookup_vtable_outside_reviewed_image'
                else:
                    m.modules[m.lookup_table] = struct.pack('<Q', m.module_base + module.TEXT_END)
                    state = 'leaf_result_lookup_slot0_outside_reviewed_text'
                route = m.collect()['context_boundary']
                self.assertEqual(route['state'], state)
                self.assertNotIn('lookup_slot0_prefix_hex', route)

    def test_lookup_prefix_stops_at_text_end(self):
        m = LookupMemory(lookup_target=module.TEXT_END - 3)
        route = m.collect()['context_boundary']
        self.assertEqual(route['lookup_slot0_prefix_size'], 3)
        self.assertEqual(route['lookup_slot0_prefix_hex'], '000102')

    def test_owned_field_or_object_change_and_packet_swap_reject(self):
        for change in ('pointer', 'vtable', 'packet'):
            with self.subTest(change=change):
                m = LookupMemory()

                def mutate(address, _size, count):
                    if change == 'pointer' and address == m.slot and count == 2:
                        m.pack(m.slot, '<Q', 0)
                    if address == m.lookup and count == 2:
                        if change == 'vtable':
                            m.pack(m.lookup, '<Q', m.module_base + m.lookup_table + 8)
                        elif change == 'packet':
                            m.packet_id += 1

                m.on_read = mutate
                with self.assertRaisesRegex(ValueError, 'dependency_changed|native_packet_changed'):
                    m.collect()

    def test_last_virtual_slot_and_code_are_rechecked(self):
        for role in ('slot', 'prefix'):
            with self.subTest(role=role):
                m = LookupMemory()
                target = m.lookup_table if role == 'slot' else m.lookup_target
                original = m.module_read
                calls = []

                def drift(rva, size):
                    value = original(rva, size)
                    if rva == target:
                        calls.append(rva)
                        if len(calls) == 2:
                            return bytes([value[0] ^ 1]) + value[1:]
                    return value

                m.module_read = drift
                with self.assertRaisesRegex(ValueError, 'dependency_changed'):
                    m.collect()
