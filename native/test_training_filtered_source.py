"""Synthetic tests for exact filtered-source authority and owned provider reads."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import Mock, patch


from native import current_training_list_impl as world
from native.abc_input_instructions import decode_input_instructions
from native.test_training_selection_route import Memory


def symbol(name, kind, uri, index):
    return {'kind': 0, 'auxiliary': 0xffffffff, 'string': {'text': name}, 'index': index,
            'original_namespace': {'native_kind': kind, 'uri_text': uri}}


def method(code, symbols, *, stack=2, decl=None):
    rows = decode_input_instructions(code)
    for row in rows:
        if row['offset'] in symbols:
            row['multiname'] = symbols[row['offset']]
    return {'dispatch': {'declaration': decl or {'traits': '0x20000', 'abc_file': '0x30000'}},
            'instruction_symbols': {'instructions': rows}, 'original_body': {
                'code_hex': code.hex(), 'code_sha256': sha256(code).hexdigest(),
                'original_runtime_cursor_verified': True, 'exceptions': [], 'trait_count': 0,
                'header': {'code_length': len(code), 'max_stack': stack, 'local_count': 1,
                           'init_scope_depth': 4, 'max_scope_depth': 5}}}


def qname(name, ns):
    return {'interned_name': {'node': name}, 'namespace': {'address': ns}}


class FilteredTests(unittest.TestCase):
    def setUp(self):
        self.vlist = {'traits': 0x10000, 'as3': 0x11000, 'owner_slot': 0x12000}
        getter = symbol('getSelectedIndex', 0, '', 386)
        late = {'kind': 6, 'index': 4287, 'auxiliary': 0xffffffff, 'string_id': 0}
        self.selection = {'late_index_multiname_raw': late, 'qnames': {'getSelectedIndex': qname('0x40000', '0x41000')}}
        self.base = {'equals_current_vlist': True, 'binding': {'name_node': '0x42000'}, 'namespace': {'address': '0x43000'}}
        self.item = method(world.SELECTED_ITEM, {3: getter, 16: symbol('_base', 3, '', 377),
             19: symbol('getFilteredItems', 5, world.FILTERED_NAMESPACE, 2199), 24: getter, 28: late})
        self.methods = {'getSelectedItem': {'method': self.item}}
        self.qnames = {'getSelectedIndex': qname('0x40000', '0x41000'), '_base': qname('0x42000', '0x43000'),
                       'getFilteredItems': qname('0x44000', '0x45000')}
        self.view = Mock()

    def collect(self, budget=127):
        return world._filtered_selection_source(self.view, self.vlist, (), self.methods, self.selection, self.base, budget)

    def test_exact_caller_and_filtered_dispatch_have_no_selected_claim(self):
        binding = {'slot_container': '0x21028'}
        dispatch = {'declaration': {'traits': '0x21000', 'abc_file': '0x30000'}, 'row_abc_file': '0x30000'}
        filtered = method(bytes.fromhex('d0302048'), {})
        with patch.object(world, '_resolve', return_value=self.qnames) as resolver, \
                patch.object(world, '_exact_rows', return_value=[binding]) as rows, \
                patch.object(world, '_dispatch', return_value=({}, dispatch)) as dispatching, \
                patch.object(world, '_original', return_value=filtered) as original:
            result = self.collect()
        spec = resolver.call_args.args[-1]
        self.assertEqual(spec[-1][1:], ('getFilteredItems', 5, world.FILTERED_NAMESPACE))
        rows.assert_called_once_with(self.view, (), self.qnames['getFilteredItems'], 'getFilteredItems', (11,))
        dispatching.assert_called_once_with(self.view, self.vlist['traits'], self.vlist['as3'], (), binding)
        original.assert_called_once_with(self.view, dispatch, 127)
        self.assertEqual(result['state'], 'current_filtered_method_original_observed')
        self.assertIsNone(result['selected_item_value'])
        self.assertFalse(result['actual_invocation_verified'])

    def test_old_vlist_or_late_operand_does_not_attempt_filtered_dispatch(self):
        for role in ('base', 'late'):
            with self.subTest(role=role), patch.object(world, '_resolve') as resolve:
                if role == 'base':
                    self.base['equals_current_vlist'] = False
                else:
                    self.base['equals_current_vlist'] = True
                    self.selection['late_index_multiname_raw'] = {**self.selection['late_index_multiname_raw'], 'index': 99}
                self.assertEqual(self.collect()['state'], 'selected_item_route_unreviewed')
                resolve.assert_not_called()

    def test_wrong_multiname_index_does_not_resolve_same_spelling(self):
        row = next(row for row in self.item['instruction_symbols']['instructions'] if row['offset'] == 19)
        row['multiname']['index'] += 1
        with patch.object(world, '_resolve') as resolve, self.assertRaisesRegex(ValueError, 'operand_index_disagrees'):
            self.collect()
        resolve.assert_not_called()

    def test_wrong_runtime_owner_qname_or_declaration_does_not_read_body(self):
        for mode in ('namespace', 'ancestor', 'file', 'budget'):
            with self.subTest(mode=mode):
                qnames = deepcopy(self.qnames)
                binding = {'slot_container': '0x21028'}
                dispatch = {'declaration': {'traits': '0x21000', 'abc_file': '0x30000'}, 'row_abc_file': '0x30000'}
                if mode == 'namespace':
                    qnames['_base']['namespace']['address'] = '0x53000'
                elif mode == 'ancestor':
                    binding['slot_container'] = '0x23028'
                elif mode == 'file':
                    dispatch['row_abc_file'] = '0x58000'
                with patch.object(world, '_resolve', return_value=qnames), \
                        patch.object(world, '_exact_rows', return_value=[binding]), \
                        patch.object(world, '_dispatch', return_value=({}, dispatch)), \
                        patch.object(world, '_original') as original:
                    with self.assertRaisesRegex(ValueError, 'owner_.*disagrees|budget_exhausted'):
                        self.collect(0 if mode == 'budget' else 127)
                    original.assert_not_called()

    def test_exactly_unmaterialized_namespace_is_unknown_and_corruption_propagates(self):
        with patch.object(world, '_resolve', side_effect=ValueError('dropdown_expansion_namespace_cache_unmaterialized')):
            self.assertEqual(self.collect()['state'], 'selected_item_runtime_namespace_unmaterialized')
        with patch.object(world, '_resolve', side_effect=ValueError('focus_domain_bytes_changed')):
            with self.assertRaisesRegex(ValueError, 'focus_domain_bytes_changed'):
                self.collect()

    def test_direct_filtered_field_requires_current_declared_and_actual_type_identity(self):
        raw = bytearray(64)
        struct.pack_into('<2Q', raw, 32, 0x50000, 0x30000)
        binding = {'offset_or_index': 0x200, 'slot_container': '0x20028',
                   'row_address': '0x51000', 'raw_hex': raw.hex()}
        filtered = method(bytes.fromhex('d030d0660148'), {3: symbol('_filteredItems', 3, '', 1)}, stack=1)
        header = bytearray(0x30)
        struct.pack_into('<Q', header, 0, 0x4df97a0)
        struct.pack_into('<Q', header, 0x28, 0x61000)
        self.view.base = 0
        for declared, expected in ((0x61000, 'Array'), (0x62000, None)):
            with self.subTest(declared=declared), patch.object(world, '_resolve', return_value={
                '_filteredItems': qname('0x52000', '0x53000')}), patch.object(world, '_exact_rows', return_value=[binding]):
                self.view.reset_mock()
                self.view.read.side_effect = [struct.pack('<Q', 0x60000), bytes(header)]
                self.view.q.side_effect = [world.CLASS_TRAITS_VTABLE, declared] + ([0x4df9860] if expected else [])
                row = world._filtered_field(self.view, self.vlist, (), filtered)
                self.assertEqual(row['native_storage_type_candidate'], expected)
                self.assertEqual(self.view.read.call_args_list[-1].args, (0x60000, 0x30, 0x11200, 0x60000, 0x30))
                self.assertEqual(self.view.read.call_count, 2)

    def test_provider_class_requires_same_packet_native_parent_and_preserves_late_failure(self):
        m = Memory()
        provider_traits = m.q(m.provider + 0x28)
        parent = m.alloc(8)
        m.pack(m.provider, '<Q', m.base + world.EVENT_DISPATCHER_INSTANCE)
        m.pack(provider_traits + 0xb0, '<Q', parent)
        m.pack(parent, '<Q', m.base + world.EVENT_DISPATCHER_TRAITS)
        provider = m.collect()['selection_route']['data_provider']
        self.assertEqual(provider['target_class']['qualified_name'], 'fixture::TrainingProvider')
        self.assertEqual(provider['target_native_parent'], 'flash.events::EventDispatcher')
        key = (parent, 8, provider_traits + 0xb0, parent, 8)
        self.assertEqual(m.reads[key], 2)
        m.pack(parent, '<Q', m.base + world.EVENT_DISPATCHER_TRAITS + 8)
        provider = m.collect()['selection_route']['data_provider']
        self.assertIsNone(provider['target_class'])
        m.pack(parent, '<Q', m.base + world.EVENT_DISPATCHER_TRAITS)
        m.reads.clear()

        def mutate(request, count):
            if request == key and count == 2:
                m.pack(parent, '<Q', 0)

        m.on_owned_read = mutate
        with self.assertRaisesRegex(ValueError, 'changed'):
            m.collect()
