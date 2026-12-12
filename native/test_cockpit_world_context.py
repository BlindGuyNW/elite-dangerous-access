"""Invented cockpit ownership with the existing exact service route fixture."""
from hashlib import sha256
import struct
import unittest
from unittest.mock import patch

from native import current_world_activity as world
from native.test_current_world_result import Memory as ResultMemory


class Memory(ResultMemory):
    def __init__(self):
        super().__init__()
        self.resource = self.alloc(0x3b0)
        self.resource_slot = self.alloc(8)
        self.node = self.alloc(24)
        self.cockpit = self.alloc(0x770)
        self.receiver = self.cockpit + world.COCKPIT_RECEIVER_OFFSET
        self.receiver_slot = self.node + 0x10
        self.pack(self.resource_slot, '<Q', self.resource)
        self.pack(self.resource + 8, '<Q', self.node)
        self.pack(self.receiver_slot, '<Q', self.receiver)
        self.pack(self.cockpit, '<3Q', self.module_base + world.COCKPIT_COMPLETE_VTABLE,
                  self.module_base + world.COCKPIT_CONTEXT_VTABLE, self.leaf)
        self.pack(self.receiver, '<Q', self.module_base + world.COCKPIT_RECEIVER_VTABLE)
        self.modules[world.COCKPIT_RECEIVER_VTABLE] = struct.pack('<Q', self.module_base + world.COCKPIT_ADJUST_THUNK)
        self.modules[world.COCKPIT_CONTEXT_VTABLE] = struct.pack('<Q', self.module_base + world.CONTEXT_LEAF)
        self.ctor = b'a' * world.COCKPIT_CTOR_SIZE
        self.modules[world.COCKPIT_CTOR] = self.ctor[:4096]
        self.modules[world.COCKPIT_CTOR + 4096] = self.ctor[4096:]
        self.row = {'list': 'published', 'node': hex(self.node), 'receiver': hex(self.receiver),
                    'receiver_owner_slot': hex(self.receiver_slot),
                    'receiver_vtable_rva': hex(world.COCKPIT_RECEIVER_VTABLE), 'activity_class': None}
        self.rows = [self.row]
        self.tombstones = []
        self.object_calls = []

    def object_fields(self, address, vtable, fields):
        self.object_calls.append((address, vtable, fields))
        return super().object_fields(address, vtable, fields)

    def collect(self):
        chain = {'source_scope': 'registered_ui_button_group_resource', 'resource': hex(self.resource),
                 'resource_owner_slot': hex(self.resource_slot)}

        def current_owners(io, **options):
            assert io.session is self and options['chain'] is chain and options['module_base'] == self.module_base
            # The registered producer is the test precondition. Exercise the
            # real native-shaped owner reads and the cockpit checks below it.
            for row in self.rows:
                address, slot = (int(row[key], 16) for key in ('receiver', 'receiver_owner_slot'))
                io.read(address, 8, slot, address, 8)
            for row in self.tombstones:
                node, slot = (int(row[key], 16) for key in ('node', 'node_owner_slot'))
                io.read(node, 24, slot, node, 24)
            return {'resource': hex(self.resource), 'chain': chain,
                    'receivers': self.rows, 'unique_receiver': None,
                    'receiver_lists': {'published': {'tombstones': self.tombstones},
                                       'pending': {'tombstones': []}}}

        with (
            patch.object(world, 'read_current_activity_owners', side_effect=current_owners),
            patch.object(world, '_SERVICE_RESULT_POOL_CODE', tuple(self.pool_code)),
            patch.object(world, '_SERVICE_SIBLING_LAYOUT_CODE', tuple(self.profiles)),
            patch.object(world, 'COCKPIT_CTOR_SHA256', sha256(self.ctor).hexdigest()),
        ):
            return world.read_current_world_activity(self, chain=chain)


class CockpitTests(unittest.TestCase):
    def test_exact_owned_receiver_rejoins_inline_context_and_full_service(self):
        m = Memory()
        result = m.collect()
        self.assertEqual(result['state'], 'cockpit_published_receiver_context_observed')
        boundary = result['context_boundary']
        self.assertEqual(boundary['state'], 'service_sibling_result_world_writer_layout_observed')
        self.assertEqual(boundary['context'], hex(m.cockpit + 8))
        self.assertEqual(boundary['leaf_result_owner_slot'], hex(m.cockpit + 0x10))
        self.assertEqual(boundary['cockpit_receiver_owner_slot'], hex(m.receiver_slot))
        self.assertEqual(boundary['service_sibling_slot0_model_result'], hex(m.interface))
        self.assertEqual(boundary['service_sibling_result_writer_state_byte_raw'], 1)
        self.assertEqual(m.object_calls, [(m.cockpit, world.COCKPIT_COMPLETE_VTABLE,
                                         ((8, 8), (0x10, 8), (0xb8, 8)))] * 2)
        self.assertGreaterEqual(m.requests.count((m.receiver, 8, m.receiver_slot, m.receiver, 8)), 2)
        self.assertEqual(m.requests.count((m.leaf, 8, m.cockpit + 0x10, m.leaf, 8)), 2)
        self.assertFalse(boundary['cockpit_constructor_executed'])
        self.assertFalse(boundary['method_execution_observed'])
        self.assertFalse(result['actual_writer_execution_verified'])
        self.assertTrue(result['caller_native_end_required'])
        self.assertFalse(result['product_eligible'])
        self.assertIsNone(result['current_world'])

    def test_null_inline_return_leaves_local_world_value_unobserved(self):
        m = Memory()
        m.pack(m.cockpit + 0x10, '<Q', 0)
        result = m.collect()
        self.assertEqual(result['context_boundary']['state'], 'context_leaf_result_null')
        self.assertFalse(any(key[3] == m.leaf for key in m.requests))
        self.assertIsNone(result['current_world'])

    def test_wrong_vptr_or_offset_cannot_use_copied_pointer(self):
        for field in ('primary', 'context', 'receiver', 'offset', 'owner_slot'):
            with self.subTest(field=field):
                m = Memory()
                if field == 'offset':
                    moved = m.receiver + 8
                    m.row['receiver'] = hex(moved)
                    m.pack(moved, '<Q', m.module_base + world.COCKPIT_RECEIVER_VTABLE)
                    m.pack(m.receiver_slot, '<Q', moved)
                elif field == 'owner_slot':
                    wrong_slot = m.alloc(8)
                    m.row['receiver_owner_slot'] = hex(wrong_slot)
                    m.pack(wrong_slot, '<Q', m.receiver)
                else:
                    offset = {'primary': 0, 'context': 8, 'receiver': 0xb8}[field]
                    m.pack(m.cockpit + offset, '<Q', m.module_base + 0x523d780)
                with self.assertRaisesRegex(ValueError, 'cockpit_|fixture_object_vtable_mismatch'):
                    m.collect()
                self.assertFalse(any(key[3] == m.leaf for key in m.requests))

    def test_exact_constructor_split_context_slot_and_adjust_thunk_required(self):
        for rva in (world.COCKPIT_CTOR, world.COCKPIT_CTOR + 4096,
                    world.COCKPIT_CONTEXT_VTABLE, world.COCKPIT_ADJUST_THUNK):
            with self.subTest(rva=hex(rva)):
                m = Memory()
                raw = m.modules[rva]
                m.modules[rva] = bytes([raw[0] ^ 1]) + raw[1:]
                with self.assertRaisesRegex(ValueError, 'constructor_changed|virtual_slot_changed|reviewed_instruction_changed'):
                    m.collect()
                self.assertEqual(m.object_calls, [])

    def test_late_identity_owner_and_return_changes_fail_recheck(self):
        for field in ('receiver_slot', 'context_result', 'packet'):
            with self.subTest(field=field):
                m = Memory()

                def change(address, vtable, fields):
                    if len(m.object_calls) != 2:
                        return
                    if field == 'receiver_slot':
                        m.pack(m.receiver_slot, '<Q', m.receiver + 8)
                    elif field == 'context_result':
                        m.pack(m.cockpit + 0x10, '<Q', 0)
                    else:
                        m.packet_id += 1

                m.on_object = change
                with self.assertRaisesRegex(ValueError, 'fixture_owner_anchor_mismatch|dependency_changed|native_packet_changed'):
                    m.collect()

    def test_pointer_alias_and_range_overflow_fail_before_dereference(self):
        for source in ('inline', 'registration', 'overflow', 'lookup_alias'):
            with self.subTest(source=source):
                m = Memory()
                if source == 'lookup_alias':
                    m.pack(m.leaf + 0x138, '<Q', m.cockpit + 8)
                    expected = 'leaf_result_lookup_object_alias'
                else:
                    address = {'inline': m.cockpit + 0x20, 'registration': m.node,
                               'overflow': (1 << 47) - 8}[source]
                    m.pack(m.cockpit + 0x10, '<Q', address)
                    expected = 'context_leaf_result_alias'
                with self.assertRaisesRegex(ValueError, expected):
                    m.collect()

    def test_published_tombstone_is_owned_even_when_receiver_is_null(self):
        for mode in ('result', 'lookup', 'disjoint'):
            with self.subTest(mode=mode):
                m = Memory()
                node = m.alloc(24) if mode == 'disjoint' else {
                    'result': m.leaf + 0x20, 'lookup': m.lookup + 8,
                }[mode]
                anchor = m.alloc(8)
                m.pack(anchor, '<Q', node)
                m.pack(node, '<3Q', m.resource + 8, anchor, 0)
                m.tombstones.append({'node': hex(node), 'node_owner_slot': hex(anchor)})
                if mode == 'disjoint':
                    self.assertEqual(m.collect()['context_boundary']['service_sibling_result_writer_state_byte_raw'], 1)
                else:
                    expected = {'result': 'context_leaf_result_alias',
                                'lookup': 'leaf_result_lookup_object_alias'}[mode]
                    with self.assertRaisesRegex(ValueError, expected):
                        m.collect()
                    self.assertNotIn(m.leaf if mode == 'result' else m.lookup,
                                     {entry[0] for entry in m.requests})

    def test_pending_or_competing_owner_cannot_promote_cockpit_result(self):
        m = Memory()
        m.row['list'] = 'pending'
        self.assertEqual(m.collect()['state'], 'cockpit_receiver_not_published')
        self.assertEqual(m.object_calls, [])
        for kind in ('same_profile', 'known_activity', 'unrelated_unknown'):
            with self.subTest(kind=kind):
                m = Memory()
                node = m.alloc(24)
                receiver = m.alloc(8)
                m.pack(node + 0x10, '<Q', receiver)
                table = world.COCKPIT_RECEIVER_VTABLE if kind == 'same_profile' else 0x5353158
                m.pack(receiver, '<Q', m.module_base + table)
                m.rows.append({**m.row, 'node': hex(node), 'receiver': hex(receiver),
                               'receiver_owner_slot': hex(node + 0x10), 'receiver_vtable_rva': hex(table),
                               'activity_class': 'MainMenuActivity' if kind == 'known_activity' else None})
                if kind == 'unrelated_unknown':
                    self.assertEqual(m.collect()['context_boundary']['service_sibling_result_writer_state_byte_raw'], 1)
                else:
                    with self.assertRaisesRegex(ValueError, 'cockpit_receiver_ambiguous'):
                        m.collect()
                    self.assertEqual(m.object_calls, [])
