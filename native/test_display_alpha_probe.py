"""Private byte fixtures only; no game, process reader, input or NVDA."""
import json
import math
import struct
import unittest

from native.display_alpha_probe import (ALPHA_BINDING_RVA, ALPHA_NATIVE_RVA, BUILD_ID,
                                 DEFAULT_TRANSFORM_RVA, parse_color_transform,
                                 probe_display_alpha, render_entry_layout)


class Memory:
    def __init__(self, node=0x800c0, alpha=1.):
        self.base, self.display, self.slot = 0x140000000, 0x40000, 0x30000
        self.node, self.data, self.calls, self.counts, self.hook = node, {}, [], {}, None
        self.put(self.slot, struct.pack('<Q', self.display))
        self.put(self.display, struct.pack('<Q', self.base + 0x4def008))
        self.put(self.display + 0x48, struct.pack('<Q', node))
        if node:
            self.put(node, bytes(0x48))
        self.put(self.base + ALPHA_BINDING_RVA, struct.pack('<Qi', self.base + ALPHA_NATIVE_RVA, 0))
        self.put(self.base + DEFAULT_TRANSFORM_RVA, struct.pack('<8f', 1, 1, 1, alpha, 0, 0, 0, 0))

    def put(self, address, raw):
        self.data.update({address + index: byte for index, byte in enumerate(raw)})

    def raw(self, address, size):
        return bytes(self.data[address + index] for index in range(size))

    def read(self, request):
        self.calls.append(request)
        address, size = request['address'], request['size']
        self.counts[address] = self.counts.get(address, 0) + 1
        if self.hook:
            self.hook(request, self.counts[address])
        if request['kind'] == 'anchored':
            self.assert_anchor(request)
        else:
            assert request['kind'] == 'module_rva'
            assert request['build_id'] == BUILD_ID and request['module_base'] == self.base
            assert address == self.base + request['rva']
        return self.raw(address, size)

    def assert_anchor(self, request):
        actual, = struct.unpack('<Q', self.raw(request['owner_slot'], 8))
        assert actual == request['expected_owner'], 'fixture_owner_changed'
        assert 0 <= request['address'] - actual and request['address'] - actual + request['size'] <= request['span']

    def probe(self, **overrides):
        options = dict(build_id=BUILD_ID, module_base=self.base, display=self.display,
                       display_owner_slot=self.slot, expected_vtable_rva=0x4def008)
        options.update(overrides)
        return probe_display_alpha(self.read, **options)


class AlphaFrontierTests(unittest.TestCase):
    def test_nonnull_entry_stops_before_page_even_when_memory_is_available(self):
        memory = Memory()
        # Deliberately supply a plausible all-zero alpha behind the blocked edge.
        memory.put(0x80020, struct.pack('<Q', 0x90000))
        memory.put(0x90038, struct.pack('<Q', 0xa0000))
        memory.put(0xa0050, bytes(32))
        result = memory.probe()
        self.assertEqual(result['status'], 'blocked_missing_page_owner_anchor')
        self.assertTrue(result['endpoint_consistent'])
        self.assertIsNone(result['alpha'])
        self.assertEqual(result['render_entry']['index'], 2)
        self.assertIsNone(result['render_entry']['table'])
        self.assertIsNone(result['render_entry']['selected_state'])
        self.assertFalse(result['default_transform']['applies_to_this_display'])
        self.assertTrue(all(not x['execute'] for x in result['blocked_read_plan']))
        self.assertFalse(any(0x80000 <= x['address'] < memory.node for x in memory.calls))
        self.assertFalse(any(0x90000 <= x['address'] < 0xb0000 for x in memory.calls))

    def test_null_entry_uses_runtime_default_and_keeps_visibility_unknown(self):
        for alpha in (0., .3, 1.):
            memory = Memory(node=0, alpha=alpha)
            result = memory.probe()
            self.assertEqual(result['status'], 'default_branch_observed')
            self.assertAlmostEqual(result['alpha']['alpha_multiplier'], alpha, places=6)
            self.assertTrue(result['default_transform']['applies_to_this_display'])
            self.assertIsNone(result['visible_in_game'])
            self.assertIsNone(result['modal_active'])
            self.assertFalse(result['parent_alpha_accumulated'])
            self.assertFalse(result['product_eligible'])
            self.assertFalse(result['atomic_snapshot'])

    def test_nonfinite_and_outside_range_defaults_are_diagnostic(self):
        for alpha in (math.inf, -math.inf, math.nan, -0.01, 1.01):
            with self.subTest(alpha=alpha):
                result = Memory(node=0, alpha=alpha).probe()
                self.assertEqual(result['status'], 'default_alpha_outside_validated_range')
                self.assertFalse(result['alpha']['alpha_in_unit_interval'])
                self.assertIsNone(result['alpha']['as3_getter_value_candidate'])
                json.dumps(result, allow_nan=False)

    def test_entry_bounds_do_not_turn_arbitrary_pointer_into_a_table_index(self):
        for entry in (0x80020, 0x80038, 0x80ff0):
            memory = Memory(node=entry)
            result = memory.probe()
            self.assertEqual(result['status'], 'blocked_unsupported_entry_layout')
            self.assertEqual(result['render_entry']['index_status'], 'unsupported_entry_layout')
            self.assertIn('render_entry_layout_not_supported', result['diagnostics'])
            self.assertFalse(any(x['address'] == entry for x in memory.calls))
            self.assertIsNone(result['alpha'])
        self.assertEqual(render_entry_layout(0x80030)['index'], 0)
        self.assertEqual(render_entry_layout(0x80fa8)['index'], 55)
        self.assertTrue(render_entry_layout(0x80fa8)['full_stride_within_page'])
        self.assertFalse(render_entry_layout(0x80ff0)['full_stride_within_page'])

    def test_unsupported_build_vtable_or_alignment_makes_no_read(self):
        for values in ({'build_id': 'unknown'}, {'expected_vtable_rva': 0}, {'module_base': True},
                       {'display': 0x40001}, {'display_owner_slot': 0x30001}):
            memory = Memory()
            self.assertEqual(memory.probe(**values)['status'], 'read_or_validation_failed')
            self.assertEqual(memory.calls, [])

    def test_wrong_runtime_vtable_and_getter_target_are_rejected(self):
        for address_kind in ('vtable', 'binding'):
            memory = Memory(node=0)
            address = memory.display if address_kind == 'vtable' else memory.base + ALPHA_BINDING_RVA
            memory.put(address, bytes(8))
            result = memory.probe()
            self.assertEqual(result['status'], 'read_or_validation_failed')
            self.assertIsNone(result['alpha'])

    def test_nonzero_this_adjustment_is_not_silently_ignored(self):
        memory = Memory()
        memory.put(memory.base + ALPHA_BINDING_RVA + 8, struct.pack('<i', 8))
        result = memory.probe()
        self.assertEqual(result['error']['message'], 'runtime_alpha_getter_binding_mismatch')
        self.assertFalse(result['getter_binding']['verified'])

    def test_node_pointer_change_discards_result_before_old_node_reread(self):
        memory = Memory()
        def mutate(request, count):
            if request['address'] == memory.display + 0x48 and count == 2:
                memory.put(memory.display + 0x48, bytes(8))
        memory.hook = mutate
        result = memory.probe()
        self.assertEqual(result['error']['message'], 'render_entry_pointer_changed')
        self.assertEqual(memory.counts[memory.node], 1)
        self.assertFalse(result['endpoint_consistent'])

    def test_entry_header_change_discards_result(self):
        memory = Memory()
        def mutate(request, count):
            if request['address'] == memory.node and count == 2:
                memory.put(memory.node, b'X')
        memory.hook = mutate
        self.assertEqual(memory.probe()['error']['message'], 'render_entry_header_changed')

    def test_runtime_default_change_does_not_become_observed_alpha(self):
        memory = Memory(node=0)
        def mutate(request, count):
            if request['address'] == memory.base + DEFAULT_TRANSFORM_RVA and count == 2:
                memory.put(request['address'] + 12, struct.pack('<f', 0.))
        memory.hook = mutate
        result = memory.probe()
        self.assertEqual(result['error']['message'], 'runtime_module_endpoint_changed')
        self.assertIsNone(result['alpha'])

    def test_reader_failure_is_not_retried_with_an_invented_owner(self):
        memory = Memory()
        def reject_module(request, _):
            if request['kind'] == 'module_rva':
                raise ValueError('module_reader_not_available')
        memory.hook = reject_module
        result = memory.probe()
        self.assertEqual(result['error']['message'], 'module_reader_not_available')
        self.assertEqual(sum(x['kind'] == 'module_rva' for x in memory.calls), 1)
        self.assertEqual(result['requests'][-1]['status'], 'failed')
        self.assertIsNone(result['alpha'])

    def test_short_read_is_failure_and_color_parser_requires_exact_size(self):
        memory = Memory()
        result = probe_display_alpha(lambda _: b'', build_id=BUILD_ID, module_base=memory.base,
                                     display=memory.display, display_owner_slot=memory.slot, expected_vtable_rva=0x4def008)
        self.assertEqual(result['error']['message'], 'short_or_nonbytes_read')
        for raw in (b'', bytes(31), bytes(33), bytearray(32)):
            with self.assertRaises(ValueError):
                parse_color_transform(raw)


if __name__ == '__main__':
    unittest.main()
