"""Invented byte/owner fixtures. No process, game, image file or VM calls."""
import hashlib
import struct
import unittest
from unittest.mock import patch

from native.as3_catalog import BUILD_ID
from native.dropdown_expansion import (read_dropdown_expansion, PRIVATE_URI, NATIVE_BYTES,
    MATERIALIZE_RVA, MATERIALIZE_SIZE, MATERIALIZE_SHA256, _hash_namespace)
from native import focus_manager_domain
from native.test_current_stage_property import StageMemory
from elite_access.native_client import NativeReadError

MATERIALIZE = bytes.fromhex(
    '48895c2408574883ec2048837910000fb6fa488bd975264883790800751fe82d00000084c07416'
    '400fb6d7488bcb488b5c24304883c4205fe98303000033c0488b5c24304883c4205fc3')


class ExpansionMemory(StageMemory):
    def __init__(self):
        super().__init__()
        self.menu, self.menu_s, self.menu_d = self.item, self.s, self.display
        self.stage_rows, self.stage_values = self.parent_rows, self.values
        # Interned aliases share the actual node, not merely matching text.
        stage_name = struct.unpack_from('<Q', self.data, self.stage_rows)[0]
        self.pack(self.stage_rows + 64, '<Q', stage_name)
        self.chain = self.add_registered_chain()
        self.stage_i = self.stage + 0x130
        self.stage_s, self.stage_t = self.alloc(0x90), self.alloc(0x100)
        self.pack(self.stage + 0x6a, '<H', 0x6380)
        self.pack(self.stage + 0x6d, '<B', 76)
        self.pack(self.stage_i, '<4Q', self.module_base + 0x04df3878, self.stage_s, 0, self.stage)
        self.pack(self.stage_s, '<Q', self.module_base + 0x04e144b0)
        self.pack(self.stage_s + 0x28, '<Q', self.stage_t)
        self.pack(self.stage_s + 0x88, '<Q', self.stage)
        self.pack(self.stage_t, '<Q', self.module_base + 0x04e14588)
        self.pack(self.stage_t + 0x90, '<I', 0x22)
        for offset, target in ((8, 0x3da730), (0x28, 0x3da670), (0x70, MATERIALIZE_RVA), (0xb0, 0x201130)):
            self.modules[0x04df3878 + offset, 8] = struct.pack('<Q', self.module_base + target)
        self.modules.update(NATIVE_BYTES)
        self.modules[MATERIALIZE_RVA, MATERIALIZE_SIZE] = MATERIALIZE
        self.private_ns = self.namespace(PRIVATE_URI, 1)
        self.skin_parent = self.make_traits('core.skins::AbstractComboBoxSkin',
            [('_vMenu', 3, 0x110), ('isDropDownShowing', 11, 1)])
        self.skin_t = self.make_traits('frontend.skins::OptionComboBoxSkin', [])
        self.pack(self.skin_t + 0x28, '<2Q', 2, self.skin_parent + 0x28)
        self.skin_rows = struct.unpack_from('<Q', self.data, self.skin_parent + 0x38)[0]
        for i in range(2):
            self.pack(self.skin_rows + 64*i + 24, '<Q', self.private_ns)
            self.pack(self.skin_rows + 64*i + 40, '<Q', self.file)
        self.skin_d = self.node()
        self.skin = self.attach(self.skin_d, self.skin_t)
        self.skin_s = int(self.skin['as3'], 0)
        self.pack(self.skin_s + 0x110, '<Q', self.menu_s)
        self.pack(self.skin_d + 0x20, '<Q', self.script_root)
        self.set_children(self.root, [self.menu_d, self.skin_d])
        self.skin_table, self.skin_values = self.alloc(24), self.alloc(64)
        self.pack(self.skin_t + 0xb8, '<Q', self.skin_table)
        self.pack(self.skin_table, '<3Q', self.skin_t, self.skin_values, 2)
        self.pack(self.skin_values + 32, '<I', 6)
        self.pack(self.skin_values + 48, '<IIQ', 1, 0x1234, self.skin_parent)
        glob, gt = self.alloc(0x30), self.alloc(0x108)
        self.pack(self.skin_parent + 0xe8, '<Q', glob)
        self.pack(glob, '<Q', self.module_base + 0x04dfbe30)
        self.pack(glob + 0x28, '<Q', gt)
        self.pack(gt, '<Q', self.module_base + 0x04dfc038)
        self.pack(gt + 0x100, '<Q', self.file)
        self.file_slot = gt + 0x100
        self.abc, self.source = self.alloc(0x188), self.alloc(0x1028)
        self.pack(self.file + 0xa0, '<Q', self.abc)
        self.pack(self.abc, '<Q', self.module_base + 0x04df3b18)
        self.pack(self.abc + 0x20, '<HH', 16, 46)
        self.pack(self.abc + 0x10, '<I', 0x1000)
        self.pack(self.abc + 0x180, '<Q', self.source)
        self.pack(self.source + 0x18, '<I', 0x1000)
        self.pack(self.source + 0x28, '<HH', 16, 46)
        original, mapping, runtime = self.alloc(8), self.alloc(8), self.alloc(80)
        self.pack(self.abc + 0x90, '<3Q', original, 1, 1)
        self.pack(self.abc + 0xa8, '<2Q', mapping, 2)
        self.pack(mapping + 4, '<I', 0)
        self.pack(self.file + 0x130, '<3Q', runtime, 1, 1)
        # IDs 1/2 deliberately differ from the observed production file.
        code = bytes.fromhex('d030d06601660220ab9648')
        body = bytes((1, 2, 1, 0, 1, len(code))) + code + b'\0\0'
        self.record = self.source + 0x28 + 0x503
        self.code_address = self.record + 6
        self.pack(original, '<Q', self.record)
        self.data[self.record:self.record + len(body)] = body
        self.pack(runtime + 8, '<Q', self.record + len(body))
        self.strings, self.namespaces = self.alloc(24), self.alloc(72)
        self.multinames, self.name_cache = self.alloc(48), self.alloc(24)
        self.pack(self.abc + 0x100, '<3Q', self.strings, 3, 3)
        self.pack(self.abc + 0x118, '<3Q', self.namespaces, 3, 3)
        self.pack(self.abc + 0x148, '<3Q', self.multinames, 3, 3)
        self.pack(self.file + 0x58, '<3Q', self.name_cache, 3, 3)
        for i, text in ((1, '_vMenu'), (2, 'stage')):
            record = self.source + 0x28 + i * 64
            raw = text.encode()
            self.data[record:record + 1 + len(raw)] = bytes((len(raw),)) + raw
            self.pack(self.strings + 8*i, '<Q', record)
            self.pack(self.multinames + 16*i, '<4I', i, 0xffffffff, i, 0)
        uri = self.source + 0x28 + 0x180
        self.data[uri:uri + len(PRIVATE_URI)] = PRIVATE_URI.encode()
        self.pack(self.namespaces + 24, '<IIQQ', 1, 0, uri, len(PRIVATE_URI))
        self.pack(self.namespaces + 48, '<IIQQ', 0, 0, self.source + 0x28, 0)
        private_name = struct.unpack_from('<Q', self.data, self.skin_rows)[0]
        self.pack(self.name_cache + 8, '<2Q', private_name, stage_name)
        self.ns_table = self.alloc(16 + 8*40)
        self.pack(self.file + 0x38, '<Q', self.ns_table)
        self.pack(self.ns_table, '<2Q', 2, 7)
        for i in range(8): self.pack(self.ns_table + 16 + 40*i, '<q', -2)
        self.ns_entries = {}
        for nsid, ns in ((1, self.private_ns), (2, self.public_ns)):
            bucket = _hash_namespace(nsid) & 7
            self.ns_entries[nsid] = self.ns_table + 16 + 40*bucket
            self.pack(self.ns_entries[nsid], '<q4Q', -1, bucket, nsid, (1 << 64)-1, ns)
        self.command_id, self.requests, self.counts, self.module_calls = 0, [], {}, []

    def gather_expansion(self, **kwargs):
        args = dict(build_id=BUILD_ID, module_base=self.module_base, chain=self.chain,
                    skin=self.skin, menu=self.menu)
        args.update(kwargs)
        return read_dropdown_expansion(self, **args)


class DropdownExpansionTests(unittest.TestCase):
    def test_current_original_predicate_cache_namespace_and_stage_link(self):
        m = ExpansionMemory(); r = m.gather_expansion()
        self.assertEqual(len(MATERIALIZE), MATERIALIZE_SIZE)
        self.assertEqual(hashlib.sha256(MATERIALIZE).hexdigest(), MATERIALIZE_SHA256)
        self.assertIs(r['expanded'], True)
        self.assertTrue(r['expanded_semantics_verified'])
        self.assertEqual(r['state'], 'pending_caller_packet_validation')
        self.assertEqual(r['method']['method_id'], 1)
        self.assertTrue(r['original_method']['runtime_wordcode']['unmaterialized'])
        self.assertEqual(r['qnames']['_vMenu']['namespace']['address'], hex(m.private_ns))
        self.assertEqual(r['qnames']['stage']['namespace']['address'], hex(m.public_ns))
        self.assertEqual(r['vmenu_reference_owner_slot'], hex(m.skin_s + 0x110))
        self.assertEqual(r['materialized_stage']['as3'], hex(m.stage_s))
        self.assertLessEqual(r['additional_read_count'], 1500)
        self.assertLess(len(m.requests) + len(m.module_calls), 12000)
        for key in ('product_eligible', 'function_executed', 'actual_execution_verified',
                    'closed_state_supported', 'global_focus_verified', 'modal_order_verified',
                    'lazy_as3_creation_called', 'atomic_snapshot', 'aba_excluded'):
            self.assertIs(r[key], False)
        for key in ('caller_uncached_recheck_required', 'caller_current_owner_recheck_required',
                    'caller_native_end_required', 'caller_coordinator_recheck_required'):
            self.assertIs(r[key], True)

    def test_same_text_private_and_public_namespace_aliases_are_not_identity(self):
        for nsid, uri, kind in ((1, PRIVATE_URI, 1), (2, '', 0)):
            with self.subTest(nsid=nsid):
                m = ExpansionMemory()
                m.pack(m.ns_entries[nsid] + 32, '<Q', m.namespace(uri, kind))
                with self.assertRaisesRegex(ValueError, 'namespace_identity_mismatch|qname_identity_mismatch'):
                    m.gather_expansion()

    def test_same_text_name_cache_node_does_not_replace_current_slot_node(self):
        for index, text in ((1, '_vMenu'), (2, 'stage')):
            with self.subTest(index=index):
                m = ExpansionMemory(); m.pack(m.name_cache + 8*index, '<Q', m.string(text))
                with self.assertRaisesRegex(ValueError, 'binding_mismatch|qname_identity_mismatch'):
                    m.gather_expansion()

    def test_duplicate_private_slot_or_method_is_ambiguous(self):
        for duplicate in (0, 1):
            m = ExpansionMemory(); rows = m.alloc(3*64)
            m.data[rows:rows + 128] = m.data[m.skin_rows:m.skin_rows + 128]
            m.data[rows + 128:rows + 192] = m.data[m.skin_rows + duplicate*64:m.skin_rows + (duplicate+1)*64]
            m.pack(m.skin_parent + 0x38, '<2Q', rows, 3)
            m.pack(m.skin_t + 0x28, '<Q', 3)
            with self.assertRaisesRegex(ValueError, 'alias_ambiguous'): m.gather_expansion()

    def test_missing_namespace_cache_or_wrong_namespace_kind_stays_unknown(self):
        for mode in ('null', 'empty', 'wrong_kind', 'cycle'):
            m = ExpansionMemory()
            if mode == 'null': m.pack(m.file + 0x38, '<Q', 0)
            if mode == 'empty': m.pack(m.ns_entries[1], '<q', -2)
            if mode == 'wrong_kind': m.pack(m.private_ns + 0x28, '<Q', 0)
            if mode == 'cycle':
                m.pack(m.ns_entries[1], '<q', _hash_namespace(1) & 7)
                m.pack(m.ns_entries[1] + 16, '<Q', 9)
            with self.assertRaises(ValueError): m.gather_expansion()

    def test_current_original_body_and_qname_must_match_supported_predicate(self):
        for mode in ('opcode', 'name', 'private_uri', 'kind', 'stack'):
            m = ExpansionMemory()
            if mode == 'opcode': m.data[m.code_address + 9] = 0x90
            if mode == 'name': m.data[m.source + 0x28 + 64 + 1] = ord('X')
            if mode == 'private_uri': m.data[m.source + 0x28 + 0x180] = ord('X')
            if mode == 'kind': m.pack(m.multinames + 16 + 12, '<I', 2)
            if mode == 'stack': m.data[m.record + 1] = 3
            with self.assertRaises(ValueError): m.gather_expansion()

    def test_stage_getter_override_or_file_change_is_not_native_stage(self):
        for mode in ('kind', 'descriptor', 'row_file'):
            m = ExpansionMemory()
            if mode == 'kind': m.pack(m.stage_values + 64, '<I', 6)
            if mode == 'descriptor': m.pack(m.stage_values + 80, '<Q', m.module_base + 0x04e0d681)
            if mode == 'row_file': m.pack(m.stage_rows + 40, '<Q', m.file)
            with self.assertRaises(ValueError): m.gather_expansion()

    def test_tagged_null_changed_menu_reference_is_rejected(self):
        for value in (0, 1, 2):
            m = ExpansionMemory()
            m.pack(m.skin_s + 0x110, '<Q', m.menu_s | value if value else 0)
            with self.assertRaises(ValueError): m.gather_expansion()
        m = ExpansionMemory(); m.pack(m.skin_s + 0x110, '<Q', m.skin_s)
        with self.assertRaisesRegex(ValueError, 'vmenu_reference_changed'): m.gather_expansion()

    def test_current_skin_and_menu_membership_cannot_be_replaced_by_parent_pointer(self):
        for mode in ('menu_detached', 'skin_detached', 'script', 'resource', 'chain'):
            m = ExpansionMemory()
            if mode == 'menu_detached': m.set_children(m.root, [m.skin_d])
            if mode == 'skin_detached': m.set_children(m.root, [m.menu_d])
            if mode == 'script': m.pack(m.skin_d + 0x20, '<Q', m.movie)
            if mode == 'resource': m.pack(m.resource + 0x100, '<Q', m.movie)
            if mode == 'chain': m.chain['stage'] = hex(m.root)
            with self.assertRaises(ValueError): m.gather_expansion()

    def test_materialized_stage_type_traits_and_backlink_are_required(self):
        for mode in ('null', 'tagged', 'instance', 'traits', 'traits_kind', 'backlink'):
            m = ExpansionMemory()
            if mode == 'null': m.pack(m.stage_i + 8, '<Q', 0)
            if mode == 'tagged': m.pack(m.stage_i + 8, '<Q', m.stage_s | 1)
            if mode == 'instance': m.pack(m.stage_s, '<Q', m.module_base + 0x04e15b00)
            if mode == 'traits': m.pack(m.stage_t, '<Q', m.module_base + 0x04dfc0b0)
            if mode == 'traits_kind': m.pack(m.stage_t + 0x90, '<I', 0x21)
            if mode == 'backlink': m.pack(m.stage_s + 0x88, '<Q', m.root)
            with self.assertRaises(ValueError): m.gather_expansion()

    def test_current_strong_stage_reference_is_selected_before_weak(self):
        m = ExpansionMemory()
        m.pack(m.stage_i + 8, '<2Q', m.menu_s, m.stage_s)
        r = m.gather_expansion()
        self.assertEqual(r['materialized_stage']['owner_slot'], hex(m.stage_i + 16))
        self.assertEqual(r['materialized_stage']['as3'], hex(m.stage_s))

    def test_native_type_boolean_interface_and_materialization_code_are_checked(self):
        keys = [(MATERIALIZE_RVA, MATERIALIZE_SIZE), *NATIVE_BYTES,
                (0x04df3878 + 8, 8), (0x04df3878 + 0x28, 8),
                (0x04df3878 + 0x70, 8), (0x04df3878 + 0xb0, 8)]
        for key in keys:
            with self.subTest(key=key):
                m = ExpansionMemory(); m.modules[key] = bytes([m.modules[key][0] ^ 1]) + m.modules[key][1:]
                with self.assertRaises(ValueError): m.gather_expansion()

    def test_stage_interface_slots_cannot_swap_valid_native_functions(self):
        for offset,replacement in ((8,0x003da670),(0x28,0x003da730)):
            m=ExpansionMemory()
            m.modules[(0x04df3878+offset,8)]=struct.pack('<Q',m.module_base+replacement)
            with self.subTest(offset=offset),self.assertRaisesRegex(ValueError,'native_stage_path_unsupported'):
                m.gather_expansion()

    def test_late_stage_and_private_cache_change_reject_result(self):
        for mode in ('stage', 'cache'):
            m = ExpansionMemory()
            address = m.stage_s + 0x88 if mode == 'stage' else m.name_cache + 8
            def change(where, size, count):
                if where == address and count == 2: m.data[where] ^= 8
            m.on_read = change
            with self.assertRaisesRegex(ValueError, 'bytes_changed'): m.gather_expansion()

    def test_late_module_change_and_final_callback_deadline_are_not_promoted(self):
        m = ExpansionMemory(); key = (MATERIALIZE_RVA, MATERIALIZE_SIZE)
        def altered(rva, size, count):
            if (rva, size) == key and count == 2: m.modules[key] = bytes(MATERIALIZE_SIZE)
        m.module_hook = altered
        with self.assertRaisesRegex(ValueError, 'module_dependency_changed'): m.gather_expansion()
        m = ExpansionMemory(); clock = [0.0]
        def late(rva, size, count):
            if (rva, size) == (0x3da670, 14) and count == 2: clock[0] = 3.01
        m.module_hook = late
        with patch.object(focus_manager_domain.time, 'monotonic', side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(ValueError, 'deadline'): m.gather_expansion()

    def test_wrong_build_reader_and_input_shapes_are_rejected(self):
        m = ExpansionMemory()
        for kwargs in ({'build_id': 'other'}, {'skin': None}, {'menu': []}, {'chain': None}):
            with self.assertRaises(ValueError): m.gather_expansion(**kwargs)
        with self.assertRaises(ValueError):
            read_dropdown_expansion(object(), build_id=BUILD_ID, module_base=m.module_base,
                                    chain=m.chain, skin=m.skin, menu=m.menu)


if __name__ == '__main__':
    unittest.main()
