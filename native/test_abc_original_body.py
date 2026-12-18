"""Synthetic original-ABC boundaries; no process access or VM calls."""
import struct
import unittest
from copy import deepcopy
from unittest.mock import patch

from native.abc_original_body import BUILD_ID, OriginalABC, read_original_method_body, u30
from native.dialog_focus_original_abc import (read_dialog_original_focus, decode_focus_instructions,
                                            verify_focus_control_flow)
from native.test_dialog_focus_behavior import Memory as CurrentMetadataMemory


def enc(value):
    result = bytearray()
    while True:
        part, value = value & 0x7f, value >> 7
        result.append(part | (0x80 if value else 0))
        if not value:
            return bytes(result)


def code(first, second, returns_this):
    prefix = b"\xd0\x30\xd0\x66\x01\x66\x02"
    yes = b"\x5d\x03\x2c" + enc(first) + b"\x4f\x03\x01"
    no = b"\x5d\x03\x2c" + enc(second) + b"\x4f\x03\x01"
    ending = b"\xd0\x48" if returns_this else b"\x47"
    return prefix + b"\x12" + (len(yes) + 4).to_bytes(3, "little") + yes + b"\x10" + len(no).to_bytes(3, "little") + no + ending


class ABCMemory(CurrentMetadataMemory):
    def __init__(self):
        super().__init__()
        old_abc = self.abc
        self.abc = self.alloc(0x188)
        self.data[self.abc:self.abc + 0xb8] = self.data[old_abc:old_abc + 0xb8]
        self.pack(self.file + 0xa0, '<Q', self.abc)
        self.source = self.alloc(0x1028)
        self.pack(self.abc + 0x180, '<Q', self.source)
        self.pack(self.source + 0x18, '<I', 0x1000)
        self.pack(self.source + 0x28, '<HH', 16, 46)
        self.pack(self.abc + 0x20, '<HH', 16, 46)
        self.pack(self.abc + 0x10, '<I', 0x1000)
        self.original_bodies = self.alloc(16)
        self.pack(self.abc + 0x90, '<3Q', self.original_bodies, 2, 2)
        self.strings = self.alloc(8 * 8)
        self.pack(self.abc + 0x100, '<3Q', self.strings, 8, 8)
        for index, text in enumerate(('focus', 'focusDisabled', 'idle', 'disabled', '_data', 'selectable', 'gotoAndPlay'), 1):
            record = self.source + 0x28 + 0x100 + index * 40 + 1
            raw = text.encode()
            serialized = enc(len(raw)) + raw
            self.data[record:record + len(serialized)] = serialized
            self.pack(self.strings + index * 8, '<Q', record)
        self.multinames = self.alloc(16 * 4)
        self.pack(self.abc + 0x148, '<3Q', self.multinames, 4, 4)
        for index, string_id in ((1, 5), (2, 6), (3, 7)):
            self.pack(self.multinames + index * 16, '<4I', 1, 0xffffffff, string_id, 2)
        self.pack(self.multinames + 3 * 16 + 12, '<I', 0)
        self.namespaces = self.alloc(48)
        self.pack(self.abc + 0x118, '<3Q', self.namespaces, 2, 2)
        self.pack(self.namespaces + 24, '<IIQQ', 0, 0, self.source + 0x28, 0)
        self.vm, self.default_ns = self.alloc(0x1e0), self.alloc(64)
        self.pack(self.file + 0x28, '<Q', self.vm)
        self.pack(self.vm + 0x1d8, '<Q', self.default_ns)
        self.pack(self.default_ns, '<Q', self.base + 0x04ea78c0)
        self.pack(self.default_ns + 0x38, '<Q', self.text(''))
        parent = struct.unpack_from('<Q', self.data, self.t + 0x30)[0]
        inherited = struct.unpack_from('<Q', self.data, parent + 16)[0]
        self.goto_row = inherited
        self.pack(inherited + 24, '<Q', self.default_ns)
        self.pack(self.t + 0x90, '<I', 0x21)
        self.string_cache = self.alloc(8 * 8)
        self.pack(self.file + 0x58, '<3Q', self.string_cache, 8, 8)
        name_node = struct.unpack_from('<Q', self.data, inherited)[0]
        self.pack(self.string_cache + 7 * 8, '<Q', name_node)
        self.records, self.original_code = {}, {}
        for body_index, name, first, second, method_id in ((0, 'focusOn', 1, 2, 5), (1, 'focusOff', 3, 4, 6)):
            raw_code = code(first, second, name == 'focusOn')
            header = b''.join(enc(v) for v in (method_id, 2, 1, 0, 1, len(raw_code)))
            body = header + raw_code + b'\0\0'
            record = self.source + 0x28 + 0x500 + body_index * 0x100 + 3
            self.pack(self.original_bodies + body_index * 8, '<Q', record)
            self.data[record:record + len(body)] = body
            self.pack(self.bodies + body_index * 80, '<I', 0)
            self.pack(self.bodies + body_index * 80 + 8, '<Q', record + len(body))
            self.pack(self.bodies + body_index * 80 + 56, '<3Q', 0, 0, 0)
            self.records[name], self.original_code[name] = record, (record + len(header), raw_code)

    def view(self, **options):
        return OriginalABC(self.read, build_id=BUILD_ID, module_base=self.base,
                           abc_file=self.file, file_owner_slot=self.ct + 0x100, **options)

    def verify_original(self, **options):
        return read_dialog_original_focus(self.read, build_id=BUILD_ID, module_base=self.base,
            as3=self.s, as3_owner_slot=self.slot, expected_display=self.d, **options)


class OriginalABCTests(unittest.TestCase):
    def test_original_body_available_with_both_wordcodes_unmaterialized(self):
        m = ABCMemory()
        result = m.verify_original()
        self.assertTrue(result['behavior_mapping_verified'])
        self.assertFalse(result['product_eligible'])
        self.assertIsNone(result['current_focus'])
        for name, strings in (('focusOn', ['focus', 'focusDisabled']), ('focusOff', ['idle', 'disabled'])):
            method = result['methods'][name]
            self.assertTrue(method['runtime_wordcode']['unmaterialized'])
            self.assertTrue(method['original_runtime_cursor_verified'])
            self.assertEqual([i['string']['text'] for i in method['instructions'] if i['name'] == 'pushstring'], strings)
        self.assertTrue(result['caller_uncached_recheck_required'])
        self.assertTrue(result['caller_packet_end_required'])
        self.assertTrue(result['goto_namespace']['exact_default_pointer_match'])
        self.assertTrue(result['goto_namespace']['lookup_semantics_verified'])
        self.assertTrue(result['goto_namespace']['exact_name_node_match'])

    def test_generic_method_reader_needs_no_dialog_specific_metadata(self):
        m = ABCMemory()
        result = read_original_method_body(m.read, build_id=BUILD_ID, module_base=m.base,
            abc_file=m.file, file_owner_slot=m.ct + 0x100, method_id=6)
        self.assertEqual(result['method']['header']['method_id'], 6)
        self.assertFalse(result['product_eligible'])

    def test_large_body_cardinality_reads_only_selected_pointer_and_runtime_record(self):
        for count in (4748, 4750, 8192):
            m = ABCMemory()
            m.data.extend(bytearray(0x200000))
            original, runtime = m.alloc(count * 8), m.alloc(count * 80)
            chosen = count - 1
            m.pack(m.abc + 0x90, '<3Q', original, count, count)
            m.pack(m.file + 0x130, '<3Q', runtime, count, count)
            m.pack(m.mapping + 6 * 4, '<I', chosen)
            m.pack(original + chosen * 8, '<Q', m.records['focusOff'])
            m.data[runtime + chosen * 80:runtime + (chosen + 1) * 80] = m.data[m.bodies + 80:m.bodies + 160]
            result = m.view().method(6)
            with self.subTest(count=count):
                self.assertEqual(result['body_index'], chosen)
                self.assertEqual(result['body_count'], count)
                self.assertEqual(result['code_hex'], m.original_code['focusOff'][1].hex())
                self.assertEqual([(address, size) for address, size, _, owner, _ in m.calls if owner == original],
                                 [(original + chosen * 8, 8)])
                self.assertEqual([(address, size) for address, size, _, owner, _ in m.calls if owner == runtime],
                                 [(runtime + chosen * 80, 80)])

    def test_body_table_count_or_capacity_above_8192_is_rejected(self):
        for kind, values in (('original', (8193, 8193)), ('original', (2, 8193)),
                             ('runtime', (8193, 8193)), ('runtime', (2, 8193))):
            m = ABCMemory()
            address = m.abc + 0x98 if kind == 'original' else m.file + 0x138
            m.pack(address, '<2Q', *values)
            with self.subTest(kind=kind, values=values), self.assertRaisesRegex(ValueError, 'array_bounds_invalid'):
                m.view().method(6)

    def test_canonical_varints_and_overflow(self):
        for value in (0, 1, 127, 128, 0x3fffffff):
            self.assertEqual(u30(enc(value)), (value, len(enc(value))))
        for raw in (b'', b'\x80', b'\x80\0', b'\xff\xff\xff\xff\x04', b'\x80'*5):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                u30(raw)

    def test_owner_change_type_version_and_source_length_fail(self):
        modifications = [(lambda m: m.file, '<Q', 1),
            (lambda m: m.abc + 0x20, '<I', 0),
            (lambda m: m.source + 0x18, '<I', 0),
            (lambda m: m.abc + 0x10, '<I', 2048),
            (lambda m: m.ct + 0x100, '<Q', 1)]
        for location, fmt, value in modifications:
            m = ABCMemory()
            m.pack(location(m), fmt, value)
            with self.assertRaises(ValueError):
                m.view()

    def test_original_record_bounds_method_id_and_runtime_cursor(self):
        for change in ('outside', 'method', 'cursor', 'count', 'mapping'):
            m = ABCMemory()
            if change == 'outside':
                m.pack(m.original_bodies + 8, '<Q', m.source + 0x1028)
            elif change == 'method':
                m.data[m.records['focusOff']] = 5
            elif change == 'cursor':
                m.pack(m.bodies + 80 + 8, '<Q', 0)
            elif change == 'count':
                m.pack(m.file + 0x138, '<Q', 1)
            else:
                m.pack(m.mapping + 6 * 4, '<I', 2)
            with self.subTest(change=change), self.assertRaises(ValueError):
                m.view().method(6)

    def test_code_size_and_unsupported_traits_fail(self):
        m = ABCMemory()
        with self.assertRaisesRegex(ValueError, 'header_bounds'):
            m.view().method(6, max_code_bytes=4)
        m = ABCMemory()
        end = struct.unpack_from('<Q', m.data, m.bodies + 80 + 8)[0]
        m.data[end - 1] = 1
        with self.assertRaisesRegex(ValueError, 'traits_unsupported'):
            m.view().method(6)

    def test_string_table_owner_and_range_not_runtime_cache(self):
        m = ABCMemory()
        self.assertEqual(m.view().string(4)['text'], 'disabled')
        m.pack(m.strings + 4 * 8, '<Q', m.source - 1)
        with self.assertRaisesRegex(ValueError, 'outside'):
            m.view().string(4)

    def test_branch_middle_truncation_and_unknown_opcode_rejected(self):
        for raw in (b'\x10\xff\xff\xff\x47', b'\x12\0', b'\x2c\x80', b'\xff', b'\x65'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                decode_focus_instructions(raw)

    def test_observed_overlap_conflict_and_late_deadline(self):
        m = ABCMemory()
        view = m.view()
        location = m.abc + 0x20
        m.data[location] ^= 1
        with self.assertRaisesRegex(ValueError, 'observed_bytes_changed'):
            view.read(location, 1, m.file + 0xa0, m.abc, 0x188)
        m = ABCMemory()
        ticks = [0.0]
        def late(*args):
            raw = m.read(*args)
            ticks[0] = 4.0
            return raw
        with patch('native.abc_original_body.time.monotonic', side_effect=lambda: ticks[0]):
            with self.assertRaisesRegex(ValueError, 'time_limit_exceeded'):
                OriginalABC(late, build_id=BUILD_ID, module_base=m.base, abc_file=m.file,
                            file_owner_slot=m.ct + 0x100)

    def test_read_budget_short_read_and_invalid_limits(self):
        m = ABCMemory()
        with self.assertRaisesRegex(ValueError, 'read_limit'):
            m.view(max_reads=1)
        for value in (float('nan'), 0, True, 4):
            with self.assertRaisesRegex(ValueError, 'time_limit'):
                m.view(max_seconds=value)
        with self.assertRaisesRegex(ValueError, 'short_or_nonbytes'):
            OriginalABC(lambda *args: b'', build_id=BUILD_ID, module_base=m.base,
                        abc_file=m.file, file_owner_slot=m.ct + 0x100)

    def test_current_class_method_binding_alias_and_native_target_remain_required(self):
        for change in ('class', 'alias', 'goto'):
            m = ABCMemory()
            if change == 'class':
                m.pack(m.t + 0xe0, '<Q', m.text('OtherButton'))
            elif change == 'alias':
                m.pack(m.rows + 3 * 64 + 20, '<i', 4)
            else:
                m.pack(m.values + 32 + 16, '<Q', 1)
            with self.subTest(change=change), self.assertRaises(ValueError):
                m.verify_original()

    def test_namespace_current_qname_original_bounds_and_exact_runtime_owner(self):
        for change in ('kind', 'uri', 'out_of_source', 'different_namespace', 'runtime_kind', 'node_length'):
            m = ABCMemory()
            if change == 'kind':
                m.pack(m.namespaces + 24, '<I', 2)
            elif change == 'uri':
                m.pack(m.namespaces + 24 + 16, '<Q', 1)
            elif change == 'out_of_source':
                m.pack(m.namespaces + 24 + 8, '<2Q', m.source - 1, 1)
            elif change == 'different_namespace':
                m.pack(m.goto_row + 24, '<Q', m.default_ns + 8)
            elif change == 'runtime_kind':
                m.data[m.default_ns + 0x28] = 2
            else:
                node = struct.unpack_from('<Q', m.data, m.default_ns + 0x38)[0]
                m.pack(node + 32, '<I', 129)
            with self.subTest(change=change), self.assertRaises(ValueError):
                m.verify_original()

    def test_exact_cfg_rejects_wrong_scope_branch_target_arity_literal_and_exceptions(self):
        original = ABCMemory().verify_original()['methods']['focusOn']
        for change in ('scope', 'branch', 'jump', 'target', 'arity', 'literal', 'extra', 'exceptions', 'header'):
            m = deepcopy(original)
            ins = m['instructions']
            if change == 'scope':
                ins[0]['name'] = 'pushnull'
            elif change == 'branch':
                ins[5]['target'] = ins[11]['offset']
            elif change == 'jump':
                ins[9]['target'] = ins[12]['offset']
            elif change == 'target':
                ins[10]['operands'] = [2]
            elif change == 'arity':
                ins[12]['operands'] = [3, 2]
            elif change == 'literal':
                ins[11]['string']['text'] = 'focusExtra'
            elif change == 'extra':
                ins.insert(6, {'name': 'nop'})
            elif change == 'exceptions':
                m['exceptions'] = [{'from': 0, 'to': 1, 'target': 0, 'type': 0, 'name': 0}]
            else:
                m['header']['max_scope_depth'] = 2
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify_focus_control_flow('focusOn', m, 3)

    def test_native_qname_uses_exact_current_name_node_and_non_special_traits(self):
        for change in ('null_cache', 'other_node_same_text', 'special_traits', 'name_bytes'):
            m = ABCMemory()
            if change == 'null_cache':
                m.pack(m.string_cache + 56, '<Q', 0)
            elif change == 'other_node_same_text':
                m.pack(m.string_cache + 56, '<Q', m.text('gotoAndPlay'))
            elif change == 'special_traits':
                m.pack(m.t + 0x90, '<I', 0x17)
            else:
                node = struct.unpack_from('<Q', m.data, m.string_cache + 56)[0]
                address = struct.unpack_from('<Q', m.data, node)[0]
                m.data[address] = ord('G')
            with self.subTest(change=change), self.assertRaises(ValueError):
                m.verify_original()


if __name__ == '__main__':
    unittest.main()
