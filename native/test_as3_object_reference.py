"""Pure byte fixtures for non-display AS3 references; no target process."""
import struct
import unittest

from native.as3_catalog import BUILD_ID
from native.as3_object_reference import discover_object, field_binding


class Memory:
    def __init__(self):
        self.data = bytearray(0x20000)
        self.calls = []
        self.base, self.parent, self.parent_slot = 0x140000000, 0x1000, 0x800
        self.slot, self.s, self.t = 0x1140, 0x4000, 0x6000
        self.pack(self.parent_slot, '<Q', self.parent)
        self.pack(self.slot, '<Q', self.s)
        self.pack(self.s, '<Q', self.base + 0x04ea6df0)
        self.pack(self.s + 0x28, '<Q', self.t)
        self.pack(self.t, '<Q', self.base + 0x04eaa590)
        self.pack(self.t + 0x28, '<4Q', 0, 0, 0xb000, 2)
        self.pack(self.t + 0xd8, '<2Q', 0x7000, 0x8000)
        self.pack(0x7038, '<Q', 0x8040)
        self.text(0x8000, 0xa001, 'ListLinearFocusInputHandler')
        self.text(0x8040, 0xa080, 'core.focus')
        self.row(0xb000, 0x8200, 0xa100, '_focusedItem', 3, 0x60)
        self.row(0xb040, 0x8240, 0xa180, '_wrap', 5, 0x40)
        self.pack(self.s + 0x60, '<Q', 0xc000)

    def pack(self, address, fmt, *values):
        struct.pack_into(fmt, self.data, address, *values)

    def text(self, node, address, value):
        encoded = value.encode('utf-8')
        self.pack(node, '<Q', address)
        self.pack(node + 32, '<I', len(encoded))
        self.data[address:address + len(encoded)] = encoded

    def row(self, address, node, string, name, kind, offset):
        self.pack(address, '<QqIi', node, -1, kind << 6, offset)
        self.text(node, string, name)

    def read(self, address, size, slot, owner, span):
        self.calls.append((address, size, slot, owner, span))
        if struct.unpack_from('<Q', self.data, slot)[0] != owner:
            raise ValueError('fixture_owner_changed')
        if not 0 < size <= 4096 or not owner <= address < address + size <= owner + span:
            raise AssertionError('fixture_read_outside_owner')
        return bytes(self.data[address:address + size])

    def discover(self, **kwargs):
        options = dict(build_id=BUILD_ID, module_base=self.base, owner_slot=self.slot,
                       owner_read=(self.parent_slot, self.parent, 0x200))
        options.update(kwargs)
        return discover_object(self.read, **options)


class ObjectReferenceTests(unittest.TestCase):
    def test_current_reference_class_and_named_data_are_discovered(self):
        m = Memory()
        result = m.discover(expected_class='core.focus::ListLinearFocusInputHandler', read_values=True)
        self.assertEqual((result['state'], result['as3'], result['traits']), ('object', m.s, m.t))
        self.assertEqual(result['owner_read'], [m.parent_slot, m.parent, 0x200])
        row = field_binding(result, '_focusedItem', 'reference_wrapper')
        self.assertEqual(row['offset_or_index'], 0x60)
        self.assertEqual(row['value']['reference_address'], '0xc000')
        self.assertFalse(result['product_eligible'])
        self.assertFalse(result['atomic_snapshot'])
        self.assertFalse(result['aba_excluded'])
        self.assertEqual(result['packet_validation'], 'caller_required')
        self.assertNotIn('display', result)
        self.assertTrue(all(address != m.s + 0x88 for address, *_ in m.calls))

    def test_shared_native_vtable_does_not_establish_exact_class(self):
        m = Memory()
        m.text(0x8000, 0xa001, 'OtherHandler')
        self.assertEqual(m.discover()['class']['qualified_name'], 'core.focus::OtherHandler')
        with self.assertRaisesRegex(ValueError, 'object_class_mismatch'):
            m.discover(expected_class='core.focus::ListLinearFocusInputHandler')

    def test_null_is_unknown_without_dereferencing_or_inventing_class(self):
        m = Memory()
        m.pack(m.slot, '<Q', 0)
        result = m.discover(expected_reference=0, expected_class='core.focus::ListLinearFocusInputHandler')
        self.assertEqual(result['state'], 'null')
        self.assertIsNone(result['traits'])
        self.assertIsNone(result['class'])
        self.assertIsNone(result['catalog'])
        self.assertEqual(len(m.calls), 2)
        with self.assertRaisesRegex(ValueError, 'object_reference_null'):
            m.discover(allow_null=False)
        with self.assertRaisesRegex(ValueError, 'object_catalog_absent'):
            field_binding(result, '_focusedItem', 'reference_wrapper')

    def test_tagged_weak_unaligned_and_noncanonical_references_are_rejected(self):
        for value in (0x4001, 0x4002, 0x4003, 0x4004, 0xffff800000004000):
            with self.subTest(value=value):
                m = Memory()
                m.pack(m.slot, '<Q', value)
                with self.assertRaisesRegex(ValueError, 'object_reference_not_strong'):
                    m.discover()
                self.assertEqual(len(m.calls), 1)

    def test_current_owner_is_required_even_with_expected_reference(self):
        m = Memory()
        m.pack(m.parent_slot, '<Q', 0x2000)
        with self.assertRaisesRegex(ValueError, 'fixture_owner_changed'):
            m.discover(expected_reference=m.s)
        m = Memory()
        with self.assertRaisesRegex(ValueError, 'object_reference_changed'):
            m.discover(expected_reference=0x5000)
        with self.assertRaisesRegex(ValueError, 'object_field_outside_current_parent'):
            m.discover(owner_read=(m.parent_slot, m.parent, 0x100))

    def test_builtin_and_display_instances_are_outside_generic_contract(self):
        for vtable in (0x04df97a0, 0x04e15b00, 0x04e02a60):
            m = Memory()
            m.pack(m.s, '<Q', m.base + vtable)
            with self.assertRaisesRegex(ValueError, 'object_instance_type_unverified'):
                m.discover()
        m = Memory()
        m.pack(m.t, '<Q', m.base + 0x04e15a88)
        with self.assertRaisesRegex(ValueError, 'object_traits_type_unverified'):
            m.discover()

    def test_changed_owner_traits_or_vtable_are_rejected(self):
        for target, replacement in ((0x1140, 0x5000), (0x4028, 0x6800), (0x4000, 0x140000000)):
            with self.subTest(target=target):
                m = Memory()
                original = m.read
                count = 0

                def changing(address, size, slot, owner, span):
                    nonlocal count
                    if address == target:
                        count += 1
                        # These locations are read again at the module/catalog
                        # boundary; change only after their initial observation.
                        if count == 2:
                            m.pack(target, '<Q', replacement)
                    return original(address, size, slot, owner, span)

                m.read = changing
                with self.assertRaises(ValueError):
                    m.discover()

    def test_changed_null_rejected(self):
        m = Memory()
        m.pack(m.slot, '<Q', 0)
        original = m.read
        count = 0

        def changing(*args):
            nonlocal count
            count += 1
            if count == 2:
                m.pack(m.slot, '<Q', m.s)
            return original(*args)

        m.read = changing
        with self.assertRaisesRegex(ValueError, 'object_reference_changed'):
            m.discover()

    def test_duplicate_data_name_and_unknown_storage_rejected(self):
        m = Memory()
        m.row(0xb040, 0x8240, 0xa180, '_focusedItem', 3, 0x68)
        with self.assertRaisesRegex(ValueError, 'object_field_name_ambiguous'):
            m.discover()
        m = Memory()
        m.pack(0xb010, '<I', 15 << 6)
        # Unknown positive method-like kinds are excluded by catalog default;
        # include_methods exposes it but cannot turn it into a data binding.
        result = m.discover(include_methods=True)
        with self.assertRaisesRegex(ValueError, 'object_field_binding_storage_mismatch'):
            field_binding(result, '_focusedItem', 'reference_wrapper')
        m = Memory()
        m.pack(0xb010, '<I', 0)
        with self.assertRaisesRegex(ValueError, 'object_field_storage_unverified'):
            m.discover()

    def test_named_binding_requires_current_exact_name_and_storage(self):
        result = Memory().discover()
        with self.assertRaisesRegex(ValueError, 'object_field_binding_storage_mismatch'):
            field_binding(result, '_focusedItem', 'object_pointer')
        with self.assertRaisesRegex(ValueError, 'object_field_binding_ambiguous_or_absent'):
            field_binding(result, 'focusedItem', 'reference_wrapper')

    def test_metadata_changes_limits_and_short_read_fail_closed(self):
        m = Memory()
        original = m.read
        count = 0

        def changing(address, *args):
            nonlocal count
            if address == 0xb000:
                count += 1
                if count == 2:
                    m.data[0xb014] ^= 1
            return original(address, *args)

        m.read = changing
        with self.assertRaisesRegex(ValueError, 'slot_array_changed'):
            m.discover()
        for args in ({'build_id': 'bad'}, {'max_depth': 17}, {'max_slots': 1025},
                     {'instance_span': 143}, {'owner_read': None}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                Memory().discover(**args)
        m = Memory()
        m.read = lambda *args: b'\0'
        with self.assertRaisesRegex(ValueError, 'object_short_read'):
            m.discover()


if __name__ == '__main__':
    unittest.main()
