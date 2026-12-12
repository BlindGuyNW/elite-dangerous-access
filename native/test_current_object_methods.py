"""Synthetic byte/owner fixtures for method metadata; no real process APIs."""
import struct
import unittest
from unittest.mock import patch

from native.test_control_options_probe import OptionsMemory
from native.as3_catalog import BUILD_ID
from native.current_object_methods import read_current_object_methods
from native import focus_manager_domain
from elite_access.native_client import NativeReadError


class MethodMemory(OptionsMemory):
    def __init__(self):
        super().__init__()
        self.public_ns = self.namespace('', 0)
        self.private_ns = self.namespace('fixture::Widget', 5)
        self.file = self.alloc(0x150)
        self.pack(self.file, '<Q', self.module_base + 0x04df1c38)
        self.grand_t = self.make_traits('fixture::GrandWidget', [('nativeStop', 11, 0)])
        self.parent_t = self.make_traits('fixture::BaseWidget', [('_data', 2, 0x300), ('handleInput', 11, 7)])
        self.object_t = self.make_traits('fixture::Widget', [('_menuVisible', 5, 0x290),
            ('openChoices', 11, 5), ('closeChoices', 11, 6),
            ('menuVisible', 12, 2), ('menuVisible', 14, 2), ('openChoices', 11, 5)])
        self.grand_rows = struct.unpack_from('<Q', self.data, self.grand_t + 0x38)[0]
        self.parent_rows = struct.unpack_from('<Q', self.data, self.parent_t + 0x38)[0]
        self.object_rows = struct.unpack_from('<Q', self.data, self.object_t + 0x38)[0]
        self.pack(self.parent_t + 0x28, '<2Q', 1, self.grand_t + 0x28)
        self.pack(self.object_t + 0x28, '<2Q', 3, self.parent_t + 0x28)
        for rows, count in ((self.grand_rows, 1), (self.parent_rows, 2), (self.object_rows, 6)):
            for i in range(count):
                self.pack(rows + 64*i + 24, '<Q', self.public_ns)
                self.pack(rows + 64*i + 40, '<Q', 0 if rows == self.grand_rows else self.file)
        self.pack(self.object_rows + 5*64 + 24, '<Q', self.private_ns)
        self.display = self.node()
        self.item = self.attach(self.display, self.object_t)
        self.s = int(self.item['as3'], 0)
        self.table, self.values = self.alloc(24), self.alloc(16*32)
        self.pack(self.object_t + 0xb8, '<Q', self.table)
        self.pack(self.table, '<3Q', self.object_t, self.values, 16)
        self.pack(self.values, '<I', 5)
        self.pack(self.values + 16, '<Q', self.module_base + 0x1234)
        for index, declaring in ((2, self.parent_t), (5, self.object_t), (6, self.object_t), (7, self.parent_t)):
            self.pack(self.values + 32*index, '<I', 6)
            self.pack(self.values + 32*index + 16, '<IIQ', 100 + index, 0x12345678, declaring)
        # The adjacent slot is deliberately uninterpretable. A metadata getter
        # row does not authorize guessing that this is its setter operation.
        self.pack(self.values + 3*32, '<I', 0xdead)
        self.globals, self.global_traits = {}, {}
        for traits in (self.object_t, self.parent_t):
            glob, gt = self.alloc(0x30), self.alloc(0x108)
            self.pack(traits + 0xe8, '<Q', glob)
            self.pack(glob, '<Q', self.module_base + 0x04dfbe30)
            self.pack(glob + 0x28, '<Q', gt)
            self.pack(gt, '<Q', self.module_base + 0x04dfc038)
            self.pack(gt + 0x100, '<Q', self.file)
            self.globals[traits], self.global_traits[traits] = glob, gt
        self.command_id, self.requests, self.counts = 0, [], {}

    def namespace(self, text, kind):
        p = self.alloc(0x40)
        self.pack(p, '<Q', self.module_base + 0x04df93e0)
        self.pack(p + 0x28, '<Q', kind)
        self.pack(p + 0x38, '<Q', self.string(text))
        return p

    def gather(self, **kwargs):
        args = dict(build_id=BUILD_ID, module_base=self.module_base, item=self.item,
                    expected_class='fixture::Widget')
        args.update(kwargs)
        return read_current_object_methods(self.read, **args)


class CurrentObjectMethodTests(unittest.TestCase):
    def test_current_names_namespace_and_declaring_traits_are_linked_without_executing(self):
        m = MethodMemory(); r = m.gather()
        self.assertEqual(r['method_count'], 6)
        self.assertEqual(r['selected_method_containers'], [hex(m.object_t+0x28), hex(m.parent_t+0x28)])
        self.assertEqual(r['class']['qualified_name'], 'fixture::Widget')
        self.assertFalse(r['all_inherited_method_names_requested'])
        for method in r['methods']:
            self.assertTrue(method['declaring_relationship_verified'])
            self.assertEqual(method['declaration']['abc_file'], hex(m.file))
            self.assertEqual(method['unused_upper_dword'], 0x12345678)
            self.assertFalse(method['method_executed'])
            self.assertFalse(method['original_abc_body_read'])
            self.assertFalse(method['behavior_semantics_verified'])
        method = next(x for x in r['methods'] if x['binding']['name'] == 'handleInput')
        self.assertEqual(method['declaration']['class']['qualified_name'], 'fixture::BaseWidget')
        self.assertEqual(method['declaring_traits'], hex(m.parent_t))
        for name in ('product_eligible', 'global_focus_verified', 'modal_order_verified', 'atomic_snapshot', 'aba_excluded'):
            self.assertIs(r[name], False)
        for name in ('caller_uncached_recheck_required', 'caller_current_owner_recheck_required',
                     'caller_native_end_required', 'caller_coordinator_recheck_required'):
            self.assertIs(r[name], True)

    def test_actual_method_containers_filter_is_a_prefix_and_never_invented(self):
        for count, names in ((1, {'openChoices', 'closeChoices', 'menuVisible'}),
                             (2, {'openChoices', 'closeChoices', 'menuVisible', 'handleInput'}),
                             (3, {'openChoices', 'closeChoices', 'menuVisible', 'handleInput', 'nativeStop'}),
                             (4, {'openChoices', 'closeChoices', 'menuVisible', 'handleInput', 'nativeStop'})):
            r = MethodMemory().gather(method_container_count=count)
            self.assertEqual({x['binding']['name'] for x in r['methods']}, names)
            self.assertEqual(r['selected_method_container_count'], min(count, 3))
            self.assertEqual(r['all_inherited_method_names_requested'], count >= 3)

    def test_namespace_pointer_identity_is_not_collapsed_into_text(self):
        m = MethodMemory()
        same_text_other_ns = m.namespace('', 0)
        m.pack(m.object_rows + 5*64 + 24, '<Q', same_text_other_ns)
        aliases = [x for x in m.gather()['methods'] if x['binding']['name'] == 'openChoices']
        self.assertEqual(len(aliases), 2)
        self.assertEqual({x['qname']['namespace_uri'] for x in aliases}, {''})
        self.assertEqual(len({x['qname']['namespace_address'] for x in aliases}), 2)

    def test_accessor_metadata_index_does_not_assign_adjacent_setter(self):
        m = MethodMemory(); r = m.gather()
        accessors = [x for x in r['methods'] if x['binding']['storage_kind'] in (12, 14)]
        self.assertEqual(len(accessors), 2)
        self.assertTrue(all(x['metadata_index'] == 2 for x in accessors))
        self.assertTrue(all(x['accessor_side'] == 'metadata_index_only_adjacent_setter_not_read' for x in accessors))
        self.assertFalse(any(address == m.values + 3*32 for address, *_ in m.requests))

    def test_native_and_uninterpreted_values_keep_declaring_unknown(self):
        m = MethodMemory(); r = m.gather(method_container_count=3)
        native = next(x for x in r['methods'] if x['binding']['name'] == 'nativeStop')
        self.assertEqual(native['state'], 'native_image_descriptor_only')
        self.assertIsNone(native['declaring_traits'])
        m.pack(m.values + 6*32, '<I', 0)
        unknown = next(x for x in m.gather()['methods'] if x['binding']['name'] == 'closeChoices')
        self.assertEqual(unknown['state'], 'uninterpreted_metadata_index_value')
        self.assertFalse(unknown['declaring_relationship_verified'])
        self.assertNotIn('method_id', unknown)

    def test_current_item_class_traits_display_bridge_and_owner_are_required(self):
        for mode in ('owner', 'traits', 'display', 'bridge', 'instance', 'class'):
            with self.subTest(mode=mode):
                m = MethodMemory()
                if mode == 'owner': m.pack(int(m.item['owner_slot'], 0), '<Q', 0)
                if mode == 'traits': m.pack(m.s + 0x28, '<Q', m.parent_t)
                if mode == 'display': m.pack(m.s + 0x88, '<Q', m.root)
                if mode == 'bridge': m.pack(m.display + 0x140 + 24, '<Q', m.root)
                if mode == 'instance': m.pack(m.s, '<Q', m.module_base + 0x04df8910)
                with self.assertRaises((ValueError, NativeReadError)):
                    m.gather(**({'expected_class': 'fixture::OtherWidget'} if mode == 'class' else {}))

    def test_container_cycle_discontinuity_and_excess_count_are_rejected(self):
        for mode in ('cycle', 'gap', 'count', 'missing_base'):
            m = MethodMemory()
            if mode == 'cycle': m.pack(m.parent_t + 0x30, '<Q', m.object_t + 0x28)
            if mode == 'gap': m.pack(m.parent_t + 0x28, '<Q', 2)
            if mode == 'count': m.pack(m.object_t + 0x40, '<Q', 1025)
            if mode == 'missing_base': m.pack(m.parent_t + 0x30, '<Q', 0)
            with self.assertRaises(ValueError): m.gather()

    def test_table_bounds_backlink_and_metadata_index_are_verified(self):
        for mode in ('backlink', 'count', 'negative_index', 'outside_index'):
            m = MethodMemory()
            if mode == 'backlink': m.pack(m.table, '<Q', m.parent_t)
            if mode == 'count': m.pack(m.table + 16, '<Q', 2049)
            if mode == 'negative_index': m.pack(m.object_rows + 64 + 20, '<i', -1)
            if mode == 'outside_index': m.pack(m.object_rows + 64 + 20, '<i', 16)
            with self.assertRaises(ValueError): m.gather()

    def test_declaring_pointer_requires_actual_ancestor_not_type_name_similarity(self):
        m = MethodMemory()
        foreign = m.make_traits('fixture::Widget', [])
        m.pack(m.values + 5*32 + 24, '<Q', foreign)
        with self.assertRaisesRegex(ValueError, 'declaring_traits_not_current_ancestor'): m.gather()
        self.assertFalse(any(address == foreign for address, *_ in m.requests))

    def test_row_file_and_declaring_current_file_must_agree(self):
        m = MethodMemory()
        m.pack(m.object_rows + 64 + 40, '<Q', m.file + 8)
        with self.assertRaisesRegex(ValueError, 'row_and_declaring_file_mismatch'): m.gather()
        m = MethodMemory()
        m.pack(m.global_traits[m.object_t], '<Q', m.module_base + 7)
        with self.assertRaises(ValueError): m.gather()

    def test_fileless_slot_and_current_script_dispatch_keep_separate_sources(self):
        m = MethodMemory()
        # A copied native-origin getter/getter-setter slot keeps file=0 while
        # its current table entry is a script method declared by an ancestor.
        for i in (3, 4):
            m.pack(m.object_rows + i*64 + 40, '<Q', 0)
        methods = [x for x in m.gather()['methods'] if x['binding']['name'] == 'menuVisible']
        self.assertEqual(len(methods), 2)
        for method in methods:
            self.assertEqual(method['row_abc_file'], '0x0')
            self.assertEqual(method['row_declaration_source'],
                             {'abc_file': '0x0', 'representation': 'fileless_metadata_row'})
            self.assertEqual(method['row_dispatch_relationship'],
                             'fileless_row_current_ancestor_kind6_dispatch')
            self.assertEqual(method['current_dispatch_source']['abc_file'], hex(m.file))
            self.assertEqual(method['declaring_traits'], hex(m.parent_t))
            self.assertEqual(method['method_id'], 102)
            self.assertFalse(method['fileless_dispatch_evidence']['property_lookup_verified'])
            self.assertFalse(method['fileless_dispatch_evidence']['adjacent_setter_resolved'])
        self.assertFalse(any(address == m.values + 3*32 for address, *_ in m.requests))

    def test_fileless_row_never_authorizes_foreign_declaring_traits(self):
        m = MethodMemory()
        m.pack(m.object_rows + 64 + 40, '<Q', 0)
        foreign = m.make_traits('fixture::Widget', [])
        m.pack(m.values + 5*32 + 24, '<Q', foreign)
        with self.assertRaisesRegex(ValueError, 'declaring_traits_not_current_ancestor'):
            m.gather()
        self.assertFalse(any(address == foreign for address, *_ in m.requests))

    def test_fileless_alias_conflict_is_rejected_even_with_valid_current_dispatch(self):
        m = MethodMemory()
        m.pack(m.object_rows + 5*64 + 24, '<Q', m.public_ns)
        m.pack(m.object_rows + 64 + 40, '<Q', 0)
        # Same exact namespace/name/storage cannot have fileless and nonzero
        # declarations accepted as interchangeable aliases.
        with self.assertRaisesRegex(ValueError, 'same_qname_conflicting_binding'):
            m.gather()
        m.pack(m.object_rows + 5*64 + 40, '<Q', 0)
        m.pack(m.object_rows + 5*64 + 20, '<i', 6)
        with self.assertRaisesRegex(ValueError, 'same_qname_conflicting_binding'):
            m.gather()

    def test_nonzero_mismatch_does_not_use_fileless_exception(self):
        m = MethodMemory()
        m.pack(m.object_rows + 3*64 + 40, '<Q', m.file + 8)
        with self.assertRaisesRegex(ValueError, 'row_and_declaring_file_mismatch'):
            m.gather()

    def test_fileless_uninterpreted_value_does_not_gain_script_dispatch(self):
        m = MethodMemory()
        m.pack(m.object_rows + 2*64 + 40, '<Q', 0)
        m.pack(m.values + 6*32, '<I', 0)
        row = next(x for x in m.gather()['methods'] if x['binding']['name'] == 'closeChoices')
        self.assertEqual(row['state'], 'uninterpreted_metadata_index_value')
        self.assertIsNone(row['current_dispatch_source'])
        self.assertIsNone(row['row_dispatch_relationship'])
        self.assertFalse(row['declaring_relationship_verified'])
        self.assertNotIn('fileless_dispatch_evidence', row)

    def test_namespace_type_and_same_qname_conflict_are_not_silently_accepted(self):
        m = MethodMemory(); m.pack(m.private_ns, '<Q', m.module_base + 1)
        with self.assertRaises(ValueError): m.gather()
        m = MethodMemory()
        m.pack(m.object_rows + 5*64 + 24, '<Q', m.public_ns)
        m.pack(m.object_rows + 5*64 + 20, '<i', 6)
        with self.assertRaisesRegex(ValueError, 'same_qname_conflicting_binding'): m.gather()
        # Exact duplicate row aliases are preserved, as in merged getter rows.
        m.pack(m.object_rows + 5*64 + 20, '<i', 5)
        self.assertEqual(len([x for x in m.gather()['methods'] if x['binding']['name'] == 'openChoices']), 2)

    def test_late_dependency_change_is_rejected_before_return(self):
        for mode in ('value', 'namespace', 'file'):
            m = MethodMemory()
            changed = [False]
            address = m.values + 6*32 if mode == 'value' else (
                m.private_ns + 0x28 if mode == 'namespace' else m.global_traits[m.object_t] + 0x100)
            def alter(where, size, count):
                if where == address and count == 2 and not changed[0]:
                    m.data[where] ^= 1; changed[0] = True
            m.on_read = alter
            with self.assertRaises(ValueError): m.gather()
            self.assertTrue(changed[0])

    def test_namespace_text_length_and_nonempty_name_are_bounded(self):
        m = MethodMemory()
        node = m.string('x'*257)
        m.pack(m.private_ns + 0x38, '<Q', node)
        with self.assertRaises(ValueError): m.gather()
        m = MethodMemory()
        m.pack(m.object_rows + 64, '<Q', m.string(''))
        with self.assertRaisesRegex(ValueError, 'name_invalid'): m.gather()

    def test_read_time_and_container_limits_include_last_callback(self):
        for kwargs in ({'method_container_count': 0}, {'method_container_count': 5},
                       {'method_container_count': True}, {'max_reads': 2001},
                       {'max_seconds': float('nan')}, {'build_id': 'other'}):
            with self.assertRaises(ValueError): MethodMemory().gather(**kwargs)
        with self.assertRaisesRegex(ValueError, 'read_limit'): MethodMemory().gather(max_reads=1)
        clock = [0.0]
        m = MethodMemory()
        def late(where, size, count):
            if where == m.s and count == 2:
                clock[0] = 4.0
        m.on_read = late
        with patch.object(focus_manager_domain.time, 'monotonic', side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(ValueError, 'deadline'): m.gather()


if __name__ == '__main__':
    unittest.main()
