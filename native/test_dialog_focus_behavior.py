"""Pure current-owner fixtures for Dialog focus behavior. No process access."""
import struct
import unittest
from unittest.mock import patch

from native.dialog_focus_behavior import (
    BUILD_ID, GOTO_AND_PLAY_DESCRIPTOR_RVA, VT, read_dialog_focus_behavior,
)


class Memory:
    def __init__(self):
        self.data = bytearray(0x80000)
        self.cursor = 0x10000
        self.calls = []
        self.base = 0x140000000
        self.slot = self.alloc(8)
        self.s, self.d, self.t = self.alloc(0x100), self.alloc(0x120), self.alloc(0x100)
        self.c, self.ct, self.file, self.abc = (self.alloc(n) for n in (0x30, 0x108, 0x148, 0xb8))
        self.v, self.values, self.mapping, self.bodies = (self.alloc(n) for n in (24, 6 * 32, 8 * 4, 2 * 80))
        self.public, self.interface = self.alloc(8), self.alloc(8)
        self.pack(self.slot, '<Q', self.s)
        for address, kind in ((self.s, 'instance'), (self.d, 'display'), (self.t, 'traits'),
                              (self.c, 'class'), (self.ct, 'class_traits'), (self.file, 'file'), (self.abc, 'abc')):
            self.pack(address, '<Q', self.base + VT[kind])
        self.pack(self.s + 0x28, '<Q', self.t)
        self.pack(self.s + 0x88, '<Q', self.d)
        namespace = self.alloc(0x40)
        self.pack(namespace + 0x38, '<Q', self.text('components'))
        self.class_node = self.text('DialogButton')
        self.pack(self.t + 0xd8, '<3Q', namespace, self.class_node, self.c)
        self.pack(self.c + 0x28, '<Q', self.ct)
        self.pack(self.ct + 0x100, '<Q', self.file)
        self.pack(self.file + 0xa0, '<Q', self.abc)
        self.pack(self.abc + 0xa8, '<2Q', self.mapping, 8)
        self.pack(self.file + 0x130, '<3Q', self.bodies, 2, 3)
        self.pack(self.mapping + 5 * 4, '<2I', 0, 1)
        self.pack(self.t + 0xb8, '<Q', self.v)
        self.pack(self.v, '<3Q', self.t, self.values, 6)
        self.pack(self.values + 32, '<I', 5)
        self.pack(self.values + 32 + 16, '<Q', self.base + GOTO_AND_PLAY_DESCRIPTOR_RVA)
        for index, method_id in ((3, 5), (4, 6)):
            self.pack(self.values + 32 * index, '<I', 6)
            self.pack(self.values + 32 * index + 16, '<IIQ', method_id, 0xffffffff, self.t)

        self.rows, parent, inherited = self.alloc(5 * 64), self.alloc(32), self.alloc(2 * 64)
        self.pack(self.t + 0x28, '<4Q', 2, parent, self.rows, 5)
        self.pack(parent, '<4Q', 0, 0, inherited, 2)
        self.make_row(inherited, 'gotoAndPlay', 11, 1, self.public, 0)
        self.make_row(inherited + 64, 'stop', 11, 2, self.public, 0)
        for i, name, kind, index, ns, file in (
                (0, 'focusOn', 11, 3, self.public, self.file),
                (1, 'focusOff', 11, 4, self.public, self.file),
                (2, '_data', 2, 0xe0, self.public, 0),
                (3, 'focusOn', 11, 3, self.interface, self.file),
                (4, 'focusOff', 11, 4, self.interface, self.file)):
            self.make_row(self.rows + 64 * i, name, kind, index, ns, file)
        self.codes, self.nodes = {}, {}
        for body_index, name, first, second in ((0, 'focusOn', 'focus', 'focusDisabled'),
                                                (1, 'focusOff', 'idle', 'disabled')):
            first_node, second_node = self.text(first), self.text(second)
            words = [0xd0, 0x30, 0xd0, 0xb6, 5, 0x66, 0x38e, 0, 0, 0, 0,
                0x12, 12, 0x65, 0, 0x2c, first_node, 0x20, 0x43, 1, 2, 1, 0x29,
                0x10, 10, 0x65, 0, 0x2c, second_node, 0x20, 0x43, 1, 2, 1, 0x29]
            words += [0xd0, 0x48] if name == 'focusOn' else [0x47]
            code = self.alloc(len(words) * 8)
            self.pack(code, '<' + 'Q' * len(words), *words)
            self.pack(self.bodies + 80 * body_index + 56, '<3Q', code, len(words), 44)
            self.codes[name], self.nodes[name] = code, (first_node, second_node)

    def alloc(self, size):
        result = self.cursor
        self.cursor += (size + 15) & ~15
        return result

    def pack(self, address, fmt, *values):
        struct.pack_into(fmt, self.data, address, *values)

    def text(self, value):
        node, encoded = self.alloc(40), value.encode('utf-8')
        # A text byte buffer does not need pointer alignment.
        address = self.alloc(len(encoded) + 1) + 1
        self.pack(node, '<Q', address)
        self.pack(node + 32, '<I', len(encoded))
        self.data[address:address + len(encoded)] = encoded
        return node

    def make_row(self, address, name, kind, index, namespace, file):
        self.pack(address, '<QqIiQ', self.text(name), -1, kind << 6, index, namespace)
        self.pack(address + 40, '<Q', file)

    def read(self, address, size, slot, owner, span):
        self.calls.append((address, size, slot, owner, span))
        if struct.unpack_from('<Q', self.data, slot)[0] != owner:
            raise ValueError('fixture_owner_changed')
        if not owner <= address < address + size <= owner + span:
            raise AssertionError('fixture_range_invalid')
        return bytes(self.data[address:address + size])

    def verify(self, **options):
        args = dict(build_id=BUILD_ID, module_base=self.base, as3=self.s,
                    as3_owner_slot=self.slot, expected_display=self.d)
        args.update(options)
        return read_dialog_focus_behavior(self.read, **args)


class DialogFocusBehaviorTests(unittest.TestCase):
    def test_optional_predicate_receives_current_file_owner_and_data_binding(self):
        m = Memory()
        m.pack(m.rows + 2 * 64 + 20, '<i', 0x120)
        def name_proof(read, *, build_id, module_base, abc_file, file_owner_slot):
            self.assertEqual((abc_file, file_owner_slot), (m.file, m.ct + 0x100))
            self.assertEqual(struct.unpack('<Q', read(abc_file, 8, file_owner_slot, abc_file, 8))[0],
                             m.base + VT['file'])
            return {'property_name': 'selectable', 'name_node': '0x2000',
                    'name_owner_slot': '0x3000', 'product_eligible': False}
        with patch('native.dialog_predicate_name.read_dialog_predicate_name', side_effect=name_proof):
            r = m.verify(include_predicate=True)
        self.assertEqual(r['data_binding']['offset'], 0x120)
        self.assertEqual(r['methods']['focusOn']['predicate_property_meaning'], 'selectable')
        self.assertEqual(r['methods']['focusOff']['predicate_property_meaning'], 'selectable')
        self.assertFalse(r['product_eligible'])

    def test_unverified_predicate_and_nonboolean_option_return_no_behavior(self):
        with patch('native.dialog_predicate_name.read_dialog_predicate_name',
                   side_effect=ValueError('fixture_namespace_changed')):
            with self.assertRaisesRegex(ValueError, 'fixture_namespace_changed'):
                Memory().verify(include_predicate=True)
        with self.assertRaisesRegex(ValueError, 'predicate_option_not_boolean'):
            Memory().verify(include_predicate=1)

    def test_current_methods_and_namespace_aliases_prove_only_behavior_mapping(self):
        m = Memory()
        result = m.verify()
        self.assertEqual(result['methods']['focusOn']['labels'], ['focus', 'focusDisabled'])
        self.assertEqual(result['methods']['focusOff']['labels'], ['idle', 'disabled'])
        self.assertEqual(len(result['methods']['focusOn']['bindings']), 2)
        self.assertTrue(result['all_dependencies_rechecked'])
        self.assertIsNone(result['current_focus'])
        self.assertIsNone(result['methods']['focusOn']['predicate_property_meaning'])
        self.assertFalse(result['product_eligible'])
        self.assertFalse(result['atomic_snapshot'])
        self.assertFalse(result['aba_excluded'])
        self.assertEqual(result['packet_validation'], 'caller_required')
        self.assertEqual(result['class']['qualified_name'], 'components::DialogButton')

    def test_wrong_exact_class_or_native_type_rejected(self):
        for member in ('s', 'd', 't', 'c', 'ct', 'file', 'abc'):
            with self.subTest(member=member):
                m = Memory()
                m.pack(getattr(m, member), '<Q', m.base + 8)
                with self.assertRaises(ValueError):
                    m.verify()
        m = Memory()
        m.pack(m.t + 0xe0, '<Q', m.text('OtherButton'))
        with self.assertRaisesRegex(ValueError, 'dialog_button_class_mismatch'):
            m.verify()

    def test_current_owner_and_display_identity_required(self):
        m = Memory()
        m.pack(m.slot, '<Q', m.s + 8)
        with self.assertRaisesRegex(ValueError, 'fixture_owner_changed'):
            m.verify()
        with self.assertRaisesRegex(ValueError, 'display_backlink_mismatch'):
            Memory().verify(expected_display=0x1000)

    def test_duplicate_namespace_or_conflicting_alias_is_rejected(self):
        for offset, fmt, value, error in ((24, '<Q', 'public', 'duplicate_binding_namespace'),
                (20, '<i', 5, 'ambiguous_binding'), (40, '<Q', 0, 'ambiguous_binding')):
            with self.subTest(offset=offset):
                m = Memory()
                m.pack(m.rows + 3 * 64 + offset, fmt, getattr(m, value) if isinstance(value, str) else value)
                with self.assertRaisesRegex(ValueError, error):
                    m.verify()

    def test_named_data_binding_is_current_and_not_a_guessed_offset(self):
        m = Memory()
        m.pack(m.rows + 2 * 64 + 16, '<I', 3 << 6)
        with self.assertRaisesRegex(ValueError, 'wrong_storage'):
            m.verify()
        m = Memory()
        m.pack(m.rows + 2 * 64, '<Q', m.text('_other'))
        with self.assertRaisesRegex(ValueError, 'missing'):
            m.verify()

    def test_method_table_indices_types_and_descriptor_are_checked(self):
        changes = [('backlink', 0, '<Q', 1), ('descriptor', 32 + 16, '<Q', 1),
                   ('native_flags', 32, '<I', 0x205), ('method_flags', 96, '<I', 7),
                   ('method_traits', 96 + 24, '<Q', 1), ('method_id', 96 + 16, '<I', 8)]
        for name, offset, fmt, value in changes:
            with self.subTest(name=name):
                m = Memory()
                m.pack(m.v if name == 'backlink' else m.values + offset, fmt, value)
                with self.assertRaises(ValueError):
                    m.verify()

    def test_file_mapping_body_and_wordcode_bounds_rejected(self):
        for location, offset, fmt, value in (('abc', 0xb0, '<Q', 8193),
                ('file', 0x138, '<Q', 4), ('mapping', 20, '<I', 2),
                ('bodies', 64, '<Q', 38), ('bodies', 72, '<Q', 129)):
            with self.subTest(location=location, offset=offset):
                m = Memory()
                m.pack(getattr(m, location) + offset, fmt, value)
                with self.assertRaises(ValueError):
                    m.verify()

    def test_modified_opcode_branch_cache_data_slot_or_call_target_rejected(self):
        for index, value in ((0, 0x47), (4, 6), (7, 1), (12, 13), (19, 2), (20, 1), (24, 9)):
            with self.subTest(index=index):
                m = Memory()
                m.pack(m.codes['focusOn'] + 8 * index, '<Q', value)
                with self.assertRaisesRegex(ValueError, 'wordcode_structure_unverified'):
                    m.verify()

    def test_exact_operand_strings_required_not_prefix_or_substring(self):
        for value in ('focusDisabled', 'focusExtra', 'Focus', 'focus\0'):
            with self.subTest(value=value):
                m = Memory()
                m.pack(m.codes['focusOn'] + 16 * 8, '<Q', m.text(value))
                with self.assertRaises(ValueError):
                    m.verify()
        m = Memory()
        m.pack(m.codes['focusOn'] + 16 * 8, '<Q', m.nodes['focusOn'][0] | 1)
        with self.assertRaisesRegex(ValueError, 'invalid_string_node'):
            m.verify()

    def test_mutation_between_initial_read_and_final_recheck_discards_all(self):
        for target_name in ('code', 'traits', 'slot'):
            with self.subTest(target=target_name):
                m = Memory()
                original = m.read
                target = m.codes['focusOff'] if target_name == 'code' else m.s + 0x28
                count = 0

                def changing(address, size, slot, owner, span):
                    nonlocal count
                    if address == target:
                        count += 1
                        if count == 2:
                            if target_name == 'slot':
                                m.pack(m.slot, '<Q', m.s + 8)
                            else:
                                m.data[target] ^= 8
                    return original(address, size, slot, owner, span)

                m.read = changing
                with self.assertRaises(ValueError):
                    m.verify()

    def test_invalid_build_alignment_limits_and_short_reads(self):
        for options in ({'build_id': 'other'}, {'as3': 0x1001}, {'as3_owner_slot': 0},
                        {'max_slots': 257}, {'max_traits_depth': 17}, {'max_reads': 1},
                        {'max_bodies': 1}, {'max_method_ids': 2}, {'module_base': True}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                Memory().verify(**options)
        m = Memory()
        m.read = lambda *args: b'\0'
        with self.assertRaisesRegex(ValueError, 'short_or_nonbytes_read'):
            m.verify()


if __name__ == '__main__':
    unittest.main()
