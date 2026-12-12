"""Offline tests for the R82 linked accessor shape and dispatch."""
from copy import deepcopy
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch


from native import current_enabled_contract as contract
from native import current_named_original_method as named
from native.as3_catalog import decode_slot_rows
from native import test_current_enabled_contract as baseline


def linked_shape():
    parent = {'address': 0x60028, 'parent': 0, 'rows': 0x30000, 'count': 10, 'base_index': 0}
    child = {'address': 0x80028, 'parent': parent['address'], 'rows': 0x38000, 'count': 8, 'base_index': 10}
    rows = []
    for group, relative, kind, previous in ((parent, 7, 12, -1), (parent, 8, 14, 7),
                                           (child, 2, 14, 8), (child, 3, 14, 12)):
        address = group['rows'] + 64 * relative
        raw = struct.pack('<QqIi5Q', 0x39000, previous, kind << 6 | 0x14, 3,
                          0x41000, 0, 0, 0, 0x39000)
        row, = decode_slot_rows(raw, group['base_index'] + relative)
        row.update(name='enabled', relative_index=relative, row_address=hex(address),
                   name_node=hex(row['name_node']), namespace_pointer=hex(row['namespace_pointer']),
                   slot_container=hex(group['address']), namespace={
                       'address': hex(row['namespace_pointer']), 'owner_slot': hex(address + 24),
                       'kind_low4': 0, 'uri': {'text': ''},
                   })
        rows.append(row)
    # Real scans enumerate descendant containers first.
    return rows[2:] + rows[:2], [child, parent]


def change_raw(row, offset, fmt, value):
    raw = bytearray.fromhex(row['raw_hex'])
    struct.pack_into(fmt, raw, offset, value)
    row['raw_hex'] = raw.hex()


class LinkedDispatch(baseline.SetterFixture):
    def __init__(self):
        super().__init__()
        self.rows, self.chain = linked_shape()
        self.item = {'as3': '0x100000', 'traits': '0x110000', 'display': '0x120000',
                     'owner_slot': '0x130000'}
        self.getter_key = (0x51060, 32, 0x50008, 0x51000, 160)
        self.heap.update({
            (0x1100b8, 8, 0x100028, 0x110000, 0xf0): struct.pack('<Q', 0x50000),
            (0x50000, 24, 0x1100b8, 0x50000, 24): struct.pack('<3Q', 0x110000, 0x51000, 5),
            self.getter_key: struct.pack('<IIQIIQ', 6, 0, 0, 29, 0, 0x60000),
            (0x60000, 8, 0x51078, 0x60000, 0xf0): self.heap[(0x60000, 8, 0x51098, 0x60000, 0xf0)],
            (0x600e8, 8, 0x51078, 0x60000, 0xf0): struct.pack('<Q', 0x61000),
        })
        targets = [0] * 14
        targets[11] = targets[13] = contract._READ_BRANCH_RVA
        self.read_table_key = (contract._READ_TABLE_RVA, 56)
        self.entry_key = (contract._READ_ENTRY_RVA, len(contract._READ_ENTRY))
        self.branch_key = (contract._READ_BRANCH_RVA, len(contract._READ_BRANCH))
        self.modules.update({
            self.read_table_key: struct.pack('<14I', *targets),
            self.entry_key: contract._READ_ENTRY, self.branch_key: contract._READ_BRANCH,
        })
        self.row_keys = {}
        for row in self.rows:
            group, = [group for group in self.chain if hex(group['address']) == row['slot_container']]
            key = (int(row['row_address'], 0), 64, group['address'] + 16, group['rows'], group['count'] * 64)
            self.heap[key] = bytes.fromhex(row['raw_hex'])
            self.row_keys[row['index']] = key

    def collect(self, *, getter=named._dispatch, setter=contract._setter_dispatch):
        with (patch.object(contract, '_containers', return_value=self.chain),
              patch.object(contract, '_rows', return_value=self.rows),
              patch.object(named, 'qualified_class_name', return_value=self.getter['declaration']['class']),
              patch.object(contract, '_dispatch', side_effect=getter) as reads,
              patch.object(contract, '_setter_dispatch', side_effect=setter) as writes,
              patch.object(contract, '_original', return_value=baseline.method()) as originals,
              patch.object(contract, '_direct_field', return_value=None)):
            result = contract._collect(self.view, self.item)
        return result, reads, writes, originals


class LinkedAccessorTests(unittest.TestCase):
    def test_same_owned_linked_candidates_all_follow_current_dispatch(self):
        fixture = LinkedDispatch()
        result, reads, writes, originals = fixture.collect()
        aliases = result['accessor_alias_evidence']
        self.assertIs(result['public_enabled_rows'], fixture.rows)
        self.assertEqual([call.args[-1]['index'] for call in reads.call_args_list], [7, 8, 12, 13])
        self.assertEqual([call.args[-1]['index'] for call in writes.call_args_list], [8, 12, 13])
        self.assertEqual([row['selected_value_index'] for row in aliases['write_candidates']], [4] * 3)
        self.assertEqual([row['method_id'] for row in aliases['write_candidates']], [30] * 3)
        self.assertIs(aliases['lookup_priority_verified'], False)
        self.assertEqual(aliases['representative_write_row_index'], 8)
        self.assertEqual(result['setter_state'], 'same_packet_shared_candidate_original_body')
        self.assertEqual([key for kind, key in fixture.requests if kind == 'heap' and key[1] == 64],
                         [fixture.row_keys[index] for index in (8, 12, 13)])
        self.assertEqual([call.args[1]['method_id'] for call in originals.call_args_list], [29, 30])
        self.assertEqual([call.args[2] for call in originals.call_args_list], [1024, 1018])
        self.assertIn(('heap', fixture.getter_key), fixture.requests)
        self.assertIn(('heap', fixture.value_key), fixture.requests)

    def test_additional_or_missing_candidates_and_unlinked_parent_are_ambiguous(self):
        rows, chain = linked_shape()
        for alternate in (rows[1:], rows + [rows[0]]):
            with self.subTest(count=len(alternate)), self.assertRaisesRegex(ValueError, 'rows_ambiguous'):
                contract._accessor_shape(alternate, chain)
        chain[0]['parent'] = 0x90028
        with self.assertRaisesRegex(ValueError, 'rows_ambiguous'):
            contract._accessor_shape(rows, chain)

    def test_changed_namespace_flags_file_payload_index_and_link_are_ambiguous(self):
        for offset, fmt, value, fields in (
            (24, '<Q', 0x41100, {'namespace_pointer': '0x41100'}),
            (16, '<I', 14 << 6 | 0x15, {'flags': 14 << 6 | 0x15}),
            (20, '<i', 4, {'offset_or_index': 4}),
            (40, '<Q', 0x70000, {}),
            (56, '<Q', 0x39008, {}),
            (8, '<q', 13, {'next_index': 13}),
        ):
            rows, chain = linked_shape()
            row = rows[0]
            if offset == 24:
                row['namespace']['address'] = '0x41100'
            row.update(fields)
            change_raw(row, offset, fmt, value)
            with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, 'rows_ambiguous'):
                contract._accessor_shape(rows, chain)

    def test_unowned_row_or_wrong_namespace_anchor_is_ambiguous(self):
        for key, value in (('row_address', '0x38000'), ('relative_index', 7)):
            rows, chain = linked_shape()
            rows[0][key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'rows_ambiguous'):
                contract._accessor_shape(rows, chain)
        rows, chain = linked_shape()
        rows[0]['namespace']['owner_slot'] = rows[1]['namespace']['owner_slot']
        with self.assertRaisesRegex(ValueError, 'rows_ambiguous'):
            contract._accessor_shape(rows, chain)

    def test_read_abi_target_entry_and_branch_mutations_fail_before_dispatch(self):
        initial = LinkedDispatch()
        for key in (initial.read_table_key, initial.entry_key, initial.branch_key):
            fixture = LinkedDispatch()
            fixture.modules[key] = bytes(key[1])
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'alias_getter_read_abi_disagrees'):
                fixture.collect()
            self.assertNotIn(('heap', fixture.getter_key), fixture.requests)

    def test_each_write_binding_requires_its_original_owned_row(self):
        fixture = LinkedDispatch()
        fixture.heap[fixture.row_keys[13]] = bytes(64)
        with self.assertRaisesRegex(ValueError, 'setter_original_row_changed'):
            fixture.collect()

    def test_mismatched_current_getter_and_setter_dispatches_reject(self):
        current_setter_dispatch = contract._setter_dispatch
        for side in ('getter', 'setter'):
            fixture = LinkedDispatch()

            def getter(*args):
                table, current = named._dispatch(*args)
                if args[-1]['index'] == 13:
                    current = deepcopy(current)
                    current['declaration']['abc_file'] = '0x71000'
                return table, current

            def setter(*args):
                current = current_setter_dispatch(*args)
                if args[-1]['index'] == 13:
                    current['selected_value_raw_hex'] = bytes(32).hex()
                return current

            dispatch = {side: getter if side == 'getter' else setter}
            with self.subTest(side=side), self.assertRaisesRegex(ValueError, f'enabled_{side}_alias_dispatch_disagrees'):
                fixture.collect(**dispatch)

    def test_final_uncached_recheck_rejects_each_alias_dependency_change(self):
        for target in ('row', 'value', 'module'):
            fixture = LinkedDispatch()
            fixture.collect()
            if target == 'module':
                fixture.modules[fixture.entry_key] = bytes(fixture.entry_key[1])
                error = 'module_read_changed'
            else:
                key = fixture.value_key if target == 'value' else fixture.row_keys[13]
                fixture.heap[key] = bytes(key[1])
                error = 'focus_domain_bytes_changed'
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, error):
                fixture.view.finish()


if __name__ == '__main__':
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(case)
                               for case in (LinkedAccessorTests, baseline.EnabledContractTests))
    sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
