"""Invented original ABC reads under the real local training ledger."""
from copy import deepcopy
from hashlib import sha256
import unittest


from native import current_training_list_impl as training
from native.abc_input_instructions import decode_input_instructions
from native.test_abc_original_body import ABCMemory, enc


def symbol(name, kind, uri, index):
    return {'kind': 0, 'auxiliary': 0xffffffff, 'string': {'text': name}, 'index': index,
            'original_namespace': {'native_kind': kind, 'uri_text': uri}}


class SourceFixture:
    def __init__(self, length=503006, maximum=2000):
        self.m = m = ABCMemory()
        m.data.extend(bytes(length + 0x100))
        m.source = m.alloc(0x28 + length)
        m.pack(m.abc + 0x180, '<Q', m.source)
        m.pack(m.source + 0x18, '<I', length)
        m.pack(m.abc + 0x10, '<I', length)
        self.start = m.source + 0x28
        m.pack(self.start, '<HH', 16, 46)
        self.code = training.FILTERED_REBUILD
        self.offset = 4090
        header = b''.join(enc(v) for v in (5, 2, 1, 11, 12, len(self.code)))
        record = self.start + self.offset - len(header)
        raw = header + self.code + b'\0\0'
        m.data[record:record + len(raw)] = raw
        m.pack(m.original_bodies, '<Q', record)
        m.pack(m.bodies + 8, '<Q', record + len(raw))
        self.view = training._LinkReads(m.read, m.base, maximum, 3, current=lambda: None)
        origin = training.OriginalABC(self.view.read, build_id=training.BUILD_ID,
            module_base=m.base, abc_file=m.file, file_owner_slot=m.ct + 0x100)
        rows = decode_input_instructions(self.code)
        by_offset = {
            4: symbol('_filteredItemsInvalid', 1, training.FILTERED_REBUILD_URI, 2174),
            17: symbol('__getFilteredItems', 1, training.FILTERED_REBUILD_URI, 2200),
            21: symbol('_filteredItems', 3, '', 2175),
        }
        for row in rows:
            offset = {8: 4, 26: 4, 30: 21}.get(row['offset'], row['offset'])
            if offset in by_offset:
                row['multiname'] = deepcopy(by_offset[offset])
        self.method = {'dispatch': {'declaration': {'abc_file': hex(m.file),
            'abc_file_owner_slot': hex(m.ct + 0x100),
            'class': {'qualified_name': training.FILTERED_REBUILD_CLASS}}},
            'original_body': origin.method(5), 'original_file': origin.evidence(),
            'instruction_symbols': {'instructions': rows}}

    def collect(self):
        return training._filtered_abc_source(self.view, self.method)

    def bulk_keys(self):
        return [key for key in self.m.calls if key[3] == self.m.source and key[4] > 0x2c]


class SourceTests(unittest.TestCase):
    def test_full_owned_source_is_split_hashed_and_reverse_checked(self):
        f = SourceFixture()
        result = f.collect()
        self.assertEqual(result['length'], 503006)
        self.assertEqual(result['sha256'], sha256(f.m.data[f.start:f.start + 503006]).hexdigest())
        self.assertEqual(result['current_method_code_offset'], 4090)
        self.assertEqual(result['current_method_id'], 5)
        self.assertEqual(result['chunks'], 123)
        self.assertFalse(result['product_eligible'])
        self.assertFalse(result['rebuild_call_target_verified'])
        self.assertNotIn('raw_hex', result)
        keys = [(f.start + position, min(4096, 503006 - position), f.m.abc + 0x180,
                 f.m.source, 503046) for position in range(0, 503006, 4096)]
        self.assertEqual(f.bulk_keys(), keys)
        f.view.finish()
        self.assertEqual(f.bulk_keys(), keys + keys[::-1])

    def test_length_and_remaining_local_budget_decline_before_any_bulk_read(self):
        for length, maximum, reason in (
                (524289, 2000, 'research_bound'),
                (503006, 200, 'remaining_read_budget')):
            with self.subTest(reason=reason):
                f = SourceFixture(length, maximum)
                result = f.collect()
                self.assertTrue(result['state'].endswith(reason))
                self.assertEqual(result['length'], length)
                self.assertEqual(f.bulk_keys(), [])
                f.view.finish()

    def test_method_and_repeated_symbols_are_bound_before_reading_source(self):
        f = SourceFixture()
        f.method['dispatch']['declaration']['class']['qualified_name'] = 'fixture::SameText'
        self.assertIsNone(f.collect())
        self.assertEqual(f.bulk_keys(), [])
        f.method['dispatch']['declaration']['class']['qualified_name'] = training.FILTERED_REBUILD_CLASS
        row = next(row for row in f.method['instruction_symbols']['instructions'] if row['offset'] == 26)
        row['multiname']['index'] += 1
        with self.assertRaisesRegex(ValueError, 'filtered_rebuild_operand_disagrees'):
            f.collect()
        self.assertEqual(f.bulk_keys(), [])

    def test_old_source_receipt_or_pointer_swap_cannot_grant_scope(self):
        f = SourceFixture()
        f.method['original_file']['serialized_source'] = '0x10000'
        with self.assertRaisesRegex(ValueError, 'filtered_rebuild_original_source_disagrees'):
            f.collect()
        self.assertEqual(f.bulk_keys(), [])
        f.method['original_file']['serialized_source'] = hex(f.m.source)
        f.m.pack(f.m.abc + 0x180, '<Q', f.m.source + 8)
        with self.assertRaisesRegex(ValueError, 'owner'):
            f.collect()

    def test_code_changed_inside_cross_chunk_read_rejects(self):
        f = SourceFixture()
        f.m.data[f.start + f.offset + 9] ^= 1
        with self.assertRaisesRegex(ValueError, 'bytes_changed'):
            f.collect()

    def test_any_late_source_byte_drift_rejects(self):
        f = SourceFixture()
        f.collect()
        f.m.data[f.start + 503005] ^= 1
        with self.assertRaisesRegex(ValueError, 'bytes_changed'):
            f.view.finish()


if __name__ == '__main__':
    unittest.main()
