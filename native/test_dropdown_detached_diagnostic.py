"""Invented detached/rooted byte fixtures; no process or VM access."""
import struct
import unittest
from unittest.mock import patch

from native.as3_catalog import BUILD_ID
from native.dropdown_detached_diagnostic import read_dropdown_detached_diagnostic
from native import focus_manager_domain
from native.test_dropdown_expansion import ExpansionMemory
from elite_access.native_client import NativeReadError


class DetachedMemory(ExpansionMemory):
    def __init__(self):
        super().__init__()
        self.set_children(self.root, [self.skin_d])
        self.pack(self.menu_d + 0x38, '<Q', 0)

    def gather_detached(self, **kwargs):
        args = dict(build_id=BUILD_ID, module_base=self.module_base, chain=self.chain,
                    skin=self.skin, menu=self.menu)
        args.update(kwargs)
        return read_dropdown_detached_diagnostic(self, **args)

    def detached_parent(self):
        parent = self.node()
        self.attach(parent, self.object_t)
        self.pack(parent + 0x20, '<Q', self.script_root)
        self.set_children(parent, [self.menu_d])
        return parent


class DropdownDetachedDiagnosticTests(unittest.TestCase):
    def assert_unknown(self, result):
        self.assertIsNone(result['expanded'])
        self.assertIsNone(result['structural_observations']['native_predicate_result'])
        self.assertIsNone(result['structural_observations']['native_stage_return'])
        for key in ('expanded_semantics_verified', 'original_qname_lookup_verified',
                    'product_eligible', 'function_executed', 'actual_execution_verified',
                    'global_focus_verified', 'modal_order_verified', 'atomic_snapshot', 'aba_excluded'):
            self.assertIs(result[key], False)
        self.assertEqual(result['state'], 'pending_caller_packet_validation')
        for key in ('caller_uncached_recheck_required', 'caller_current_owner_recheck_required',
                    'caller_native_end_required', 'caller_coordinator_recheck_required'):
            self.assertIs(result[key], True)

    def test_current_private_reference_parent_null_does_not_require_root_membership(self):
        m = DetachedMemory(); r = m.gather_detached()
        self.assert_unknown(r)
        self.assertTrue(r['structural_observations']['menu_parent_null'])
        self.assertFalse(r['structural_observations']['menu_reaches_current_root'])
        self.assertEqual(len(r['native_parent_path']), 1)
        self.assertEqual(r['parent_memberships'], [])
        self.assertEqual(r['vmenu_reference_owner_slot'], hex(m.skin_s + 0x110))
        self.assertEqual(r['native_parent_path'][0]['dispatch_slots']['0xb0']['target_rva'], '0x1f75f0')
        self.assertLessEqual(r['additional_read_count'], 1500)
        self.assertFalse(r['stage_metadata']['property_lookup_verified'])

    def test_bit7_and_visibility_are_raw_without_expanded_inference(self):
        for flags in (0, 0x80, 0x4000, 0x4080):
            with self.subTest(flags=flags):
                m = DetachedMemory(); m.pack(m.menu_d + 0x6a, '<H', flags)
                r = m.gather_detached(); self.assert_unknown(r)
                self.assertEqual(r['native_parent_path'][0]['bit7_6a_raw'], bool(flags & 0x80))
                self.assertEqual(r['native_parent_path'][0]['own_visible_raw'], bool(flags & 0x4000))

    def test_cached_script_root_is_preserved_even_when_parent_null(self):
        for script in (None, 0, 0x123400):
            m = DetachedMemory()
            value = m.script_root if script is None else script
            m.pack(m.menu_d + 0x20, '<Q', value)
            r = m.gather_detached(); self.assert_unknown(r)
            self.assertTrue(r['structural_observations']['menu_parent_null'])
            self.assertEqual(r['native_parent_path'][0]['script_root_raw'], hex(value))
            self.assertEqual(r['native_parent_path'][0]['script_root_matches_current'], value == m.script_root)

    def test_detached_nonempty_chain_checks_current_parent_child_arrays(self):
        m = DetachedMemory(); parent = m.detached_parent(); r = m.gather_detached()
        self.assert_unknown(r)
        self.assertEqual([n['display'] for n in r['native_parent_path']], [hex(m.menu_d), hex(parent)])
        self.assertEqual(r['parent_memberships'][0]['kind'], 'current_container_child_array')
        self.assertEqual(r['parent_memberships'][0]['child'], hex(m.menu_d))
        self.assertFalse(r['structural_observations']['terminal_is_current_stage'])

    def test_rooted_input_is_diagnostic_and_stage_uses_its_root_slot(self):
        m = DetachedMemory(); m.set_children(m.root, [m.menu_d, m.skin_d])
        r = m.gather_detached(); self.assert_unknown(r)
        self.assertTrue(r['structural_observations']['terminal_is_current_stage'])
        self.assertTrue(r['structural_observations']['menu_reaches_current_root'])
        self.assertEqual(r['parent_memberships'][-1]['kind'], 'stage_root_slot')
        self.assertEqual(r['parent_memberships'][-1]['child_owner_slot'], hex(m.stage + 0x110))

    def test_parent_pointer_without_member_duplicate_or_large_array_is_rejected(self):
        for mode in ('missing', 'duplicate', 'count'):
            m = DetachedMemory(); parent = m.detached_parent()
            if mode == 'missing': m.set_children(parent, [])
            if mode == 'duplicate': m.set_children(parent, [m.menu_d, m.menu_d])
            if mode == 'count': m.pack(parent + 0xe0, '<Q', 257)
            with self.assertRaisesRegex(ValueError, 'membership_missing|duplicate|too_large'):
                m.gather_detached()

    def test_owner_current_skin_reference_and_native_getter_are_required(self):
        for mode in ('owner', 'null', 'tag', 'other', 'getter', 'target'):
            with self.subTest(mode=mode):
                m = DetachedMemory()
                if mode == 'owner': m.pack(int(m.skin['owner_slot'], 0), '<Q', 0)
                if mode == 'null': m.pack(m.skin_s + 0x110, '<Q', 0)
                if mode == 'tag': m.pack(m.skin_s + 0x110, '<Q', m.menu_s | 2)
                if mode == 'other': m.pack(m.skin_s + 0x110, '<Q', m.skin_s)
                if mode == 'getter': m.pack(m.stage_values + 64, '<I', 6)
                if mode == 'target': m.modules[0x05f1abb0, 16] = struct.pack('<2Q', m.module_base + 0x471950, 0)
                with self.assertRaises((ValueError, NativeReadError)): m.gather_detached()

    def test_changed_skin_root_chain_cannot_be_treated_as_current_closed_menu(self):
        for mode in ('resource', 'skin_detached', 'root_hidden', 'script', 'old_chain'):
            m = DetachedMemory()
            if mode == 'resource': m.pack(m.resource + 0x100, '<Q', m.movie)
            if mode == 'skin_detached': m.pack(m.skin_d + 0x38, '<Q', 0)
            if mode == 'root_hidden': m.pack(m.root + 0x6a, '<H', 0)
            if mode == 'script': m.pack(m.skin_d + 0x20, '<Q', m.movie)
            if mode == 'old_chain': m.chain['root'] = hex(m.menu_d)
            with self.assertRaises(ValueError): m.gather_detached()

    def test_parent_cycle_limit_and_unknown_type_are_rejected(self):
        m = DetachedMemory(); parent = m.detached_parent()
        m.pack(parent + 0x38, '<Q', m.menu_d)
        with self.assertRaisesRegex(ValueError, 'cycle_or_depth'): m.gather_detached()
        m = DetachedMemory(); m.detached_parent()
        with self.assertRaisesRegex(ValueError, 'cycle_or_depth'): m.gather_detached(max_parent_depth=1)
        m = DetachedMemory(); parent = m.detached_parent()
        m.pack(parent, '<Q', m.module_base + 0x1234)
        with self.assertRaisesRegex(ValueError, 'parent_type_unsupported'): m.gather_detached()

    def test_bridge_backlink_dispatch_and_code_are_current(self):
        for mode in ('bridge', 'backlink', 'index', 'slot', 'code', 'gate'):
            m = DetachedMemory(); parent = m.detached_parent()
            if mode == 'bridge': m.pack(parent + 0x140, '<Q', m.module_base + 0x04df3878)
            if mode == 'backlink': m.pack(parent + 0x140 + 24, '<Q', m.root)
            if mode == 'index': m.pack(parent + 0x6d, '<B', 0)
            if mode == 'slot': m.modules[0x04df30e0 + 8, 8] = struct.pack('<Q', m.module_base + 1)
            if mode == 'code': m.modules[0x1f75f0, 3] = bytes.fromhex('b001c3')
            if mode == 'gate': m.modules[0x3a83b0, 237] = bytes(237)
            with self.assertRaises(ValueError): m.gather_detached()

    def test_late_parent_and_child_array_change_is_not_a_closed_observation(self):
        for mode in ('parent', 'array'):
            m = DetachedMemory()
            if mode == 'parent': address = m.menu_d + 0x38
            else:
                parent = m.detached_parent()
                address = struct.unpack_from('<Q', m.data, parent + 0xd8)[0]
            def change(where, size, count):
                if where == address and count == 2: m.data[where] ^= 8
            m.on_read = change
            with self.assertRaisesRegex(ValueError, 'bytes_changed'): m.gather_detached()

    def test_late_module_and_last_read_deadline_reject(self):
        m = DetachedMemory(); key = (0x003a83b0, 237)
        def change(rva, size, count):
            if (rva, size) == key and count == 2: m.modules[key] = bytes(237)
        m.module_hook = change
        with self.assertRaisesRegex(ValueError, 'module_changed'): m.gather_detached()
        m = DetachedMemory(); clock = [0.0]
        def late(rva, size, count):
            if rva == 0x04df30e0 + 0xb0 and count == 2: clock[0] = 3.01
        m.module_hook = late
        with patch.object(focus_manager_domain.time, 'monotonic', side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(ValueError, 'deadline'): m.gather_detached()

    def test_limits_and_invalid_reader_are_rejected(self):
        m = DetachedMemory()
        for kwargs in ({'max_parent_depth': 0}, {'max_parent_depth': 33}, {'max_parent_depth': True},
                       {'build_id': 'other'}, {'skin': None}, {'menu': None}, {'chain': None}):
            with self.assertRaises(ValueError): m.gather_detached(**kwargs)
        with self.assertRaises(ValueError):
            read_dropdown_detached_diagnostic(object(), build_id=BUILD_ID, module_base=m.module_base,
                                             chain=m.chain, skin=m.skin, menu=m.menu)


if __name__ == '__main__':
    unittest.main()
