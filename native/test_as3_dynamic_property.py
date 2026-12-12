"""Synthetic own-property lookup boundaries; no game or process access."""
import struct
import unittest
from unittest.mock import patch

from native.as3_catalog import BUILD_ID
from native.as3_dynamic_property import read_dynamic_property


class DynamicMemory:
    def __init__(self):
        self.data = {}
        self.calls = []
        self.base = 0x140000000
        self.object, self.traits, self.table = 0x2000, 0x3000, 0x4000
        self.object_slot, self.name_slot, self.name = 0x1000, 0x1010, 0x6000
        self.capacity, self.bucket_count = 6, 8
        self.bitmap_end = self.table + 0x48
        self.keys = (self.bitmap_end + 6 * 8 + 15) & ~15
        self.values = (self.keys + 6 * 16 + 31) & ~31
        self.buckets = (self.values + 6 * 32 + 15) & ~15
        self.pack(self.object_slot, '<Q', self.object)
        self.pack(self.name_slot, '<Q', self.name)
        self.pack(self.object, '<Q', self.base + 0x04ea6dd0)
        self.pack(self.object + 0x28, '<QQ', self.traits, self.table)
        self.pack(self.traits, '<Q', self.base + 0x04ea6e90)
        self.pack(self.traits + 0x88, '<B', 2)
        self.pack(self.table, '<QIIQQQQQQ', 0x5000, 1, 1, self.bitmap_end,
                  6, self.keys, self.values, 7, self.buckets)
        self.pack(self.table + 0x40, '<Q', 1)
        for i in range(8):
            self.pack(self.buckets + i * 16, '<qq', -1, -1)
        self.node(self.name, 0x7001, 'selectable', 0x5bc1e7)
        self.pack(self.keys, '<QQ', 0, self.name)
        self.pack(self.buckets + 7 * 16, '<qq', 0, -1)
        # The payload's unused union bytes intentionally are nonzero.
        self.pack(self.values, '<4Q', 0x1f100000001, 0, 0xfedcba9876543201, 0x12345678)

    def put(self, address, raw):
        self.data.update({address + i: value for i, value in enumerate(raw)})

    def pack(self, address, fmt, *values):
        self.put(address, struct.pack(fmt, *values))

    def get(self, address, size):
        return bytes(self.data.get(address + i, 0) for i in range(size))

    def node(self, node, chars, text, name_hash):
        encoded = text.encode('utf-8')
        self.pack(node, '<Q', chars)
        self.pack(node + 0x1c, '<II', name_hash | 0x40000000, len(encoded))
        self.put(chars, encoded)

    def read(self, address, size, slot, owner, span):
        self.calls.append((address, size, slot, owner, span))
        if struct.unpack('<Q', self.get(slot, 8))[0] != owner:
            raise ValueError('fixture_owner_changed')
        if not owner <= address < address + size <= owner + span:
            raise AssertionError('fixture_outside_owner')
        return self.get(address, size)

    def lookup(self, **kwargs):
        options = dict(build_id=BUILD_ID, module_base=self.base,
            object_address=self.object, object_owner_slot=self.object_slot,
            name_node=self.name, name_owner_slot=self.name_slot, expected_name='selectable')
        options.update(kwargs)
        return read_dynamic_property(self.read, **options)

    def add_collision(self):
        self.pack(self.table + 8, '<II', 2, 2)
        self.pack(self.table + 0x40, '<Q', 3)
        self.node(0x6080, 0x7080, 'other', 0x15bc1e7)
        self.pack(self.keys, '<QQ', 0, 0x6080)
        self.pack(self.keys + 16, '<QQ', 0, self.name)
        self.pack(self.buckets + 7 * 16, '<qq', 0, 0)
        self.pack(self.buckets, '<qq', 1, -1)
        self.put(self.values + 32, self.get(self.values, 32))


class DynamicPropertyTests(unittest.TestCase):
    def test_current_interned_name_returns_boolean_without_activation_promotion(self):
        m = DynamicMemory()
        result = m.lookup()
        self.assertEqual((result['state'], result['entry_index'], result['value_kind'],
                          result['boolean_value']), ('found', 0, 1, True))
        self.assertIsNone(result['activation_available'])
        self.assertIsNone(result['namespace_verified'])
        self.assertIsNone(result['qualified_class_name'])
        self.assertFalse(result['product_eligible'])
        self.assertFalse(result['atomic_snapshot'])
        self.assertFalse(result['aba_excluded'])
        self.assertTrue(result['caller_recheck_required'])
        self.assertEqual(result['helper_recheck'], 'all_used_callback_reads')
        self.assertEqual(result['packet_validation'], 'caller_required')

    def test_false_uses_only_payload_byte_and_other_kinds_remain_raw(self):
        m = DynamicMemory()
        m.pack(m.values + 0x10, '<B', 0)
        self.assertIs(m.lookup()['boolean_value'], False)
        m.pack(m.values, '<I', 12)
        result = m.lookup()
        self.assertEqual(result['value_kind'], 12)
        self.assertIsNone(result['boolean_value'])
        self.assertEqual(result['value_raw_hex'], m.get(m.values, 32).hex())

    def test_real_collision_chain_matches_interned_pointer_not_hash_alone(self):
        m = DynamicMemory()
        m.add_collision()
        result = m.lookup()
        self.assertEqual(result['entry_index'], 1)
        self.assertEqual([row['bucket'] for row in result['lookup_steps']], [7, 0])

    def test_absent_requires_valid_membership_and_does_not_mean_false(self):
        m = DynamicMemory()
        m.node(0x6080, 0x7080, 'other', 3)
        m.pack(m.keys + 8, '<Q', 0x6080)
        m.pack(m.buckets + 7 * 16, '<qq', -1, -1)
        m.pack(m.buckets + 3 * 16, '<qq', 0, -1)
        result = m.lookup()
        self.assertEqual(result['state'], 'absent')
        self.assertIsNone(result['boolean_value'])
        self.assertIsNone(result['value_raw_hex'])
        m.pack(m.buckets + 3 * 16, '<qq', 5, -1)
        with self.assertRaisesRegex(ValueError, 'bucket_entry_not_occupied'):
            m.lookup()

    def test_canonical_empty_table_only(self):
        m = DynamicMemory()
        empty = m.base + 0x05f2cfb0
        m.pack(m.object + 0x30, '<Q', empty)
        m.pack(empty + 0x10, '<Q', empty + 0x40)
        self.assertEqual(m.lookup()['state'], 'absent')
        m.pack(empty + 0x08, '<I', 1)
        with self.assertRaisesRegex(ValueError, 'canonical_empty_table_changed'):
            m.lookup()

    def test_allocated_empty_table_has_no_own_property(self):
        m = DynamicMemory()
        m.pack(m.table + 8, '<II', 0, 0)
        m.pack(m.table + 0x40, '<Q', 0)
        m.pack(m.buckets + 7 * 16, '<qq', -1, -1)
        self.assertEqual(m.lookup()['state'], 'absent')

    def test_collision_bucket_cannot_have_multiple_predecessors(self):
        m = DynamicMemory()
        m.add_collision()
        m.pack(m.table + 8, '<II', 3, 3)
        m.pack(m.table + 0x40, '<Q', 7)
        m.node(0x6100, 0x7100, 'third', 7)
        m.pack(m.keys + 32, '<QQ', 0, 0x6100)
        m.pack(m.buckets + 16, '<qq', 2, 0)
        with self.assertRaisesRegex(ValueError, 'multiple_predecessors'):
            m.lookup()

    def test_owner_name_traits_type_and_dynamic_flag_are_required(self):
        changes = [
            (0x1000, '<Q', 0x2100, 'fixture_owner_changed'),
            (0x1010, '<Q', 0x6080, 'fixture_owner_changed'),
            (0x2000, '<Q', 0x140000000, 'dynamic_object_type_unverified'),
            (0x3000, '<Q', 0x144dfc0b0, 'dynamic_object_traits_type_unverified'),
            (0x3088, '<B', 0, 'dynamic_object_lookup_flag_absent'),
        ]
        for address, fmt, value, reason in changes:
            with self.subTest(reason=reason):
                m = DynamicMemory()
                m.pack(address, fmt, value)
                with self.assertRaisesRegex(ValueError, reason):
                    m.lookup()
        with self.assertRaisesRegex(ValueError, 'dynamic_property_name_mismatch'):
            DynamicMemory().lookup(expected_name='enabled')

    def test_tagged_weak_unaligned_pointers_are_not_followed(self):
        for field in ('object_address', 'name_node'):
            for value in (0, 0x2001, 0x2002, 0x2004, 1 << 47):
                with self.subTest(field=field, value=value):
                    m = DynamicMemory()
                    with self.assertRaises(ValueError):
                        m.lookup(**{field: value})
                    self.assertFalse(m.calls)
        m = DynamicMemory()
        m.pack(m.keys + 8, '<Q', m.name | 1)
        with self.assertRaisesRegex(ValueError, 'invalid_interned_key_node'):
            m.lookup()

    def test_count_capacity_bitmap_layout_and_bounds_are_enforced(self):
        changes = [(8, '<I', 7, 'bounds'), (12, '<I', 7, 'bounds'),
            (24, '<I', 5, 'bounds'), (48, '<I', 8, 'bounds'),
            (16, '<Q', 0x4050, 'layout'), (32, '<Q', 0x4088, 'layout'),
            (64, '<Q', 3, 'bitmap'), (64, '<Q', 1 << 6, 'bitmap')]
        for offset, fmt, value, reason in changes:
            with self.subTest(offset=offset, value=value):
                m = DynamicMemory()
                m.pack(m.table + offset, fmt, value)
                with self.assertRaisesRegex(ValueError, reason):
                    m.lookup()

    def test_duplicate_keys_entries_cycles_and_invalid_links_rejected(self):
        for case in ('key', 'entry', 'cycle', 'empty_link', 'out_of_range', 'unreachable'):
            with self.subTest(case=case):
                m = DynamicMemory()
                m.add_collision()
                if case == 'key':
                    m.pack(m.keys + 8, '<Q', m.name)
                elif case == 'entry':
                    m.pack(m.buckets, '<q', 0)
                elif case == 'cycle':
                    m.pack(m.buckets + 8, '<q', 7)
                elif case == 'empty_link':
                    m.pack(m.buckets + 8, '<q', 1)
                elif case == 'out_of_range':
                    m.pack(m.buckets + 8, '<q', 8)
                else:
                    m.pack(m.buckets + 7 * 16 + 8, '<q', -1)
                with self.assertRaises(ValueError):
                    m.lookup()

    def test_key_attributes_and_boolean_union_format_are_bounded(self):
        m = DynamicMemory()
        m.pack(m.keys, '<I', 2)
        with self.assertRaisesRegex(ValueError, 'attributes_unverified'):
            m.lookup()
        for flags, value in ((1, 2), (0x201, 1)):
            m = DynamicMemory()
            m.pack(m.values, '<I', flags)
            m.pack(m.values + 0x10, '<B', value)
            with self.assertRaisesRegex(ValueError, 'boolean_value_representation'):
                m.lookup()

    def test_final_recheck_rejects_changed_owner_traits_value_and_name(self):
        for target, fmt, value in ((0x1000, '<Q', 0x2100), (0x2028, '<Q', 0x3100),
                (0x3000, '<Q', 0x140000000), (0x6000, '<Q', 0x7080)):
            with self.subTest(target=target):
                m = DynamicMemory()
                original = m.read
                count = 0

                def changed(address, size, *args):
                    nonlocal count
                    if address == m.object:
                        count += 1
                        if count == 2:
                            m.pack(target, fmt, value)
                    return original(address, size, *args)

                m.read = changed
                with self.assertRaises(ValueError):
                    m.lookup()
        m = DynamicMemory()
        original = m.read
        count = 0

        def changed_value(address, *args):
            nonlocal count
            if address == m.values:
                count += 1
                if count == 2:
                    m.pack(m.values + 0x10, '<B', 0)
            return original(address, *args)

        m.read = changed_value
        with self.assertRaisesRegex(ValueError, 'observed_bytes_changed'):
            m.lookup()

    def test_late_final_callback_cannot_bypass_deadline(self):
        baseline = DynamicMemory()
        with patch('native.as3_dynamic_property.time.monotonic', return_value=0.0):
            baseline.lookup()
        total = len(baseline.calls)
        m = DynamicMemory()
        original, clock = m.read, [0.0]

        def slow(*args):
            raw = original(*args)
            if len(m.calls) == total:
                clock[0] = 2.0
            return raw

        m.read = slow
        with patch('native.as3_dynamic_property.time.monotonic', side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(ValueError, 'deadline_exceeded'):
                m.lookup(max_seconds=1)

    def test_read_limits_short_reads_and_invalid_parameters_fail_closed(self):
        with self.assertRaisesRegex(ValueError, 'read_limit_exceeded'):
            DynamicMemory().lookup(max_reads=1)
        m = DynamicMemory()
        m.read = lambda *args: b'\0'
        with self.assertRaisesRegex(ValueError, 'short_or_nonbytes'):
            m.lookup()
        for args in ({'build_id': 'unknown'}, {'max_capacity': 65}, {'max_buckets': 65},
                {'max_reads': 257}, {'max_seconds': 3.1}, {'max_seconds': float('nan')},
                {'expected_name': b'selectable'}, {'expected_name': ''}, {'expected_name': 'x\0y'}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                DynamicMemory().lookup(**args)


if __name__ == '__main__':
    unittest.main()
