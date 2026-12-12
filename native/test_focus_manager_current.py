"""Invented byte layouts and closed artifacts only; no process or VM APIs."""
import json
from pathlib import Path
import struct
import unittest
from unittest.mock import patch

from native.as3_catalog import BUILD_ID
from native.focus_manager_current import read_focus_manager_current, CurrentReader
from native.test_focus_manager_static import Memory as StaticMemory


class Memory(StaticMemory):
    def __init__(self):
        super().__init__()
        self.instance = self.alloc(4096)
        self.make_row(self.rows, self.instance_name, self.public_ns, 3, 0x58, self.file)
        self.pack(self.rows + 32, '<Q', self.target)
        self.pack(self.cls + 0x58, '<Q', self.instance)
        self.pack(self.instance, '<Q', self.base + 0x04eb8890)
        self.pack(self.instance + 0x28, '<Q', self.it)
        self.native_parent = self.alloc(0x88)
        self.pack(self.native_parent, '<Q', self.base + 0x04eb8960)
        self.pack(self.native_parent + 0x80, '<I', 0x80)
        self.pack(self.it + 0xb0, '<Q', self.native_parent)
        self.current_rows = self.alloc(5 * 64)
        self.pack(self.it + 0x28, '<4Q', 0, 0, self.current_rows, 4)
        self.private_ns = self.namespace(self.text('fixture.private', 37))
        self.focus_offset = 0x188
        self.make_row(self.current_rows, self.text('_currentFocus', 19), self.private_ns,
                      3, self.focus_offset, self.file)
        self.method_indices, self.method_ids = (5, 2, 7), (17, 4, 11)
        for i, (name, index) in enumerate(zip(('getFocus', 'setFocus', 'bubbleInputThroughFocusChain'),
                                             self.method_indices), 1):
            self.make_row(self.current_rows + i * 64, self.text(name, 20 + i), self.public_ns,
                          11, index, self.file)
        self.method_table, self.method_values = self.alloc(24), self.alloc(9 * 32)
        self.pack(self.it + 0xb8, '<Q', self.method_table)
        self.pack(self.method_table, '<3Q', self.it, self.method_values, 9)
        for index, method_id in zip(self.method_indices, self.method_ids):
            self.pack(self.method_values + 32 * index, '<I', 6)
            self.pack(self.method_values + 32 * index + 16, '<IIQ', method_id, 0x12345678, self.it)
        self.source = self.alloc(0x828)
        self.pack(self.abc + 0x180, '<Q', self.source)
        self.pack(self.source + 0x18, '<I', 0x800)
        self.pack(self.source + 0x28, '<HH', 16, 46)
        self.pack(self.abc + 0x10, '<I', 0x800)
        self.bodies, self.mapping, self.runtime = self.alloc(24), self.alloc(18 * 4), self.alloc(3 * 80)
        self.pack(self.abc + 0x90, '<3Q', self.bodies, 3, 3)
        self.pack(self.abc + 0xa8, '<2Q', self.mapping, 18)
        self.pack(self.file + 0x130, '<3Q', self.runtime, 3, 3)
        for i in range(18): self.pack(self.mapping + i * 4, '<I', 0xffffffff)
        # These original bodies are deliberately invented, not game expectations.
        self.codes = [bytes.fromhex('d030d0660148'), bytes.fromhex('d030d0d1610147'), bytes.fromhex('d030d148')]
        for i, (mid, code) in enumerate(zip(self.method_ids, self.codes)):
            self.install_body(i, mid, code)
        string_table = self.alloc(16)
        self.pack(self.abc + 0x100, '<3Q', string_table, 2, 2)
        self.string_record = self.source + 0x420
        text = b'_currentFocus'
        self.data[self.string_record:self.string_record + len(text) + 1] = bytes([len(text)]) + text
        self.pack(string_table + 8, '<Q', self.string_record)
        self.pack(self.pool + 16, '<4I', 1, 0xffffffff, 1, 0)
        self.original_namespaces = self.alloc(48)
        self.pack(self.abc + 0x118, '<3Q', self.original_namespaces, 2, 2)
        uri = b'fixture.private'
        self.data[self.source + 0x480:self.source + 0x480 + len(uri)] = uri
        self.pack(self.original_namespaces + 24, '<II2Q', 5, 0, self.source + 0x480, len(uri))
        self.root, self.root_s, self.root_t = self.display_object('FixtureRoot')
        self.focus_d, self.focus_s, self.focus_t = self.display_object('fixture::ChosenControl')
        self.root_slot = self.alloc(8)
        self.pack(self.root_slot, '<Q', self.root)
        self.children = self.alloc(16)
        self.pack(self.root + 0xd8, '<2Q', self.children, 1)
        self.pack(self.children, '<Q', self.focus_d)
        self.pack(self.focus_d + 0x38, '<Q', self.root)
        self.pack(self.instance + self.focus_offset, '<Q', self.focus_s)

    def install_body(self, i, mid, code):
        record = self.source + 0x80 + i * 0x100
        raw = bytes([mid, 3, 2, 0, 1, len(code)]) + code + bytes([0, 0])
        self.data[record:record + len(raw)] = raw
        self.pack(self.bodies + 8 * i, '<Q', record)
        self.pack(self.mapping + 4 * mid, '<I', i)
        self.pack(self.runtime + 80 * i + 8, '<Q', record + len(raw))

    def display_object(self, qualified):
        d, s, t = self.alloc(0x500), self.alloc(0x100), self.alloc(0xf0)
        namespace, _, name = qualified.rpartition('::')
        ns = self.namespace(self.text(namespace, 3))
        self.pack(t, '<Q', self.base + 0x04eaa570)
        self.pack(t + 0xd8, '<2Q', ns, self.text(name, 5))
        self.pack(s, '<Q', self.base + 0x04ec3fc0)
        self.pack(s + 0x28, '<Q', t)
        self.pack(s + 0x88, '<Q', d)
        self.pack(d, '<Q', self.base + 0x04e9d4c8)
        self.pack(d + 0x6a, '<HBB', 0x4000, 0, 0x50)
        self.pack(d + 0x140, '<4Q', self.base + 0x04ea15a0, 0, s, d)
        return d, s, t

    def current(self, **kwargs):
        return read_focus_manager_current(self.read, build_id=BUILD_ID, module_base=self.base,
            abc_file=self.file, file_owner_slot=self.slot, method=self.method,
            root=self.root, root_owner_slot=self.root_slot, root_class='FixtureRoot', **kwargs)


class CurrentTests(unittest.TestCase):
    def test_real_bytes_join_current_metadata_reference_bridge_and_root(self):
        m = Memory()
        r = m.current()
        self.assertEqual(r['state'], 'current_named_reference_with_display_root_membership')
        self.assertEqual(r['current_focus']['as3'], hex(m.focus_s))
        self.assertEqual(r['current_focus']['class']['qualified_name'], 'fixture::ChosenControl')
        self.assertEqual(r['reference']['address'], hex(m.instance + 0x188))
        self.assertEqual([node['address'] for node in r['current_focus']['parent_path']],
                         [hex(m.focus_d), hex(m.root)])
        for i, name in enumerate(('getFocus', 'setFocus', 'bubbleInputThroughFocusChain')):
            self.assertEqual(r['methods'][name]['method_id'], m.method_ids[i])
            self.assertEqual(r['methods'][name]['original_body']['code_hex'], m.codes[i].hex())
            self.assertFalse(r['methods'][name]['executed'])
        self.assertEqual(r['methods']['getFocus']['instruction_symbols']['instructions'][3]['multiname']['string']['text'], '_currentFocus')
        self.assertEqual(r['methods']['currentFocus']['state'], 'absent_in_complete_current_catalog')
        for flag in ('product_eligible', 'current_input_target_verified', 'global_uniqueness_verified',
                     'global_focus_verified', 'atomic_snapshot', 'aba_excluded'):
            self.assertFalse(r[flag])
        self.assertFalse(r['current_focus']['focus_method_return_verified'])

    def test_null_never_uses_previous_target_and_does_not_read_it(self):
        m = Memory()
        m.pack(m.instance + m.focus_offset, '<Q', 0)
        reads, original = [], m.read
        def read(*args):
            reads.append(args[0]); return original(*args)
        m.read = read
        r = m.current()
        self.assertEqual(r['state'], 'current_focus_null')
        self.assertIsNone(r['current_focus'])
        self.assertNotIn(m.focus_s, reads)

    def test_tagged_weak_unaligned_and_noncanonical_references_rejected_unmasked(self):
        for target in (1, 2, 3, 4, (1 << 47)):
            m = Memory()
            m.pack(m.instance + m.focus_offset, '<Q', m.focus_s | target if target < 8 else target)
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, 'current_focus_strong_reference'):
                m.current()

    def test_storage_method_ambiguity_namespace_and_file_fail_closed(self):
        for failure in ('kind', 'missing', 'duplicate', 'namespace', 'rowfile', 'methodkind'):
            m = Memory()
            if failure == 'kind': m.pack(m.current_rows + 16, '<I', 4 << 6)
            elif failure == 'missing': m.pack(m.current_rows + 64, '<Q', m.text('other', 1))
            elif failure == 'duplicate':
                m.pack(m.it + 0x40, '<Q', 5)
                m.data[m.current_rows + 256:m.current_rows + 320] = m.data[m.current_rows + 64:m.current_rows + 128]
            elif failure == 'namespace': m.pack(m.current_rows + 64 + 24, '<Q', m.private_ns)
            elif failure == 'rowfile': m.pack(m.current_rows + 64 + 40, '<Q', m.file + 8)
            else: m.pack(m.current_rows + 64 + 16, '<I', 12 << 6)
            with self.subTest(failure=failure), self.assertRaises(ValueError): m.current()

    def test_current_table_declaring_global_file_and_original_body_must_agree(self):
        for failure in ('count', 'backlink', 'weakvalue', 'declaring', 'global', 'file', 'methodid', 'cursor'):
            m = Memory()
            value = m.method_values + m.method_indices[0] * 32
            if failure == 'count': m.pack(m.method_table + 16, '<Q', 2049)
            elif failure == 'backlink': m.pack(m.method_table, '<Q', m.it + 8)
            elif failure == 'weakvalue': m.pack(value, '<I', 0x206)
            elif failure == 'declaring': m.pack(value + 24, '<Q', m.it + 8)
            elif failure == 'global': m.pack(m.global_object, '<Q', m.base + 0x04df8910)
            elif failure == 'file': m.pack(m.gt + 0x100, '<Q', m.file + 8)
            elif failure == 'methodid': m.pack(value + 16, '<I', 10)
            else: m.pack(m.runtime + 8, '<Q', m.source + 0x80)
            with self.subTest(failure=failure), self.assertRaises(ValueError): m.current()

    def test_unknown_opcode_preserves_verified_body_without_inventing_symbols(self):
        m = Memory()
        m.install_body(2, m.method_ids[2], bytes([0xff, 0x47]))
        r = m.current()['methods']['bubbleInputThroughFocusChain']
        self.assertEqual(r['state'], 'original_body_only_symbols_unsupported')
        self.assertEqual(r['original_body']['code_hex'], 'ff47')
        self.assertFalse(r['instruction_symbols']['property_lookup_verified'])

    def test_display_type_bridge_traits_parent_membership_visibility_and_cycle_reject(self):
        for failure in ('type', 'trait', 'bridge', 'display', 'parent', 'membership', 'hidden', 'cycle'):
            m = Memory()
            if failure == 'type': m.pack(m.focus_s, '<Q', m.base + 0x04df8910)
            elif failure == 'trait': m.pack(m.focus_t, '<Q', m.base + 0x04dfc128)
            elif failure == 'bridge': m.pack(m.focus_d + 0x150, '<Q', m.root_s)
            elif failure == 'display': m.pack(m.focus_s + 0x88, '<Q', m.root)
            elif failure == 'parent': m.pack(m.focus_d + 0x38, '<Q', 0)
            elif failure == 'membership': m.pack(m.children, '<Q', m.root)
            elif failure == 'hidden': m.pack(m.root + 0x6a, '<H', 0)
            else: m.pack(m.focus_d + 0x38, '<Q', m.focus_d)
            with self.subTest(failure=failure), self.assertRaises(ValueError): m.current()

    def test_reference_method_row_and_original_code_mutation_fail_end_recheck(self):
        for target in ('reference', 'method', 'code'):
            m = Memory()
            address = {'reference': m.instance + m.focus_offset, 'method': m.current_rows + 64,
                       'code': m.source + 0x80 + 6}[target]
            original, counts = m.read, [0]
            def read(a, n, *rest):
                if a <= address < a + n:
                    counts[0] += 1
                    if counts[0] > (3 if target == 'reference' else 1):
                        m.data[address] ^= 8
                return original(a, n, *rest)
            m.read = read
            with self.subTest(target=target), self.assertRaises(ValueError): m.current()

    def test_budget_short_read_deadline_and_build_validation(self):
        m = Memory()
        with self.assertRaisesRegex(ValueError, 'read_limit'): m.current(max_reads=10)
        with self.assertRaisesRegex(ValueError, 'time_limit'): m.current(max_seconds=float('nan'))
        with self.assertRaisesRegex(ValueError, 'read_limit'): m.current(max_reads=6001)
        io = CurrentReader(lambda *args: b'1234567', m.base, 50, 1)
        with self.assertRaisesRegex(ValueError, 'short_read'): io.read(0x1000, 8, 0x2000, 0x1000, 8)
        io = CurrentReader(lambda *args: bytes(8), m.base, 50, 1)
        with patch('native.focus_manager_domain.time.monotonic', return_value=io.started + 1):
            with self.assertRaisesRegex(ValueError, 'deadline'): io.read(0x1000, 8, 0x2000, 0x1000, 8)
        with self.assertRaisesRegex(ValueError, 'unsupported_build'):
            read_focus_manager_current(m.read, build_id='other', module_base=m.base,
                abc_file=m.file, file_owner_slot=m.slot, method=m.method,
                root=m.root, root_owner_slot=m.root_slot, root_class='FixtureRoot')

    def test_closed_static_packets_do_not_supply_unread_current_target_or_methods(self):
        from native.menu_watch_probe import SavedReads
        root = Path(__file__).resolve().parents[1] / 'runtime/sessions/20261103T235244Z-ada48247/internal'
        seen = 0
        for name in ('home-focus-static-03', 'general-controls-focus-static-01'):
            directory = root / name
            if not directory.is_dir(): continue
            summary = json.loads((directory / 'summary.json').read_text(encoding='utf-8'))
            rows = [json.loads(line) for line in (directory / 'reads.jsonl').read_text().splitlines() if line]
            saved = SavedReads(rows, summary['game'], BUILD_ID)
            method = summary['callback_registry']['methods']['OnInputButton']['callbacks'][0]['target']['method']
            with self.subTest(capture=name), self.assertRaisesRegex(ValueError, 'source_required_bytes_missing'):
                read_focus_manager_current(lambda a,n,*_: saved.get(a,n), build_id=BUILD_ID,
                    module_base=int(summary['module_base'],0), abc_file=int(method['abc_file'],0),
                    file_owner_slot=int(method['abc_file_owner_slot'],0), method=method,
                    root=int(summary['chain']['root'],0), root_owner_slot=int(summary['chain']['root_owner_slot'],0),
                    root_class='MainMenuApp' if name.startswith('home') else 'OptionScreen2App')
            seen += 1
        if not seen: self.skipTest('closed local artifacts not distributed')


if __name__ == '__main__':
    unittest.main()
