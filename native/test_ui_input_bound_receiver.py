"""Synthetic tagged receiver/Traits boundaries. Never opens a process."""
import struct
import unittest
from unittest.mock import patch

from native.test_abc_original_body import ABCMemory
from native.ui_input_bound_receiver import (BUILD_ID, GENERIC_VTABLE, EVENT_DISPATCHER_VTABLE,
                                            EVENT_DISPATCHER_TRAITS_VTABLE, read_bound_callback_target,
                                            read_bound_callback_types)


class BoundMemory(ABCMemory):
    def __init__(self):
        super().__init__()
        self.pack(self.s, '<Q', self.base + GENERIC_VTABLE)
        self.cb_owner, self.cb = self.alloc(8), self.alloc(64)
        self.pack(self.cb_owner, '<Q', self.cb)
        self.pack(self.cb, '<2Q', self.cb_owner, self.cb_owner)
        self.pack(self.cb + 0x28, '<I', 0x4b)
        self.pack(self.cb + 0x30, '<2Q', self.s | 2, 3)
        self.callback = {'node': hex(self.cb), 'owner_slot': hex(self.cb_owner),
                         'value_address': hex(self.cb + 16)}
        self.refresh()
        self.object_calls = []

    def refresh(self):
        self.callback['node_raw_hex'] = bytes(self.data[self.cb:self.cb + 64]).hex()

    def object_read(self, address, vtable, fields):
        self.object_calls.append((address, vtable, fields))
        if struct.unpack_from('<Q', self.data, address)[0] != self.base + vtable:
            raise ValueError('fixture_object_vtable_mismatch')
        return {(offset, size): bytes(self.data[address + offset:address + offset + size])
                for offset, size in fields}

    def inspect(self, **options):
        return read_bound_callback_target(self.read, self.object_read, build_id=BUILD_ID,
            module_base=self.base, callback=self.callback, **options)


class BoundCallbackTests(unittest.TestCase):
    def test_type_diagnostic_reads_current_custom_class_without_assuming_receiver_vtable(self):
        memory = BoundMemory()
        memory.pack(memory.s, '<Q', memory.base + 0x04e01230)
        parent = memory.alloc(0x40)
        memory.pack(parent, '<Q', memory.base + 0x04e05678)
        memory.pack(memory.t + 0xb0, '<Q', parent)
        result = read_bound_callback_types(memory.read, build_id=BUILD_ID,
            module_base=memory.base, callback=memory.callback)
        self.assertEqual(result['class']['qualified_name'], 'components::DialogButton')
        self.assertEqual(result['class_source'], 'current_custom_instance_traits')
        self.assertEqual(result['parent_traits_diagnostic']['vptr_rva_candidate'], '0x4e05678')
        self.assertFalse(result['receiver_native_type_verified'])
        self.assertIsNone(result['receiver_vptr_low_two_bytes'])
        self.assertFalse(memory.object_calls)

    def test_type_diagnostic_preserves_unknown_headers_without_object_type_assumption(self):
        memory = BoundMemory()
        memory.pack(memory.s, '<Q', memory.base + 0x04dfbe30)
        memory.pack(memory.t, '<Q', memory.base + 0x04dfc038)
        result = read_bound_callback_types(memory.read, build_id=BUILD_ID,
            module_base=memory.base, callback=memory.callback)
        self.assertEqual(result['traits_vptr_rva_candidate'], '0x4dfc038')
        self.assertEqual(result['receiver_semantics'], 'unknown')
        self.assertIsNone(result['receiver_vptr_low_two_bytes'])
        self.assertIsNone(result['class'])
        self.assertFalse(result['registered_receiver_metadata_verified'])
        self.assertFalse(result['product_eligible'])
        self.assertFalse(memory.object_calls)

    def test_type_diagnostic_rejects_changed_payload_and_late_last_read(self):
        memory = BoundMemory()
        memory.pack(memory.cb + 0x30, '<Q', memory.s + 0x12)
        with self.assertRaisesRegex(ValueError, 'callback_changed'):
            read_bound_callback_types(memory.read, build_id=BUILD_ID,
                module_base=memory.base, callback=memory.callback)
        memory, tick, count = BoundMemory(), [0.0], [0]
        def late(*args):
            raw = memory.read(*args)
            count[0] += 1
            if count[0] == 6:
                tick[0] = 4.0
            return raw
        with patch('native.ui_input_bound_receiver.time.monotonic', side_effect=lambda: tick[0]), \
                self.assertRaisesRegex(ValueError, 'time_limit'):
            read_bound_callback_types(late, build_id=BUILD_ID,
                module_base=memory.base, callback=memory.callback)

    def test_registered_current_class_method_and_original_unmaterialized_body(self):
        memory = BoundMemory()
        result = memory.inspect()
        self.assertEqual(result['class']['qualified_name'], 'components::DialogButton')
        self.assertEqual(result['method']['name'], 'focusOn')
        self.assertTrue(result['method']['original_body']['runtime_wordcode']['unmaterialized'])
        self.assertTrue(result['registered_receiver_metadata_verified'])
        self.assertFalse(result['actual_event_delivery_verified'])
        self.assertFalse(result['product_eligible'])
        self.assertIsNone(result['current_focus'])
        target_reads = [row for row in memory.calls if row[2] == memory.cb + 0x30]
        self.assertTrue(target_reads)
        self.assertTrue(all(row[3] == memory.s | 2 and row[0] >= memory.s + 2 for row in target_reads))
        self.assertEqual(memory.object_calls[0][0], memory.s)

    def test_native_event_dispatcher_selected_only_by_current_parent_and_full_object_check(self):
        memory = BoundMemory()
        parent = memory.alloc(0x40)
        memory.pack(parent, '<Q', memory.base + EVENT_DISPATCHER_TRAITS_VTABLE)
        memory.pack(memory.t + 0xb0, '<Q', parent)
        memory.pack(memory.s, '<Q', memory.base + EVENT_DISPATCHER_VTABLE)
        result = memory.inspect()
        self.assertEqual(result['object_vtable_rva'], hex(EVENT_DISPATCHER_VTABLE))
        self.assertEqual(result['native_base_proof']['native_base_class'], 'flash.events::EventDispatcher')
        self.assertEqual(memory.object_calls[0][1], EVENT_DISPATCHER_VTABLE)
        memory.pack(memory.s, '<Q', memory.base + GENERIC_VTABLE)
        with self.assertRaisesRegex(ValueError, 'object_vtable_mismatch'):
            memory.inspect()
        memory.pack(parent, '<Q', memory.base + 0x04e0a4a8)
        with self.assertRaisesRegex(ValueError, 'native_parent_unverified'):
            memory.inspect()

    def test_product_type_proof_reads_the_exact_owned_fields(self):
        memory = BoundMemory()
        parent = memory.alloc(64)
        memory.pack(parent, '<Q', memory.base + EVENT_DISPATCHER_TRAITS_VTABLE)
        memory.pack(memory.t + 0xb0, '<Q', parent)
        memory.pack(memory.s, '<Q', memory.base + EVENT_DISPATCHER_VTABLE)
        full = memory.inspect()
        receiver_prefix = (memory.s + 8, 40, memory.cb + 0x30, memory.s | 2, 64)
        parent_prefix = (parent, 64, memory.t + 0xb0, parent, 64)
        self.assertIn(receiver_prefix, memory.calls)
        self.assertIn(parent_prefix, memory.calls)

        memory.pack(memory.s + 8, '<Q', memory.alloc(8))
        memory.pack(parent + 0x10, '<Q', memory.alloc(8))
        memory.calls.clear()
        current = memory.inspect(_receiver_type_fields_only=True)
        self.assertIn((memory.s + 0x28, 8, memory.cb + 0x30, memory.s | 2, 64), memory.calls)
        self.assertIn((parent, 8, memory.t + 0xb0, parent, 8), memory.calls)
        self.assertNotIn(receiver_prefix, memory.calls)
        self.assertNotIn(parent_prefix, memory.calls)
        self.assertEqual(current['traits'], full['traits'])
        self.assertEqual(current['object_vtable_rva'], full['object_vtable_rva'])
        self.assertEqual(current['receiver_traits_hex'], full['receiver_prefix_after_vptr_hex'][64:])
        self.assertEqual(current['native_base_proof']['traits_vptr_hex'],
                         full['native_base_proof']['prefix_hex'][:16])

        memory.pack(parent, '<Q', memory.base + EVENT_DISPATCHER_TRAITS_VTABLE + 8)
        with self.assertRaisesRegex(ValueError, 'native_parent_unverified'):
            memory.inspect(_receiver_type_fields_only=True)

    def test_metadata_values_complete_without_initializing_or_reading_original_abc(self):
        memory = BoundMemory()
        with patch('native.ui_input_bound_receiver.OriginalABC', side_effect=AssertionError('body_not_requested')):
            result = memory.inspect(include_original_abc=False, read_field_values=True)
        self.assertEqual(result['method']['state'], 'abc_method_metadata')
        self.assertFalse(result['method']['original_body_read'])
        self.assertNotIn('original_body', result['method'])
        self.assertTrue(result['field_values_read'])
        self.assertEqual(result['method']['abc_file'], hex(memory.file))
        self.assertFalse(result['product_eligible'])

    def test_current_symbols_use_the_verified_method_file_and_remain_diagnostic(self):
        result = BoundMemory().inspect(include_symbols=True, read_field_values=True)
        self.assertEqual(result['method']['instruction_symbols']['multinames']['1']['string']['text'], '_data')
        self.assertFalse(result['method']['instruction_symbols']['execution_verified'])
        self.assertFalse(result['method']['original_semantics_verified'])
        with self.assertRaisesRegex(ValueError, 'options_invalid'):
            BoundMemory().inspect(include_symbols=True, include_original_abc=False)

    def test_registered_type_tags_index_and_owner_are_not_guessed(self):
        for change in ('type', 'strong', 'weak', 'tag3', 'index', 'owner'):
            memory = BoundMemory()
            if change == 'type':
                memory.pack(memory.cb + 0x28, '<I', 0x49)
            elif change == 'index':
                memory.pack(memory.cb + 0x38, '<Q', 2048)
            elif change == 'owner':
                memory.pack(memory.cb_owner, '<Q', memory.cb + 8)
            else:
                memory.pack(memory.cb + 0x30, '<Q', memory.s | {'strong': 0, 'weak': 1, 'tag3': 3}[change])
            memory.refresh()
            with self.subTest(change=change), self.assertRaises(ValueError):
                memory.inspect()

    def test_old_callback_value_or_separate_object_traits_change_is_rejected(self):
        memory = BoundMemory()
        memory.pack(memory.cb + 0x38, '<Q', 4)
        with self.assertRaisesRegex(ValueError, 'registry_value_changed'):
            memory.inspect()
        memory = BoundMemory()
        original = memory.object_read
        def wrong(*args):
            value = original(*args)
            value[(0x28, 8)] = struct.pack('<Q', memory.t + 8)
            return value
        with self.assertRaisesRegex(ValueError, 'type_or_traits'):
            read_bound_callback_target(memory.read, wrong, build_id=BUILD_ID,
                module_base=memory.base, callback=memory.callback)

    def test_no_expected_class_or_method_name_is_carried_from_previous_capture(self):
        memory = BoundMemory()
        memory.pack(memory.t + 0xe0, '<Q', memory.text('CurrentInputHandler'))
        for index in (0, 3):
            memory.pack(memory.rows + index * 64, '<Q', memory.text('currentOnInput'))
        result = memory.inspect()
        self.assertEqual(result['class']['name'], 'CurrentInputHandler')
        self.assertEqual(result['method']['name'], 'currentOnInput')

    def test_catalog_binding_file_or_current_table_mismatch_is_rejected(self):
        for change in ('alias', 'file', 'value', 'declaring', 'count', 'backlink'):
            memory = BoundMemory()
            if change == 'alias':
                memory.pack(memory.rows + 3 * 64, '<Q', memory.text('AnotherName'))
            elif change == 'file':
                memory.pack(memory.ct + 0x100, '<Q', memory.file + 16)
            elif change == 'value':
                memory.pack(memory.values + 96, '<I', 7)
            elif change == 'declaring':
                memory.pack(memory.values + 96 + 24, '<Q', memory.t + 16)
            elif change == 'count':
                memory.pack(memory.v + 16, '<Q', 3)
            else:
                memory.pack(memory.v, '<Q', memory.t + 16)
            with self.subTest(change=change), self.assertRaises(ValueError):
                memory.inspect()

    def test_native_method_remains_descriptor_only(self):
        memory = BoundMemory()
        memory.pack(memory.cb + 0x38, '<Q', 1)
        memory.refresh()
        result = memory.inspect()
        self.assertEqual(result['method']['state'], 'native_descriptor')
        self.assertNotIn('original_body', result['method'])

    def test_final_uncached_callback_change_and_late_object_are_rejected(self):
        memory, hits = BoundMemory(), [0]
        def changed(*args):
            if args[0] == memory.cb:
                hits[0] += 1
                if hits[0] == 2:
                    memory.pack(memory.cb + 0x38, '<Q', 4)
            return memory.read(*args)
        with self.assertRaisesRegex(ValueError, 'bytes_changed'):
            read_bound_callback_target(changed, memory.object_read, build_id=BUILD_ID,
                module_base=memory.base, callback=memory.callback)
        memory, tick = BoundMemory(), [0.0]
        def late(*args):
            value = memory.object_read(*args)
            tick[0] = 4.0
            return value
        with patch('native.ui_input_bound_receiver.time.monotonic', side_effect=lambda: tick[0]), \
                self.assertRaisesRegex(ValueError, 'time_limit'):
            read_bound_callback_target(memory.read, late, build_id=BUILD_ID,
                module_base=memory.base, callback=memory.callback)

    def test_short_object_and_limits_fail(self):
        memory = BoundMemory()
        with self.assertRaisesRegex(ValueError, 'object_shape'):
            read_bound_callback_target(memory.read, lambda *args: {}, build_id=BUILD_ID,
                module_base=memory.base, callback=memory.callback)
        with self.assertRaisesRegex(ValueError, 'read_limit'):
            memory.inspect(max_reads=1)


if __name__ == '__main__':
    unittest.main()
