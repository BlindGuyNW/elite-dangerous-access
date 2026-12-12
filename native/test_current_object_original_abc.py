"""Synthetic current rows/owners/original ABC; no live process or VM calls."""
import copy
import struct
import unittest
from unittest.mock import patch

from elite_access.native_client import NativeReadError
from native.as3_catalog import BUILD_ID
from native import focus_manager_domain
from native.current_object_methods import read_current_object_methods
from native.current_object_original_abc import read_current_object_original_abc
from native.test_dropdown_expansion import ExpansionMemory, PRIVATE_URI


SELECTOR = {'name': 'isDropDownShowing', 'namespace_kind_low4': 1,
            'namespace_uri': PRIVATE_URI, 'storage_kind': 11}


class OriginalMethodMemory(ExpansionMemory):
    def metadata(self):
        return read_current_object_methods(self.read, build_id=BUILD_ID, module_base=self.module_base,
            item=self.skin, expected_class='frontend.skins::OptionComboBoxSkin', method_container_count=3)

    def gather(self, metadata=None, selectors=None, **kwargs):
        args = {'build_id': BUILD_ID, 'module_base': self.module_base,
                'metadata': self.metadata() if metadata is None else metadata,
                'selectors': [dict(SELECTOR)] if selectors is None else selectors}
        args.update(kwargs)
        return read_current_object_original_abc(self.read, **args)

    def add_alias_method(self):
        rows = self.alloc(3 * 64)
        self.data[rows:rows + 128] = self.data[self.skin_rows:self.skin_rows + 128]
        self.data[rows + 128:rows + 192] = self.data[self.skin_rows + 64:self.skin_rows + 128]
        self.pack(rows + 128, '<Q', self.string('peekState'))
        self.pack(rows + 128 + 20, '<I', 2)
        self.pack(self.skin_parent + 0x38, '<2Q', rows, 3)
        self.pack(self.skin_t + 0x28, '<Q', 3)
        values = self.alloc(3 * 32)
        self.data[values + 32:values + 64] = self.data[self.skin_values + 32:self.skin_values + 64]
        self.data[values + 64:values + 96] = self.data[self.skin_values + 32:self.skin_values + 64]
        self.pack(self.skin_table + 8, '<2Q', values, 3)
        self.skin_rows, self.skin_values = rows, values


class CurrentObjectOriginalABCTests(unittest.TestCase):
    def test_exact_current_method_reads_original_without_wordcode_or_invocation(self):
        m = OriginalMethodMemory(); r = m.gather(); method = r['methods'][0]
        self.assertEqual(method['selector'], SELECTOR)
        self.assertEqual(method['method_id'], 1)
        self.assertEqual(method['state'], 'original_instructions_and_current_names')
        self.assertTrue(method['original_body']['runtime_wordcode']['unmaterialized'])
        self.assertEqual(method['declaration']['owner_slot'], hex(m.skin_values + 32 + 24))
        self.assertEqual(method['declaration']['class']['qualified_name'], 'core.skins::AbstractComboBoxSkin')
        self.assertEqual(method['namespace']['address'], hex(m.private_ns))
        self.assertTrue(r['selected_current_metadata_rechecked'])
        self.assertTrue(r['all_callback_dependencies_rechecked'])
        self.assertEqual(r['state'], 'pending_caller_packet_validation')
        self.assertLessEqual(r['read_count'], 2000)
        self.assertIsNone(r['effective_availability']); self.assertIsNone(r['expanded'])
        for key in ('numeric_method_ids_supplied_by_caller', 'named_heap_address_input',
                    'actual_invocation_verified', 'behavior_semantics_verified', 'property_lookup_verified',
                    'product_eligible', 'global_focus_verified', 'modal_order_verified', 'atomic_snapshot', 'aba_excluded'):
            self.assertIs(r[key], False)
        for key in ('caller_uncached_recheck_required', 'caller_current_owner_recheck_required',
                    'caller_native_end_required', 'caller_coordinator_recheck_required'):
            self.assertIs(r[key], True)

    def test_multiple_names_use_their_current_rows_and_shared_current_file(self):
        m = OriginalMethodMemory(); m.add_alias_method()
        selectors = [SELECTOR, {**SELECTOR, 'name': 'peekState'}]
        r = m.gather(selectors=selectors)
        self.assertEqual([x['qname']['name'] for x in r['methods']], ['isDropDownShowing', 'peekState'])
        self.assertEqual([x['metadata_index'] for x in r['methods']], [1, 2])
        self.assertEqual(len(r['original_files']), 1)
        self.assertNotEqual(r['methods'][0]['current_value_address'], r['methods'][1]['current_value_address'])

    def test_fileless_inherited_row_can_dispatch_to_current_leaf_override(self):
        m = OriginalMethodMemory()
        glob = struct.unpack_from('<Q', m.data, m.skin_parent + 0xe8)[0]
        m.pack(m.skin_rows + 64 + 40, '<Q', 0)
        m.pack(m.skin_t + 0xe8, '<Q', glob)
        m.pack(m.skin_values + 32 + 24, '<Q', m.skin_t)
        r = m.gather()['methods'][0]
        self.assertEqual(r['row_abc_file'], '0x0')
        self.assertEqual(r['row_dispatch_relationship'], 'fileless_row_current_ancestor_kind6_dispatch')
        self.assertEqual(r['declaration']['class']['qualified_name'], 'frontend.skins::OptionComboBoxSkin')
        self.assertFalse(r['fileless_dispatch_evidence']['property_lookup_verified'])

    def test_current_getter_index_is_allowed_but_adjacent_setter_is_not(self):
        m = OriginalMethodMemory(); flags = (12 << 6) | 4
        m.pack(m.skin_rows + 64 + 16, '<I', flags)
        r = m.gather(selectors=[{**SELECTOR, 'storage_kind': 12}])
        self.assertEqual(r['methods'][0]['accessor_side'], 'current_getter_metadata_index')
        self.assertFalse(r['methods'][0]['adjacent_setter_resolved'])
        for kind in (13,):
            with self.assertRaisesRegex(ValueError, 'selector_or_accessor_unsupported'):
                m.gather(selectors=[{**SELECTOR, 'storage_kind': kind}])

    def test_getter_setter_14_reads_exact_index_without_adjacent_setter_value(self):
        m = OriginalMethodMemory()
        m.pack(m.skin_rows + 64 + 16, '<I', (14 << 6) | 4)
        values = m.alloc(3 * 32)
        m.data[values:values+64] = m.data[m.skin_values:m.skin_values+64]
        m.data[values+64:values+96] = b'\xff' * 32  # Adjacent setter trap.
        m.pack(m.skin_table + 8, '<2Q', values, 3)
        m.skin_values = values
        md = m.metadata(); m.requests.clear()
        r = m.gather(md, [{**SELECTOR, 'storage_kind': 14}])['methods'][0]
        self.assertEqual(r['metadata_index'], 1)
        self.assertEqual(r['current_value_address'], hex(values + 32))
        self.assertEqual(r['method_id'], 1)
        self.assertEqual(r['accessor_side'], 'current_getter_metadata_index')
        self.assertEqual(r['getter_index_evidence']['getter_index_delta'], 0)
        self.assertFalse(r['adjacent_setter_value_read'])
        self.assertFalse(any(a < values+96 and a+n > values+64 for a,n,*_ in m.requests))

    def test_kind_14_never_falls_back_to_valid_adjacent_setter(self):
        m = OriginalMethodMemory(); m.pack(m.skin_rows+64+16, '<I', (14 << 6) | 4)
        values = m.alloc(3 * 32)
        m.data[values+64:values+96] = m.data[m.skin_values+32:m.skin_values+64]
        m.pack(values+32, '<I', 5)
        m.pack(m.skin_table+8, '<2Q', values, 3)
        md = m.metadata(); m.requests.clear()
        with self.assertRaisesRegex(ValueError, 'current_script_method_required'):
            m.gather(md, [{**SELECTOR, 'storage_kind': 14}])
        self.assertFalse(any(a < values+96 and a+n > values+64 for a,n,*_ in m.requests))

    def test_name_namespace_kind_uri_and_duplicate_identity_are_strict(self):
        m = OriginalMethodMemory(); metadata = m.metadata()
        for selector in ({**SELECTOR, 'name': 'unknown'}, {**SELECTOR, 'namespace_kind_low4': 0},
                         {**SELECTOR, 'namespace_uri': ''}, {**SELECTOR, 'storage_kind': 12}):
            with self.assertRaisesRegex(ValueError, 'qname_not_unique'):
                m.gather(metadata, [selector])
        for change_namespace_pointer in (False, True):
            md = copy.deepcopy(metadata); duplicate = copy.deepcopy(md['methods'][0])
            if change_namespace_pointer: duplicate['qname']['namespace_address'] = hex(m.namespace(PRIVATE_URI, 1))
            md['methods'].append(duplicate)
            with self.assertRaisesRegex(ValueError, 'qname_not_unique'): m.gather(md)

    def test_current_owner_traits_display_bridge_and_class_are_rechecked(self):
        for mode in ('owner', 'traits', 'display', 'bridge', 'class'):
            m = OriginalMethodMemory(); md = m.metadata()
            if mode == 'owner': m.pack(int(m.skin['owner_slot'], 0), '<Q', 0)
            if mode == 'traits': m.pack(m.skin_s + 0x28, '<Q', m.skin_parent)
            if mode == 'display': m.pack(m.skin_s + 0x88, '<Q', m.menu_d)
            if mode == 'bridge': m.pack(m.skin_d + 0x140 + 24, '<Q', m.root)
            if mode == 'class': md['class']['qualified_name'] = 'other::Skin'
            with self.subTest(mode=mode), self.assertRaises((ValueError, NativeReadError)):
                m.gather(md)

    def test_changed_row_name_namespace_or_nonzero_source_file_rejects(self):
        for mode in ('row', 'name', 'namespace', 'file'):
            m = OriginalMethodMemory(); md = m.metadata(); row = m.skin_rows + 64
            if mode == 'row': m.pack(row + 20, '<I', 0)
            if mode == 'name': m.pack(row, '<Q', m.string('other'))
            if mode == 'namespace': m.pack(row + 24, '<Q', m.namespace(PRIVATE_URI, 1))
            if mode == 'file': m.pack(row + 40, '<Q', m.file + 8)
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, 'current_row_changed'):
                m.gather(md)

    def test_claimed_same_text_alias_pointer_cannot_replace_current_qname(self):
        m = OriginalMethodMemory(); md = m.metadata()
        md['methods'][0]['qname']['namespace_address'] = hex(m.namespace(PRIVATE_URI, 1))
        with self.assertRaisesRegex(ValueError, 'namespace_identity_mismatch'): m.gather(md)

    def test_changed_dispatch_id_declaring_traits_or_table_is_rejected(self):
        for mode in ('method', 'declaring', 'table', 'native'):
            m = OriginalMethodMemory(); md = m.metadata()
            if mode == 'method': m.pack(m.skin_values + 48, '<I', 2)
            if mode == 'declaring': m.pack(m.skin_values + 56, '<Q', m.menu['traits'] if isinstance(m.menu['traits'], int) else int(m.menu['traits'], 0))
            if mode == 'table': m.pack(m.skin_table + 16, '<Q', 1)
            if mode == 'native': m.pack(m.skin_values + 32, '<I', 5)
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, 'dispatch_changed|method_table_changed'):
                m.gather(md)

    def test_forged_declaring_nonancestor_even_with_matching_raw_value_is_rejected(self):
        m = OriginalMethodMemory(); md = m.metadata(); other = int(m.menu['traits'], 0)
        m.pack(m.skin_values + 56, '<Q', other)
        method = md['methods'][0]
        method['metadata_index_value_hex'] = bytes(m.data[m.skin_values + 32:m.skin_values + 64]).hex()
        method['declaring_traits'] = hex(other)
        with self.assertRaisesRegex(ValueError, 'declaring_traits_not_current_ancestor'): m.gather(md)

    def test_declaring_file_and_container_ancestry_cannot_change(self):
        for mode in ('file', 'chain', 'claimed_file'):
            m = OriginalMethodMemory(); md = m.metadata()
            if mode == 'file': m.pack(m.file_slot, '<Q', m.file + 8)
            if mode == 'chain': m.pack(m.skin_t + 0x30, '<Q', 0)
            if mode == 'claimed_file': md['methods'][0]['declaration']['abc_file'] = hex(m.file + 8)
            with self.subTest(mode=mode), self.assertRaises(ValueError): m.gather(md)

    def test_unsupported_opcode_preserves_original_body_only_diagnostic(self):
        m = OriginalMethodMemory(); m.data[m.code_address + 9] = 0xff
        r = m.gather()['methods'][0]
        self.assertEqual(r['state'], 'original_body_only_symbols_unsupported')
        self.assertEqual(r['instruction_symbols']['state'], 'unsupported')
        self.assertFalse(r['behavior_semantics_verified'])

    def test_late_original_code_and_current_binding_change_reject(self):
        for mode in ('code', 'row'):
            m = OriginalMethodMemory(); md = m.metadata(); m.counts.clear()
            target = m.code_address if mode == 'code' else m.skin_rows + 64
            def changed(address, size, count):
                if address == target and count == 2: m.data[address] ^= 8
            m.on_read = changed
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, 'bytes_changed'):
                m.gather(md)

    def test_last_callback_deadline_is_not_promoted(self):
        before = OriginalMethodMemory(); md = before.metadata(); before.requests.clear(); before.gather(md)
        count = len(before.requests)
        m = OriginalMethodMemory(); md = m.metadata(); m.requests.clear(); clock = [0.0]
        def late(address, size, nth):
            if len(m.requests) == count: clock[0] = 3.01
        m.on_read = late
        with patch.object(focus_manager_domain.time, 'monotonic', side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(ValueError, 'deadline'): m.gather(md)

    def test_read_code_and_time_budgets_are_enforced(self):
        m = OriginalMethodMemory(); md = m.metadata()
        for kw in ({'max_reads': 8}, {'max_reads': 2001}, {'max_seconds': 0}, {'max_seconds': 4},
                   {'max_seconds': True}, {'max_code_bytes': 0}, {'max_code_bytes': 4097}, {'max_code_bytes': 2}):
            with self.subTest(kw=kw), self.assertRaises(ValueError): m.gather(md, **kw)

    def test_selectors_do_not_accept_ids_addresses_or_unbounded_lists(self):
        m = OriginalMethodMemory(); md = m.metadata()
        for selectors in ([], [SELECTOR] * 5, [SELECTOR, SELECTOR], [{'method_id': 1}],
                          [{**SELECTOR, 'address': m.skin_s}], [{**SELECTOR, 'name': ''}],
                          [{**SELECTOR, 'namespace_kind_low4': True}], [{**SELECTOR, 'storage_kind': True}]):
            with self.subTest(selectors=selectors), self.assertRaises(ValueError): m.gather(md, selectors)

    def test_incomplete_or_malformed_metadata_is_not_current_evidence(self):
        m = OriginalMethodMemory(); md = m.metadata()
        for key,value in (('build_id','wrong'), ('kind','other'), ('source','visual'),
                          ('product_eligible',True), ('full_slot_ancestry_verified',False),
                          ('display_bridge_roundtrip_verified',False), ('all_callback_dependencies_rechecked',False),
                          ('methods',[]), ('item',{}), ('catalog',None)):
            altered = copy.deepcopy(md); altered[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError): m.gather(altered)


if __name__ == '__main__':
    unittest.main()
