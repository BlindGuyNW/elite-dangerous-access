"""Pure callback fixtures; never opens game/process/input/output transports."""
import math
import struct
import unittest

from native.ui_button_ownership import (
    BUILD_ID, BUTTON_GROUP_VTABLE_RVA, COMPONENT_VTABLE_RVAS,
    MANAGER_VTABLE_RVA, RESOURCE_VTABLE_RVA, OwnershipError,
    read_ui_button_ownership,
)


class Memory:
    def __init__(self, count=2):
        self.base, self.resource, self.slot = 0x140000000, 0x20000, 0x10000
        self.manager, self.component = 0x30000, 0x40000
        self.group, self.sentinel = self.manager + 0x5B0, self.manager + 0x5D8
        self.nodes = [0x60000 + 0x100 * i for i in range(count)]
        self.resources = [self.resource] + [0x80000 + 0x1000 * i for i in range(count - 1)]
        if count == 0:
            self.resources = []
        self.data, self.requests, self.time = {}, [], 10.0
        self.before = self.after = None
        self.put(self.slot, struct.pack('<Q', self.resource))
        self.put(self.manager, bytes(0x800))
        self.put(self.component, bytes(0x158))
        self.q(self.manager, self.base + MANAGER_VTABLE_RVA)
        self.q(self.manager + 0x760, self.component)
        self.q(self.manager + 0x790, self.component + 0x58)
        for offset, vtable in COMPONENT_VTABLE_RVAS:
            self.q(self.component + offset, self.base + vtable)
        self.q(self.component + 0x150, self.manager)
        self.q(self.group, self.base + BUTTON_GROUP_VTABLE_RVA)
        for offset, value in ((8, 1), (16, 2), (24, 4), (32, 8)):
            self.q(self.group + offset, value)
        self.q(self.sentinel, self.nodes[0] if count else self.sentinel)
        self.q(self.sentinel + 8, self.nodes[-1] if count else self.sentinel)
        self.put(self.group + 0x39, b'\1')
        self.put(self.group + 0x3C, struct.pack('<I', int(count > 0)))
        self.make_resource(self.resource, 0x100000, flags=8, priority=-15)
        for index, (node, resource) in enumerate(zip(self.nodes, self.resources)):
            if index:
                self.make_resource(resource, 0x100000 + index * 0x100,
                                   flags=0, priority=index - 10)
            self.put(node, struct.pack('<QQQ',
                self.nodes[index + 1] if index + 1 < count else self.sentinel,
                self.nodes[index - 1] if index else self.sentinel, resource))

    def make_resource(self, resource, metadata, *, flags=0, priority=0, tie=0.0):
        self.put(resource, bytes(0x488))
        self.q(resource, self.base + RESOURCE_VTABLE_RVA)
        self.q(resource + 0x100, self.manager)
        self.q(resource + 0x108, metadata)
        self.q(resource + 0xE0, flags)
        self.put(resource + 0x478, b'\1')
        self.put(metadata, bytes(0x1C))
        self.put(metadata + 0x14, struct.pack('<h', priority))
        self.put(metadata + 0x18, struct.pack('<f', tie))

    def put(self, address, data):
        self.data.update({address + i: byte for i, byte in enumerate(data)})

    def q(self, address, value):
        self.put(address, struct.pack('<Q', value))

    def raw(self, address, size):
        return bytes(self.data[address + i] for i in range(size))

    def read(self, address, size, slot, owner, span):
        request = (address, size, slot, owner, span)
        self.requests.append(request)
        if self.before:
            self.before(request)
        if int.from_bytes(self.raw(slot, 8), 'little') != owner:
            raise RuntimeError('fixture_owner_changed')
        assert owner <= address and address + size <= owner + span
        value = self.raw(address, size)
        if self.after:
            self.after(request)
        return value

    def parse(self, **changes):
        options = dict(build_id=BUILD_ID, module_base=self.base, resource=self.resource,
                       owner_slot=self.slot, deadline=13.0, clock=lambda:self.time)
        options.update(changes)
        return read_ui_button_ownership(self.read, **options)


class UiButtonOwnershipTests(unittest.TestCase):
    def test_typed_backlinks_order_mask_and_gate_without_input_claim(self):
        memory = Memory(3)
        result = memory.parse(expected_wrapper_interface=memory.component + 0x58)
        self.assertEqual([int(x['resource'], 0) for x in result['resources']], memory.resources)
        self.assertEqual([x['priority'] for x in result['resources']], [-15, -9, -8])
        self.assertTrue(result['supplied_wrapper_interface_matches'])
        self.assertEqual(result['group']['target_count'], 1)
        self.assertTrue(result['group']['settled'])
        current = result['current_resource']
        self.assertTrue(current['in_button_list'])
        self.assertEqual(current['membership_count'], 1)
        self.assertTrue(current['target_mask_set'])
        self.assertTrue(current['passes_resource_dispatch_gate'])
        for key in ('global_uniqueness', 'modal_order', 'actual_event_delivery', 'input_reaction', 'runtime_semantics'):
            self.assertIsNone(result[key])
        for key in ('product_eligible', 'atomic_snapshot', 'aba_excluded'):
            self.assertIs(result[key], False)
        self.assertTrue(result['caller_recheck_required'])
        self.assertTrue(result['packet_completion_required'])

    def test_mask_and_gate_are_independent_exact_byte_consumers(self):
        for ready, excluded, expected in ((0, 0, False), (1, 0, True), (2, 0, True),
                                           (1, 1, False), (1, 255, False)):
            with self.subTest(ready=ready, excluded=excluded):
                memory = Memory()
                memory.put(memory.resource + 0x478, bytes([ready]))
                memory.put(memory.resource + 0x47C, bytes([excluded]))
                result = memory.parse()
                self.assertTrue(result['current_resource']['target_mask_set'])
                self.assertEqual(result['current_resource']['passes_resource_dispatch_gate'], expected)
                self.assertFalse(result['resources'][1]['target_mask_set'])
                self.assertTrue(result['resources'][1]['passes_resource_dispatch_gate'])

    def test_bit_index_eight_is_not_button_target_mask_eight(self):
        memory = Memory(1)
        memory.q(memory.resource + 0xE0, 0x100)
        memory.put(memory.group + 0x3C, bytes(4))
        result = memory.parse()
        self.assertFalse(result['current_resource']['target_mask_set'])

    def test_metadata_signed_priority_and_negative_finite_tie_preserved(self):
        memory = Memory(1)
        memory.put(0x100014, struct.pack('<h', -32768))
        memory.put(0x100018, struct.pack('<f', -1.25))
        result = memory.parse()
        self.assertEqual(result['current_resource']['priority'], -32768)
        self.assertEqual(result['current_resource']['tie_break'], -1.25)

    def test_verified_empty_list_reports_nonmembership_not_global_absence(self):
        memory = Memory(0)
        result = memory.parse()
        self.assertEqual(result['resources'], [])
        self.assertFalse(result['current_resource']['in_button_list'])
        # The raw Resource flag is preserved, not rewritten from membership.
        self.assertTrue(result['current_resource']['target_mask_set'])
        self.assertIsNone(result['global_uniqueness'])
        self.assertIsNone(result['supplied_wrapper_interface_matches'])

    def test_other_resources_can_be_listed_without_current_resource(self):
        memory = Memory(1)
        replacement = 0x90000
        memory.make_resource(replacement, 0x101000, flags=8)
        memory.q(memory.nodes[0] + 16, replacement)
        result = memory.parse()
        self.assertFalse(result['current_resource']['in_button_list'])
        self.assertEqual(result['resources'][0]['resource'], hex(replacement))

    def test_dirty_list_is_not_settled_even_when_counts_match(self):
        memory = Memory(1)
        memory.put(memory.group + 0x38, b'\1')
        result = memory.parse()
        self.assertFalse(result['group']['settled'])
        self.assertTrue(result['current_resource']['target_mask_set'])

    def test_each_node_uses_real_preceding_next_slot(self):
        memory = Memory(3)
        memory.parse()
        nodes = [r for r in memory.requests if r[0] in memory.nodes and r[1] == 24]
        self.assertEqual(nodes, [(node, 24, memory.sentinel if i == 0 else memory.nodes[i-1], node, 24)
                                 for i, node in enumerate(memory.nodes)])
        for i, item in enumerate(memory.resources):
            self.assertIn((item, 8, memory.nodes[i] + 16, item, 0x488), memory.requests)

    def test_exact_32_node_bound_and_lower_requested_bound(self):
        memory = Memory(32)
        self.assertEqual(len(memory.parse()['resources']), 32)
        memory = Memory(33)
        with self.assertRaisesRegex(OwnershipError, 'button_node_limit'):
            memory.parse()
        self.assertFalse(any(r[0] == memory.nodes[32] for r in memory.requests))
        with self.assertRaisesRegex(OwnershipError, 'button_node_limit'):
            Memory(2).parse(max_nodes=1)

    def test_build_limits_addresses_and_deadlines_fail_before_reads(self):
        cases = [dict(build_id='other'), dict(max_nodes=33), dict(max_nodes=True),
                 dict(max_reads=513), dict(max_reads=0), dict(max_reads=True),
                 dict(module_base=0x140000008), dict(resource=0), dict(resource=0x20001),
                 dict(owner_slot=True), dict(owner_slot=0x10003),
                 dict(expected_wrapper_interface=0), dict(deadline=math.inf),
                 dict(deadline=math.nan), dict(deadline=True), dict(deadline=10.0)]
        for change in cases:
            with self.subTest(change=change):
                memory = Memory()
                with self.assertRaises(OwnershipError):
                    memory.parse(**change)
                self.assertEqual(memory.requests, [])

    def test_each_type_gate_rejects_before_following_unknown_object(self):
        for place in ('resource', 'manager', 'component', 'secondary', 'interface', 'group', 'other_resource'):
            with self.subTest(place=place):
                memory = Memory()
                location = {'resource':memory.resource, 'manager':memory.manager,
                            'component':memory.component, 'secondary':memory.component+8,
                            'interface':memory.component+0x58, 'group':memory.group,
                            'other_resource':memory.resources[1]}[place]
                memory.q(location, memory.base + 0x100)
                with self.assertRaisesRegex(OwnershipError, 'vtable_mismatch'):
                    memory.parse()

    def test_component_backlinks_and_supplied_interface_are_checked(self):
        for offset, base, error in ((0x150, 'component', 'backlink'),
                                    (0x790, 'manager', 'component_interface')):
            with self.subTest(offset=offset):
                memory = Memory()
                memory.q(getattr(memory, base) + offset, 0x77770)
                with self.assertRaisesRegex(OwnershipError, error):
                    memory.parse()
        with self.assertRaisesRegex(OwnershipError, 'supplied_wrapper_interface_mismatch'):
            Memory().parse(expected_wrapper_interface=0x77770)

    def test_every_group_mask_is_exact(self):
        for offset in (8, 16, 24, 32):
            with self.subTest(offset=offset):
                memory = Memory()
                memory.q(memory.group + offset, 0x100)
                with self.assertRaisesRegex(OwnershipError, 'group_masks_mismatch'):
                    memory.parse()

    def test_nonfinite_metadata_rejected_for_current_and_other_resource(self):
        for address in (0x100018, 0x100118):
            for value in (math.nan, math.inf, -math.inf):
                with self.subTest(address=address, value=value):
                    memory = Memory()
                    memory.put(address, struct.pack('<f', value))
                    with self.assertRaisesRegex(OwnershipError, 'metadata_priority_nonfinite'):
                        memory.parse()

    def test_metadata_null_or_unaligned_is_not_an_empty_record(self):
        for pointer in (0, 0x100001):
            with self.subTest(pointer=pointer):
                memory = Memory()
                memory.q(memory.resource + 0x108, pointer)
                with self.assertRaisesRegex(OwnershipError, 'invalid_metadata'):
                    memory.parse()

    def test_null_unaligned_and_cycle_node_fail_closed(self):
        for target, reason in ((0, 'invalid_button_node'), (0x60003, 'invalid_button_node'),
                               (0x60000, 'button_node_cycle')):
            with self.subTest(target=target):
                memory = Memory(1)
                memory.q(memory.nodes[0], target)
                with self.assertRaisesRegex(OwnershipError, reason):
                    memory.parse()

    def test_previous_and_tail_including_empty_sentinel_must_match(self):
        memory = Memory()
        memory.q(memory.nodes[1] + 8, memory.sentinel)
        with self.assertRaisesRegex(OwnershipError, 'button_node_previous_mismatch'):
            memory.parse()
        for count in (0, 2):
            with self.subTest(count=count):
                memory = Memory(count)
                memory.q(memory.sentinel + 8, 0x99990)
                with self.assertRaisesRegex(OwnershipError, 'button_list_tail_mismatch'):
                    memory.parse()

    def test_duplicate_resource_rejected_even_with_distinct_nodes(self):
        memory = Memory()
        memory.q(memory.nodes[1] + 16, memory.resource)
        with self.assertRaisesRegex(OwnershipError, 'duplicate_list_resource'):
            memory.parse()

    def test_every_list_resource_must_belong_to_same_manager(self):
        memory = Memory()
        memory.q(memory.resources[1] + 0x100, 0x90000)
        with self.assertRaisesRegex(OwnershipError, 'list_resource_manager_mismatch'):
            memory.parse()

    def test_target_count_mismatch_rejected_including_dirty_state(self):
        for dirty in (0, 1):
            with self.subTest(dirty=dirty):
                memory = Memory()
                memory.put(memory.group + 0x38, bytes([dirty]))
                memory.put(memory.group + 0x3C, struct.pack('<I', 2))
                with self.assertRaisesRegex(OwnershipError, 'button_target_count_mismatch'):
                    memory.parse()

    def test_owner_change_callback_exception_propagates_without_retry(self):
        memory = Memory()
        def change(request):
            if request[0] == memory.nodes[0]:
                memory.q(memory.sentinel, 0)
        memory.before = change
        with self.assertRaisesRegex(RuntimeError, 'fixture_owner_changed'):
            memory.parse()
        self.assertEqual(sum(r[0] == memory.nodes[0] for r in memory.requests), 1)

    def test_current_resource_changed_between_initial_and_list_observation(self):
        memory = Memory()
        def change(request):
            if request[0] == memory.nodes[0]:
                memory.put(memory.resource + 0x478, b'\0')
        memory.before = change
        with self.assertRaisesRegex(OwnershipError, 'current_resource_observation_changed'):
            memory.parse()

    def test_short_and_nonbytes_results_cannot_be_parsed(self):
        for value in (b'', bytearray(8), '00000000', None):
            with self.subTest(value=value):
                memory = Memory()
                with self.assertRaisesRegex(OwnershipError, 'short_or_nonbytes_read'):
                    read_ui_button_ownership(lambda *args:value, build_id=BUILD_ID,
                        module_base=memory.base, resource=memory.resource, owner_slot=memory.slot,
                        deadline=13.0, clock=lambda:10.0)

    def test_read_limit_does_not_make_one_extra_call(self):
        memory = Memory()
        with self.assertRaisesRegex(OwnershipError, 'observation_read_limit'):
            memory.parse(max_reads=5)
        self.assertEqual(len(memory.requests), 5)

    def test_caller_deadline_and_hard_three_seconds_checked_after_last_read(self):
        for deadline, delay in ((11.0, 1.0), (100.0, 3.0)):
            with self.subTest(deadline=deadline):
                memory = Memory(0)
                def delay_final(request):
                    if request[0] == memory.group:
                        memory.time += delay
                memory.after = delay_final
                with self.assertRaisesRegex(OwnershipError, 'observation_deadline_exceeded'):
                    memory.parse(deadline=deadline)
                self.assertEqual(memory.requests[-1][0], memory.group)

    def test_deadline_checked_before_next_read_and_nonmonotonic_clock_rejected(self):
        memory = Memory()
        ticks = iter([10.0, 10.0, 10.5, 13.0])
        with self.assertRaisesRegex(OwnershipError, 'observation_deadline_exceeded'):
            memory.parse(clock=lambda:next(ticks))
        self.assertEqual(len(memory.requests), 1)
        memory = Memory()
        ticks = iter([10.0, 9.0])
        with self.assertRaisesRegex(OwnershipError, 'clock_moved_backwards'):
            memory.parse(clock=lambda:next(ticks))
        self.assertEqual(memory.requests, [])

    def test_user_address_range_overflow_is_rejected_before_callback(self):
        memory = Memory()
        with self.assertRaisesRegex(OwnershipError, 'read_range_overflow'):
            memory.parse(resource=(1 << 47) - 8)
        self.assertEqual(memory.requests, [])


if __name__ == '__main__':
    unittest.main()
