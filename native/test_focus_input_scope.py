"""Pure owned bytes and completed local recordings; no process/VM/input APIs."""
import copy
import hashlib
import json
from pathlib import Path
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from native.as3_catalog import BUILD_ID
from native.abc_input_instructions import decode_input_instructions
from native.focus_input_scope import (BUBBLE_SHA256, BUBBLE_221_SHA256, ScopeReads, _bubble_symbols,
                                      read_focus_input_scope)
from native.test_focus_manager_current import Memory as CurrentMemory


# The exact small supported CFG from the completed settings capture. Addresses,
# class fields, method IDs, name nodes and owner paths below are invented.
BUBBLE_CODE = bytes.fromhex(
    'd03060851c120e00005db31c2ccf22d166f71d4fb31c02d066a7072014130000'
    '60851c120a00005db31c2cd0224fb31c012748d066a707800ed620800ed71085000009'
    '60851c120c00005db31c2cd122d2a04fb31c01d066a807121c000060851c120a0000'
    '5db31c2cd2224fb31c01d2d1d34f81010210520000d2d1d34681010212130000'
    '60851c120a00005db31c2cd3224fb31c01264860851c120a00005db31c2cd4224fb31c01'
    'd2800ed7d2667d800ed6d066a90720130b0000d066a907d3140200002748d21176ffff'
    '60851c120a00005db31c2cd5224fb31c012748')

# The second exact code body was present twice in a failed diagnostic stream.
# It is not an accepted game snapshot: its two shorter handleInput U30 indices
# move later branch byte offsets. Synthetic owners below test the whole reader.
BUBBLE_221_CODE = bytes.fromhex(
    'd030609b1f120e00005dd11f2cac26d166b4214fd11f02d066c7072014130000'
    '609b1f120a00005dd11f2cad264fd11f012748d066c7078005d6208005d71083000009'
    '609b1f120c00005dd11f2cae26d2a04fd11f01d066c807121b0000609b1f120a0000'
    '5dd11f2caf264fd11f01d2d1d34f420210510000d2d1d346420212130000'
    '609b1f120a00005dd11f2cb0264fd11f012648609b1f120a00005dd11f2cb1264fd11f01'
    'd28005d7d2663e8005d6d066c90720130b0000d066c907d3140200002748d21178ffff'
    '609b1f120a00005dd11f2cb2264fd11f012748')


def u30(value):
    raw = bytearray()
    while value >= 128:
        raw.append((value & 127) | 128); value >>= 7
    raw.append(value)
    return bytes(raw)


class ScopeMemory(CurrentMemory):
    def __init__(self):
        super().__init__()
        self.data.extend(bytes(0x50000))
        self.source = self.alloc(0x9000)
        self.pack(self.abc + 0x180, '<Q', self.source)
        self.pack(self.abc + 0x10, '<I', 0x8fd8)
        self.pack(self.source + 0x18, '<I', 0x8fd8)
        self.pack(self.source + 0x28, '<HH', 16, 46)
        self.pool = self.alloc(4000 * 16)
        self.pack(self.abc + 0x148, '<3Q', self.pool, 4000, 4000)
        self.pack(self.pool + 4 * 16, '<4I', 3, 0xffffffff, 2, 0)
        self.pack(self.pool + 5 * 16, '<4I', 1, 0xffffffff, 3, 0)
        self.names = self.alloc(32 * 8)
        self.pack(self.file + 0x58, '<3Q', self.names, 32, 32)
        self.pack(self.names + 16, '<2Q', self.name, self.instance_name)
        self.string_table = self.alloc(4500 * 8)
        self.pack(self.abc + 0x100, '<3Q', self.string_table, 4500, 4500)
        self.original_namespaces = self.alloc(573 * 24)
        self.pack(self.abc + 0x118, '<3Q', self.original_namespaces, 573, 573)
        self.record_next = self.source + 0x800
        self.protected_ns = self.namespace(self.public_uri)
        self.pack(self.protected_ns + 0x28, '<B', 3)
        self.interface_ns = self.namespace(self.text('core.focus:IFocusElement', 41))
        self.namespace_rows = {1: (0, '', self.public_ns), 3: (0, 'core.focus', self.ns),
            6: (0, 'core.focus', self.ns), 43: (0, 'core.focus:IFocusElement', self.interface_ns),
            572: (3, '', self.protected_ns)}
        self.nsmap = self.alloc(16 + 40 * 128)
        self.pack(self.nsmap, '<2Q', len(self.namespace_rows), 127)
        self.pack(self.file + 0x38, '<Q', self.nsmap)
        for i in range(128): self.pack(self.nsmap + 16 + 40 * i, '<q', -2)
        homes = {}
        for nsid, (kind, uri, pointer) in self.namespace_rows.items():
            raw = uri.encode(); address = self.record_next; self.record_next += max(len(raw), 1)
            self.data[address:address + len(raw)] = raw
            self.pack(self.original_namespaces + 24 * nsid, '<II2Q', kind, 0, address, len(raw))
            h = 0x1505
            for b in reversed(struct.pack('<Qq', nsid, -1)):
                h = (h * 0x1003f + b) & ((1 << 64) - 1)
            home = h & 127
            if home in homes: raise AssertionError('fixture needs another hash capacity')
            homes[home] = nsid
            self.entry(self.nsmap, home, -1, home, nsid, (1 << 64) - 1, pointer)
        self.symbols = {
            14: (6, 7, 'IFocusElement'), 125: (43, 8, 'parentFocusElement'),
            129: (43, 9, 'handleInput'), 935: (572, 4, '_currentFocus'),
            936: (572, 5, '_focusLockedGlobally'), 937: (572, 6, '_focusLockedAbove'),
            3589: (1, 10, 'VERBOSE'), 3635: (1, 11, 'trace'), 3831: (1, 12, 'type')}
        self.nodes_by_name = {}
        for index, (nsid, sid, name) in self.symbols.items():
            self.pack(self.pool + 16 * index, '<4I', nsid, 0xffffffff, sid, 0)
            self.install_string(sid, name)
            node = self.text(name, sid)
            self.nodes_by_name[name] = node
            self.pack(self.names + 8 * sid, '<Q', node)
        for index in range(4431, 4438): self.install_string(index, 'fixture debug ' + str(index))
        self.current_rows = self.alloc(7 * 64)
        self.pack(self.it + 0x28, '<4Q', 0, 0, self.current_rows, 6)
        for i, (name, kind, offset) in enumerate((('_currentFocus', 3, self.focus_offset),
                ('_focusLockedGlobally', 5, 0x180), ('_focusLockedAbove', 3, 0x190))):
            self.make_row(self.current_rows + i * 64, self.nodes_by_name[name],
                          self.protected_ns, kind, offset, self.file)
        for i, (name, index) in enumerate(zip(('getFocus', 'setFocus', 'bubbleInputThroughFocusChain'),
                                             self.method_indices), 3):
            self.make_row(self.current_rows + i * 64, self.text(name, 20 + i),
                          self.public_ns, 11, index, self.file)
        for i, (mid, code, stack, locals_) in enumerate(zip(self.method_ids,
                (bytes.fromhex('d030d066a70748'), bytes.fromhex('d03047'), BUBBLE_CODE),
                (1, 1, 3), (1, 1, 4))):
            self.install_scope_body(i, mid, code, stack, locals_)
        self.scope_d, self.scope_s, self.scope_t = self.display_object('core.components::HMenu')
        self.pack(self.children, '<Q', self.scope_d)
        self.scope_children = self.alloc(16)
        self.pack(self.scope_d + 0xd8, '<2Q', self.scope_children, 1)
        self.pack(self.scope_children, '<Q', self.focus_d)
        self.pack(self.focus_d + 0x38, '<Q', self.scope_d)
        self.pack(self.scope_d + 0x38, '<Q', self.root)
        self.pack(self.instance + 0x190, '<Q', self.scope_s)
        self.scope_slot = self.alloc(8)
        self.pack(self.scope_slot, '<Q', self.scope_s)
        self.expected = {'as3': hex(self.scope_s), 'owner_slot': hex(self.scope_slot),
            'traits': hex(self.scope_t), 'display': hex(self.scope_d),
            'class': {'qualified_name': 'core.components::HMenu'}}

    def install_string(self, index, text):
        raw = text.encode(); address = self.record_next
        data = u30(len(raw)) + raw; self.record_next += len(data)
        self.data[address:address + len(data)] = data
        self.pack(self.string_table + 8 * index, '<Q', address)

    def install_scope_body(self, index, method, code, stack, locals_):
        record = self.source + 0x80 + index * 0x180
        raw = b''.join(map(u30, [method, stack, locals_, 5, 6, len(code)])) + code + b'\0\0'
        self.data[record:record + len(raw)] = raw
        self.pack(self.bodies + 8 * index, '<Q', record)
        self.pack(self.runtime + 80 * index + 8, '<Q', record + len(raw))

    def inspect(self, prior=None, expected=True, **kwargs):
        if prior is None: prior = self.current()
        return read_focus_input_scope(SimpleNamespace(read=self.read, phase='scope'),
            build_id=BUILD_ID, module_base=self.base, current_result=prior,
            expected_scope_item=self.expected if expected else None, **kwargs)


class ScopeMemory221(ScopeMemory):
    """Fresh invented current pools/owners for the exact second code body."""
    def __init__(self):
        super().__init__()
        self.data.extend(bytes(0x40000))
        old_pool, self.pool = self.pool, self.alloc(4500 * 16)
        self.data[self.pool:self.pool + 4000 * 16] = self.data[old_pool:old_pool + 4000 * 16]
        self.pack(self.abc + 0x148, '<3Q', self.pool, 4500, 4500)
        # This code uses QName 5 for IFocusElement; move the independently
        # supplied current Class.instance lookup selector to unused QName 6.
        self.data[self.pool + 96:self.pool + 112] = self.instance_row
        self.method['instruction_symbols']['instructions'][-1]['multiname']['index'] = 6
        for new, old in ((967, 935), (968, 936), (969, 937), (3995, 3589),
                         (4049, 3635), (4276, 3831), (66, 129), (62, 125), (5, 14)):
            self.data[self.pool + new * 16:self.pool + (new + 1) * 16] = \
                self.data[old_pool + old * 16:old_pool + (old + 1) * 16]
        old_strings, self.string_table = self.string_table, self.alloc(5000 * 8)
        self.data[self.string_table:self.string_table + 4500 * 8] = \
            self.data[old_strings:old_strings + 4500 * 8]
        self.pack(self.abc + 0x100, '<3Q', self.string_table, 5000, 5000)
        for index in range(4908, 4915): self.install_string(index, 'fixture debug ' + str(index))
        self.install_scope_body(0, self.method_ids[0], bytes.fromhex('d030d066c70748'), 1, 1)
        self.install_scope_body(2, self.method_ids[2], BUBBLE_221_CODE, 3, 4)


class ScopeTests(unittest.TestCase):
    def test_second_exact_profile_reads_current_pools_fields_and_ceiling(self):
        m = ScopeMemory221(); result = m.inspect()
        profile = result['bubble_control_flow_profile']
        self.assertEqual(profile['id'], 'current_build_bubble_221')
        self.assertEqual(profile['code_sha256'], BUBBLE_221_SHA256)
        self.assertEqual(profile['parent_focus_element_getproperty_offset'], 172)
        self.assertFalse(profile['arbitrary_cfg_or_qname_reindexing_supported'])
        self.assertEqual(result['current_focus']['as3'], hex(m.focus_s))
        self.assertEqual(result['propagation_ceiling']['as3'], hex(m.scope_s))
        self.assertTrue(result['all_helper_callback_dependencies_rechecked'])
        self.assertFalse(result['logical_parent_getter_verified'])
        self.assertFalse(result['product_eligible'])
        self.assertTrue(result['caller_native_end_required'])

    def test_second_profile_null_ceiling_and_current_only_global_lock(self):
        m = ScopeMemory221(); m.pack(m.instance + 0x190, '<Q', 0)
        result = m.inspect(expected=False)
        self.assertIsNone(result['propagation_ceiling'])
        self.assertFalse(result['modal_order_verified'])
        m = ScopeMemory221(); m.pack(m.instance + 0x180, '<B', 1)
        result = m.inspect()
        self.assertEqual(result['snapshot_rule'], 'current_element_only')
        self.assertFalse(result['logical_propagation_chain_verified'])

    def test_profiles_share_instruction_branch_graph_not_arbitrary_code_acceptance(self):
        decoded = [decode_input_instructions(code) for code in (BUBBLE_CODE, BUBBLE_221_CODE)]
        normalized = []
        for rows in decoded:
            offsets = {row['offset']: i for i, row in enumerate(rows)}
            normalized.append([(row['name'], offsets[row['target']] if 'target' in row else None)
                               for row in rows])
        self.assertEqual(len(normalized[0]), 92)
        self.assertEqual(normalized[0], normalized[1])
        for code_index, replacement in ((191, 0x13), (115, 0x43)):
            m = ScopeMemory221(); prior = m.current()
            code = bytearray(BUBBLE_221_CODE); code[code_index] = replacement
            m.install_scope_body(2, m.method_ids[2], bytes(code), 3, 4)
            with self.subTest(index=code_index), self.assertRaisesRegex(ValueError, 'bubble_cfg_unsupported'):
                m.inspect(prior)

    def test_supplied_instruction_description_must_match_raw_code(self):
        for factory in (ScopeMemory, ScopeMemory221):
            original = factory().current()['methods']['bubbleInputThroughFocusChain']
            for key, replacement in (('target', 999), ('offset', 999), ('opcode', 0x47),
                                      ('name', 'returnvoid'), ('operands', [999])):
                method = copy.deepcopy(original)
                method['instruction_symbols']['instructions'][3][key] = replacement
                with self.subTest(factory=factory.__name__, key=key), self.assertRaisesRegex(
                        ValueError, 'instruction_description_mismatch'):
                    _bubble_symbols(method)
            method = copy.deepcopy(original)
            method['instruction_symbols']['instructions'][2]['multiname']['index'] = 0
            with self.assertRaisesRegex(ValueError, 'instruction_symbol_index_mismatch'):
                _bubble_symbols(method)

    def test_second_profile_current_namespace_name_and_coercion_remain_strict(self):
        for change in ('namespace_alias', 'name_alias', 'wrong_interface', 'wrong_coerce'):
            m = ScopeMemory221(); prior = m.current()
            if change == 'namespace_alias':
                other = m.namespace(m.public_uri); m.pack(other + 0x28, '<B', 3)
                m.pack(m.current_rows + 24, '<Q', other)
            elif change == 'name_alias': m.pack(m.names + 4 * 8, '<Q', m.text('_currentFocus', 4))
            elif change == 'wrong_interface': m.pack(m.pool + 66 * 16, '<I', 1)
            else: m.pack(m.pool + 5 * 16, '<I', 1)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'qname'):
                m.inspect(prior)

    def test_second_profile_does_not_mix_old_getter_qname_with_new_body(self):
        m = ScopeMemory221(); prior = m.current()
        m.install_scope_body(0, m.method_ids[0], bytes.fromhex('d030d066a70748'), 1, 1)
        with self.assertRaisesRegex(ValueError, 'getter_and_bubble_current_focus_qname_disagree'):
            m.inspect(prior)

    def test_failed_closed_stream_code_profile_is_diagnostic_not_completed_snapshot(self):
        from native.menu_watch_probe import SavedReads
        root = Path(__file__).resolve().parents[1]
        source = root / 'runtime/sessions/20261104T035612Z-6f9012bf/internal/after-discard-current-scope-01'
        diagnostic = root / 'runtime/plans/phase1-focus-scope-variants/after-discard-diagnostic-method.json'
        if not source.is_dir() or not diagnostic.is_file():
            self.skipTest('local failed diagnostic stream is not distributed')
        method = json.loads(diagnostic.read_text(encoding='utf-8'))
        for name, expected in method['source_sha256'].items():
            self.assertEqual(hashlib.sha256((source / name).read_bytes()).hexdigest(), expected)
        self.assertFalse(method['packet_end_verified'])
        self.assertTrue(method['diagnostic_only'])
        self.assertFalse(method['product_eligible'])
        self.assertEqual(_bubble_symbols(method)['_currentFocus']['index'], 967)
        summary = json.loads((source / 'summary.json').read_text(encoding='utf-8'))
        rows = [json.loads(line) for line in (source / 'reads.jsonl').read_text(encoding='utf-8').splitlines()]
        code = method['original_body']['code_hex']
        identical_code_rows = [row for row in rows if row.get('payload', {}).get('bytes_hex') == code]
        self.assertEqual(len(identical_code_rows), 2)
        for row in identical_code_rows:
            self.assertEqual(row['kind'], 'native_pending_sample')
            self.assertTrue(row['payload']['double_read_equal'])
            self.assertTrue(row['payload']['owner_anchor_checked'])
            self.assertFalse(row['payload']['validated'])
        self.assertFalse(summary['complete'])
        self.assertFalse(any(row.get('kind') == 'native_packet_finished' for row in rows))
        with self.assertRaises(ValueError): SavedReads(rows, summary['game'], BUILD_ID)

    def test_current_getter_qnames_and_ceiling_match_two_real_owners(self):
        m = ScopeMemory(); result = m.inspect()
        self.assertTrue(result['get_focus_field_representation_verified'])
        self.assertTrue(result['bubble_original_control_flow_verified'])
        self.assertEqual(result['current_focus']['as3'], hex(m.focus_s))
        self.assertEqual(result['propagation_ceiling']['as3'], hex(m.scope_s))
        self.assertTrue(result['expected_owned_scope_identity_matched'])
        self.assertEqual(result['current_fields']['_focusLockedAbove']['value'], hex(m.scope_s))
        self.assertEqual(result['focus_display_path'], list(map(hex, (m.focus_d, m.scope_d, m.root))))
        self.assertTrue(result['pending'])
        for key in ('logical_parent_getter_verified', 'logical_propagation_chain_verified',
                    'topmost_dialog_verified', 'current_input_target_verified', 'product_eligible',
                    'actual_event_delivery_verified', 'modal_order_verified', 'atomic_snapshot', 'aba_excluded'):
            self.assertIs(result[key], False)
        json.dumps(result)

    def test_null_ceiling_is_not_no_modal_and_global_lock_is_not_enabled(self):
        m = ScopeMemory(); m.pack(m.instance + 0x190, '<Q', 0)
        result = m.inspect(expected=False)
        self.assertIsNone(result['propagation_ceiling'])
        self.assertFalse(result['propagation_ceiling_reference_verified'])
        self.assertFalse(result['modal_order_verified'])
        m = ScopeMemory(); m.pack(m.instance + 0x180, '<B', 1)
        result = m.inspect()
        self.assertEqual(result['snapshot_rule'], 'current_element_only')
        self.assertNotIn('enabled', result)

    def test_forged_prior_values_are_not_accepted_without_reads(self):
        m = ScopeMemory(); prior = m.current()
        for item in prior['focus_manager_static']['current_instance']['data_fields']:
            if item['binding']['name'] == '_focusLockedGlobally': item['value'] = True
        result = m.inspect(prior)
        self.assertIs(result['current_fields']['_focusLockedGlobally']['value'], False)

    def test_field_name_or_namespace_text_alias_is_not_identity(self):
        for change in ('name_cache', 'protected_ns'):
            m = ScopeMemory(); prior = m.current()
            if change == 'name_cache': m.pack(m.names + 4 * 8, '<Q', m.text('_currentFocus', 4))
            else:
                other = m.namespace(m.public_uri); m.pack(other + 0x28, '<B', 3)
                m.pack(m.current_rows + 24, '<Q', other)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'qname_pointer'):
                m.inspect(prior)

    def test_duplicate_field_noncanonical_bool_and_wrong_storage_rejected(self):
        for change in ('duplicate', 'boolean', 'storage', 'offset'):
            m = ScopeMemory(); prior = m.current()
            if change == 'duplicate':
                m.pack(m.it + 0x40, '<Q', 7)
                m.data[m.current_rows + 384:m.current_rows + 448] = m.data[m.current_rows:m.current_rows + 64]
            elif change == 'boolean': m.pack(m.instance + 0x180, '<B', 2)
            elif change == 'storage': m.pack(m.current_rows + 16, '<I', 4 << 6)
            else: m.pack(m.current_rows + 20, '<i', 0x20)
            with self.subTest(change=change), self.assertRaises(ValueError): m.inspect(prior)

    def test_changed_instance_focus_scope_and_tagged_refs_are_rejected(self):
        for change in ('instance', 'focus', 'null_focus', 'scope', 'weak_scope', 'expected_owner'):
            m = ScopeMemory(); prior = m.current()
            if change == 'instance': m.pack(m.cls + 0x58, '<Q', m.instance + 8)
            elif change == 'focus': m.pack(m.instance + m.focus_offset, '<Q', m.scope_s)
            elif change == 'null_focus': m.pack(m.instance + m.focus_offset, '<Q', 0)
            elif change == 'scope': m.pack(m.instance + 0x190, '<Q', m.focus_s)
            elif change == 'weak_scope': m.pack(m.instance + 0x190, '<Q', m.scope_s | 2)
            else: m.pack(m.scope_slot, '<Q', m.focus_s)
            with self.subTest(change=change), self.assertRaises(ValueError): m.inspect(prior)

    def test_wrong_current_method_value_file_and_cfg_refuse_proof(self):
        for change in ('value_kind', 'declaration', 'row_file', 'code'):
            m = ScopeMemory(); prior = m.current()
            address = m.method_values + m.method_indices[2] * 32
            if change == 'value_kind': m.pack(address, '<I', 5)
            elif change == 'declaration': m.pack(address + 24, '<Q', m.target)
            elif change == 'row_file': m.pack(m.current_rows + 5 * 64 + 40, '<Q', m.file + 8)
            else:
                # Valid instruction encoding, changed branch condition.
                code = bytearray(BUBBLE_CODE); code[193] = 0x13
                m.install_scope_body(2, m.method_ids[2], bytes(code), 3, 4)
            with self.subTest(change=change), self.assertRaises(ValueError): m.inspect(prior)

    def test_root_membership_visibility_and_bridge_cannot_be_reused(self):
        for change in ('membership', 'hidden', 'backlink'):
            m = ScopeMemory(); prior = m.current()
            if change == 'membership': m.pack(m.children, '<Q', m.focus_d)
            elif change == 'hidden': m.pack(m.scope_d + 0x6a, '<H', 0)
            else: m.pack(m.scope_d + 0x158, '<Q', m.root)
            with self.subTest(change=change), self.assertRaises(ValueError): m.inspect(prior)

    def test_final_dependency_change_and_late_return_are_rejected(self):
        m = ScopeMemory(); prior = m.current(); original = m.read; hits = [0]
        target = m.instance + 0x190
        def changed(a, n, *rest):
            if a == target:
                hits[0] += 1
                if hits[0] > 3: m.pack(target, '<Q', m.focus_s)
            return original(a, n, *rest)
        m.read = changed
        with self.assertRaises(ValueError): m.inspect(prior)
        clock = [0.0]
        def late(*args): clock[0] = 2.0; return bytes(args[1])
        with patch('native.focus_manager_domain.time.monotonic', side_effect=lambda: clock[0]):
            r = ScopeReads(late, m.base, 20, 1)
            with self.assertRaisesRegex(ValueError, 'deadline'): r.read(0x2000, 8, 0x1000, 0x2000, 8)

    def test_limits_uncached_phase_and_build_are_required(self):
        m = ScopeMemory(); prior = m.current()
        with self.assertRaisesRegex(ValueError, 'read_limit'): m.inspect(prior, max_reads=20)
        with self.assertRaisesRegex(ValueError, 'read_limit'): m.inspect(prior, max_reads=3001)
        with self.assertRaisesRegex(ValueError, 'time_limit'): m.inspect(prior, max_seconds=float('nan'))
        for build, phase in ((BUILD_ID, 'discovery'), ('wrong', 'scope')):
            with self.assertRaises(ValueError):
                read_focus_input_scope(SimpleNamespace(read=m.read, phase=phase), build_id=build,
                    module_base=m.base, current_result=prior)

    def test_closed_cfg_positive_and_mutation_negative_do_not_claim_live_qname_proof(self):
        directory = Path(__file__).resolve().parents[1] / 'runtime/sessions/20261104T020242Z-1254b521/internal'
        count = 0
        for name in ('graphics-discard-dialog-owned-cancel-01', 'graphics-discard-dialog-owned-confirm-01'):
            path = directory / name / 'summary.json'
            if not path.is_file(): continue
            result = json.loads(path.read_text(encoding='utf-8'))
            self.assertTrue(result['complete'])
            method = result['candidates'][0]['details']['named_focus']['methods']['bubbleInputThroughFocusChain']
            self.assertEqual(hashlib.sha256(bytes.fromhex(method['original_body']['code_hex'])).hexdigest(), BUBBLE_SHA256)
            symbols = _bubble_symbols(method)
            self.assertEqual(set(symbols), set(('_currentFocus', '_focusLockedGlobally', '_focusLockedAbove')))
            changed = copy.deepcopy(method)
            changed['original_body']['code_hex'] = '47'
            with self.assertRaises(ValueError): _bubble_symbols(changed)
            count += 1
        if not count: self.skipTest('completed local captures not distributed')

    def test_closed_packets_without_new_qname_reads_do_not_become_positive(self):
        from native.menu_watch_probe import SavedReads
        directory = Path(__file__).resolve().parents[1] / 'runtime/sessions/20261104T020242Z-1254b521/internal/graphics-discard-dialog-owned-cancel-01'
        if not directory.is_dir(): self.skipTest('completed local capture not distributed')
        summary = json.loads((directory / 'summary.json').read_text(encoding='utf-8'))
        rows = [json.loads(line) for line in (directory / 'reads.jsonl').read_text(encoding='utf-8').splitlines()]
        saved = SavedReads(rows, summary['game'], BUILD_ID)
        io = SimpleNamespace(read=lambda a,n,*args: saved.get(a,n), phase='scope')
        with self.assertRaisesRegex(ValueError, 'source_required_bytes_missing'):
            read_focus_input_scope(io, build_id=BUILD_ID, module_base=int(summary['module_base'], 0),
                current_result=summary['candidates'][0]['details']['named_focus'])


if __name__ == '__main__':
    unittest.main()
