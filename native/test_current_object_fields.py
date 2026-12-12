"""Raw current-field byte fixtures only; no process, input, VM or NVDA calls."""
from dataclasses import replace
import math
import struct
import unittest
from unittest.mock import patch

from native.control_options_probe import ControlOptionsPacket
from native.current_menu_probe import BUILD_ID, Limits
from native.current_object_fields import read_current_object_fields
from native.menu_watch_probe import WatchReads
from elite_access.native_client import NativeReadError
from native.test_current_menu_probe import MemoryFixture
from native.test_help_menu_probe import HelpMemory
from native.test_menu_watch_probe import WatchMemory


class FieldMemory(MemoryFixture):
    make_traits, attach = HelpMemory.make_traits, HelpMemory.attach
    begin, end = WatchMemory.begin, WatchMemory.end

    def __init__(self, fields=None):
        super().__init__(labels=())
        self.names = {}
        self.build_id, self.packet_id, self.end_failure = BUILD_ID, None, False
        self.game = {'pid': 17, 'creation': 31, 'path': 'synthetic-only'}
        self.field_defs = fields or [('_currValue', 8, 0x2d8), ('_minValue', 8, 0x260),
            ('_maxValue', 8, 0x2c0), ('_incrementValue', 8, 0x2b0),
            ('_decimalPlaces', 6, 0x2a4), ('_useInputLock', 5, 0x2f1),
            ('_filteredItems', 3, 0x300), ('_dataProvider', 3, 0x318)]
        self.field_traits = self.make_traits('fixture::ValueControl', self.field_defs)
        self.field_display = self.node()
        self.item = self.attach(self.field_display, self.field_traits)
        self.instance_address = int(self.item['as3'], 0)
        self.owner_slot = int(self.item['owner_slot'], 0)
        self.rows = struct.unpack_from('<Q', self.data, self.field_traits + 0x38)[0]
        self.set_children(self.root, [self.field_display])
        if fields is None:
            for offset, value in ((0x2d8, 0.625), (0x260, -2.5), (0x2c0, 7.25), (0x2b0, .125)):
                self.pack(self.instance_address + offset, '<d', value)
            self.pack(self.instance_address + 0x2a4, '<i', -3)
            self.pack(self.instance_address + 0x2f1, '<B', 1)
            # Deliberately not readable heap references, including low tag bits.
            self.pack(self.instance_address + 0x300, '<Q', 0xfffffffffffffff3)
            self.pack(self.instance_address + 0x318, '<Q', 0)
        self.command_id, self.requests, self.counts = 0, [], {}

    def packet(self, *, limits=None):
        self.begin(8000, 15000)
        io = WatchReads(self, limits or Limits(max_requests=8000, max_seconds=15))
        packet = ControlOptionsPacket(io, self.module_base)
        current = packet.instance(self.instance_address, self.owner_slot,
                                  expected_display=self.field_display)
        return packet, current


class CurrentObjectFieldTests(unittest.TestCase):
    def test_all_supported_fields_use_current_rows_and_exact_owner_span(self):
        m = FieldMemory(); packet, item = m.packet()
        names = [name for name, *_ in m.field_defs]
        result = read_current_object_fields(packet, item, names)
        values = {name: field['value'] for name, field in result['fields'].items()}
        self.assertEqual(values, {'_currValue': .625, '_minValue': -2.5, '_maxValue': 7.25,
            '_incrementValue': .125, '_decimalPlaces': -3, '_useInputLock': True,
            '_filteredItems': '0xfffffffffffffff3', '_dataProvider': '0x0'})
        for name, field in result['fields'].items():
            offset = int(field['offset'], 0)
            self.assertIn((m.instance_address + offset, field['size'], m.owner_slot,
                           m.instance_address, offset + field['size']), m.requests)
            self.assertEqual(field['row_address'], hex(m.rows + names.index(name) * 64))
        packet.io.recheck()
        self.assertTrue(m.end()['validated'])
        self.assertTrue(result['pending'])
        self.assertFalse(result['complete'])
        for name in ('caller_uncached_recheck_required', 'caller_current_owner_recheck_required',
                     'caller_native_end_required', 'caller_coordinator_recheck_required'):
            self.assertIs(result[name], True)
        for name in ('product_eligible', 'property_lookup_verified', 'atomic_snapshot', 'aba_excluded'):
            self.assertIs(result[name], False)
        for name in ('expanded', 'activation_available', 'runtime_semantics', 'generation'):
            self.assertIsNone(result[name])

    def test_reference_null_tags_and_noncanonical_address_are_preserved_never_followed(self):
        for raw in (0, 0x1234567890, 0x1234567891, 0x1234567892, 0xffffffffffffffff):
            with self.subTest(raw=raw):
                m = FieldMemory(); packet, item = m.packet()
                m.pack(m.instance_address + 0x300, '<Q', raw)
                result = read_current_object_fields(packet, item, ['_filteredItems'])['fields']['_filteredItems']
                self.assertEqual(result['value'], hex(raw))
                self.assertEqual(result['raw_hex'], struct.pack('<Q', raw).hex())
                self.assertEqual(result['low_tag_bits'], raw & 3)
                self.assertEqual(result['has_low_tag_bits'], bool(raw & 3))
                self.assertEqual(result['is_null'], raw == 0)
                self.assertFalse(result['reference_target_followed'])
                self.assertIsNone(result['reference_target_type'])
                self.assertTrue(all(address < len(m.data) for address, *_ in m.requests))

    def test_signed_int_and_double_bits_are_not_reinterpreted_as_ui_meaning(self):
        for value in (-2**31, 2**31-1):
            m = FieldMemory(); packet, item = m.packet()
            m.pack(m.instance_address + 0x2a4, '<i', value)
            self.assertEqual(read_current_object_fields(packet, item, ['_decimalPlaces'])
                             ['fields']['_decimalPlaces']['value'], value)
        for value in (-0.0, 5e-324, 1.7976931348623157e308):
            m = FieldMemory(); packet, item = m.packet()
            m.pack(m.instance_address + 0x2d8, '<d', value)
            field = read_current_object_fields(packet, item, ['_currValue'])['fields']['_currValue']
            self.assertEqual(struct.pack('<d', field['value']).hex(), field['raw_hex'])
            self.assertTrue(math.isfinite(field['value']))

    def test_nan_infinity_and_noncanonical_boolean_fail_without_partial_result(self):
        for value in (math.nan, math.inf, -math.inf):
            m = FieldMemory(); packet, item = m.packet()
            m.pack(m.instance_address + 0x2d8, '<d', value)
            with self.assertRaisesRegex(ValueError, 'nonfinite_number'):
                read_current_object_fields(packet, item, ['_minValue', '_currValue'])
        for value in (2, 255):
            m = FieldMemory(); packet, item = m.packet()
            m.pack(m.instance_address + 0x2f1, '<B', value)
            with self.assertRaisesRegex(ValueError, 'noncanonical_boolean'):
                read_current_object_fields(packet, item, ['_useInputLock'])

    def test_names_are_bounded_exact_and_unique_before_any_read(self):
        for names in ([], ['x'] * 13, '_currValue', [None], [''], ['a\0b'], ['a' * 257],
                      ['_currValue', '_currValue']):
            m = FieldMemory(); packet, item = m.packet(); count = len(m.requests)
            with self.assertRaises(ValueError):
                read_current_object_fields(packet, item, names)
            self.assertEqual(len(m.requests), count)
        m = FieldMemory([(f'field{i}', 6, 0x200 + i*4) for i in range(12)])
        packet, item = m.packet()
        self.assertEqual(len(read_current_object_fields(packet, item,
            [name for name, *_ in m.field_defs])['fields']), 12)
        with self.assertRaisesRegex(ValueError, 'name_ambiguous_or_missing'):
            read_current_object_fields(packet, item, ['_CurrValue'])

    def test_unregistered_foreign_or_forged_owner_item_cannot_authorize_reads(self):
        m = FieldMemory(); packet, item = m.packet()
        description = packet.describe(item)
        self.assertEqual(read_current_object_fields(packet, description, ['_currValue'])
                         ['fields']['_currValue']['value'], .625)
        for key in ('as3', 'owner_slot', 'traits', 'display'):
            bad = dict(item); bad[key] += 8
            count = len(m.requests)
            with self.assertRaisesRegex(ValueError, 'not_registered'):
                read_current_object_fields(packet, bad, ['_currValue'])
            self.assertEqual(len(m.requests), count)
        foreign = ControlOptionsPacket(packet.io, m.module_base)
        with self.assertRaisesRegex(ValueError, 'not_registered'):
            read_current_object_fields(foreign, item, ['_currValue'])
        for value in (None, [], {}, {**item, 'as3': True}, {**item, 'owner_slot': '0x1'}):
            with self.assertRaisesRegex(ValueError, 'identity_invalid'):
                read_current_object_fields(packet, value, ['_currValue'])

    def test_duplicate_data_names_are_rejected_across_storage_namespaces_and_ancestry(self):
        for inherited in (False, True):
            m = FieldMemory([('shared', 8, 0x200), ('shared', 6, 0x210)])
            if inherited:
                parent = m.make_traits('fixture::Parent', [('shared', 6, 0x210)])
                m.pack(m.field_traits + 0x28, '<2Q', 1, parent + 0x28)
                m.pack(m.field_traits + 0x40, '<Q', 1)
            else:
                m.pack(m.rows + 24, '<Q', 0x1234)
                m.pack(m.rows + 64 + 24, '<Q', 0x5678)
            packet, item = m.packet()
            with self.assertRaisesRegex(ValueError, 'name_ambiguous_or_missing'):
                read_current_object_fields(packet, item, ['shared'])
            self.assertFalse(any(address == m.instance_address + 0x200 for address, *_ in m.requests))

    def test_unsupported_storage_and_invalid_metadata_offset_never_read_field(self):
        for kind in (1, 2, 4, 7, 9, 10, 11, 12, 14):
            m = FieldMemory([('unsupported', kind, 0x280)]); packet, item = m.packet()
            with self.assertRaises(ValueError):
                read_current_object_fields(packet, item, ['unsupported'])
            self.assertFalse(any(address == m.instance_address + 0x280 for address, *_ in m.requests))
        for offset in (-1, 0x28, 65529, 65536):
            m = FieldMemory([('badRange', 8, offset)]); packet, item = m.packet()
            with self.assertRaises(ValueError):
                read_current_object_fields(packet, item, ['badRange'])
            self.assertFalse(any(address == m.instance_address + offset for address, *_ in m.requests)
                             and offset not in (0x28,))

    def test_registered_actual_owner_is_checked_on_field_read(self):
        m = FieldMemory(); packet, item = m.packet()
        packet.ensure_catalog(item['traits'], item['as3'])
        m.pack(m.owner_slot, '<Q', m.instance_address + 8)
        with self.assertRaisesRegex(NativeReadError, 'owner_anchor_mismatch'):
            read_current_object_fields(packet, item, ['_currValue'])

    def test_cached_field_or_metadata_changes_are_rejected_by_outer_uncached_recheck(self):
        for changed in ('value', 'metadata', 'owner', 'traits', 'display'):
            m = FieldMemory(); packet, item = m.packet()
            result = read_current_object_fields(packet, item, ['_currValue'])
            if changed == 'value': m.pack(m.instance_address + 0x2d8, '<d', 99)
            if changed == 'metadata': m.pack(m.rows + 20, '<i', 0x2c0)
            if changed == 'owner': m.pack(m.owner_slot, '<Q', 0)
            if changed == 'traits': m.pack(m.instance_address + 0x28, '<Q', m.traits)
            if changed == 'display': m.pack(m.instance_address + 0x88, '<Q', m.root)
            with self.assertRaises((ValueError, NativeReadError)):
                packet.io.recheck()
            # The reader never self-promotes a cached diagnostic to acceptance.
            self.assertTrue(result['pending'])
            self.assertFalse(result['complete'])

    def test_metadata_row_change_before_binding_is_rejected_without_cache(self):
        m = FieldMemory(); packet, item = m.packet()
        packet.ensure_catalog(item['traits'], item['as3'])
        m.pack(m.rows + 16, '<I', 6 << 6)
        packet.io.phase = 'uncached_field_binding'
        with self.assertRaisesRegex(ValueError, 'changed'):
            read_current_object_fields(packet, item, ['_currValue'])

    def test_short_field_response_and_existing_packet_budget_are_not_bypassed(self):
        m = FieldMemory(); packet, item = m.packet()
        original = m.read
        def short(address, size, *owner):
            raw = original(address, size, *owner)
            return raw[:-1] if address == m.instance_address + 0x2d8 else raw
        with patch.object(m, 'read', side_effect=short), self.assertRaisesRegex(ValueError, 'short_read'):
            read_current_object_fields(packet, item, ['_currValue'])
        m = FieldMemory(); packet, item = m.packet()
        packet.io.limits = replace(packet.io.limits, max_requests=packet.io.count)
        with self.assertRaisesRegex(ValueError, 'request_budget_exceeded'):
            read_current_object_fields(packet, item, ['_currValue'])

    def test_native_end_or_coordinator_failure_must_discard_pending_result(self):
        for fail in ('end', 'coordinator'):
            m = FieldMemory(); packet, item = m.packet()
            pending = read_current_object_fields(packet, item, ['_currValue'])
            accepted = None
            try:
                packet.io.recheck()
                if fail == 'end': m.end_failure = True
                m.end()
                if fail == 'coordinator': raise ValueError('coordinator_changed')
                accepted = pending
            except (ValueError, NativeReadError):
                pass
            self.assertIsNone(accepted)
            self.assertTrue(pending['caller_native_end_required'])
            self.assertTrue(pending['caller_coordinator_recheck_required'])


if __name__ == '__main__':
    unittest.main()
