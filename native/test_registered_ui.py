"""Invented registered-manager bytes only; no process, input, NVDA or VM calls.

The tests borrow fixture builders, never their process-running test cases. A
real node+16 pointer owns every Resource read; no synthetic Activity or wrapper
is supplied to the registered path. All returned observations are provisional
until the caller's uncached recheck and native packet completion.
"""
from __future__ import annotations

import copy
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

from native.test_control_options_probe import OptionsMemory
from native.test_help_menu_probe import HelpMemory
from native.test_home_discovery import HomeMemory
from native.test_ui_button_ownership import Memory as ButtonMemory

from elite_access.native_client import NativeReadError
from native.current_menu_probe import Limits, MenuPacket
from native.control_options_probe import ControlOptionsPacket
from native.home_discovery import HomeDiscoveryPacket
from native.menu_discovery import DiscoveryPacket
from native.menu_watch_probe import WatchReads
from native.registered_ui import (
    RegisteredInputPacket, RegisteredResourceChain, read_registered_buttons,
)
from native.ui_button_ownership import (
    BUTTON_GROUP_VTABLE_RVA, COMPONENT_VTABLE_RVAS, MANAGER_VTABLE_RVA,
    RESOURCE_VTABLE_RVA,
)
from native.ui_input_callback_registry import (
    INTERFACE_VTABLE, REGISTRY_VTABLE, handle_hash,
)


LIMITS = Limits(max_requests=6000, max_seconds=15, max_depth=32, max_children=256)
REJECTED = (ValueError, NativeReadError, RuntimeError)


class GroupMemory(ButtonMemory):
    """Reuse the independently built linked list with a genuine C+150 owner."""

    def __init__(self, count=2):
        super().__init__(count)
        self.command_id = 0
        self.module_base = self.base

    def read(self, *args):
        self.command_id += 1
        return super().read(*args)

    @property
    def descriptor(self):
        return {'manager': hex(self.manager),
                'manager_owner_slot': hex(self.component + 0x150),
                'component': hex(self.component)}

    def inspect(self, io=None):
        io = io or WatchReads(self, LIMITS)
        return read_registered_buttons(io, self.base, self.descriptor), io


class RegisteredOptionsMemory(OptionsMemory):
    """Current Options graph plus an independently allocated manager/registry."""

    def __init__(self, count=2):
        super().__init__()
        self.manager, self.component = self.alloc(0x800), self.alloc(0x158)
        self.group, self.sentinel = self.manager + 0x5b0, self.manager + 0x5d8
        self.pack(self.manager, '<Q', self.module_base + MANAGER_VTABLE_RVA)
        self.pack(self.manager + 0x760, '<Q', self.component)
        self.pack(self.manager + 0x790, '<Q', self.component + 0x58)
        for offset, vt in COMPONENT_VTABLE_RVAS:
            self.pack(self.component + offset, '<Q', self.module_base + vt)
        self.pack(self.component + 0x150, '<Q', self.manager)
        self.pack(self.group, '<5Q', self.module_base + BUTTON_GROUP_VTABLE_RVA, 1, 2, 4, 8)
        self.resources = [self.alloc(0x800) for _ in range(count)]
        self.resource = self.resources[0]
        self.button_nodes = [self.alloc(24) for _ in self.resources]
        for index, (resource, node) in enumerate(zip(self.resources, self.button_nodes)):
            metadata = self.alloc(0x20)
            self.pack(resource, '<Q', self.module_base + RESOURCE_VTABLE_RVA)
            self.pack(resource + 0x100, '<2Q', self.manager, metadata)
            self.pack(resource + 0x110, '<Q', resource)
            self.pack(resource + 0xe0, '<Q', 8 if index == 0 else 0)
            self.pack(resource + 0x478, '<B', 1)
            self.pack(metadata + 0x14, '<h', index - 12)
            self.pack(metadata + 0x18, '<f', index / 4)
            self.pack(node, '<3Q',
                      self.button_nodes[index + 1] if index + 1 < count else self.sentinel,
                      self.button_nodes[index - 1] if index else self.sentinel, resource)
        self.pack(self.sentinel, '<2Q', self.button_nodes[0], self.button_nodes[-1])
        self.pack(self.group + 0x3c, '<I', 1)
        self.pack(self.resource + 0x3a8, '<Q', self.holder)
        # Preserve the old Activity path for the explicit compatibility test.
        self.pack(self.wrapper + 0x28, '<Q', self.resource)
        self.pack(self.handle + 8, '<Q', self.resource)
        self.pack(self.resource + 0x788, '<I', 0x18273645)
        method_table, method_values = self.alloc(24), self.alloc(32)
        self.pack(self.root_t + 0xb8, '<Q', method_table)
        self.pack(method_table, '<3Q', self.root_t, method_values, 1)
        self.install_registry()
        self.object_calls = []
        self.forbid_activity = True
        self.command_id, self.requests, self.counts = 0, [], {}

    def install_registry(self):
        # Native callback storage is intentionally different from AS3 root
        # methods. The root fixture has no named input methods; that absence
        # must not erase or reinterpret the Resource's current opaque Values.
        self.registry, self.buckets = self.alloc(0x98), self.alloc(17 * 8)
        self.hash_nodes = [self.alloc(0x20), self.alloc(0x20)]
        self.callback = self.alloc(0x40)
        self.handles = (19825, 19824)
        self.pack(self.resource + 0x4e0, '<Q', self.module_base + INTERFACE_VTABLE)
        self.pack(self.resource + 0x5c0, '<Q', self.resource)
        self.pack(self.resource + 0x600, '<Q', self.registry)
        self.pack(self.resource + 0x648, '<2H', *self.handles)
        self.pack(self.registry, '<Q', self.module_base + REGISTRY_VTABLE)
        self.pack(self.registry + 0x10, '<Q', self.resource + 0x4e0)
        self.pack(self.registry + 0x30, '<2Q', self.buckets, 17)
        self.pack(self.registry + 0x48, '<Q', 2)
        self.pack(self.registry + 0x58, '<B', 1)
        for index in range(17):
            self.pack(self.buckets + index * 8, '<Q', self.buckets + index * 8)
        for node, handle in zip(self.hash_nodes, self.handles):
            slot = self.buckets + 8 * (handle_hash(handle) % 17)
            self.pack(node, '<QH', struct.unpack_from('<Q', self.data, slot)[0], handle)
            self.pack(slot, '<Q', node)
            self.pack(node + 0x10, '<2Q', node + 0x10, node + 0x10)
        sentinel = self.hash_nodes[0] + 0x10
        self.pack(sentinel, '<2Q', self.callback, self.callback)
        self.pack(self.callback, '<2Q', sentinel, sentinel)
        self.pack(self.callback + 0x20, '<Q', 0x71000)
        self.pack(self.callback + 0x28, '<I', 0x49)
        self.pack(self.callback + 0x30, '<2Q', 0x72002, 321)

    @property
    def descriptor(self):
        return {'manager': hex(self.manager),
                'manager_owner_slot': hex(self.component + 0x150),
                'component': hex(self.component)}

    @property
    def seed(self):
        return {'resource': hex(self.resource),
                'resource_owner_slot': hex(self.button_nodes[0] + 16),
                'manager': hex(self.manager)}

    def object_fields(self, address, vtable_rva, fields):
        self.object_calls.append((address, vtable_rva, tuple(fields)))
        if self.forbid_activity:
            raise AssertionError('registered route attempted an Activity/object bootstrap')
        return super().object_fields(address, vtable_rva, fields)

    def chain(self, io=None):
        io = io or WatchReads(self, LIMITS)
        chain = RegisteredResourceChain(io, self.module_base, [])
        return chain.chain(self.resource, self.button_nodes[0] + 16, self.manager), io


class RegisteredGroupTests(unittest.TestCase):
    def test_complete_group_preserves_all_rows_and_real_node_owner_slots(self):
        memory = GroupMemory(3)
        result, io = memory.inspect()
        self.assertEqual([int(row['resource'], 0) for row in result['resources']], memory.resources)
        self.assertEqual(len(result['resources']), 3)
        self.assertTrue(result['settled'])
        self.assertFalse(result['product_eligible'])
        self.assertNotIn('focused_candidate', result)
        for node, resource in zip(memory.nodes, memory.resources):
            self.assertTrue(any(a == resource and slot == node + 16 and owner == resource
                                for a, size, slot, owner, span in memory.requests))
        self.assertEqual(memory.requests[0][2], memory.component + 0x150)
        io.recheck()

    def test_empty_group_is_current_local_absence_without_invented_resource(self):
        memory = GroupMemory(0)
        result, io = memory.inspect()
        self.assertEqual(result['state'], 'empty_button_group')
        self.assertEqual(result['resources'], [])
        self.assertFalse(result['product_eligible'])
        self.assertFalse(any(a == memory.resource for a, *_ in memory.requests))
        io.recheck()

    def test_empty_and_nonempty_both_require_same_component_backlinks_and_types(self):
        for count in (0, 2):
            for mutation in ('manager_backlink', 'interface', 'component_type', 'component_owner'):
                memory = GroupMemory(count)
                address, value = {
                    'manager_backlink': (memory.manager + 0x760, memory.component + 8),
                    'interface': (memory.manager + 0x790, memory.component),
                    'component_type': (memory.component + 0x58, memory.base + 0x111111),
                    'component_owner': (memory.component + 0x150, memory.manager + 8),
                }[mutation]
                memory.q(address, value)
                with self.subTest(count=count, mutation=mutation), self.assertRaises(REJECTED):
                    memory.inspect()

    def test_component_descriptor_cannot_name_an_unrelated_component(self):
        for count in (0, 1):
            memory = GroupMemory(count)
            descriptor = {**memory.descriptor, 'component': hex(memory.component + 8)}
            with self.subTest(count=count), self.assertRaises(REJECTED):
                read_registered_buttons(WatchReads(memory, LIMITS), memory.base, descriptor)

    def test_dirty_group_is_diagnostic_unsettled_even_when_empty(self):
        for count in (0, 2):
            memory = GroupMemory(count)
            memory.put(memory.group + 0x38, b'\1')
            result, _ = memory.inspect()
            self.assertFalse(result['settled'])
            self.assertFalse(result['product_eligible'])

    def test_empty_sentinel_tail_and_target_count_must_agree(self):
        for mutation in ('tail', 'count'):
            memory = GroupMemory(0)
            if mutation == 'tail': memory.q(memory.sentinel + 8, memory.sentinel + 8)
            else: memory.put(memory.group + 0x3c, struct.pack('<I', 1))
            with self.subTest(mutation=mutation), self.assertRaises(REJECTED): memory.inspect()

    def test_nonempty_prev_tail_cycle_duplicate_target_and_count_fail(self):
        for mutation in ('first_prev', 'next_prev', 'tail', 'cycle', 'duplicate_resource', 'count', 'resource_manager'):
            memory = GroupMemory(2)
            if mutation == 'first_prev': memory.q(memory.nodes[0] + 8, memory.nodes[0])
            elif mutation == 'next_prev': memory.q(memory.nodes[1] + 8, memory.sentinel)
            elif mutation == 'tail': memory.q(memory.sentinel + 8, memory.nodes[0])
            elif mutation == 'cycle': memory.q(memory.nodes[1], memory.nodes[0])
            elif mutation == 'duplicate_resource': memory.q(memory.nodes[1] + 16, memory.resource)
            elif mutation == 'count': memory.put(memory.group + 0x3c, struct.pack('<I', 2))
            else: memory.q(memory.resources[1] + 0x100, memory.manager + 8)
            with self.subTest(mutation=mutation), self.assertRaises(REJECTED): memory.inspect()

    def test_manager_type_masks_and_real_manager_owner_are_required(self):
        for mutation in ('manager_type', 'group_type', 'mask', 'owner'):
            memory = GroupMemory(1)
            at = {'manager_type': memory.manager, 'group_type': memory.group,
                  'mask': memory.group + 32, 'owner': memory.component + 0x150}[mutation]
            memory.q(at, 0)
            with self.subTest(mutation=mutation), self.assertRaises(REJECTED): memory.inspect()

    def test_group_and_node_change_after_collection_is_caught_by_uncached_recheck(self):
        for mutation in ('dirty', 'node'):
            memory = GroupMemory(2)
            result, io = memory.inspect()
            self.assertEqual(len(result['resources']), 2)
            if mutation == 'dirty': memory.put(memory.group + 0x38, b'\1')
            else: memory.q(memory.nodes[1] + 16, memory.resource)
            with self.subTest(mutation=mutation), self.assertRaises(REJECTED): io.recheck()


class RegisteredChainTests(unittest.TestCase):
    def test_real_resource_to_movie_root_chain_needs_no_activity_or_wrapper(self):
        memory = RegisteredOptionsMemory()
        chain, io = memory.chain()
        self.assertEqual(chain['root'], hex(memory.root))
        self.assertEqual(chain['resource_owner_slot'], hex(memory.button_nodes[0] + 16))
        self.assertNotIn('activity', chain)
        self.assertNotIn('wrapper', chain)
        self.assertEqual(chain['activity_manager_ownership'], 'not_observed')
        self.assertFalse(chain['active_view_verified'])
        self.assertFalse(chain['product_eligible'])
        self.assertEqual(memory.object_calls, [])
        self.assertFalse(any(a in (memory.activity, memory.wrapper, memory.handle)
                             for a, *_ in memory.requests))
        io.recheck()

    def test_null_holder_is_unknown_not_fake_owner_or_ready_movie(self):
        memory = RegisteredOptionsMemory()
        memory.pack(memory.resource + 0x3a8, '<Q', 0)
        with self.assertRaisesRegex(ValueError, 'null_or_unaligned_pointer'): memory.chain()
        self.assertFalse(any(a == 0 for a, *_ in memory.requests))

    def test_typed_manager_holder_movie_stage_and_backlinks_required(self):
        for mutation in ('owner_slot', 'resource_type', 'manager', 'holder_type', 'movie_type',
                         'script_type', 'script_backlink', 'stage_type', 'root_type', 'root_backlink'):
            memory = RegisteredOptionsMemory()
            addresses = {'owner_slot': memory.button_nodes[0] + 16, 'resource_type': memory.resource,
                         'manager': memory.resource + 0x100, 'holder_type': memory.holder,
                         'movie_type': memory.movie, 'script_type': memory.script_root,
                         'script_backlink': memory.script_root + 0x10, 'stage_type': memory.stage,
                         'root_type': memory.root, 'root_backlink': memory.root + 0x38}
            memory.pack(addresses[mutation], '<Q', memory.manager + 8)
            with self.subTest(mutation=mutation), self.assertRaises(REJECTED): memory.chain()

    def test_same_typed_holder_replacement_requires_a_new_packet(self):
        memory = RegisteredOptionsMemory()
        original, io = memory.chain()
        replacement = memory.alloc(0x20)
        memory.data[replacement:replacement + 0x20] = memory.data[memory.holder:memory.holder + 0x20]
        memory.pack(memory.resource + 0x3a8, '<Q', replacement)
        with self.assertRaises(REJECTED): io.recheck()
        fresh, _ = memory.chain()
        self.assertNotEqual(original['holder'], fresh['holder'])
        self.assertEqual(fresh['root'], original['root'])
        self.assertEqual(fresh['object_lifetime'], 'unproven')

    def test_late_stage_or_root_backlink_changes_invalidate_the_old_packet(self):
        for address_name in ('stage', 'root_backlink'):
            memory = RegisteredOptionsMemory()
            _, io = memory.chain()
            memory.pack(memory.stage if address_name == 'stage' else memory.root + 0x38, '<Q', 0)
            with self.subTest(address_name=address_name), self.assertRaises(REJECTED): io.recheck()

    def test_scope_owner_can_supply_current_chain_without_any_activity_latch(self):
        memory = RegisteredOptionsMemory()
        chain, io = memory.chain()
        packet = ControlOptionsPacket(io, memory.module_base)
        current = packet.collect_current_chain(chain, ['content'], True, ('_skin', 'nativeTextField'))
        self.assertEqual(current['focused_leaf_candidate']['as3'], memory.leaves[1]['as3'])
        self.assertEqual(current['nodes'][-1]['text'], memory.texts[1])
        self.assertNotIn('activity', current['chain'])
        self.assertEqual(memory.object_calls, [])
        io.recheck()


class RegisteredInputTests(unittest.TestCase):
    def test_opaque_callback_registry_uses_same_actual_resource_node_owner(self):
        memory = RegisteredOptionsMemory()
        io = WatchReads(memory, LIMITS)
        group = read_registered_buttons(io, memory.module_base, memory.descriptor)
        current = RegisteredInputPacket(io, memory.module_base, memory.seed,
                                        'OptionScreen2App', callbacks=True).collect(None)
        self.assertEqual(current['chain']['resource'], hex(memory.resource))
        self.assertEqual(len(group['resources']), 2)
        registry = current['callback_registry']
        self.assertEqual(registry['resource_owner_slot'], hex(memory.button_nodes[0] + 16))
        callback = registry['methods']['OnInputButton']['callbacks'][0]
        self.assertEqual(callback['value_address'], hex(memory.callback + 0x10))
        self.assertEqual(callback['payload_raw'], '0x72002')
        self.assertEqual(callback['aux_raw'], hex(321))
        self.assertEqual(registry['methods']['ReceivingButtons']['state'], 'empty_callback_list')
        self.assertIsNone(callback['as3_receiver'])
        for method in current['root_methods']['methods'].values():
            self.assertEqual(method['state'], 'absent_in_complete_current_catalog')
        self.assertFalse(registry['input_delivery_verified'])
        self.assertFalse(registry['product_eligible'])
        self.assertEqual(memory.object_calls, [])
        resource_requests = [request for request in memory.requests if request[3] == memory.resource]
        self.assertTrue(resource_requests)
        self.assertTrue(all(request[2] == memory.button_nodes[0] + 16 for request in resource_requests))
        io.recheck()

    def test_callback_target_adapter_receives_current_value_without_activity(self):
        memory = RegisteredOptionsMemory()
        io = WatchReads(memory, LIMITS)
        with patch('native.ui_input_receiver_probe.read_bound_callback_target',
                   return_value={'fixture_only': True, 'product_eligible': False}) as target:
            current = RegisteredInputPacket(io, memory.module_base, memory.seed,
                'OptionScreen2App', callback_metadata=True).collect(None)
        target.assert_called_once()
        self.assertEqual(target.call_args.kwargs['callback']['node'], hex(memory.callback))
        self.assertEqual(target.call_args.kwargs['callback']['owner_slot'], hex(memory.hash_nodes[0] + 0x10))
        self.assertFalse(target.call_args.kwargs['include_original_abc'])
        self.assertTrue(target.call_args.kwargs['read_field_values'])
        self.assertNotIn('activity', current['chain'])
        io.recheck()

    def test_activity_argument_and_unknown_root_class_are_rejected_before_reads(self):
        memory = RegisteredOptionsMemory()
        io = WatchReads(memory, LIMITS)
        packet = RegisteredInputPacket(io, memory.module_base, memory.seed, 'OptionScreen2App')
        with self.assertRaisesRegex(ValueError, 'does_not_accept_activity'): packet.collect(memory.activity)
        self.assertEqual(memory.requests, [])
        with self.assertRaisesRegex(ValueError, 'root_class_unsupported'):
            RegisteredInputPacket(io, memory.module_base, memory.seed, 'FixtureUnsupported')
        self.assertEqual(memory.requests, [])

    def test_wrong_actual_root_class_and_invoke_backlink_do_not_pass(self):
        for mutation in ('root_class', 'resource_backlink'):
            memory = RegisteredOptionsMemory()
            if mutation == 'root_class':
                memory.pack(memory.root_t + 0xe0, '<Q', memory.string('OtherScreen'))
            else: memory.pack(memory.resource + 0x110, '<Q', memory.resources[1])
            packet = RegisteredInputPacket(WatchReads(memory, LIMITS), memory.module_base,
                                           memory.seed, 'OptionScreen2App', callbacks=True)
            with self.subTest(mutation=mutation), self.assertRaises(REJECTED): packet.collect(None)

    def test_callback_resource_registry_owner_and_late_value_change_are_rejected(self):
        for mutation in ('registry_owner', 'callback_previous', 'late_payload'):
            memory = RegisteredOptionsMemory()
            io = WatchReads(memory, LIMITS)
            if mutation == 'registry_owner': memory.pack(memory.registry + 0x10, '<Q', memory.resources[1] + 0x4e0)
            elif mutation == 'callback_previous': memory.pack(memory.callback + 8, '<Q', memory.callback)
            packet = RegisteredInputPacket(io, memory.module_base, memory.seed, 'OptionScreen2App', callbacks=True)
            if mutation == 'late_payload':
                packet.collect(None)
                memory.pack(memory.callback + 0x30, '<Q', 0x73002)
                with self.assertRaises(REJECTED): io.recheck()
            else:
                with self.subTest(mutation=mutation), self.assertRaises(REJECTED): packet.collect(None)


class CurrentChainRefactorTests(unittest.TestCase):
    def test_existing_options_activity_entry_matches_current_chain_entry(self):
        memory = OptionsMemory()
        old = ControlOptionsPacket(WatchReads(memory, LIMITS), memory.module_base)
        expected = old.collect_path(memory.activity, ['content'], True, ('_skin', 'nativeTextField'))
        io = WatchReads(memory, LIMITS)
        new = ControlOptionsPacket(io, memory.module_base)
        actual = new.collect_current_chain(copy.deepcopy(expected['chain']), ['content'], True,
                                           ('_skin', 'nativeTextField'))
        self.assertEqual(actual, expected)
        io.recheck()

    def test_existing_home_and_help_activity_entries_preserve_all_artifacts(self):
        for fixture, packet_type in ((HomeMemory, HomeDiscoveryPacket), (HelpMemory, DiscoveryPacket)):
            memory = fixture()
            first = packet_type(WatchReads(memory, LIMITS), memory.module_base)
            expected = first.collect(memory.activity)
            io = WatchReads(memory, LIMITS)
            second = packet_type(io, memory.module_base)
            actual = second.collect_current_chain(copy.deepcopy(expected['chain']))
            with self.subTest(fixture=fixture.__name__):
                self.assertEqual(actual, expected)
                self.assertEqual(second.artifacts, first.artifacts)
            io.recheck()

    def test_existing_home_help_activity_latch_is_not_silently_removed(self):
        for fixture, packet_type in ((HomeMemory, HomeDiscoveryPacket), (HelpMemory, DiscoveryPacket)):
            memory = fixture()
            memory.pack(memory.activity + 0x79, '<B', 0)
            with self.subTest(fixture=fixture.__name__), self.assertRaisesRegex(ValueError, 'activation_latch_false'):
                packet_type(WatchReads(memory, LIMITS), memory.module_base).collect(memory.activity)

    def test_current_chain_home_help_need_no_activity_key_and_do_not_invent_one(self):
        for fixture, packet_type in ((HomeMemory, HomeDiscoveryPacket), (HelpMemory, DiscoveryPacket)):
            memory = fixture()
            io = WatchReads(memory, LIMITS)
            chain = MenuPacket(io, memory.module_base, []).chain(memory.activity)
            minimal = {key: chain[key] for key in ('resource', 'movie', 'script_root', 'root', 'root_owner_slot')}
            minimal.update(source_scope='fixture_registered_resource', active_view_verified=False,
                           product_eligible=False, object_lifetime='unproven')
            packet = packet_type(io, memory.module_base)
            with patch.object(memory, 'object_fields', side_effect=AssertionError('unexpected Activity read')):
                result = packet.collect_current_chain(minimal)
            self.assertNotIn('activity', result['chain'])
            self.assertNotIn('activation_latch_candidate', result['chain'])
            self.assertFalse(result['chain']['active_view_verified'])
            io.recheck()


if __name__ == '__main__':
    unittest.main()
