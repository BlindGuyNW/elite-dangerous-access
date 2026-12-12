"""Invented byte/owner fixtures for one closed predicate; no process or VM calls."""
import struct
import unittest
from unittest.mock import patch

from elite_access.native_client import NativeReadError
from native.as3_catalog import BUILD_ID
from native import focus_manager_domain
from native.dropdown_closed_state import read_closed_dropdown
from native.dropdown_expansion import PRIVATE_URI, read_dropdown_expansion
from native.test_dropdown_detached_diagnostic import DetachedMemory
from native.test_dropdown_expansion import ExpansionMemory


class ClosedMemory(DetachedMemory):
    def gather_closed(self, **kwargs):
        args = dict(build_id=BUILD_ID, module_base=self.module_base, chain=self.chain,
                    skin=self.skin, menu=self.menu)
        args.update(kwargs)
        return read_closed_dropdown(self, **args)


class DropdownClosedStateTests(unittest.TestCase):
    def test_current_original_qnames_and_parent_null_branch_link(self):
        m = ClosedMemory(); r = m.gather_closed()
        self.assertIs(r['expanded'], False)
        self.assertTrue(r['expanded_semantics_verified'])
        self.assertEqual(r['state'], 'pending_caller_packet_validation')
        self.assertEqual(r['method']['method_id'], 1)
        self.assertTrue(r['original_method']['runtime_wordcode']['unmaterialized'])
        self.assertEqual(r['qnames']['_vMenu']['namespace']['address'], hex(m.private_ns))
        self.assertEqual(r['qnames']['stage']['namespace']['address'], hex(m.public_ns))
        self.assertEqual(r['vmenu_reference_owner_slot'], hex(m.skin_s + 0x110))
        branch = r['native_null_branch']
        self.assertTrue(branch['initial_parent_null_verified'])
        self.assertIs(branch['evaluated_predicate_result'], False)
        self.assertEqual(branch['evaluated_getter_result'], 'null')
        self.assertEqual(len(r['detached_diagnostic']['native_parent_path']), 1)
        self.assertIsNone(r['detached_diagnostic']['expanded'])
        self.assertTrue(r['condition_dependencies_rechecked'])
        self.assertLessEqual(r['condition_additional_read_count'], 1500)
        self.assertLess(len(m.requests) + len(m.module_calls), 12000)
        for key in ('product_eligible', 'function_executed', 'actual_execution_verified',
                    'all_closed_cases_supported', 'global_focus_verified', 'modal_order_verified',
                    'visibility_used_as_closed_condition', 'script_root_used_as_closed_condition',
                    'atomic_snapshot', 'aba_excluded'):
            self.assertIs(r[key], False)
        for key in ('caller_uncached_recheck_required', 'caller_current_owner_recheck_required',
                    'caller_native_end_required', 'caller_coordinator_recheck_required'):
            self.assertIs(r[key], True)

    def test_bit7_self_false_and_direct_parent_null_have_same_result(self):
        for flags in (0, 0x80, 0x4000, 0x4080):
            with self.subTest(flags=flags):
                m = ClosedMemory(); m.pack(m.menu_d + 0x6a, '<H', flags)
                r = m.gather_closed()
                self.assertIs(r['expanded'], False)
                route = 'self_boolean_false_then_parent_null' if flags & 0x80 else 'direct_parent_null'
                self.assertEqual(r['native_null_branch']['bit7_route'], route)
                self.assertEqual(r['detached_diagnostic']['native_parent_path'][0]['own_visible_raw'],
                                 bool(flags & 0x4000))

    def test_cached_script_root_is_not_the_stage_return_on_this_false_branch(self):
        for script in (None, 0, 0x123400):
            m = ClosedMemory(); value = m.script_root if script is None else script
            m.pack(m.menu_d + 0x20, '<Q', value)
            r = m.gather_closed()
            self.assertIs(r['expanded'], False)
            self.assertEqual(r['detached_diagnostic']['native_parent_path'][0]['script_root_raw'], hex(value))
            self.assertFalse(r['script_root_used_as_closed_condition'])

    def test_current_strong_menu_bridge_can_own_the_same_nonnull_instance(self):
        m = ClosedMemory()
        m.pack(m.menu_d + 0x140 + 8, '<2Q', 0, m.menu_s)
        r = m.gather_closed()
        self.assertIs(r['expanded'], False)
        self.assertEqual(r['vmenu']['owner_slot'], hex(m.skin_s + 0x110))
        self.assertEqual(r['detached_diagnostic']['native_parent_path'][0]['as3_strong_raw'], hex(m.menu_s))

    def test_rooted_or_nonempty_detached_parent_is_unknown_not_false(self):
        for rooted in (False, True):
            m = ClosedMemory()
            if rooted: m.set_children(m.root, [m.menu_d, m.skin_d])
            else: m.detached_parent()
            with self.assertRaisesRegex(ValueError, 'only_initial_parent_null_supported'):
                m.gather_closed()

    def test_open_and_closed_entry_points_are_deliberately_not_fallbacks(self):
        m = ClosedMemory()
        with self.assertRaises(ValueError):
            read_dropdown_expansion(m, build_id=BUILD_ID, module_base=m.module_base,
                                    chain=m.chain, skin=m.skin, menu=m.menu)
        m = ExpansionMemory()
        with self.assertRaisesRegex(ValueError, 'only_initial_parent_null_supported'):
            read_closed_dropdown(m, build_id=BUILD_ID, module_base=m.module_base,
                                 chain=m.chain, skin=m.skin, menu=m.menu)

    def test_null_tagged_or_replaced_private_reference_does_not_mean_closed(self):
        for mode in ('null', 'tag1', 'tag2', 'other'):
            m = ClosedMemory()
            value = {'null': 0, 'tag1': m.menu_s | 1, 'tag2': m.menu_s | 2, 'other': m.skin_s}[mode]
            m.pack(m.skin_s + 0x110, '<Q', value)
            with self.subTest(mode=mode), self.assertRaises(ValueError): m.gather_closed()

    def test_same_text_different_namespace_or_name_node_is_rejected(self):
        for mode in ('private_ns', 'public_ns', 'private_name', 'public_name'):
            m = ClosedMemory()
            if mode == 'private_ns': m.pack(m.ns_entries[1] + 32, '<Q', m.namespace(PRIVATE_URI, 1))
            if mode == 'public_ns': m.pack(m.ns_entries[2] + 32, '<Q', m.namespace('', 0))
            if mode == 'private_name': m.pack(m.name_cache + 8, '<Q', m.string('_vMenu'))
            if mode == 'public_name': m.pack(m.name_cache + 16, '<Q', m.string('stage'))
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, 'mismatch'):
                m.gather_closed()

    def test_missing_cache_or_ambiguous_current_private_slot_is_unknown(self):
        m = ClosedMemory(); m.pack(m.file + 0x38, '<Q', 0)
        with self.assertRaises(ValueError): m.gather_closed()
        m = ClosedMemory(); rows = m.alloc(3*64)
        m.data[rows:rows + 128] = m.data[m.skin_rows:m.skin_rows + 128]
        m.data[rows + 128:rows + 192] = m.data[m.skin_rows:m.skin_rows + 64]
        m.pack(m.skin_parent + 0x38, '<2Q', rows, 3)
        m.pack(m.skin_t + 0x28, '<Q', 3)
        with self.assertRaisesRegex(ValueError, 'ambiguous'): m.gather_closed()

    def test_original_predicate_and_current_method_id_cannot_be_substituted(self):
        for mode in ('opcode', 'name', 'method_id', 'stack'):
            m = ClosedMemory()
            if mode == 'opcode': m.data[m.code_address + 9] = 0x90
            if mode == 'name': m.data[m.source + 0x28 + 65] = ord('X')
            if mode == 'method_id': m.pack(m.skin_values + 48, '<I', 2)
            if mode == 'stack': m.data[m.record + 1] = 3
            with self.subTest(mode=mode), self.assertRaises(ValueError): m.gather_closed()

    def test_current_public_stage_getter_override_or_code_change_is_unknown(self):
        for mode in ('kind', 'descriptor', 'target', 'adjustment', 'code', 'boolean', 'interface'):
            m = ClosedMemory()
            if mode == 'kind': m.pack(m.stage_values + 64, '<I', 6)
            if mode == 'descriptor': m.pack(m.stage_values + 80, '<Q', m.module_base + 0x04e0d681)
            if mode == 'target': m.modules[0x05f1abb0, 16] = struct.pack('<2Q', m.module_base + 0x471950, 0)
            if mode == 'adjustment': m.modules[0x05f1abb0, 16] = struct.pack('<2Q', m.module_base + 0x471940, 8)
            if mode == 'code': m.modules[0x471940, 250] = bytes(250)
            if mode == 'boolean': m.modules[0x1f75f0, 3] = bytes.fromhex('b001c3')
            if mode == 'interface': m.modules[0x04df30e0 + 8, 8] = struct.pack('<Q', m.module_base + 0x3da670)
            with self.subTest(mode=mode), self.assertRaises(ValueError): m.gather_closed()

    def test_typed_vmenu_bridge_and_current_skin_root_are_still_required(self):
        for mode in ('owner', 'menu_type', 'bridge', 'backlink', 'skin_detached', 'resource', 'old_root'):
            m = ClosedMemory()
            if mode == 'owner': m.pack(int(m.skin['owner_slot'], 0), '<Q', 0)
            if mode == 'menu_type': m.pack(m.menu_d, '<Q', m.module_base + 0x04df3478)
            if mode == 'bridge': m.pack(m.menu_d + 0x140, '<Q', m.module_base + 0x04df3878)
            if mode == 'backlink': m.pack(m.menu_d + 0x140 + 24, '<Q', m.root)
            if mode == 'skin_detached': m.pack(m.skin_d + 0x38, '<Q', 0)
            if mode == 'resource': m.pack(m.resource + 0x100, '<Q', m.movie)
            if mode == 'old_root': m.chain['root'] = hex(m.menu_d)
            with self.subTest(mode=mode), self.assertRaises((ValueError, NativeReadError)):
                m.gather_closed()

    def test_late_parent_cache_and_original_bytes_are_rejected(self):
        for mode in ('parent', 'cache', 'original'):
            m = ClosedMemory()
            address = {'parent': m.menu_d + 0x38, 'cache': m.name_cache + 8,
                       'original': m.code_address}[mode]
            def changed(where, size, count):
                if where == address and count == 2: m.data[where] ^= 8
            m.on_read = changed
            with self.subTest(mode=mode), self.assertRaises(ValueError): m.gather_closed()

    def test_late_module_change_is_not_accepted(self):
        m = ClosedMemory(); key = (0x003a83b0, 237)
        def changed(rva, size, count):
            if (rva, size) == key and count == 2: m.modules[key] = bytes(237)
        m.module_hook = changed
        with self.assertRaisesRegex(ValueError, 'module_changed'): m.gather_closed()

    def test_final_callback_after_deadline_is_rejected(self):
        baseline = ClosedMemory(); baseline.gather_closed()
        final_request_count = len(baseline.requests)
        m = ClosedMemory(); clock = [0.0]
        def late(address, size, count):
            if len(m.requests) == final_request_count: clock[0] = 3.01
        m.on_read = late
        with patch.object(focus_manager_domain.time, 'monotonic', side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(ValueError, 'deadline'): m.gather_closed()

    def test_current_readers_build_and_item_shapes_are_required(self):
        m = ClosedMemory()
        for kwargs in ({'build_id': 'other'}, {'skin': None}, {'menu': []}, {'chain': None}):
            with self.assertRaises(ValueError): m.gather_closed(**kwargs)
        with self.assertRaises(ValueError):
            read_closed_dropdown(object(), build_id=BUILD_ID, module_base=m.module_base,
                                 chain=m.chain, skin=m.skin, menu=m.menu)


if __name__ == '__main__':
    unittest.main()
