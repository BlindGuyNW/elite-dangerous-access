"""Invented owner links and table values. No native process or game APIs."""
from hashlib import sha256
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch


from native import current_world_activity as world
from native.test_current_world_service_lookup import Memory as LookupMemory


class Memory(LookupMemory):
    def __init__(self, count=5):
        super().__init__()
        self.complete = self.alloc(0x510)
        self.stored = self.complete + 0x30
        self.sibling = self.complete + 0x38
        self.leaf = self.complete + 0x288
        self.holder = self.alloc(0xd0)
        self.service = self.alloc(0x570)
        self.descriptor = self.alloc(0x50)
        self.sparse = self.alloc(16)
        self.dense = self.alloc(count * 16)
        self.storage = self.alloc((count + 2) * 8)
        self.pack(self.context + 8, '<Q', self.leaf)
        self.pack(self.leaf, '<Q', self.module_base + world.CONTEXT_RESULT_TABLE)
        self.pack(self.leaf + 0x138, '<Q', self.lookup)
        self.pack(self.match + 16, '<Q', self.service)
        self.pack(self.service, '<Q', self.module_base + world.SERVICE_ROOT_TABLE)
        self.pack(self.service + 0x568, '<Q', self.holder)
        self.pack(self.holder + 0xc8, '<Q', self.stored)
        self.pack(self.stored, '<2Q', self.module_base + world.SERVICE_STORED_TABLE,
                  self.module_base + world.SERVICE_SIBLING_TABLE)
        self.pack(self.complete, '<4Q', self.module_base + world.SERVICE_COMPLETE_TABLE, 0,
                  self.descriptor, self.storage + 16)
        self.pack(self.complete + 0x3d0, '<Q', self.storage)
        for offset in (0x3e8, 0x3f8):
            self.pack(self.complete + offset, '<Q', self.complete)
        self.pack(self.descriptor + 0x18, '<I', 2)
        self.pack(self.descriptor + 0x30, '<3Q2I', self.sparse, self.dense, 0, count, 0)
        for i in range(count):
            self.pack(self.dense + 16 * i, '<I4xQ', 0xffffffff, 0)
        self.pack(self.dense + 16 * (count - 1), '<I4xQ', 0x66e, 1)
        for offset, target in ((0, world.SERVICE_ROOT_SLOT0), (0x18, world.SERVICE_ROOT_SLOT18),
                               (0x38, world.SERVICE_ROOT_NAME_SLOT38)):
            self.modules[world.SERVICE_ROOT_TABLE + offset] = struct.pack('<Q', self.module_base + target)
        self.modules[world.SERVICE_ROOT_NAME_LITERAL] = world.SERVICE_ROOT_NAME
        self.modules[world.SERVICE_SIBLING_TABLE] = struct.pack('<Q', self.module_base + world.SERVICE_SIBLING_SLOT0)
        self.modules[world.SERVICE_SIBLING_SLOT0] = world._SERVICE_SIBLING_PREFIX
        self.modules[world.SERVICE_TABLE_KEY_HIGH_WATER] = struct.pack('<I', 0x700)
        self.profiles = []
        for rva, size, _ in world._SERVICE_SIBLING_LAYOUT_CODE:
            raw = bytes([size & 255]) * size
            self.modules[rva] = raw
            self.profiles.append((rva, size, sha256(raw).hexdigest()))

    def module_read(self, rva, size):
        if rva == world.SERVICE_ROOT_SLOT18 and size == 24:
            self.command_id += 1
            return self.modules[rva][:24]
        return super().module_read(rva, size)

    def collect(self, **options):
        with patch.object(world, '_SERVICE_SIBLING_LAYOUT_CODE', tuple(self.profiles)):
            return super().collect(**options)


class SiblingTests(unittest.TestCase):
    def test_current_self_owner_and_dense_observation_stop_before_sparse_or_result_read(self):
        m = Memory(260)
        result = m.collect()
        b = result['context_boundary']
        self.assertEqual(b['state'], 'service_sibling_dense_index_observed_sparse_extent_unverified')
        self.assertEqual(b['service_sibling_dense_index_candidate'], 1)
        self.assertFalse(b['service_sibling_slot0_model_executed'])
        self.assertIsNone(b['service_sibling_slot0_model_result'])
        self.assertIsNone(result['current_world'])
        self.assertFalse(result['product_eligible'])
        for key in ((m.complete + 0x3e8, 8, m.holder + 0xc8, m.stored, 0x3d0),
                    (m.complete + 0x3f8, 8, m.holder + 0xc8, m.stored, 0x3d0),
                    (m.complete + 0x10, 24, m.complete + 0x3e8, m.complete, 0x28),
                    (m.dense, 4096, m.descriptor + 0x38, m.dense, 4160),
                    (m.dense + 4096, 64, m.descriptor + 0x38, m.dense, 4160)):
            self.assertEqual(m.requests.count(key), 2)
        self.assertFalse(any(key[3] in (m.sparse, m.storage, m.storage + 16) for key in m.requests))

    def test_inconsistent_self_or_base_rejects_unowned_earlier_fields(self):
        for address, value in ((0x3e8, 0), (0x3f8, 8), (0, 0)):
            with self.subTest(address=address):
                m = Memory()
                m.pack(m.complete + address, '<Q', m.complete + value if value else 0)
                b = m.collect()['context_boundary']
                self.assertEqual(b['state'], 'service_sibling_original_base_unverified')
                self.assertFalse(any(key[0] == m.complete + 0x10 for key in m.requests))

    def test_code_changes_reject_before_owned_self_reads(self):
        for rva in (world.SERVICE_SIBLING_SLOT0, world.SERVICE_SIBLING_BODY, *[rva for rva, _, _ in world._SERVICE_SIBLING_LAYOUT_CODE]):
            with self.subTest(rva=hex(rva)):
                m = Memory()
                raw = m.modules[rva]
                m.modules[rva] = bytes([raw[0] ^ 1]) + raw[1:]
                with self.assertRaisesRegex(ValueError, 'reviewed_.*_changed'):
                    m.collect()
                self.assertFalse(any(key[0] == m.complete + 0x3e8 for key in m.requests))

    def test_dense_count_backing_and_aliases_fail_closed(self):
        for mode in ('count', 'base', 'alias', 'materialization'):
            with self.subTest(mode=mode):
                m = Memory()
                if mode == 'count':
                    m.pack(m.descriptor + 0x48, '<I', world.MAX_SERVICE_DENSE_COUNT + 1)
                elif mode == 'base':
                    m.pack(m.complete + 0x18, '<Q', m.storage + 24)
                elif mode == 'materialization':
                    m.pack(m.complete + 0x20, '<Q', 1)
                else:
                    m.pack(m.descriptor + 0x38, '<Q', m.lookup)
                if mode == 'alias':
                    with self.assertRaisesRegex(ValueError, 'range_alias_or_outside'):
                        m.collect()
                else:
                    self.assertIsNone(m.collect()['context_boundary']['service_sibling_dense_index_candidate'])
                self.assertFalse(any(key[0] == m.dense for key in m.requests))

    def test_missing_duplicate_and_outside_key_are_unknown(self):
        for mode, state in (('missing', 'service_sibling_dense_key_absent'),
                            ('duplicate', 'service_sibling_dense_index_ambiguous_or_outside'),
                            ('outside', 'service_sibling_dense_index_ambiguous_or_outside')):
            with self.subTest(mode=mode):
                m = Memory()
                if mode == 'missing':
                    m.pack(m.dense + 64, '<I', 0x66d)
                elif mode == 'duplicate':
                    m.pack(m.dense + 16, '<I4xQ', 0x66e, 1)
                else:
                    m.pack(m.dense + 64 + 8, '<Q', 5)
                b = m.collect()['context_boundary']
                self.assertEqual(b['state'], state)
                self.assertIsNone(b['service_sibling_dense_index_candidate'])

    def test_late_self_owner_header_or_dense_payload_change_is_rejected(self):
        for role in ('self', 'descriptor', 'dense'):
            with self.subTest(role=role):
                m = Memory()
                watched = {'self': m.complete + 0x3e8, 'descriptor': m.descriptor + 0x30, 'dense': m.dense}[role]

                def changed(address, size, count):
                    if address == watched and count == 2:
                        m.pack(address, '<Q', 0)

                m.on_read = changed
                with self.assertRaisesRegex(ValueError, 'dependency_changed'):
                    m.collect()
