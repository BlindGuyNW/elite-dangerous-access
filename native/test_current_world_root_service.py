"""Research fixture for the next currently owned service load. No game APIs."""
import hashlib
import struct
import sys
import unittest
from pathlib import Path


from native import current_world_activity as world
from native.test_current_world_service_lookup import Memory as LookupMemory


class Memory(LookupMemory):
    def __init__(self):
        super().__init__()
        self.service = self.alloc(0x570)
        self.holder = self.alloc(0xd0)
        self.returned_base = self.alloc(0x40)
        self.stored = self.returned_base + 0x30
        self.sibling = self.stored + 8
        self.sibling_vtable, self.sibling_target = 0x4ddf610, 0x200200
        self.pack(self.match + 16, '<Q', self.service)
        self.pack(self.service, '<Q', self.module_base + world.SERVICE_ROOT_TABLE)
        self.pack(self.service + 0x568, '<Q', self.holder)
        self.pack(self.holder + 0xc8, '<Q', self.stored)
        self.pack(self.sibling, '<Q', self.module_base + self.sibling_vtable)
        for offset, target in ((0, world.SERVICE_ROOT_SLOT0), (0x18, world.SERVICE_ROOT_SLOT18),
                               (0x38, world.SERVICE_ROOT_NAME_SLOT38)):
            self.modules[world.SERVICE_ROOT_TABLE + offset] = struct.pack('<Q', self.module_base + target)
        self.modules[world.SERVICE_ROOT_NAME_LITERAL] = b'Win64/Root\0'
        self.modules[self.sibling_vtable] = struct.pack('<Q', self.module_base + self.sibling_target)
        self.modules[self.sibling_target] = bytes(range(24))

    def module_read(self, rva, size):
        if rva == world.SERVICE_ROOT_SLOT18 and size == 24:
            self.command_id += 1
            return self.modules[rva][:24]
        return super().module_read(rva, size)


class Slot18Tests(unittest.TestCase):
    def test_current_owner_chain_follows_exact_sibling_not_unowned_adjusted_base(self):
        memory = Memory()
        report = memory.collect()
        boundary = report['context_boundary']
        self.assertEqual(boundary['state'], 'service_slot18_sibling_slot0_requires_review')
        self.assertEqual(boundary['service_lookup_result_reviewed_name'], 'Win64/Root')
        self.assertEqual(boundary['service_slot18_model_result'], hex(memory.returned_base))
        self.assertEqual(boundary['service_slot18_sibling_vptr_address'], hex(memory.sibling))
        self.assertEqual(boundary['service_slot18_sibling_slot0_target_rva'], hex(memory.sibling_target))
        self.assertEqual(boundary['service_slot18_sibling_slot0_prefix_sha256'],
                         hashlib.sha256(bytes(range(24))).hexdigest())
        for request in ((memory.service + 0x568, 8, memory.match + 16, memory.service, 0x570),
                        (memory.holder + 0xc8, 8, memory.service + 0x568, memory.holder, 0xd0),
                        (memory.sibling, 8, memory.holder + 0xc8, memory.stored, 16)):
            self.assertEqual(memory.requests.count(request), 2)
        self.assertFalse(any(row[0] == memory.returned_base or row[3] == memory.returned_base
                             for row in memory.requests))
        self.assertIsNone(boundary['service_slot18_holder_type'])
        self.assertIsNone(boundary['service_slot18_result_type'])
        self.assertIsNone(report['current_world'])
        self.assertFalse(report['product_eligible'])
        self.assertFalse(boundary['service_slot18_method_executed'])

    def test_nulls_and_foreign_boundary_remain_unknown_without_extra_reads(self):
        for mode in ('holder', 'stored', 'vtable', 'target'):
            with self.subTest(mode=mode):
                memory = Memory()
                if mode == 'holder':
                    memory.pack(memory.service + 0x568, '<Q', 0)
                    expected = 'service_slot18_holder_null'
                elif mode == 'stored':
                    memory.pack(memory.holder + 0xc8, '<Q', 0)
                    expected = 'service_slot18_stored_result_null'
                elif mode == 'vtable':
                    memory.pack(memory.sibling, '<Q', memory.module_base + 0x1000)
                    expected = 'service_slot18_sibling_vtable_outside_reviewed_image'
                else:
                    memory.modules[memory.sibling_vtable] = struct.pack('<Q', memory.module_base + world.TEXT_END)
                    expected = 'service_slot18_sibling_slot0_outside_reviewed_text'
                route = memory.collect()['context_boundary']
                self.assertEqual(route['state'], expected)
                self.assertNotIn('service_slot18_sibling_slot0_prefix_hex', route)
                if mode == 'holder':
                    self.assertFalse(any(row[0] == memory.holder + 0xc8 for row in memory.requests))
                if mode in ('holder', 'stored'):
                    self.assertFalse(any(row[0] == memory.sibling for row in memory.requests))

    def test_exact_code_after_prefix_helper_type_key_and_name_are_required(self):
        for rva, index in ((world.SERVICE_ROOT_SLOT18, 24), (world.SERVICE_HOLDER_GET, 10),
                           (world.SERVICE_ROOT_SLOT0, 2), (world.SERVICE_ROOT_NAME_SLOT38, 55),
                           (world.SERVICE_ROOT_NAME_LITERAL, 0)):
            with self.subTest(rva=hex(rva)):
                memory = Memory()
                original = bytearray(memory.modules[rva])
                original[index] ^= 1
                memory.modules[rva] = bytes(original)
                with self.assertRaisesRegex(ValueError, 'reviewed_.*_changed'):
                    memory.collect()
                self.assertFalse(any(row[0] == memory.service + 0x568 for row in memory.requests))

    def test_service_holder_and_stored_ranges_reject_alias_and_noncanonical_pointer(self):
        for role in ('service', 'holder', 'stored', 'unaligned', 'underflow'):
            with self.subTest(role=role):
                memory = Memory()
                if role == 'service':
                    prefix = world._CODE[world.SERVICE_ROOT_SLOT18][:48]
                    reads = world._Reads(memory, world.MAX_READS, world.MAX_SECONDS)
                    with self.assertRaisesRegex(ValueError, 'range_alias_or_outside'):
                        world._root_service_boundary(reads, memory.module_base,
                            {'service_lookup_result_slot18_prefix_hex': prefix}, memory.service,
                            memory.match + 16, ((memory.service + 8, memory.service + 16),))
                    self.assertFalse(any(row[0] == memory.service + 0x568 for row in memory.requests))
                    continue
                elif role == 'holder':
                    memory.pack(memory.service + 0x568, '<Q', memory.buckets)
                elif role == 'stored':
                    memory.pack(memory.holder + 0xc8, '<Q', memory.holder + 8)
                elif role == 'unaligned':
                    memory.pack(memory.holder + 0xc8, '<Q', memory.stored + 1)
                else:
                    memory.pack(memory.holder + 0xc8, '<Q', 0x10008)
                with self.assertRaisesRegex(ValueError, 'range_alias_or_outside|invalid_pointer'):
                    memory.collect()

    def test_final_reread_rejects_edited_holder_result_and_sibling(self):
        for role in ('holder', 'stored', 'sibling'):
            with self.subTest(role=role):
                memory = Memory()
                address = {'holder': memory.service + 0x568, 'stored': memory.holder + 0xc8,
                           'sibling': memory.sibling}[role]

                def changed(at, size, count):
                    if at == address and count == 2:
                        memory.pack(address, '<Q', 0)

                memory.on_read = changed
                with self.assertRaisesRegex(ValueError, 'dependency_changed'):
                    memory.collect()


if __name__ == '__main__':
    unittest.main()
