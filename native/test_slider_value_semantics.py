"""Invented owners/Traits/serialized getters; no game, process or VM calls."""
import copy
import math
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from elite_access.native_client import NativeReadError
from native import slider_value_semantics as module
from native.control_options_probe import ControlOptionsPacket
from native.current_menu_probe import Limits
from native.dropdown_expansion import _hash_namespace
from native.test_dropdown_expansion import ExpansionMemory


class SliderMemory(ExpansionMemory):
    def __init__(self):
        super().__init__()
        self.protected_ns = self.namespace('', 3)
        self.ui_traits = self.make_traits('core.components::UIComponent',
            [('_isFocused', 5, 0x230), ('_enabled', 5, 0x231)])
        self.offsets = (0x180, 0x1a8, 0x1d0, 0x1e8)
        fields = [(field, 8, offset) for (_, field, _), offset in zip(module.GETTERS, self.offsets)]
        for index, (getter, _, _) in enumerate(module.GETTERS):
            fields += [(getter, 12, 2 + index * 2), (getter, 14, 2 + index * 2)]
        self.slider_base = self.make_traits(module.DECLARING, fields)
        self.slider_traits = self.make_traits(module.SLIDER, [])
        self.pack(self.slider_base + 0x28, '<2Q', 2, self.ui_traits + 0x28)
        self.pack(self.slider_traits + 0x28, '<2Q', 14, self.slider_base + 0x28)
        self.slider_rows = struct.unpack_from('<Q', self.data, self.slider_base + 0x38)[0]
        for index in range(12):
            row = self.slider_rows + index * 64
            self.pack(row + 24, '<Q', self.protected_ns if index < 4 else self.public_ns)
            self.pack(row + 40, '<Q', self.file)
        # Native accessor aliases share the exact interned name node.
        for index in range(4):
            getter_row = self.slider_rows + (4 + 2*index) * 64
            self.pack(getter_row + 64, '<Q', struct.unpack_from('<Q', self.data, getter_row)[0])
        self.slider_d = self.node()
        self.slider = self.attach(self.slider_d, self.slider_traits)
        self.slider_s = int(self.slider['as3'], 0)
        self.pack(self.slider_d + 0x20, '<Q', self.script_root)
        self.set_children(self.root, [self.slider_d])
        self.pack(self.slider_s + 0x230, '<2B', 1, 1)
        for offset, value in zip(self.offsets, (0.375, 0., 1., 0.125)):
            self.pack(self.slider_s + offset, '<d', value)
        self.slider_table, self.slider_values = self.alloc(24), self.alloc(10 * 32)
        self.pack(self.slider_traits + 0xb8, '<Q', self.slider_table)
        self.pack(self.slider_table, '<3Q', self.slider_traits, self.slider_values, 10)
        self.ids = (5, 9, 11, 12)
        for index, method_id in enumerate(self.ids):
            address = self.slider_values + (2 + 2*index) * 32
            self.pack(address, '<I', 6)
            self.pack(address + 16, '<IIQ', method_id, 0, self.slider_base)
            self.pack(address + 32, '<I', 0xdead)  # Unread adjacent setter.
        glob, gt = self.alloc(0x30), self.alloc(0x108)
        self.pack(self.slider_base + 0xe8, '<Q', glob)
        self.pack(glob, '<Q', self.module_base + 0x04dfbe30)
        self.pack(glob + 0x28, '<Q', gt)
        self.pack(gt, '<Q', self.module_base + 0x04dfc038)
        self.pack(gt + 0x100, '<Q', self.file)
        self.slider_file_slot = gt + 0x100

        original, mapping, runtime = self.alloc(4*8), self.alloc(13*4), self.alloc(4*80)
        self.pack(self.abc + 0x90, '<3Q', original, 4, 4)
        self.pack(self.abc + 0xa8, '<2Q', mapping, 13)
        self.pack(self.file + 0x130, '<3Q', runtime, 4, 4)
        self.records, self.codes = [], []
        for index, method_id in enumerate(self.ids):
            self.pack(mapping + method_id * 4, '<I', index)
            code = bytes((0xd0, 0x30, 0xd0, 0x66, index + 1, 0x48))
            body = bytes((method_id, 1, 1, 4, 5, len(code))) + code + b'\0\0'
            record = self.source + 0x28 + 0x600 + index * 64
            self.data[record:record + len(body)] = body
            self.pack(original + index * 8, '<Q', record)
            self.pack(runtime + index * 80 + 8, '<Q', record + len(body))
            self.records.append(record); self.codes.append(record + 6)
        self.strings, self.multinames, self.name_cache = self.alloc(5*8), self.alloc(5*16), self.alloc(5*8)
        self.namespaces = self.alloc(2*24)
        self.pack(self.abc + 0x100, '<3Q', self.strings, 5, 5)
        self.pack(self.abc + 0x118, '<3Q', self.namespaces, 2, 2)
        self.pack(self.abc + 0x148, '<3Q', self.multinames, 5, 5)
        self.pack(self.file + 0x58, '<3Q', self.name_cache, 5, 5)
        self.pack(self.namespaces + 24, '<IIQQ', 3, 0, self.source + 0x28, 0)
        for index, (_, field, _) in enumerate(module.GETTERS, 1):
            record, raw = self.source + 0x28 + 0x100 + index * 64, field.encode()
            self.data[record:record+len(raw)+1] = bytes((len(raw),)) + raw
            self.pack(self.strings + index * 8, '<Q', record)
            self.pack(self.multinames + index * 16, '<4I', 1, 0xffffffff, index, 0)
            self.pack(self.name_cache + index * 8, '<Q',
                      struct.unpack_from('<Q', self.data, self.slider_rows + (index-1) * 64)[0])
        self.ns_table = self.alloc(16 + 8*40)
        self.pack(self.file + 0x38, '<Q', self.ns_table)
        self.pack(self.ns_table, '<2Q', 1, 7)
        for index in range(8): self.pack(self.ns_table + 16 + index * 40, '<q', -2)
        bucket = _hash_namespace(1) & 7
        self.ns_entry = self.ns_table + 16 + bucket * 40
        self.pack(self.ns_entry, '<q4Q', -1, bucket, 1, (1 << 64) - 1, self.protected_ns)
        self.command_id, self.requests, self.counts = 0, [], {}
        self.io = SimpleNamespace(read=self.read, phase='slider_value_semantics',
            limits=Limits(max_depth=32, max_nodes=200, max_children=256, max_trait_depth=16))
        self.packet = ControlOptionsPacket(self.io, self.module_base)
        self.current = self.packet.instance(self.slider_s, int(self.slider['owner_slot'], 0),
                                            expected=self.slider, wanted_class=module.SLIDER)
        self.on_read = None

    def gather_slider(self, **kwargs):
        return module.read_slider_value_semantics(self.packet, self.chain, self.current, **kwargs)


class SliderValueTests(unittest.TestCase):
    def test_current_getters_qnames_and_number_fields_are_linked_without_vm_call(self):
        m = SliderMemory(); r = m.gather_slider()
        self.assertEqual(r['values'], {'current_value': .375, 'minimum': 0., 'maximum': 1., 'increment': .125})
        self.assertTrue(r['supported_getter_field_representation_verified'])
        self.assertTrue(r['all_helper_callback_dependencies_rechecked'])
        self.assertTrue(r['pending']); self.assertEqual(r['state'], 'pending_caller_packet_validation')
        self.assertLessEqual(r['read_count'], 6000)
        self.assertEqual(r['display_path_to_root'], [hex(m.slider_d), hex(m.root)])
        for index, (getter, field, _) in enumerate(module.GETTERS):
            proof = r['getter_field_proofs'][getter]
            self.assertEqual(proof['getter']['method_id'], m.ids[index])
            self.assertTrue(proof['getter']['original_body']['runtime_wordcode']['unmaterialized'])
            self.assertEqual(proof['field']['offset'], hex(m.offsets[index]))
            self.assertEqual(proof['runtime_qname']['namespace']['address'], hex(m.protected_ns))
            self.assertEqual(proof['runtime_qname']['interned_name']['node'],
                             hex(struct.unpack_from('<Q', m.data, m.slider_rows + index*64)[0]))
            setter = m.slider_values + (3 + 2*index) * 32
            self.assertFalse(any(a == setter for a, *_ in m.requests))
        for name in ('unit', 'actual_single_input_change', 'persisted_game_setting', 'activation_available'):
            self.assertIsNone(r[name])
        for name in ('product_eligible', 'function_executed', 'actual_execution_verified',
                     'global_focus_verified', 'modal_order_verified', 'atomic_snapshot', 'aba_excluded'):
            self.assertIs(r[name], False)
        for name in ('caller_uncached_recheck_required', 'caller_current_owner_recheck_required',
                     'caller_native_end_required', 'caller_coordinator_recheck_required'):
            self.assertIs(r[name], True)

    def test_description_must_be_current_registered_identity_including_owner(self):
        for key in module.IDENTITY:
            m = SliderMemory(); item = copy.deepcopy(m.current); item[key] += 8
            with self.subTest(key=key), self.assertRaises(ValueError):
                module.read_slider_value_semantics(m.packet, m.chain, item)

    def test_stale_registered_metadata_is_not_reused(self):
        m = SliderMemory(); m.packet.ensure_catalog(m.current['traits'], m.current['as3'])
        m.pack(m.slider_rows + 16, '<I', 6 << 6)
        with self.assertRaises(ValueError): m.gather_slider()

    def test_owner_traits_bridge_class_or_root_change_is_rejected(self):
        for mode in ('owner', 'traits', 'bridge', 'class', 'stage', 'root', 'script', 'hidden', 'membership'):
            m = SliderMemory()
            if mode == 'owner': m.pack(m.current['owner_slot'], '<Q', 0)
            if mode == 'traits': m.pack(m.slider_s + 0x28, '<Q', m.ui_traits)
            if mode == 'bridge': m.pack(m.slider_d + 0x140 + 24, '<Q', m.root)
            if mode == 'class': m.pack(m.slider_traits + 0xe0, '<Q', m.string('OtherSlider'))
            if mode == 'stage': m.pack(m.script_root + 0x198, '<Q', m.slider_d)
            if mode == 'root': m.pack(m.stage + 0x110, '<Q', m.slider_d)
            if mode == 'script': m.pack(m.slider_d + 0x20, '<Q', m.movie)
            if mode == 'hidden': m.pack(m.slider_d + 0x6a, '<H', 0)
            if mode == 'membership': m.set_children(m.root, [])
            with self.subTest(mode=mode), self.assertRaises((ValueError, NativeReadError)):
                m.gather_slider()

    def test_root_closing_or_local_focus_false_is_unknown(self):
        for address_kind, value in (('focus', 0), ('focus', 2), ('open', 0), ('closing', 1)):
            m = SliderMemory()
            address = (m.slider_s + 0x230 if address_kind == 'focus' else
                       int(m.root_info['as3'], 0) + (0x315 if address_kind == 'open' else 0x316))
            m.pack(address, '<B', value)
            with self.subTest(kind=address_kind, value=value), self.assertRaises(ValueError): m.gather_slider()

    def test_same_text_namespace_or_interned_name_alias_does_not_match(self):
        for mode in ('namespace', 'name', 'kind', 'uri', 'empty_cache'):
            m = SliderMemory()
            if mode == 'namespace': m.pack(m.ns_entry + 32, '<Q', m.namespace('', 3))
            if mode == 'name': m.pack(m.name_cache + 8, '<Q', m.string('_currValue'))
            if mode == 'kind': m.pack(m.protected_ns + 0x28, '<Q', 0)
            if mode == 'uri': m.pack(m.protected_ns + 0x38, '<Q', m.string('other'))
            if mode == 'empty_cache': m.pack(m.ns_entry, '<q', -2)
            with self.subTest(mode=mode), self.assertRaises(ValueError): m.gather_slider()

    def test_original_body_must_be_exact_supported_getter(self):
        for mode in ('opcode', 'field', 'stack', 'locals', 'scope', 'namespace'):
            m = SliderMemory()
            if mode == 'opcode': m.data[m.codes[0]+5] = 0x47
            if mode == 'field': m.data[m.codes[0]+4] = 2
            if mode == 'stack': m.data[m.records[0]+1] = 2
            if mode == 'locals': m.data[m.records[0]+2] = 2
            if mode == 'scope': m.data[m.records[0]+4] = 6
            if mode == 'namespace': m.pack(m.namespaces+24, '<I', 1)
            with self.subTest(mode=mode), self.assertRaises(ValueError): m.gather_slider()

    def test_override_or_getter_alias_is_not_a_supported_current_getter(self):
        for mode in ('declaring', 'namespace', 'getter_kind', 'row_file'):
            m = SliderMemory()
            if mode == 'declaring': m.pack(m.slider_values+64+24, '<Q', m.slider_traits)
            if mode == 'namespace': m.pack(m.slider_rows+4*64+24, '<Q', m.namespace('', 1))
            if mode == 'getter_kind': m.pack(m.slider_rows+4*64+16, '<I', 11 << 6)
            if mode == 'row_file': m.pack(m.slider_rows+4*64+40, '<Q', m.abc)
            with self.subTest(mode=mode), self.assertRaises(ValueError): m.gather_slider()

    def test_duplicate_field_same_text_other_namespace_is_rejected(self):
        m = SliderMemory()
        duplicate = m.alloc(64); m.data[duplicate:duplicate+64] = m.data[m.slider_rows:m.slider_rows+64]
        m.pack(duplicate+24, '<Q', m.namespace('', 3))
        m.pack(m.slider_traits+0x38, '<2Q', duplicate, 1)
        with self.assertRaises(ValueError): m.gather_slider()

    def test_nonfinite_numbers_and_outside_range_or_nonpositive_increment_rejected(self):
        for index, value in ((0, math.nan), (1, -math.inf), (2, math.inf), (3, math.nan),
                             (0, -1.), (0, 2.), (1, .5), (2, .2), (3, 0.), (3, -.1)):
            m = SliderMemory(); m.pack(m.slider_s+m.offsets[index], '<d', value)
            with self.subTest(index=index, value=value), self.assertRaises(ValueError): m.gather_slider()

    def test_no_integer_step_alignment_or_degree_inference(self):
        m = SliderMemory(); m.pack(m.slider_s+m.offsets[0], '<d', .33961281180381775)
        m.pack(m.slider_s+m.offsets[3], '<d', .10000000149011612)
        r = m.gather_slider()
        self.assertEqual(r['values']['current_value'], .33961281180381775)
        self.assertIsNone(r['actual_single_input_change']); self.assertIsNone(r['unit'])

    def test_condition_or_number_change_at_final_reread_is_rejected(self):
        for mode in ('focus', 'value', 'root', 'field_row', 'code'):
            m = SliderMemory(); changed = False
            address = {'focus':m.slider_s+0x230, 'value':m.slider_s+m.offsets[0],
                'root':int(m.root_info['as3'],0)+0x315, 'field_row':m.slider_rows,
                'code':m.codes[0]}[mode]
            def change(a, size, count):
                nonlocal changed
                if a == address and count >= 2 and not changed:
                    changed = True
                    if mode == 'value': m.pack(address, '<d', .5)
                    elif mode == 'field_row': m.pack(address, '<Q', m.string('_currValue'))
                    else: m.data[address] ^= 1
            m.on_read = change
            with self.subTest(mode=mode), self.assertRaises((ValueError, NativeReadError)): m.gather_slider()

    def test_late_last_callback_deadline_is_rejected(self):
        baseline = SliderMemory(); result = baseline.gather_slider(); total = result['read_count']
        m = SliderMemory(); tick, count = [0.], [0]
        original = m.io.read
        def late(*args):
            raw = original(*args); count[0] += 1
            if count[0] == total: tick[0] = 2.
            return raw
        m.io.read = late
        with patch.object(module.time, 'monotonic', side_effect=lambda: tick[0]):
            with self.assertRaisesRegex(ValueError, 'deadline'): m.gather_slider(max_seconds=1)
        self.assertEqual(count[0], total)

    def test_bounds_short_reads_and_discovery_cache_are_rejected(self):
        for kwargs in ({'max_reads':6001}, {'max_reads':1}, {'max_reads':True},
                       {'max_seconds':4}, {'max_seconds':math.nan}, {'max_seconds':False}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError): SliderMemory().gather_slider(**kwargs)
        m = SliderMemory(); m.io.phase = 'discovery'
        with self.assertRaisesRegex(ValueError, 'uncached_callback'): m.gather_slider()
        m = SliderMemory(); m.io.read = lambda *args: b''
        with self.assertRaisesRegex(ValueError, 'short_read'): m.gather_slider()


if __name__ == '__main__':
    unittest.main()
