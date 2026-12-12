"""Synthetic exact owned world-service result route checks."""
from hashlib import sha256
import struct
import unittest
from unittest.mock import patch

from native import current_world_activity as world
from native.test_current_world_sibling import Memory as SiblingMemory


class Memory(SiblingMemory):
    key, index = 0x66e, 3
    sparse_min = (key + 1) * 16

    def __init__(self):
        super().__init__(5)
        self.sparse = self.alloc(self.sparse_min)
        self.pool = self.alloc(0xc0)
        self.entry = self.sparse + self.key * 16
        self.result_slot = self.storage + 16 + self.index * 8
        self.pack(self.descriptor + 0x30, '<3Q2I', self.sparse, self.dense, self.pool, 5, 64)
        for row, (key, index) in enumerate(((0xffffffff, 0x3333), (0x67f, 4), (0x300, 2),
                                           (0x66e, 3), (4, 1))):
            self.pack(self.dense + row * 16, '<I4xQ', key, index)
        self.pack(self.pool, '<Q', self.module_base + world.SERVICE_RESULT_POOL_TABLE)
        self.pack(self.pool + 0x68, '<Q', 56)
        self.pack(self.entry, '<2Q', self.index, self.index + 1)
        self.pack(self.result_slot, '<Q', self.interface)
        self.modules[world.WRITER_VTABLE] = struct.pack('<Q', self.module_base + 0x200100)
        self.modules[0x200100] = b'\x90' * 24
        self.pool_code = []
        for rva, size, _ in world._SERVICE_RESULT_POOL_CODE:
            raw = bytes([size & 255]) * size
            self.modules[rva] = raw
            self.pool_code.append((rva, size, sha256(raw).hexdigest()))

    def module_read(self, rva, size):
        if rva == 0x1d7bdf0 and size == 24:
            self.command_id += 1
            return self.modules[rva].ljust(24, b'\xcc')
        return super().module_read(rva, size)

    def collect(self, **options):
        with patch.object(world, '_SERVICE_RESULT_POOL_CODE', tuple(self.pool_code)):
            return super().collect(**options)


class ResultTests(unittest.TestCase):
    def test_exact_owned_requests_rechecked_without_using_live_high_water(self):
        m = Memory()
        m.modules[world.SERVICE_TABLE_KEY_HIGH_WATER] = b'\0' * 4
        r = m.collect()
        b = r['context_boundary']
        self.assertEqual(b['state'], 'service_sibling_result_world_writer_layout_observed')
        self.assertEqual(b['service_sibling_sparse_interval'], [3, 4])
        self.assertEqual(b['service_sibling_sparse_producer_min_bytes'], m.sparse_min)
        self.assertEqual(b['service_sibling_slot0_model_result'], hex(m.interface))
        self.assertEqual(b['service_sibling_result_targets']['0x18']['rva'], '0x1d7bdf0')
        self.assertEqual(b['service_sibling_result_writer_state_byte_raw'], 1)
        for field in ('service_sibling_sparse_exact_extent_verified', 'service_sibling_slot0_model_executed',
                      'service_sibling_result_world_writer_execution_verified'):
            self.assertFalse(b[field])
        self.assertTrue(r['all_dependencies_rechecked'])
        self.assertIsNone(r['current_world'])
        self.assertFalse(r['product_eligible'])
        for key in ((m.pool, 8, m.descriptor+0x40, m.pool, 0x70),
                    (m.pool+0x68, 8, m.descriptor+0x40, m.pool, 0x70),
                    (m.entry, 16, m.descriptor+0x30, m.sparse, m.sparse_min),
                    (m.result_slot, 8, m.complete+0x18, m.storage+16, 40),
                    (m.interface, 8, m.result_slot, m.interface, 8),
                    (m.interface+8, 9, m.result_slot, m.interface, 0x18)):
            self.assertEqual(m.requests.count(key), 2)
        self.assertEqual([row[0] for row in m.requests if row[3] == m.sparse], [m.entry, m.entry])

    def test_pool_mismatch_and_inconsistent_dense_rows_never_read_sparse(self):
        for target in ('pool_vtable', 'pool_stride', 'other_dense_key', 'other_dense_index'):
            with self.subTest(target=target):
                m = Memory()
                address = {'pool_vtable': m.pool, 'pool_stride': m.pool+0x68,
                           'other_dense_key': m.dense+16, 'other_dense_index': m.dense+24}[target]
                m.pack(address, '<Q', 0xffffffff if target == 'other_dense_key' else 0)
                b = m.collect()['context_boundary']
                self.assertIsNone(b['service_sibling_slot0_model_result'])
                self.assertNotIn(m.entry, [row[0] for row in m.requests])

    def test_sparse_start_and_end_both_required(self):
        for interval in ((2, 4), (3, 5), (0, 0), (5, 6)):
            with self.subTest(interval=interval):
                m = Memory()
                m.pack(m.entry, '<2Q', *interval)
                b = m.collect()['context_boundary']
                self.assertEqual(b['state'], 'service_sibling_sparse_interval_disagrees')
                self.assertNotIn(m.result_slot, [row[0] for row in m.requests])

    def test_sparse_tail_overlap_is_rejected_before_dereference(self):
        m = Memory()
        m.pack(m.descriptor+0x30, '<Q', m.dense-0x10)
        with self.assertRaisesRegex(ValueError, 'range_alias_or_outside'):
            m.collect()
        self.assertFalse(any(row[2] == m.descriptor+0x30 for row in m.requests))

    def test_null_generic_and_writer_type_disagree(self):
        m = Memory()
        m.pack(m.result_slot, '<Q', 0)
        self.assertEqual(m.collect()['context_boundary']['state'], 'service_sibling_result_null')
        m = Memory()
        m.pack(m.interface, '<Q', m.module_base + 0x4ddf608)
        m.modules[0x4ddf608] = struct.pack('<Q', m.module_base + 0x1d7bdf0)
        m.modules[0x4ddf620] = m.modules[0x4ddf608]
        b = m.collect()['context_boundary']
        self.assertEqual(b['state'], 'service_sibling_result_original_targets_observed')
        self.assertNotIn('service_sibling_result_writer_state_byte_raw', b)
        m = Memory()
        m.pack(m.interface+8, '<Q', 0)
        with self.assertRaisesRegex(ValueError, 'result_writer_layout_disagrees'):
            m.collect()

    def test_late_pool_sparse_result_and_type_changes_rejected(self):
        for target in ('pool', 'entry', 'result_slot', 'interface'):
            with self.subTest(target=target):
                m = Memory()
                addr = getattr(m, target)
                def change(address, size, count):
                    if addr == address and count == 2:
                        m.pack(address, '<Q', 0)
                m.on_read = change
                with self.assertRaisesRegex(ValueError, '(dependency_changed|owner_anchor_mismatch)'):
                    m.collect()

    def test_result_matches_same_entered_setter_only(self):
        m = Memory()
        m.setter()
        r = m.collect()
        self.assertTrue(r['context_boundary']['service_sibling_result_matches_entered_setter'])
        self.assertFalse(r['actual_writer_execution_verified'])
        self.assertIsNone(r['current_world'])
        m = Memory()
        m.setter()
        alternate = m.alloc(0x18)
        m.pack(alternate, '<2QB', m.module_base+world.WRITER_VTABLE, m.module_base+world.READER_VTABLE, 1)
        m.pack(m.result_slot, '<Q', alternate)
        with self.assertRaisesRegex(ValueError, 'current_setter_and_service_writer_disagree'):
            m.collect()
