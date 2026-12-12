"""Use the real OriginalABC and current QName resolver on owned fixture bytes."""
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch


from native import current_training_list_impl as training
from native.dropdown_expansion import _hash_namespace
from native.test_dropdown_expansion import ExpansionMemory


class AtDispatch(Exception):
    pass


class QNameMemory(ExpansionMemory):
    def __init__(self):
        super().__init__()
        self.names, self.ns, self.qnames, self.cache = (
            self.alloc(246 * 8), self.alloc(66 * 24), self.alloc(180 * 16), self.alloc(246 * 8))
        for offset, table, count in ((0x100, self.names, 246), (0x118, self.ns, 66), (0x148, self.qnames, 180)):
            self.pack(self.abc + offset, '<3Q', table, count, count)
        self.pack(self.file + 0x58, '<3Q', self.cache, 246, 246)
        string, uri = self.source + 0x328, self.source + 0x368
        raw = training.RENDERER_DATA_URI.encode()
        self.data[string:string + 8] = b'\x07getData'
        self.data[uri:uri + len(raw)] = raw
        self.pack(self.names + 245 * 8, '<Q', string)
        self.pack(self.ns + 65 * 24, '<IIQQ', 0, 0, uri, len(raw))
        self.qname_row = self.qnames + 179 * 16
        self.pack(self.qname_row, '<4I', 65, 0xffffffff, 245, 0)
        self.name_node = self.string('getData')
        self.pack(self.cache + 245 * 8, '<Q', self.name_node)
        self.namespace_object = self.namespace(training.RENDERER_DATA_URI, 0)
        table = self.alloc(16 + 8 * 40)
        self.pack(self.file + 0x38, '<Q', table)
        self.pack(table, '<2Q', 1, 7)
        for slot in range(8):
            self.pack(table + 16 + 40 * slot, '<q', -2)
        bucket = _hash_namespace(65) & 7
        self.ns_entry = table + 16 + 40 * bucket
        self.pack(self.ns_entry, '<q4Q', -1, bucket, 65, (1 << 64) - 1, self.namespace_object)
        self.view = training._LinkReads(self.read, self.module_base, 2000, 3, current=lambda: None)

    def route(self):
        return training._renderer_data_route(self.view, {'rows': [{'row': self.skin}]},
            hex(self.file), {'abc_file': hex(self.file), 'abc_file_owner_slot': hex(self.file_slot)}, 1024)


class IndependentQNameTests(unittest.TestCase):
    def test_real_original_schema_resolves_current_owned_name_and_namespace(self):
        memory = QNameMemory()
        with patch.object(training, '_route_method', side_effect=AtDispatch) as route:
            with self.assertRaises(AtDispatch):
                memory.route()
        route.assert_called_once()
        qname = route.call_args.args[3]
        self.assertEqual(qname['original']['string']['index'], 245)
        self.assertEqual(qname['original']['string_id'], 245)
        self.assertEqual(qname['original']['raw_hex'], '41000000fffffffff500000000000000')
        self.assertEqual(qname['interned_name']['node'], hex(memory.name_node))
        self.assertEqual(qname['namespace']['address'], hex(memory.namespace_object))
        self.assertTrue(qname['runtime_identity_read'])
        memory.view.finish()

    def test_missing_original_string_and_wrong_runtime_cache_never_dispatch(self):
        for mode in ('original', 'name_cache', 'namespace_cache'):
            with self.subTest(mode=mode):
                memory = QNameMemory()
                if mode == 'original':
                    memory.pack(memory.qname_row + 8, '<I', 0)
                    expected = 'serialized_string_index_out_of_range'
                elif mode == 'name_cache':
                    memory.pack(memory.cache + 245 * 8, '<Q', memory.string('different'))
                    expected = 'focus_domain_string_mismatch'
                else:
                    memory.pack(memory.ns_entry + 32, '<Q', memory.namespace('different', 0))
                    expected = 'focus_domain_string_mismatch'
                with patch.object(training, '_route_method') as dispatch:
                    with self.assertRaisesRegex(ValueError, expected):
                        memory.route()
                dispatch.assert_not_called()

    def test_missing_conflicting_and_bool_nested_index_fail_before_dispatch(self):
        reader = training.OriginalABC.multiname
        for mode, error, message in (
            ('missing', KeyError, 'index'),
            ('conflicting', ValueError, 'dropdown_expansion_qname_changed'),
            ('bool', ValueError, 'dropdown_expansion_qname_pool_bounds'),
        ):
            with self.subTest(mode=mode):
                memory = QNameMemory()

                def changed(original, index):
                    symbol = reader(original, index)
                    if mode == 'missing':
                        del symbol['string']['index']
                    else:
                        symbol['string']['index'] = 244 if mode == 'conflicting' else True
                    return symbol

                with (patch.object(training.OriginalABC, 'multiname', changed),
                      patch.object(training, '_route_method') as dispatch):
                    with self.assertRaisesRegex(error, message):
                        memory.route()
                dispatch.assert_not_called()

    def test_late_current_row_change_remains_in_uncached_dependency_set(self):
        memory = QNameMemory()
        with patch.object(training, '_route_method', side_effect=AtDispatch), self.assertRaises(AtDispatch):
            memory.route()
        memory.pack(memory.qname_row + 8, '<I', 244)
        with self.assertRaisesRegex(ValueError, 'focus_domain_bytes_changed'):
            memory.view.finish()


if __name__ == '__main__':
    unittest.main()
