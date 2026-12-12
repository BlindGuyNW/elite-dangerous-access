"""Invented owned bytes and optional closed missing-evidence replay; no VM/I/O."""
import copy
import json
import struct
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from elite_access.native_client import NativeReadError
from native import button_parent_focus as module
from native.as3_catalog import BUILD_ID
from native.control_options_probe import ControlOptionsPacket
from native.current_menu_probe import Limits
from native.test_dropdown_expansion import ExpansionMemory


class ButtonMemory(ExpansionMemory):
    def __init__(self):
        super().__init__()
        self.interface_ns = self.namespace(module.INTERFACE, 0)
        self.protected_ns = self.namespace('', 3)
        self.declaring = self.make_traits('core.components::UIComponent',
            [(module.FIELD, 3, 0x110), (module.GETTER, 12, 1)])
        self.button_t = self.make_traits(module.BUTTON, [])
        self.pack(self.button_t + 0x28, '<2Q', 2, self.declaring + 0x28)
        self.rows = struct.unpack_from('<Q', self.data, self.declaring + 0x38)[0]
        self.pack(self.rows + 24, '<Q', self.protected_ns)
        self.pack(self.rows + 64 + 24, '<Q', self.interface_ns)
        for i in range(2):
            self.pack(self.rows + 64*i + 40, '<Q', self.file)
        self.button_d = self.node()
        self.button = self.attach(self.button_d, self.button_t)
        self.button_s = int(self.button['as3'], 0)
        self.pack(self.button_s + 0x110, '<Q', self.menu_s)
        self.pack(self.button_d + 0x20, '<Q', self.script_root)
        self.set_children(self.menu_d, [self.button_d])
        self.table, self.values = self.alloc(24), self.alloc(2*32)
        self.pack(self.button_t + 0xb8, '<Q', self.table)
        self.pack(self.table, '<3Q', self.button_t, self.values, 2)
        self.pack(self.values + 32, '<I', 6)
        self.pack(self.values + 48, '<IIQ', 1, 0, self.declaring)
        glob = struct.unpack_from('<Q', self.data, self.skin_parent + 0xe8)[0]
        self.pack(self.declaring + 0xe8, '<Q', glob)
        code = bytes.fromhex('d030d0660148')
        body = bytes((1, 1, 1, 0, 1, len(code))) + code + b'\0\0'
        self.data[self.record:self.record + len(body)] = body
        runtime = struct.unpack_from('<Q', self.data, self.file + 0x130)[0]
        self.pack(runtime + 8, '<Q', self.record + len(body))
        field = module.FIELD.encode()
        record = self.source + 0x28 + 64
        self.data[record:record + 1 + len(field)] = bytes((len(field),)) + field
        self.pack(self.namespaces + 24, '<IIQQ', 3, 0, self.source + 0x28, 0)
        self.pack(self.ns_entries[1] + 32, '<Q', self.protected_ns)
        self.pack(self.name_cache + 8, '<Q', struct.unpack_from('<Q', self.data, self.rows)[0])
        self.io = SimpleNamespace(read=self.read, phase='button_parent_focus',
            limits=Limits(max_depth=32, max_nodes=200, max_children=256, max_trait_depth=16))
        self.packet = ControlOptionsPacket(self.io, self.module_base)
        self.current = self.packet.instance(self.button_s, int(self.button['owner_slot'], 0),
            expected=self.button, wanted_class=module.BUTTON)
        self.parent = self.packet.instance(self.menu_s, int(self.menu['owner_slot'], 0), expected=self.menu)
        self.on_read = None

    def gather(self, **kwargs):
        return module.read_button_parent_focus(self.packet, self.chain, self.current,
            expected_parent=self.parent, **kwargs)


class ButtonParentFocusTests(unittest.TestCase):
    def test_current_exact_interface_original_and_qname_parent_link(self):
        m = ButtonMemory(); r = m.gather()
        self.assertTrue(r['getter_field_representation_verified'])
        self.assertTrue(r['current_parent_reference_verified'])
        self.assertTrue(r['expected_parent_identity_verified'])
        self.assertTrue(r['all_helper_callback_dependencies_rechecked'])
        self.assertEqual(r['parent']['as3'], hex(m.menu_s))
        self.assertEqual(r['parent']['owner_slot'], hex(m.button_s + 0x110))
        self.assertEqual(r['independent_parent']['owner_slot'], m.menu['owner_slot'])
        method = r['original_methods']['methods'][0]
        self.assertEqual(method['selector'], module.SELECTOR)
        self.assertEqual(method['declaration']['class']['qualified_name'], 'core.components::UIComponent')
        self.assertTrue(method['original_body']['runtime_wordcode']['unmaterialized'])
        self.assertEqual(r['runtime_qname']['namespace']['address'], hex(m.protected_ns))
        self.assertEqual(r['state'], 'pending_caller_packet_validation')
        self.assertEqual(r['button_display_path_to_root'], [hex(m.button_d), hex(m.menu_d), hex(m.root)])
        self.assertEqual(len(r['metadata']['methods']), 1)
        for key in ('product_eligible', 'property_lookup_verified', 'input_delivery_verified',
                    'actual_getter_invoked', 'global_focus_verified', 'modal_order_verified',
                    'atomic_snapshot', 'aba_excluded', 'complete'):
            self.assertIs(r[key], False)
        for key in ('caller_interface_qname_identity_required', 'caller_uncached_recheck_required',
                    'caller_current_owner_recheck_required', 'caller_native_end_required',
                    'caller_coordinator_recheck_required', 'caller_pre_output_fresh_fence_required'):
            self.assertIs(r[key], True)
        json.dumps(r)

    def test_other_methods_are_not_dispatched_or_required(self):
        m = ButtonMemory()
        # Many different-length names need only owned length reads, never Value
        # interpretation. Their deliberately invalid method indices stay inert.
        rows = m.alloc(102 * 64)
        m.data[rows:rows+128] = m.data[m.rows:m.rows+128]
        for i in range(100):
            at = rows + (i+2)*64
            m.pack(at, '<Q', m.string('unrelatedLongMethodName' + str(i)))
            m.pack(at+16, '<Ii', (11 << 6) | 4, 999999)
            m.pack(at+24, '<Q', m.public_ns)
        m.pack(m.declaring + 0x38, '<2Q', rows, 102)
        m.pack(m.button_t + 0x28, '<Q', 102)
        m.pack(m.name_cache+8, '<Q', struct.unpack_from('<Q', m.data, rows)[0])
        r = m.gather()
        self.assertTrue(r['current_parent_reference_verified'])
        self.assertLess(r['read_count'], 2000)
        self.assertEqual(sum(g['own_count'] for g in r['metadata']['catalog']['containers']), 102)

    def test_getter_native_missing_or_unsupported_body_is_unknown_with_evidence(self):
        for mode in ('native', 'missing', 'body', 'unsupported_opcode', 'other_field'):
            m = ButtonMemory()
            if mode == 'native': m.pack(m.values+32, '<I', 5)
            if mode == 'missing': m.pack(m.rows+64+16, '<I', (13 << 6) | 4)
            if mode == 'body': m.data[m.record+1] = 2
            if mode == 'unsupported_opcode': m.data[m.code_address] = 0xff
            if mode == 'other_field': m.data[m.code_address+4] = 2
            with self.subTest(mode=mode):
                r = m.gather()
                self.assertEqual(r['state'], 'unknown')
                self.assertFalse(r['current_parent_reference_verified'])
                self.assertIsNone(r['parent'])
                self.assertTrue(r['all_helper_callback_dependencies_rechecked'])
                self.assertIn('metadata', r)

    def test_null_parent_is_unknown_not_previous_parent_fallback(self):
        m = ButtonMemory(); m.pack(m.button_s+0x110, '<Q', 0)
        r = m.gather()
        self.assertTrue(r['getter_field_representation_verified'])
        self.assertEqual(r['reason'], 'current_parent_reference_null')
        self.assertIsNone(r['parent']); self.assertFalse(r['expected_parent_identity_verified'])

    def test_kind14_current_getter_preserves_index_and_ignores_adjacent_setter(self):
        m = ButtonMemory(); m.pack(m.rows+64+16, '<I', (14 << 6) | 4)
        values = m.alloc(3*32)
        m.data[values:values+64] = m.data[m.values:m.values+64]
        m.data[values+64:values+96] = b'\xff'*32
        m.pack(m.table+8, '<2Q', values, 3); m.requests.clear()
        r = m.gather(); method = r['original_methods']['methods'][0]
        self.assertTrue(r['current_parent_reference_verified'])
        self.assertEqual(method['selector']['storage_kind'], 14)
        self.assertEqual(method['metadata_index'], 1)
        self.assertEqual(method['current_value_address'], hex(values+32))
        self.assertFalse(method['adjacent_setter_value_read'])
        self.assertFalse(any(a < values+96 and a+n > values+64 for a,n,*_ in m.requests))

    def test_kind14_with_12_duplicate_current_or_ancestor_stays_ambiguous(self):
        for derived in (False, True):
            m = ButtonMemory()
            if derived:
                duplicate = m.alloc(64)
                m.data[duplicate:duplicate+64] = m.data[m.rows+64:m.rows+128]
                m.pack(duplicate+16, '<I', (14 << 6) | 4)
                m.pack(m.button_t+0x38, '<2Q', duplicate, 1)
            else:
                rows = m.alloc(3*64)
                m.data[rows:rows+128] = m.data[m.rows:m.rows+128]
                m.data[rows+128:rows+192] = m.data[m.rows+64:m.rows+128]
                m.pack(rows+128+16, '<I', (14 << 6) | 4)
                m.pack(m.declaring+0x38, '<2Q', rows, 3)
                m.pack(m.button_t+0x28, '<Q', 3)
            with self.subTest(derived=derived), self.assertRaisesRegex(ValueError, 'interface_getter_ambiguous'):
                m.gather()

    def test_same_text_runtime_name_or_namespace_alias_is_rejected(self):
        for mode in ('name', 'namespace', 'kind', 'uri'):
            m = ButtonMemory()
            if mode == 'name': m.pack(m.name_cache+8, '<Q', m.string(module.FIELD))
            if mode == 'namespace': m.pack(m.ns_entries[1]+32, '<Q', m.namespace('', 3))
            if mode == 'kind': m.pack(m.protected_ns+0x28, '<Q', 0)
            if mode == 'uri': m.pack(m.protected_ns+0x38, '<Q', m.string('different'))
            with self.subTest(mode=mode), self.assertRaises(ValueError): m.gather()

    def test_duplicate_getter_or_field_is_not_arbitrarily_selected(self):
        for source in (0, 64):
            m = ButtonMemory(); rows = m.alloc(192)
            m.data[rows:rows+128] = m.data[m.rows:m.rows+128]
            m.data[rows+128:rows+192] = m.data[m.rows+source:m.rows+source+64]
            m.pack(m.declaring+0x38, '<2Q', rows, 3); m.pack(m.button_t+0x28, '<Q', 3)
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, 'ambiguous'): m.gather()

    def test_dispatch_owner_file_and_ancestor_are_current(self):
        for mode in ('file', 'declaring', 'backlink', 'index', 'chain'):
            m = ButtonMemory()
            if mode == 'file': m.pack(m.rows+64+40, '<Q', m.abc)
            if mode == 'declaring': m.pack(m.values+56, '<Q', m.skin_parent)
            if mode == 'backlink': m.pack(m.table, '<Q', m.declaring)
            if mode == 'index': m.pack(m.rows+64+20, '<I', 2)
            if mode == 'chain': m.pack(m.button_t+0x30, '<Q', m.button_t+0x28)
            with self.subTest(mode=mode), self.assertRaises(ValueError): m.gather()

    def test_fileless_row_current_script_override_has_separate_provenance(self):
        m = ButtonMemory(); m.pack(m.rows+64+40, '<Q', 0)
        r = m.gather()
        method = r['original_methods']['methods'][0]
        self.assertEqual(method['row_dispatch_relationship'], 'fileless_row_current_ancestor_kind6_dispatch')
        self.assertFalse(method['fileless_dispatch_evidence']['property_lookup_verified'])

    def test_owner_bridge_root_membership_and_independent_scope_change_reject(self):
        for mode in ('owner', 'traits', 'class', 'bridge', 'hidden', 'membership', 'root',
                     'script', 'parent_script', 'expected_owner', 'expected_item', 'self', 'tagged', 'weak'):
            m = ButtonMemory()
            if mode == 'owner': m.pack(int(m.button['owner_slot'],0), '<Q', 0)
            if mode == 'traits': m.pack(m.button_s+0x28, '<Q', m.declaring)
            if mode == 'class': m.pack(m.button_t+0xe0, '<Q', m.string('OtherButton'))
            if mode == 'bridge': m.pack(m.button_d+0x140+24, '<Q', m.menu_d)
            if mode == 'hidden': m.pack(m.menu_d+0x6a, '<H', 0)
            if mode == 'membership': m.set_children(m.menu_d, [])
            if mode == 'root': m.pack(m.stage+0x110, '<Q', m.menu_d)
            if mode == 'script': m.pack(m.button_d+0x20, '<Q', m.movie)
            if mode == 'parent_script': m.pack(m.menu_d+0x20, '<Q', m.movie)
            if mode == 'expected_owner': m.pack(int(m.menu['owner_slot'],0), '<Q', 0)
            if mode == 'expected_item': m.parent = dict(m.parent, display=m.button_d)
            if mode in ('self','tagged','weak'):
                m.pack(m.button_s+0x110, '<Q', m.button_s if mode == 'self' else m.menu_s | (2 if mode == 'tagged' else 1))
            with self.subTest(mode=mode), self.assertRaises((ValueError, NativeReadError)): m.gather()

    def test_cached_item_or_fields_do_not_replace_fresh_bytes(self):
        m = ButtonMemory(); m.packet.ensure_catalog(m.current['traits'], m.current['as3'])
        m.pack(m.rows+16, '<I', (6 << 6) | 4)
        with self.assertRaises(ValueError): m.gather()

    def test_last_read_change_and_late_deadline_reject(self):
        for mode in ('field', 'code', 'name_length'):
            m = ButtonMemory(); reads = {}
            address = {'field':m.button_s+0x110, 'code':m.code_address,
                'name_length':struct.unpack_from('<Q',m.data,m.rows)[0]+32}[mode]
            def changed(a, n, count):
                if a == address:
                    reads[a] = reads.get(a,0)+1
                    if reads[a] == 2: m.data[a] ^= 1
            m.on_read = changed
            with self.subTest(mode=mode), self.assertRaises((ValueError, NativeReadError)): m.gather()
        baseline = ButtonMemory().gather()['read_count']
        m = ButtonMemory(); original = m.io.read; clock, count = [0.], [0]
        def late(*args):
            result = original(*args); count[0] += 1
            if count[0] == baseline: clock[0] = 2.
            return result
        m.io.read = late
        with patch.object(module.time, 'monotonic', side_effect=lambda:clock[0]):
            with self.assertRaisesRegex(ValueError, 'deadline'): m.gather(max_seconds=1)

    def test_registration_uncached_phase_and_budgets_are_enforced(self):
        m = ButtonMemory()
        for key in module.IDENTITY:
            wrong = dict(m.current); wrong[key] += 8
            with self.subTest(key=key), self.assertRaises(ValueError):
                module.read_button_parent_focus(m.packet, m.chain, wrong)
        m.io.phase = 'discovery'
        with self.assertRaisesRegex(ValueError, 'uncached'): m.gather()
        m.io.phase = 'button_parent_focus'
        for kw in ({'max_reads':20}, {'max_reads':6001}, {'max_reads':True},
                   {'max_seconds':0}, {'max_seconds':float('nan')}, {'max_seconds':4}):
            with self.subTest(kw=kw), self.assertRaises(ValueError): m.gather(**kw)

    def test_old_completed_raw_without_required_current_bytes_stays_missing_evidence(self):
        from native.menu_watch_probe import SavedReads
        path = Path(__file__).resolve().parents[1] / 'runtime/sessions/20261104T020242Z-1254b521/internal/graphics-discard-dialog-owned-cancel-01'
        if not path.is_dir(): self.skipTest('local completed capture not distributed')
        summary = json.loads((path/'summary.json').read_text(encoding='utf-8'))
        raw = [json.loads(line) for line in (path/'reads.jsonl').read_text(encoding='utf-8').splitlines()]
        saved = SavedReads(raw, summary['game'], BUILD_ID)
        detail = summary['candidates'][0]['details']
        item, parent = detail['menu']['focused_button']['instance'], detail['menu']['menu']
        io = SimpleNamespace(read=lambda a,n,*_:saved.get(a,n), phase='button_parent_focus',
            limits=Limits(max_depth=32,max_nodes=200,max_children=256,max_trait_depth=16))
        packet = ControlOptionsPacket(io, int(summary['module_base'],0))
        current = packet.instance(int(item['as3'],0),int(item['owner_slot'],0),expected=item,wanted_class=module.BUTTON)
        scope = packet.instance(int(parent['as3'],0),int(parent['owner_slot'],0),expected=parent)
        with self.assertRaisesRegex(ValueError, 'source_required_bytes_missing'):
            module.read_button_parent_focus(packet, detail['input_route']['chain'], current, expected_parent=scope)

    def test_actual_kind14_unknown_packet_preserved_and_not_completed_with_missing_value(self):
        from native.menu_watch_probe import SavedReads
        path = Path(__file__).resolve().parents[1] / 'runtime/sessions/20261104T035612Z-6f9012bf/internal/graphics-discard-logical-parent-confirm-01'
        if not path.is_dir(): self.skipTest('local completed kind14 capture not distributed')
        summary = json.loads((path/'summary.json').read_text(encoding='utf-8'))
        detail = summary['candidates'][0]['details']
        prior = detail['focus_input_scope']['button_parent_relation']
        self.assertTrue(summary['complete'])
        self.assertEqual(prior['state'], 'unknown')
        self.assertEqual(prior['reason'], 'supported_interface_getter_missing')
        self.assertIsNone(prior['original_methods'])
        rows = prior['metadata']['interface_name_rows']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['storage_kind'], 14)
        self.assertEqual(rows[0]['offset_or_index'], 181)
        flags, index = struct.unpack_from('<Ii', bytes.fromhex(rows[0]['raw_hex']), 16)
        self.assertEqual((flags >> 6) & 31, 14)
        self.assertEqual(index, 181)
        raw = [json.loads(line) for line in (path/'reads.jsonl').read_text(encoding='utf-8').splitlines()]
        saved = SavedReads(raw, summary['game'], BUILD_ID)
        self.assertEqual(saved.get(int(rows[0]['row_address'],0),64).hex(),rows[0]['raw_hex'])
        io = SimpleNamespace(read=lambda a,n,*_:saved.get(a,n), phase='button_parent_focus',
            limits=Limits(max_depth=32,max_nodes=200,max_children=256,max_trait_depth=16))
        packet = ControlOptionsPacket(io,int(summary['module_base'],0))
        button,parent = prior['item'],detail['menu']['menu']
        current = packet.instance(int(button['as3'],0),int(button['owner_slot'],0),expected=button,wanted_class=module.BUTTON)
        scope = packet.instance(int(parent['as3'],0),int(parent['owner_slot'],0),expected=parent)
        with self.assertRaisesRegex(ValueError,'source_required_bytes_missing'):
            module.read_button_parent_focus(packet,detail['input_route']['chain'],current,expected_parent=scope)


if __name__ == '__main__':
    unittest.main()
