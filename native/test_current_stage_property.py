"""Owned-byte fixtures only; no process, module file, or VM execution."""
import struct
import unittest
from unittest.mock import patch

from native.as3_catalog import BUILD_ID
from native.current_stage_property import read_current_stage_property, STAGE_DESCRIPTOR_RVA, STAGE_THUNK_RVA
from native import focus_manager_domain
from native.test_current_object_methods import MethodMemory
from elite_access.native_client import NativeReadError

THUNK = bytes.fromhex(
    '4883ec4848630d9dafa805490348104889542420488d5424304c894c242848c744243000000000ff1573afa805'
    '488b44242080b8b800000000754c488b4c242848895c2440488b5c24304885db740aff4308816308ffffff8f'
    '488bd3e86f2aecff4885db741cf6c30175178b4308a9ffff3f00740dffc8488bcb894308e87e76f4ff488b5c2440'
    '488b4c24304885c97419f6c10175148b4108a9ffff3f00740affc8894108e85676f4ff4883c448c3')
GATE_BYTES = {
    (0x471940, 250): bytes.fromhex(
        '48895c24084889742410574883ec20488bfa33db488b9188000000488bf14885d275048bcbeb080fb6426d488d0c82e83c6af3ff84c07474488b8e880000004885c97505488bcbeb080fb6416d488d0c81e8fa69f3ff488bc84885c074170fb6406d488d0c81488b01ff50284885c07404488d58b8488b03b201488bcbff5070488b53104885d27504488b5308f6c201740348ffca488bcf488b5c2430488b7424384883c4205fe90485f6ff488b0f4885c97436f6c101741a488d41ff48890748891f488b5c2430488b7424384883c4205fc38b4108a9ffff3f00740affc8894108e8e958f6ff48891f488b5c2430488b7424384883c4205fc3'),
    (0x3a83b0, 237): bytes.fromhex(
        '40534883ec20488b5118488bd90fb6426ac0e807a80174364885d2741a0fb6426d488d0c82488b0482ff50084885c07406488d48c8eb0233c9488b01ff90b000000084c07408b0014883c4205bc3488b4318488b48384885c974780fb6416d488d0c81488b01ff50084885c07406488d58c8eb0233db4885db74580f1f440000488b4318488b48384885c9744e0fb6416d488d0c81488b01ff50084885c0743b4883c0c87435488b4318488b48384885c974200fb6416d488d0c81488b01ff50084885c07406488d58c8eb0233db4885db75ad32c04883c4205bc3488b03488bcb4883c4205b48ffa0b0000000'),
    (0x3a8390, 16): bytes.fromhex('488b4118488b4020488b8098010000c3'),
}


class StageMemory(MethodMemory):
    def __init__(self):
        super().__init__()
        self.parent_t = self.make_traits('fixture::NativeBase', [('stage', 12, 2), ('stage', 12, 2)])
        self.object_t = self.make_traits('core.components::VMenu', [])
        self.pack(self.object_t + 0x28, '<2Q', 2, self.parent_t + 0x28)
        self.parent_rows = struct.unpack_from('<Q', self.data, self.parent_t + 0x38)[0]
        for i in range(2):
            self.pack(self.parent_rows + 64*i + 24, '<Q', self.public_ns)
            self.pack(self.parent_rows + 64*i + 40, '<Q', 0)
        self.display = self.node()
        self.item = self.attach(self.display, self.object_t)
        self.s = int(self.item['as3'], 0)
        self.table, self.values = self.alloc(24), self.alloc(4*32)
        self.pack(self.object_t + 0xb8, '<Q', self.table)
        self.pack(self.table, '<3Q', self.object_t, self.values, 4)
        self.pack(self.values + 64, '<I', 5)
        self.pack(self.values + 64 + 16, '<Q', self.module_base + STAGE_DESCRIPTOR_RVA)
        self.modules = {
            (STAGE_DESCRIPTOR_RVA, 48): struct.pack('<6Q', self.module_base + STAGE_THUNK_RVA,
                self.module_base + 0x05e70178, self.module_base + 0x04e1399c, 0, 0x10, 0),
            (0x04e1399c, 6): b'stage\0', (STAGE_THUNK_RVA, 175): THUNK,
            (0x05f1abb0, 16): struct.pack('<QiI', self.module_base + 0x470000, 0, 0),
        }
        self.module_calls, self.module_hook = [], None
        self.command_id, self.requests, self.counts = 0, [], {}

    def module_read(self, rva, size):
        self.module_calls.append((rva, size))
        if self.module_hook: self.module_hook(rva, size, self.module_calls.count((rva, size)))
        return self.modules[rva, size]

    def gather_stage(self, **kwargs):
        args = dict(build_id=BUILD_ID, module_base=self.module_base, item=self.item)
        args.update(kwargs)
        return read_current_stage_property(self, **args)

    def add_registered_chain(self):
        self.manager, resource_slot = self.alloc(8), self.alloc(8)
        self.pack(resource_slot, '<Q', self.resource)
        self.pack(self.resource + 0x100, '<Q', self.manager)
        # Fresh Stage storage leaves room for its invented diagnostic bridge.
        self.stage = self.alloc(0x500)
        self.pack(self.stage, '<Q', self.module_base + 0x04df3478)
        self.pack(self.script_root + 0x198, '<Q', self.stage)
        self.pack(self.stage + 0x110, '<Q', self.root)
        self.pack(self.root + 0x38, '<Q', self.stage)
        self.set_children(self.root, [self.display])
        for d in (self.display, self.root, self.stage):
            self.pack(d + 0x20, '<Q', self.script_root)
        self.pack(self.stage + 0x6a, '<H', 0x6000)
        self.pack(self.stage + 0x6d, '<B', 0x50)
        self.stage_bridge_vt = 0x04df4000  # Unknown on purpose; no type claim.
        self.pack(self.stage + 0x140, '<4Q', self.module_base + self.stage_bridge_vt, 0, 0, self.stage)
        for vt in (0x04df30e0, self.stage_bridge_vt):
            for offset, target in ((8, 0x003da730), (0x28, 0x003da670), (0xb0, 0x001f75f0)):
                self.modules[vt + offset, 8] = struct.pack('<Q', self.module_base + target)
        self.modules.update(GATE_BYTES)
        self.modules[0x05f1abb0, 16] = struct.pack('<2Q', self.module_base + 0x471940, 0)
        self.chain = {'resource': hex(self.resource), 'resource_owner_slot': hex(resource_slot),
            'manager': hex(self.manager), 'holder': hex(self.holder), 'movie': hex(self.movie),
            'script_root': hex(self.script_root), 'stage': hex(self.stage), 'root': hex(self.root),
            'root_owner_slot': hex(self.stage + 0x110), 'source_scope': 'registered_ui_button_group_resource',
            'activity_manager_ownership': 'not_observed', 'active_view_verified': False,
            'input_delivery_verified': False, 'object_lifetime': 'unproven', 'product_eligible': False}
        return self.chain


class CurrentStagePropertyTests(unittest.TestCase):
    def test_current_public_aliases_and_native_slot_link_without_returned_stage(self):
        m = StageMemory(); r = m.gather_stage()
        self.assertEqual(r['metadata_index'], 2)
        self.assertEqual(len(r['stage_aliases']), 2)
        self.assertEqual(r['class']['qualified_name'], 'core.components::VMenu')
        self.assertEqual(r['target_slot']['target_rva'], '0x470000')
        self.assertEqual(r['target_slot']['this_adjustment'], 0)
        self.assertIsNone(r['current_stage']); self.assertIsNone(r['expanded'])
        for key in ('product_eligible', 'function_executed', 'property_lookup_verified',
                    'expanded_semantics_verified', 'global_focus_verified', 'modal_order_verified',
                    'atomic_snapshot', 'aba_excluded'):
            self.assertIs(r[key], False)
        self.assertTrue(r['helper_dependencies_rechecked'])
        self.assertTrue(all(m.module_calls.count(key) == 2 for key in m.modules))

    def test_current_object_owner_class_and_bridge_are_not_metadata_only(self):
        for mode in ('owner', 'traits', 'display', 'bridge', 'class'):
            with self.subTest(mode=mode):
                m = StageMemory()
                if mode == 'owner': m.pack(int(m.item['owner_slot'], 0), '<Q', 0)
                if mode == 'traits': m.pack(m.s + 0x28, '<Q', m.parent_t)
                if mode == 'display': m.pack(m.s + 0x88, '<Q', m.root)
                if mode == 'bridge': m.pack(m.display + 0x140 + 24, '<Q', m.root)
                if mode == 'class': m.pack(m.object_t + 0xe0, '<Q', m.string('Other'))
                with self.assertRaises((ValueError, NativeReadError)): m.gather_stage()
                self.assertFalse(m.module_calls)

    def test_public_namespace_and_same_alias_binding_are_required(self):
        for mode in ('private', 'nonempty', 'other_pointer', 'other_index', 'getter_setter', 'file'):
            with self.subTest(mode=mode):
                m = StageMemory()
                if mode == 'private': m.pack(m.public_ns + 0x28, '<Q', 1)
                if mode == 'nonempty': m.pack(m.public_ns + 0x38, '<Q', m.string('other'))
                if mode == 'other_pointer': m.pack(m.parent_rows + 64 + 24, '<Q', m.namespace('', 0))
                if mode == 'other_index': m.pack(m.parent_rows + 64 + 20, '<i', 3)
                if mode == 'getter_setter': m.pack(m.parent_rows + 16, '<I', 14 << 6)
                if mode == 'file': m.pack(m.parent_rows + 40, '<Q', m.file)
                with self.assertRaises(ValueError): m.gather_stage()

    def test_script_override_and_wrong_native_descriptor_are_unsupported(self):
        for mode in ('kind', 'descriptor', 'table_owner', 'index', 'count'):
            m = StageMemory()
            if mode == 'kind': m.pack(m.values + 64, '<I', 6)
            if mode == 'descriptor': m.pack(m.values + 64 + 16, '<Q', m.module_base + STAGE_DESCRIPTOR_RVA + 48)
            if mode == 'table_owner': m.pack(m.table, '<Q', m.parent_t)
            if mode == 'index': m.pack(m.parent_rows + 20, '<i', 4)
            if mode == 'count': m.pack(m.table + 16, '<Q', 2049)
            with self.assertRaises(ValueError): m.gather_stage()

    def test_native_descriptor_name_thunk_and_target_bounds_are_checked(self):
        for mode in ('descriptor', 'name', 'thunk', 'target', 'short'):
            m = StageMemory()
            key = (STAGE_DESCRIPTOR_RVA, 48) if mode == 'descriptor' else (
                (0x04e1399c, 6) if mode == 'name' else (STAGE_THUNK_RVA, 175))
            if mode in ('descriptor', 'name', 'thunk'):
                m.modules[key] = bytes([m.modules[key][0] ^ 1]) + m.modules[key][1:]
            if mode == 'target': m.modules[0x05f1abb0, 16] = bytes(16)
            if mode == 'short': m.modules[0x05f1abb0, 16] = bytes(15)
            with self.assertRaises(ValueError): m.gather_stage()

    def test_adjustment_and_trailing_bytes_preserved_without_semantic_guess(self):
        m = StageMemory()
        m.modules[0x05f1abb0, 16] = struct.pack('<QiI', m.module_base + 0x470000, -8, 0x1234)
        r = m.gather_stage()
        self.assertEqual(r['target_slot']['this_adjustment'], -8)
        self.assertEqual(r['target_slot']['trailing_dword_raw'], 0x1234)
        self.assertFalse(r['target_slot']['target_semantics_verified'])

    def test_late_heap_and_module_changes_reject_the_entire_result(self):
        m = StageMemory()
        def change_heap(where, size, count):
            if where == m.values + 64 and count == 2: m.data[where] ^= 1
        m.on_read = change_heap
        with self.assertRaisesRegex(ValueError, 'bytes_changed'): m.gather_stage()
        m = StageMemory()
        def change_module(rva, size, count):
            if rva == 0x05f1abb0 and count == 2:
                m.modules[rva, size] = struct.pack('<2Q', m.module_base + 0x470100, 0)
        m.module_hook = change_module
        with self.assertRaisesRegex(ValueError, 'module_dependency_changed'): m.gather_stage()

    def test_deadline_checks_last_module_return_and_reader_contract(self):
        clock = [0.0]; m = StageMemory()
        def late(rva, size, count):
            if rva == 0x05f1abb0 and count == 2: clock[0] = 3.01
        m.module_hook = late
        with patch.object(focus_manager_domain.time, 'monotonic', side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(ValueError, 'deadline'): m.gather_stage()
        with self.assertRaises(ValueError): StageMemory().gather_stage(build_id='other')
        with self.assertRaises(ValueError): read_current_stage_property(object(), build_id=BUILD_ID,
                                                        module_base=m.module_base, item=m.item)

    def test_current_chain_parent_membership_and_unknown_stage_bridge_are_raw(self):
        m = StageMemory(); chain = m.add_registered_chain(); r = m.gather_stage(chain=chain)
        p = r['native_parent_diagnostics']
        self.assertTrue(p['current_container_parent_membership_verified'])
        self.assertEqual([n['display'] for n in p['native_parent_path']],
                         list(map(hex, (m.display, m.root, m.stage))))
        self.assertEqual(p['registered_chain_revalidated'], chain)
        self.assertEqual(len(p['native_gate_code']), 3)
        stage = p['native_parent_path'][-1]
        self.assertEqual(stage['bridge_vtable_rva'], hex(m.stage_bridge_vt))
        self.assertFalse(stage['bridge_known_movieclip_type'])
        self.assertEqual(stage['as3_strong_raw'], '0x0')
        self.assertFalse(p['lazy_as3_creation_called'])
        self.assertFalse(p['stage_bridge_type_semantics_verified'])
        self.assertIsNone(p['native_stage_return_value'])
        self.assertIsNone(r['expanded'])

    def test_parent_pointer_is_insufficient_without_current_child_membership(self):
        m = StageMemory(); chain = m.add_registered_chain()
        m.set_children(m.root, [])
        with self.assertRaisesRegex(ValueError, 'current_parent_child_membership_missing'):
            m.gather_stage(chain=chain)
        m = StageMemory(); chain = m.add_registered_chain()
        m.pack(m.display + 0x38, '<Q', m.display)
        with self.assertRaises(ValueError): m.gather_stage(chain=chain)

    def test_script_stage_and_registered_resource_links_are_current(self):
        for mode in ('script', 'stage_parent', 'resource', 'root', 'stage_type', 'old_chain'):
            with self.subTest(mode=mode):
                m = StageMemory(); chain = m.add_registered_chain()
                if mode == 'script': m.pack(m.display + 0x20, '<Q', m.movie)
                if mode == 'stage_parent': m.pack(m.stage + 0x38, '<Q', m.root)
                if mode == 'resource': m.pack(m.resource + 0x100, '<Q', m.movie)
                if mode == 'root': m.pack(m.stage + 0x110, '<Q', m.display)
                if mode == 'stage_type': m.pack(m.stage, '<Q', m.module_base + 0x04def008)
                if mode == 'old_chain': chain = {**chain, 'stage': hex(m.root)}
                with self.assertRaises(ValueError): m.gather_stage(chain=chain)

    def test_known_bridge_dispatch_and_native_gate_code_changes_are_rejected(self):
        for mode in ('slot', 'gate', 'target', 'stage_outside'):
            m = StageMemory(); chain = m.add_registered_chain()
            if mode == 'slot': m.modules[0x04df30e0 + 0xb0, 8] = struct.pack('<Q', m.module_base + 1)
            if mode == 'gate': m.modules[0x3a8390, 16] = bytes(16)
            if mode == 'target': m.modules[0x05f1abb0, 16] = struct.pack('<2Q', m.module_base + 0x471950, 0)
            if mode == 'stage_outside': m.pack(m.stage + 0x140, '<Q', m.stage)
            with self.assertRaises(ValueError): m.gather_stage(chain=chain)

    def test_late_parent_change_and_invisible_root_never_imply_closed_menu(self):
        m = StageMemory(); chain = m.add_registered_chain()
        m.pack(m.root + 0x6a, '<H', 0)
        with self.assertRaisesRegex(ValueError, 'ancestor_hidden'): m.gather_stage(chain=chain)
        m = StageMemory(); chain = m.add_registered_chain()
        def change(where, size, count):
            if where == m.stage + 0x38 and count == 2: m.pack(where, '<Q', m.root)
        m.on_read = change
        with self.assertRaisesRegex(ValueError, 'bytes_changed'): m.gather_stage(chain=chain)


if __name__ == '__main__':
    unittest.main()
