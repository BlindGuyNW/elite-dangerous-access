"""Owned invented memory with exact closed code profiles; no live capabilities."""
from copy import deepcopy
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from native.as3_catalog import BUILD_ID
from native.current_home_select_predicate import callback_null_condition, read_current_home_select_predicate
from native.current_input_method_link import read_current_input_method_link
from native.current_menu_probe import VT
from native.dropdown_expansion import _hash_namespace
from native.registered_ui import RegisteredResourceChain
from native.test_current_input_method_link import LinkMemory
from native.test_focus_input_scope import u30


HANDLER = bytes.fromhex('d030d160bb038780bb03d7d3110200002748d366b42160bb0366e11e130200002748d366bc03609c0166801b14070000d04fd30b0026482748')
PERFORM = bytes.fromhex('d0302085d5d066c90b66e90e12230000d066c90b66e70e120c0000d066c90b4fe30e0010080000d066c90b4fef0e00102600005da4092cd8202746a4090285d5d120130b000060920966af1fd14f912301d066c90b4ff00e0047')
GETTER = bytes.fromhex('d030d066d90e48')
TOGGLE_GETTER = b'\xd0\x30\xd0\x66' + u30(1880) + b'\x48'


class PredicateMemory(LinkMemory):
    def __init__(self):
        super().__init__()
        self.data.extend(bytes(0x50000))
        self.phase = 'current_home_select_predicate'
        self.limits = SimpleNamespace(max_depth=32, max_nodes=64, max_children=256)
        self.pack(self.callback_slot, '<II', 0x0c, 0x9b)
        old_names, self.names = self.names, self.alloc(64 * 8)
        self.data[self.names:self.names + 32 * 8] = self.data[old_names:old_names + 32 * 8]
        self.pack(self.file + 0x58, '<3Q', self.names, 64, 64)
        self.namespace_rows[2] = (1, 'core.components:UIComponent', struct.unpack_from('<Q', self.data, self.leaf_rows + 128 + 24)[0])
        for nsid, kind, uri in ((560, 1, 'core.skins:AbstractButtonSkin'),
                               (561, 1, 'core.components:Button'), (559, 1, 'core.skins:AbstractSkin'),
                               (10, 0, 'core.events'), (11, 0, 'core.input'), (12, 0, 'core.applications')):
            pointer = self.namespace(self.text(uri, nsid))
            self.pack(pointer + 0x28, '<B', kind)
            self.namespace_rows[nsid] = (kind, uri, pointer)
        self.nsmap = self.alloc(16 + 40 * 4096)
        self.pack(self.nsmap, '<2Q', len(self.namespace_rows), 4095)
        self.pack(self.file + 0x38, '<Q', self.nsmap)
        for index in range(4096): self.pack(self.nsmap + 16 + 40 * index, '<q', -2)
        used = set()
        for nsid, (kind, uri, pointer) in self.namespace_rows.items():
            address = self.record_next; raw = uri.encode('utf-8'); self.record_next += max(1, len(raw))
            self.data[address:address + len(raw)] = raw
            self.pack(self.original_namespaces + 24 * nsid, '<II2Q', kind, 0, address, len(raw))
            bucket = _hash_namespace(nsid) & 4095
            assert bucket not in used
            used.add(bucket)
            self.entry(self.nsmap, bucket, -1, bucket, nsid, (1 << 64) - 1, pointer)
        specs = ((1481, 560, 17, '_button'), (1897, 1, 18, 'selectable'),
                 (1895, 1, 19, 'toggleable'), (1891, 1, 20, 'toggle'),
                 (1903, 1, 21, 'select'), (1904, 1, 22, 'selectWhenDisabled'),
                 (1491, 560, 23, 'performSelect'), (1881, 561, 24, '_selectable'),
                 (443, 10, 25, 'ButtonInputEvent'), (3937, 1, 26, 'BUTTON_DOWN'),
                 (444, 1, 27, 'buttonID'), (156, 11, 28, 'InputButton'),
                 (3456, 1, 29, 'SELECT'), (1188, 559, 30, 'getStyle'),
                 (1170, 12, 31, 'UIApplication'), (4015, 1, 32, 'communicationManager'))
        specs += ((1880, 561, 34, '_toggleable'),)
        self.extra_nodes = {}
        for index, nsid, sid, name in specs:
            node = self.text(name, sid)
            self.extra_nodes[name] = node
            self._operand(index, nsid, sid, name, node)
        self.pack(self.pool + 4497 * 16, '<4I', 0, 0, 0, 9)  # Multiname unknown; never resolved.
        self.install_string(4184, 'fixture disabled sound')

        self.skin_d, self.skin_s, self.skin_t = self.display_object('skins::GlowingHomeButtonSkin')
        _, _, self.skin_decl = self.display_object('core.skins::AbstractButtonSkin')
        _, _, self.button_decl = self.display_object('core.components::Button')
        for traits in (self.skin_decl, self.button_decl): self.declaration_file(traits)
        self.skin_rows = self.alloc(3 * 64)
        self.pack(self.skin_t + 0x28, '<4Q', 3, self.skin_decl + 0x28, 0, 0)
        self.pack(self.skin_decl + 0x28, '<4Q', 0, 0, self.skin_rows, 3)
        self.make_row(self.skin_rows, self.nodes_by_name['handleInput'], self.public_ns, 11, 1, self.file)
        self.make_row(self.skin_rows + 64, self.extra_nodes['performSelect'], self.namespace_rows[560][2], 11, 2, self.file)
        self.make_row(self.skin_rows + 128, self.extra_nodes['_button'], self.namespace_rows[560][2], 3, 0xf8, self.file)
        self.skin_table, self.skin_values = self.alloc(24), self.alloc(3 * 32)
        self.pack(self.skin_t + 0xb8, '<Q', self.skin_table)
        self.pack(self.skin_table, '<3Q', self.skin_t, self.skin_values, 3)
        for index, method in ((1, 19), (2, 20)):
            self.pack(self.skin_values + 32 * index, '<I', 6)
            self.pack(self.skin_values + 32 * index + 16, '<IIQ', method, 0, self.skin_decl)
        self.pack(self.skin_slot, '<Q', self.skin_s)
        self.pack(self.skin_s + 0xf8, '<Q', self.focus_s)
        self.pack(self.skin_d + 0x38, '<Q', self.focus_d)
        self.skin_children = self.alloc(16)
        self.pack(self.focus_d + 0xd8, '<2Q', self.skin_children, 1)
        self.pack(self.skin_children, '<Q', self.skin_d)

        self.button_rows = self.alloc(7 * 64)
        self.pack(self.focus_t + 0x28, '<4Q', 10, self.button_decl + 0x28, 0, 0)
        self.pack(self.button_decl + 0x28, '<4Q', 3, self.declaring + 0x28, self.button_rows, 7)
        for index, kind in enumerate((12, 14)):
            self.make_row(self.button_rows + 64 * index, self.extra_nodes['selectable'], self.public_ns, kind, 2, self.file)
        self.make_row(self.button_rows + 128, self.extra_nodes['_selectable'], self.namespace_rows[561][2], 5, 0x160, self.file)
        self.make_row(self.button_rows + 192, self.text('_enabled', 33), self.public_ns, 5, 0x161, self.file)
        self.toggle_setter_row, self.toggle_getter_row = self.button_rows + 256, self.button_rows + 320
        self.make_row(self.toggle_setter_row, self.extra_nodes['toggleable'], self.public_ns, 13, 4, self.file)
        self.make_row(self.toggle_getter_row, self.extra_nodes['toggleable'], self.public_ns, 14, 4, self.file)
        self.make_row(self.button_rows + 384, self.extra_nodes['_toggleable'], self.namespace_rows[561][2], 5, 0x162, self.file)
        self.pack(self.focus_s + 0x160, '<3B', 1, 1, 0)
        old_values, self.leaf_values = self.leaf_values, self.alloc(6 * 32)
        self.data[self.leaf_values:self.leaf_values + 64] = self.data[old_values:old_values + 64]
        self.pack(self.leaf_table, '<3Q', self.focus_t, self.leaf_values, 6)
        self.pack(self.leaf_values + 64, '<I', 6)
        self.pack(self.leaf_values + 80, '<IIQ', 21, 0, self.button_decl)
        self.pack(self.leaf_values + 96, '<I', 0xdeadbeef)  # Forbidden adjacent setter.
        self.pack(self.leaf_values + 128, '<I', 6)
        self.pack(self.leaf_values + 144, '<IIQ', 22, 0, self.button_decl)
        self.pack(self.leaf_values + 160, '<I', 0xdeadbeef)  # Forbidden toggleable setter.
        self.more_bodies()
        self.registered_chain()

    def declaration_file(self, traits):
        glob, gt = self.alloc(0x30), self.alloc(0x108)
        self.pack(traits + 0xe8, '<Q', glob)
        self.pack(glob, '<Q', self.base + 0x04dfbe30)
        self.pack(glob + 0x28, '<Q', gt)
        self.pack(gt, '<Q', self.base + 0x04dfc038)
        self.pack(gt + 0x100, '<Q', self.file)

    def more_bodies(self):
        old_bodies, old_runtime, old_mapping = self.bodies, self.runtime, self.mapping
        self.bodies, self.runtime, self.mapping = self.alloc(8 * 8), self.alloc(8 * 80), self.alloc(23 * 4)
        self.data[self.bodies:self.bodies + 32] = self.data[old_bodies:old_bodies + 32]
        self.data[self.runtime:self.runtime + 320] = self.data[old_runtime:old_runtime + 320]
        for mid in range(23): self.pack(self.mapping + mid * 4, '<I', 0xffffffff)
        self.data[self.mapping:self.mapping + 76] = self.data[old_mapping:old_mapping + 76]
        self.pack(self.abc + 0x90, '<3Q', self.bodies, 8, 8)
        self.pack(self.file + 0x130, '<3Q', self.runtime, 8, 8)
        self.pack(self.abc + 0xa8, '<2Q', self.mapping, 23)
        self.profile_codes = {}
        for index, mid, code, stack, locals_ in ((4, 19, HANDLER, 2, 4), (5, 20, PERFORM, 3, 2), (6, 21, GETTER, 1, 1), (7, 22, TOGGLE_GETTER, 1, 1)):
            record = self.source + 0x6000 + index * 0x180
            header = b''.join(u30(value) for value in (mid, stack, locals_, 11, 12, len(code)))
            raw = header + code + b'\0\0'
            self.data[record:record + len(raw)] = raw
            self.pack(self.bodies + 8 * index, '<Q', record)
            self.pack(self.runtime + 80 * index + 8, '<Q', record + len(raw))
            self.pack(self.mapping + 4 * mid, '<I', index)
            self.profile_codes[mid] = record + len(header)

    def registered_chain(self):
        self.resource, self.holder, self.movie = self.alloc(0x3b0), self.alloc(0x20), self.alloc(0x20)
        self.script_root, self.stage, self.manager = self.alloc(0x1a0), self.alloc(0x118), self.alloc(8)
        self.resource_slot = self.alloc(8)
        self.pack(self.resource_slot, '<Q', self.resource)
        for address, kind in ((self.resource, 'resource'), (self.holder, 'holder'),
                              (self.movie, 'movie'), (self.script_root, 'script_root')):
            self.pack(address, '<Q', self.base + VT[kind])
        self.pack(self.resource + 0x100, '<Q', self.manager)
        self.pack(self.resource + 0x3a8, '<Q', self.holder)
        self.pack(self.holder + 0x18, '<Q', self.movie)
        self.pack(self.movie + 0x18, '<Q', self.script_root)
        self.pack(self.script_root + 0x10, '<Q', self.movie)
        self.pack(self.script_root + 0x198, '<Q', self.stage)
        self.pack(self.stage, '<Q', self.base + 0x04df3478)
        self.pack(self.stage + 0x110, '<Q', self.root)
        self.pack(self.root + 0x38, '<Q', self.stage)
        for display in (self.root, self.scope_d, self.focus_d, self.skin_d):
            self.pack(display + 0x20, '<Q', self.script_root)
        self.chain = RegisteredResourceChain(self, self.base, []).chain(self.resource, self.resource_slot, self.manager)

    def producer_results(self):
        scope, named = self.sources()
        link = read_current_input_method_link(self, focus_scope=scope, named_original=named)
        candidate = {'root_class': 'MainMenuApp', 'root': deepcopy(scope['root']),
            'chain': deepcopy(self.chain), 'product_eligible': False, 'target_mask_and_gate_pass': True,
            'details': {'input_route': {'chain': deepcopy(self.chain)}}}
        return candidate, scope, named, link

    def predicate(self, sources=None, **kwargs):
        candidate, scope, named, link = sources or self.producer_results()
        return read_current_home_select_predicate(self, candidate=candidate, focus_scope=scope,
            named_original=named, input_method_link=link, **kwargs)


class HomeSelectPredicateTests(unittest.TestCase):
    def test_toggleable_current_boolean_selects_only_conditional_original_endpoint(self):
        for value, endpoint in ((0, 'select_at_43'), (1, 'toggle_at_31')):
            memory = PredicateMemory()
            memory.pack(memory.focus_s + 0x162, '<B', value)
            result = memory.predicate()
            with self.subTest(value=value):
                self.assertEqual(result['source_bound_toggleable_value'], bool(value))
                self.assertEqual(result['conditional_original_endpoint'], endpoint)
                getter = result['toggleable_predicate']['getter']
                self.assertEqual(getter['binding']['storage_kind'], 14)
                self.assertEqual(getter['same_qname_setter_rows'][0]['storage_kind'], 13)
                self.assertEqual(getter['method_id'], 22)  # Invented current dispatch, not a live ID.
                self.assertFalse(getter['adjacent_setter_value_read'])
                for key in ('enabled', 'activation_available', 'method_predicate_result'):
                    self.assertIsNone(result[key])
                for key in ('property_lookup_verified', 'actual_invocation_verified',
                            'branch_endpoint_dispatch_verified', 'product_eligible'):
                    self.assertFalse(result[key])

    def test_false_selectable_does_not_read_toggleable_or_change_disabled_path(self):
        memory = PredicateMemory()
        memory.pack(memory.focus_s + 0x160, '<B', 0)
        memory.pack(memory.profile_codes[22], '<B', 0xff)
        sources = memory.producer_results()
        read, calls = memory.read, []
        def recording(*key):
            calls.append(key)
            return read(*key)
        memory.read = recording
        result = memory.predicate(sources)
        self.assertEqual(result['conditional_original_branch'], 'select_when_disabled_path')
        self.assertIsNone(result['toggleable_predicate'])
        self.assertIsNone(result['source_bound_toggleable_value'])
        self.assertIsNone(result['conditional_original_endpoint'])
        self.assertFalse(any(key[0] in (memory.leaf_values + 128, memory.focus_s + 0x162)
                             for key in calls))

    def test_toggleable_explicit_kind14_can_exist_without_a_setter_row(self):
        memory = PredicateMemory()
        memory.pack(memory.toggle_setter_row, '<Q', memory.extra_nodes['select'])
        result = memory.predicate()
        self.assertEqual(result['toggleable_predicate']['getter']['same_qname_setter_rows'], [])

    def test_toggleable_setter_getter_kind_or_index_confusion_is_rejected(self):
        for case in ('no_getter', 'two_getters', 'getter_at_setter_value', 'setter_index', 'setter_file'):
            memory = PredicateMemory()
            if case == 'no_getter':
                memory.make_row(memory.toggle_getter_row, memory.extra_nodes['toggleable'], memory.public_ns, 13, 4, memory.file)
            elif case == 'two_getters':
                memory.make_row(memory.toggle_setter_row, memory.extra_nodes['toggleable'], memory.public_ns, 14, 4, memory.file)
            elif case == 'getter_at_setter_value':
                for row in (memory.toggle_setter_row, memory.toggle_getter_row):
                    memory.pack(row + 20, '<I', 5)
            elif case == 'setter_index':
                memory.pack(memory.toggle_setter_row + 20, '<I', 5)
            else:
                memory.pack(memory.toggle_setter_row + 40, '<Q', 0)
            with self.subTest(case=case), self.assertRaisesRegex(ValueError,
                    'getter_side_ambiguous|setter_row_disagrees|current_script_method_required'):
                memory.predicate()

    def test_toggleable_body_shape_header_and_actual_operand_are_not_guessed(self):
        for case in ('receiver', 'header', 'other_property', 'returnvoid'):
            memory = PredicateMemory()
            code = memory.profile_codes[22]
            if case == 'receiver': memory.pack(code + 2, '<B', 0xd1)
            if case == 'header': memory.pack(code - 5, '<B', 2)  # max_stack in this owned one-byte header.
            if case == 'other_property': memory.pack(code + 4, '<B', 0xd9)  # _selectable, not _toggleable.
            if case == 'returnvoid': memory.pack(code + len(TOGGLE_GETTER) - 1, '<B', 0x47)
            with self.subTest(case=case), self.assertRaisesRegex(ValueError,
                    'toggleable_original_profile_unsupported|original_qname_mismatch'):
                memory.predicate()

    def test_toggleable_field_is_canonical_current_owned_declared_boolean(self):
        for case in ('boolean', 'storage', 'file'):
            memory = PredicateMemory()
            if case == 'boolean': memory.pack(memory.focus_s + 0x162, '<B', 2)
            if case == 'storage':
                memory.make_row(memory.button_rows + 384, memory.extra_nodes['_toggleable'],
                    memory.namespace_rows[561][2], 3, 0x162, memory.file)
            if case == 'file': memory.pack(memory.button_rows + 384 + 40, '<Q', 0)
            with self.subTest(case=case), self.assertRaisesRegex(ValueError,
                    'noncanonical_toggleable_boolean|predicate_storage_unsupported|declaring_file_disagrees'):
                memory.predicate()

    def test_toggleable_current_qname_cache_identity_is_required(self):
        memory = PredicateMemory()
        memory.pack(memory.names + 34 * 8, '<Q', memory.text('_toggleable', 34))
        with self.assertRaisesRegex(ValueError, 'exact_dispatch_ambiguous'):
            memory.predicate()

    def test_toggleable_change_during_uncached_reverse_recheck_discards_whole_result(self):
        for case in ('boolean', 'body', 'row_swap'):
            memory = PredicateMemory()
            sources = memory.producer_results()
            read, hits = memory.read, 0
            address = memory.focus_s + 0x162 if case == 'boolean' else memory.profile_codes[22] if case == 'body' else memory.button_rows
            size = 1 if case == 'boolean' else len(TOGGLE_GETTER) if case == 'body' else 7 * 64
            def changing(*key):
                nonlocal hits
                if key[:2] == (address, size):
                    hits += 1
                    if hits == 2:
                        if case == 'row_swap':
                            left = bytes(memory.data[memory.toggle_setter_row:memory.toggle_setter_row + 64])
                            memory.data[memory.toggle_setter_row:memory.toggle_setter_row + 64] = memory.data[memory.toggle_getter_row:memory.toggle_getter_row + 64]
                            memory.data[memory.toggle_getter_row:memory.toggle_getter_row + 64] = left
                        else:
                            memory.data[address] ^= 1
                return read(*key)
            memory.read = changing
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, 'changed'):
                memory.predicate(sources)

    def test_toggleable_never_reads_adjacent_setter_and_exact_budget_is_enforced(self):
        memory = PredicateMemory()
        sources = memory.producer_results()
        read, calls = memory.read, []
        def recording(*key):
            calls.append(key)
            return read(*key)
        memory.read = recording
        result = memory.predicate(sources)
        self.assertFalse(any(key[0] == memory.leaf_values + 160 for key in calls))
        self.assertEqual(len(calls), 2 * result['unique_read_count'])
        self.assertLessEqual(len(calls), 3000)
        needed = len(calls)
        self.assertEqual(memory.predicate(sources, max_reads=needed)['additional_read_count'], needed)
        with self.assertRaisesRegex(ValueError, 'read_limit'):
            memory.predicate(sources, max_reads=needed - 1)

    def test_generic_named_toggleable_lookup_still_rejects_thirteen_fourteen(self):
        from native.current_named_original_method import read_current_named_original_method
        memory = PredicateMemory()
        sources = memory.producer_results()
        with self.assertRaisesRegex(ValueError, 'exact_qname_not_unique'):
            read_current_named_original_method(memory, build_id=BUILD_ID, module_base=memory.base,
                item=sources[1]['current_focus'], expected_class='components.itemRenderers::HomeButton',
                selector={'name': 'toggleable', 'namespace_kind_low4': 0, 'namespace_uri': '', 'storage_kind': 14})

    def test_toggleable_slow_final_value_read_cannot_publish_partial_result(self):
        memory = PredicateMemory()
        sources = memory.producer_results()
        read, now = memory.read, [0.0]
        def delayed(*key):
            raw = read(*key)
            if key[:2] == (memory.focus_s + 0x162, 1):
                now[0] = 3.0
            return raw
        memory.read = delayed
        with patch('native.focus_manager_domain.time.monotonic', side_effect=lambda: now[0]):
            with self.assertRaisesRegex(ValueError, 'deadline'):
                memory.predicate(sources)

    def test_toggleable_getter_dispatch_declaration_and_nonzero_file_are_current(self):
        for case in ('declaring_class', 'file'):
            memory = PredicateMemory()
            if case == 'declaring_class':
                memory.pack(memory.leaf_values + 128 + 24, '<Q', memory.declaring)
            else:
                memory.pack(memory.toggle_getter_row + 40, '<Q', memory.file + 8)
                memory.pack(memory.toggle_setter_row + 40, '<Q', memory.file + 8)
            with self.subTest(case=case), self.assertRaisesRegex(ValueError,
                    'declaring_class_unsupported|row_and_dispatch_file_mismatch'):
                memory.predicate()

    def test_fixed_and_toggleable_profiles_reject_valid_owned_exception_tables(self):
        # Keep every code byte and header unchanged. OriginalABC accepts this
        # bounded table and its matching updated runtime cursor; the supported
        # method profiles must still reject the newly introduced handler.
        for mid, body_index, code in ((19, 4, HANDLER), (20, 5, PERFORM),
                                      (21, 6, GETTER), (22, 7, TOGGLE_GETTER)):
            memory = PredicateMemory()
            code_address = memory.profile_codes[mid]
            tail = b''.join(u30(value) for value in (1, 0, 1, 0, 0, 0, 0))
            memory.data[code_address + len(code):code_address + len(code) + len(tail)] = tail
            memory.pack(memory.runtime + 80 * body_index + 8, '<Q', code_address + len(code) + len(tail))
            with self.subTest(mid=mid), self.assertRaisesRegex(ValueError,
                    'original_body_integrity_or_exception|original_profile_unsupported'):
                memory.predicate()

    def test_one_packet_current_route_and_raw_boolean_never_become_enabled(self):
        memory = PredicateMemory()
        result = memory.predicate()
        self.assertTrue(result['callback_condition']['callback_value_is_null_for_supported_build'])
        self.assertEqual(result['skin_item']['as3'], hex(memory.skin_s))
        self.assertEqual(result['reverse_button_item']['as3'], hex(memory.focus_s))
        self.assertNotEqual(result['reverse_button_item']['owner_slot'], result['focus_item']['owner_slot'])
        self.assertTrue(result['source_bound_selectable_value'])
        self.assertEqual(result['conditional_original_branch'], 'selectable_true_path')
        self.assertEqual(len(result['selectable_getter']['binding_aliases']), 2)
        self.assertIsNone(result['enabled'])
        self.assertIsNone(result['activation_available'])
        self.assertIsNone(result['method_predicate_result'])
        self.assertFalse(result['property_lookup_verified'])
        self.assertFalse(result['product_eligible'])
        self.assertLessEqual(result['additional_read_count'], 3000)

    def test_false_selectable_does_not_imply_disabled_even_with_raw_enabled_true(self):
        memory = PredicateMemory()
        memory.pack(memory.focus_s + 0x160, '<B', 0)
        result = memory.predicate()
        self.assertFalse(result['source_bound_selectable_value'])
        self.assertEqual(result['conditional_original_branch'], 'select_when_disabled_path')
        self.assertIsNone(result['activation_available'])
        self.assertIsNone(result['enabled'])

    def test_null_byte_rule_preserves_unused_padding_and_rejects_other_values(self):
        raw = bytearray(32)
        struct.pack_into('<II', raw, 0, 0x80c, 0x9b)
        raw[31] = 0xff
        self.assertTrue(callback_null_condition(bytes(raw), build_id=BUILD_ID)['callback_value_is_null_for_supported_build'])
        for flags, payload in ((0, 0), (12, 1), (6, 0), (0x1c, 0)):
            struct.pack_into('<I', raw, 0, flags)
            struct.pack_into('<Q', raw, 16, payload)
            with self.subTest(flags=flags, payload=payload), self.assertRaisesRegex(ValueError, 'unsupported_callback_value'):
                callback_null_condition(bytes(raw), build_id=BUILD_ID)
        with self.assertRaisesRegex(ValueError, 'unsupported_callback_value'):
            callback_null_condition(bytes(32), build_id='different-build')

    def test_all_added_owned_keys_are_rechecked_in_reverse_and_setter_is_never_read(self):
        memory = PredicateMemory()
        sources = memory.producer_results()
        read, calls = memory.read, []
        def recording(*key):
            calls.append(key)
            return read(*key)
        memory.read = recording
        result = memory.predicate(sources)
        count = result['unique_read_count']
        self.assertEqual(len(calls), result['additional_read_count'])
        self.assertEqual(len(calls), 2 * count)
        self.assertEqual(len(set(calls[:count])), count)
        self.assertEqual(calls[count:], calls[:count][::-1])
        self.assertFalse(any(key[0] == memory.leaf_values + 96 for key in calls))
        self.assertFalse(any(key[0] == memory.focus_s + 0x161 for key in calls))
        needed = len(calls)
        self.assertEqual(memory.predicate(sources, max_reads=needed)['additional_read_count'], needed)
        with self.assertRaisesRegex(ValueError, 'read_limit'):
            memory.predicate(sources, max_reads=needed - 1)

    def test_live_callback_is_unknown_until_exact_null_byte_condition_holds(self):
        for flags, payload in ((0, 0), (12, 1), (6, 0)):
            memory = PredicateMemory()
            memory.pack(memory.callback_slot, '<I', flags)
            memory.pack(memory.callback_slot + 16, '<Q', payload)
            with self.subTest(flags=flags, payload=payload), self.assertRaisesRegex(ValueError, 'unsupported_callback_value'):
                memory.predicate()

    def test_raw_enabled_is_not_a_substitute_for_selectable_getter(self):
        memory = PredicateMemory()
        memory.pack(memory.focus_s + 0x161, '<B', 0)
        self.assertTrue(memory.predicate()['source_bound_selectable_value'])
        memory.pack(memory.profile_codes[21] + 4, '<B', 0xd8)  # Changed getter operand/body.
        with self.assertRaisesRegex(ValueError, 'original_profile_unsupported'):
            memory.predicate()

    def test_alias_exception_rejects_index_file_extra_row_and_wrong_namespace_identity(self):
        for case in ('index', 'file', 'extra_row', 'namespace'):
            memory = PredicateMemory()
            sources = memory.producer_results()
            if case == 'index': memory.pack(memory.button_rows + 64 + 20, '<I', 3)
            if case == 'file': memory.pack(memory.button_rows + 64 + 40, '<Q', 0)
            if case == 'extra_row':
                memory.data[memory.button_rows + 128:memory.button_rows + 192] = memory.data[memory.button_rows:memory.button_rows + 64]
            if case == 'namespace':
                pointer = memory.namespace(memory.text('', 1))
                for row in (memory.button_rows, memory.button_rows + 64): memory.pack(row + 24, '<Q', pointer)
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, 'getter_alias_disagrees|exact_dispatch_ambiguous'):
                memory.predicate(sources)

    def test_generic_named_lookup_still_rejects_selectable_twelve_fourteen_alias(self):
        from native.current_named_original_method import read_current_named_original_method
        memory = PredicateMemory()
        sources = memory.producer_results()
        with self.assertRaisesRegex(ValueError, 'exact_qname_not_unique'):
            read_current_named_original_method(memory, build_id=memory.session.build_id,
                module_base=memory.base, item=sources[1]['current_focus'],
                expected_class='components.itemRenderers::HomeButton', selector={
                    'name': 'selectable', 'namespace_kind_low4': 0, 'namespace_uri': '', 'storage_kind': 12})

    def test_current_qname_cache_and_exact_pointer_identities_are_required(self):
        for case in ('zero_name', 'different_name_node', 'different_namespace', 'missing_cache'):
            memory = PredicateMemory()
            sources = memory.producer_results()
            if case == 'zero_name': memory.pack(memory.names + 18 * 8, '<Q', 0)
            if case == 'different_name_node':
                memory.pack(memory.names + 18 * 8, '<Q', memory.text('selectable', 18))
            if case == 'different_namespace':
                pointer = memory.namespace(memory.text('', 1))
                slot = memory.nsmap + 16 + 40 * (_hash_namespace(1) & 4095) + 32
                memory.pack(slot, '<Q', pointer)
            if case == 'missing_cache':
                slot = memory.nsmap + 16 + 40 * (_hash_namespace(560) & 4095) + 32
                memory.pack(slot, '<Q', 0)
            with self.subTest(case=case), self.assertRaises(ValueError): memory.predicate(sources)

    def test_reverse_button_cannot_be_a_different_same_class_instance(self):
        memory = PredicateMemory()
        sources = memory.producer_results()
        _display, other, _traits = memory.display_object('components.itemRenderers::HomeButton')
        memory.pack(memory.skin_s + 0xf8, '<Q', other)
        with self.assertRaisesRegex(ValueError, 'reverse_button_mismatch'):
            memory.predicate(sources)

    def test_noncanonical_boolean_wrong_skin_type_and_changed_profile_fail_closed(self):
        for case in ('boolean', 'skin_class', 'handler', 'perform', 'boolean_file', 'reverse_file'):
            memory = PredicateMemory()
            sources = memory.producer_results()
            if case == 'boolean': memory.pack(memory.focus_s + 0x160, '<B', 2)
            if case == 'skin_class': memory._rename(memory.skin_t, 'forged', 'GlowingHomeButtonSkin')
            if case == 'handler': memory.pack(memory.profile_codes[19], '<B', 0xd1)
            if case == 'perform': memory.pack(memory.profile_codes[20], '<B', 0xd1)
            if case == 'boolean_file': memory.pack(memory.button_rows + 128 + 40, '<Q', 0)
            if case == 'reverse_file': memory.pack(memory.skin_rows + 128 + 40, '<Q', 0)
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, 'noncanonical|expected_help_type|profile_unsupported|file_disagrees'):
                memory.predicate(sources)

    def test_changed_leaf_skin_callback_boolean_or_packet_retires_whole_result(self):
        for case in ('callback', 'skin', 'boolean', 'packet', 'phase', 'candidate', 'module'):
            memory = PredicateMemory()
            sources = memory.producer_results()
            read, hits = memory.read, 0
            address, size = ((memory.callback_slot, 32) if case == 'callback'
                             else (memory.skin_slot, 8) if case == 'skin'
                             else (memory.focus_s + 0x160, 1))
            def changing(*key):
                nonlocal hits
                if key[:2] == (address, size):
                    hits += 1
                    if case in ('callback', 'skin', 'boolean') and hits == 2:
                        memory.data[address] ^= 1
                    if case == 'packet': memory.session.packet_id += 1
                    if case == 'phase': memory.phase = 'discovery'
                    if case == 'candidate': sources[0]['chain']['root'] = '0x1234000'
                    if case == 'module': memory.session.module_base += 0x10000
                return read(*key)
            memory.read = changing
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, 'changed|uncached|owner'):
                memory.predicate(sources)

    def test_other_resource_root_and_unsupported_limits_are_rejected(self):
        memory = PredicateMemory()
        sources = memory.producer_results()
        sources[0]['chain']['movie'] = hex(memory.holder)
        sources[0]['details']['input_route']['chain'] = deepcopy(sources[0]['chain'])
        with self.assertRaisesRegex(ValueError, 'resource_movie_root_disagrees'):
            memory.predicate(sources)
        for kwargs in ({'max_reads': 3001}, {'max_reads': True}, {'max_seconds': 4}, {'max_seconds': 0}):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, 'bounds_unsupported'):
                memory.predicate(**kwargs)

    def test_stale_link_claims_and_deadline_are_rejected(self):
        for field, value in (('state', 'completed'), ('build_id', 'other'),
                             ('all_helper_callback_dependencies_rechecked', False)):
            memory = PredicateMemory()
            sources = memory.producer_results()
            sources[3][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'candidate_disagrees'):
                memory.predicate(sources)
        memory = PredicateMemory()
        sources = memory.producer_results()
        ticks = iter(index * 0.05 for index in range(10000))
        with patch('native.focus_manager_domain.time.monotonic', side_effect=lambda: next(ticks)):
            with self.assertRaisesRegex(ValueError, 'deadline'):
                memory.predicate(sources, max_seconds=0.1)

    def test_many_unrelated_rows_are_chunked_without_generic_name_enumeration(self):
        memory = PredicateMemory()
        sources = memory.producer_results()
        rows = memory.alloc(500 * 64)
        unrelated = memory.text('unrelated', 33)
        for index in range(500):
            memory.make_row(rows + index * 64, unrelated, memory.public_ns, 11, 3, memory.file)
        memory.pack(memory.focus_t + 0x38, '<2Q', rows, 500)
        result = memory.predicate(sources)
        self.assertLess(result['additional_read_count'], 1000)


if __name__ == '__main__': unittest.main()
