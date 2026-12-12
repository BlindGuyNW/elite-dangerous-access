"""Invented-memory registry tests; no process, game or VM access."""
import struct
import unittest
from unittest.mock import patch

from native.ui_input_callback_registry import (BUILD_ID, RESOURCE_VTABLE, INTERFACE_VTABLE,
    REGISTRY_VTABLE, handle_hash, read_input_callback_registry)


class RegistryMemory:
    def __init__(self):
        self.data = bytearray(0x80000)
        self.base, self.slot, self.e, self.q = 0x140000000, 0x10100, 0x11000, 0x12000
        self.array, self.n1, self.n2, self.cb = 0x13000, 0x14000, 0x14100, 0x15000
        self.handles = (19825, 19824)
        self.pack(self.slot, '<Q', self.e)
        self.pack(self.e, '<Q', self.base + RESOURCE_VTABLE)
        self.pack(self.e + 0x4e0, '<Q', self.base + INTERFACE_VTABLE)
        self.pack(self.e + 0x5c0, '<Q', self.e)
        self.pack(self.e + 0x600, '<Q', self.q)
        self.pack(self.e + 0x648, '<2H', *self.handles)
        self.pack(self.q, '<Q', self.base + REGISTRY_VTABLE)
        self.pack(self.q + 0x10, '<Q', self.e + 0x4e0)
        self.pack(self.q + 0x30, '<2Q', self.array, 17)
        self.pack(self.q + 0x48, '<Q', 2)
        self.data[self.q + 0x58] = 1
        for index in range(17):
            self.pack(self.array + index * 8, '<Q', self.array + index * 8)
        for node, handle in zip((self.n1, self.n2), self.handles):
            slot = self.array + 8 * (handle_hash(handle) % 17)
            following = struct.unpack_from('<Q', self.data, slot)[0]
            self.pack(slot, '<Q', node)
            self.pack(node, '<QH', following, handle)
            self.pack(node + 0x10, '<2Q', node + 0x10, node + 0x10)
        self.pack(self.n1 + 0x10, '<2Q', self.cb, self.cb)
        self.pack(self.cb, '<2Q', self.n1 + 0x10, self.n1 + 0x10)
        self.pack(self.cb + 0x20, '<Q', 0x16000)
        self.pack(self.cb + 0x28, '<I', 0x49)
        self.pack(self.cb + 0x30, '<2Q', 0x17002, 123)

    def pack(self, at, fmt, *values):
        struct.pack_into(fmt, self.data, at, *values)

    def read(self, address, size, slot, owner, span):
        if struct.unpack_from('<Q', self.data, slot)[0] != owner:
            raise ValueError('fixture_owner_mismatch')
        if not owner <= address < address + size <= owner + span or address + size > len(self.data):
            raise ValueError('fixture_range_mismatch')
        return bytes(self.data[address:address + size])

    def inspect(self, **options):
        return read_input_callback_registry(self.read, build_id=BUILD_ID, module_base=self.base,
            resource=self.e, owner_slot=self.slot, **options)


class CallbackRegistryTests(unittest.TestCase):
    def test_current_registry_preserves_opaque_callback_and_no_delivery_claim(self):
        result = RegistryMemory().inspect()
        method = result['methods']['OnInputButton']
        self.assertEqual(method['state'], 'stored_callback_values')
        self.assertEqual(method['callbacks'][0]['payload_raw'], '0x17002')
        self.assertEqual(method['callbacks'][0]['aux_raw'], '0x7b')
        self.assertIsNone(method['callbacks'][0]['as3_receiver'])
        self.assertEqual(result['methods']['ReceivingButtons']['state'], 'empty_callback_list')
        self.assertFalse(result['input_delivery_verified'])
        self.assertFalse(result['product_eligible'])
        self.assertTrue(result['caller_uncached_recheck_required'])

    def test_absent_only_after_all_current_hash_entries_are_validated(self):
        memory = RegistryMemory()
        absent = next(value for value in range(1, 65536) if value not in memory.handles)
        memory.pack(memory.e + 0x648, '<H', absent)
        result = memory.inspect()
        self.assertEqual(result['methods']['OnInputButton']['state'], 'absent_in_validated_current_registry')

    def test_current_owner_type_and_interface_relationships_required(self):
        for field in ('owner', 'resource_type', 'interface_type', 'backlink', 'registry_type', 'registry_owner'):
            memory = RegistryMemory()
            at = {'owner': memory.slot, 'resource_type': memory.e,
                'interface_type': memory.e + 0x4e0, 'backlink': memory.e + 0x5c0,
                'registry_type': memory.q, 'registry_owner': memory.q + 0x10}[field]
            memory.pack(at, '<Q', 0x18000)
            with self.subTest(field=field), self.assertRaises(ValueError):
                memory.inspect()

    def test_hash_cycle_bad_bucket_duplicate_key_and_count_rejected(self):
        for change in ('cycle', 'key', 'count', 'duplicate'):
            memory = RegistryMemory()
            if change == 'cycle':
                memory.pack(memory.n1, '<Q', memory.n1)
            elif change == 'key':
                different = next(value for value in range(1, 65536)
                    if handle_hash(value) % 17 != handle_hash(memory.handles[0]) % 17)
                memory.pack(memory.n1 + 8, '<H', different)
            elif change == 'count':
                memory.pack(memory.q + 0x48, '<Q', 1)
            else:
                memory.pack(memory.n2 + 8, '<H', memory.handles[0])
            with self.subTest(change=change), self.assertRaises(ValueError):
                memory.inspect()

    def test_collision_chain_is_supported(self):
        memory = RegistryMemory()
        node, key = 0x14200, next(value for value in range(1, 65536)
            if value not in memory.handles and handle_hash(value) % 17 == handle_hash(memory.handles[0]) % 17)
        slot = memory.array + 8 * (handle_hash(key) % 17)
        old = struct.unpack_from('<Q', memory.data, slot)[0]
        memory.pack(node, '<QH', old, key)
        memory.pack(node + 0x10, '<2Q', node + 0x10, node + 0x10)
        memory.pack(slot, '<Q', node)
        memory.pack(memory.q + 0x48, '<Q', 3)
        self.assertEqual(memory.inspect()['observed_entry_count'], 3)

    def test_callback_backlink_tail_cycle_and_empty_inconsistency_rejected(self):
        for change in ('backlink', 'tail', 'cycle', 'empty'):
            memory = RegistryMemory()
            if change == 'backlink':
                memory.pack(memory.cb + 8, '<Q', memory.cb)
            elif change == 'tail':
                memory.pack(memory.n1 + 0x18, '<Q', memory.cb + 8)
            elif change == 'cycle':
                memory.pack(memory.cb, '<Q', memory.cb)
            else:
                memory.pack(memory.n1 + 0x10, '<Q', memory.n1 + 0x10)
            with self.subTest(change=change), self.assertRaises(ValueError):
                memory.inspect()

    def test_counts_handles_flags_and_read_limit_are_bounded(self):
        for at, fmt, value in ((0x38, '<Q', 258), (0x48, '<Q', 257), (0x58, '<B', 2)):
            memory = RegistryMemory()
            memory.pack(memory.q + at, fmt, value)
            with self.subTest(at=at), self.assertRaises(ValueError):
                memory.inspect()
        memory = RegistryMemory()
        memory.pack(memory.e + 0x648, '<H', 0)
        with self.assertRaises(ValueError):
            memory.inspect()
        with self.assertRaisesRegex(ValueError, 'read_limit'):
            RegistryMemory().inspect(max_reads=1)

    def test_late_final_read_and_short_bytes_are_rejected(self):
        memory, tick = RegistryMemory(), [0.0]
        def late(*args):
            raw = memory.read(*args)
            if args[0] == memory.cb:
                tick[0] = 4.0
            return raw
        with patch('native.ui_input_callback_registry.time.monotonic', side_effect=lambda: tick[0]), \
                self.assertRaisesRegex(ValueError, 'time_limit'):
            read_input_callback_registry(late, build_id=BUILD_ID, module_base=memory.base,
                resource=memory.e, owner_slot=memory.slot)
        with self.assertRaisesRegex(ValueError, 'short_or_nonbytes'):
            read_input_callback_registry(lambda *args: b'', build_id=BUILD_ID, module_base=memory.base,
                resource=memory.e, owner_slot=memory.slot)


if __name__ == '__main__':
    unittest.main()
