"""Synthetic owned memory only; no game, process or GUI APIs."""
import hashlib
import struct
import unittest
from unittest.mock import patch

from native import current_world_activity as module
from native.test_activity_lifecycle import LifecycleMemory
from native.current_menu_probe import Limits


class Memory(LifecycleMemory):
    def __init__(self):
        super().__init__(unknown=False)
        self.phase = module.PHASE
        self.session, self.limits = self, Limits()
        self.context = self.alloc(8)
        self.pack(self.parent + 0x48, '<Q', self.context)
        self.context_vt, self.context_target = 0x5200000, 0x200000
        self.pack(self.context, '<Q', self.module_base + self.context_vt)
        self.modules = {rva: bytes.fromhex(hex_raw) for rva, hex_raw in module._CODE.items()}
        self.modules[0x1d4e660] = bytes.fromhex('488d0591784e03c3')
        self.modules[0x5235ef8] = b'IsInGameActivity\0'
        for table, offset, target in ((self.context_vt, 0, self.context_target),
                (module.CONTEXT_VTABLE, 0, 0x6f1580),
                (module.SETTER_VTABLE, 8, 0x1d4e660), (module.SETTER_VTABLE, 0x60, 0x1d84c00),
                (0x523d680, 0x48, 0x1d5bbb0), (module.WRITER_VTABLE, 0x18, 0x1d7bdf0),
                (module.READER_VTABLE, 0x18, 0xf85d80)):
            self.modules[table + offset] = (self.module_base + target).to_bytes(8, 'little')
        self.state = self.alloc(0x70)
        self.interface = self.state + 0x58
        for offset, vtable in ((0, module.STATE_VTABLE), (8, 0x523d680),
                (0x58, module.WRITER_VTABLE), (0x60, module.READER_VTABLE)):
            self.pack(self.state + offset, '<Q', self.module_base + vtable)
        self.pack(self.state + 0x68, '<B', 1)
        self.begin(2048, 3000)

    def module_read(self, rva, size):
        self.command_id += 1
        raw = self.modules[rva]
        if len(raw) != size:
            raise AssertionError('fixture wrong module span')
        return raw

    def setter(self, index=2, flag=1):
        activity = self.alloc(0x30)
        self.members[index] = activity
        self.pack(self.nodes[index] + 0x10, '<Q', activity)
        self.pack(activity, '<3Q', self.module_base + module.SETTER_VTABLE, self.parent, self.keys[index])
        self.pack(activity + 0x1c, '<B', flag)
        self.pack(activity + 0x20, '<Q', self.interface)
        return activity

    def collect(self, *, published=True, unique=True, activity_class=None):
        chain = object()
        name = activity_class or module.ACTIVITY_TYPES[self.vtable]
        secondary = module._ACTIVITY_LAYOUT.get(self.vtable, (0,))[0]
        row = {'activity': hex(self.activity), 'activity_vtable_rva': hex(self.vtable),
               'receiver_vtable_rva': hex(secondary), 'activity_class': name,
               'list': 'published' if published else 'pending'}
        if not published and self.vtable in module._ACTIVITY_LAYOUT:
            secondary, ctor, _, _, getter, code, literal = module._ACTIVITY_LAYOUT[self.vtable]
            self.modules.setdefault(ctor, b'invented same-this code')
            self.modules[getter] = bytes.fromhex(code)
            self.modules[literal] = module.ACTIVITY_TYPES[self.vtable].encode('ascii')+b'\0'
            self.modules[self.vtable+8] = struct.pack('<Q', self.module_base+getter)
            profile = (secondary,ctor,len(self.modules[ctor]),hashlib.sha256(b'invented same-this code').hexdigest(),
                       getter,code,literal)
        else:
            profile = None
        def resource_owner(guard, **kwargs):
            assert guard.session is self and kwargs['chain'] is chain
            return {'unique_receiver': row if unique else None, 'receivers': [row],
                    'receiver_count': 1, 'receiver_lists': {'pending': {'node_count': int(not published)}}}
        layouts = dict(module._ACTIVITY_LAYOUT)
        if profile is not None:
            layouts[self.vtable] = profile
        with patch.object(module, 'read_current_activity_owners', side_effect=resource_owner), \
                patch.object(module, '_ACTIVITY_LAYOUT', layouts):
            return module.read_current_world_activity(self, chain=chain)

    def service_route(self, *, target=0x200000):
        self.context = self.alloc(0x10)
        self.returned = self.alloc(8)
        self.pack(self.parent+0x48, '<Q', self.context)
        self.pack(self.context, '<2Q', self.module_base+module.CONTEXT_LEAF_TABLE, self.returned)
        self.returned_vt = 0x5202000
        self.pack(self.returned, '<Q', self.module_base+self.returned_vt)
        self.modules[module.CONTEXT_LEAF_TABLE] = struct.pack('<Q', self.module_base+module.CONTEXT_LEAF)
        self.modules[self.returned_vt+0x20] = struct.pack('<Q', self.module_base+target)
        self.modules[module.SERVICE_PROVIDER_KEY] = struct.pack('<I', 18)
        self.modules[module.SETTER_LOOKUP_KEY] = struct.pack('<I', 23)
        self.modules[target] = bytes(range(24))
        return self.context, self.returned


class CurrentWorldActivityTests(unittest.TestCase):
    def test_same_owned_setter_reads_raw_state_without_promoting_world(self):
        memory = Memory()
        setter = memory.setter()
        memory.pack(memory.keys[2] + 8, '<B', 7)
        result = memory.collect()
        self.assertEqual(result['state'], 'same_parent_entered_setter_receiver_observed')
        self.assertIs(result['configured_argument'], True)
        self.assertEqual(result['configuration_byte_hex'], '07')
        self.assertEqual(result['local_state_byte_hex'], '01')
        self.assertIsNone(result['current_world'])
        self.assertIs(result['actual_writer_execution_verified'], False)
        self.assertIs(result['product_eligible'], False)
        self.assertIs(result['caller_native_end_required'], True)
        self.assertGreaterEqual(memory.requests.count(
            (memory.interface, 0x11, setter + 0x20, memory.interface, 0x18)), 2)

    def test_absent_not_entered_and_pending_leave_unknown(self):
        for mode, expected in (('absent', 'setter_not_in_current_parent_hash'),
                               ('not_entered', 'setter_not_entered'),
                               ('pending', 'unique_typed_receiver_pending')):
            with self.subTest(mode=mode):
                memory = Memory()
                if mode != 'absent':
                    memory.setter(flag=0 if mode == 'not_entered' else 1)
                result = memory.collect(published=mode != 'pending')
                self.assertEqual(result['state'], expected)
                self.assertIsNone(result['current_world'])
                self.assertNotIn('local_state_byte_hex', result)
                self.assertFalse(any(row[0] == memory.interface for row in memory.requests))

    def test_no_arbitrary_selection_from_duplicate_or_unentered_seed(self):
        memory = Memory()
        memory.setter(1); memory.setter(2)
        with self.assertRaisesRegex(ValueError, 'current_setter_ambiguous'):
            memory.collect()
        memory = Memory()
        memory.setter()
        memory.pack(memory.activity + 0x1c, '<B', 0)
        self.assertEqual(memory.collect()['state'], 'published_activity_not_entered_parent_member')

    def test_foreign_interface_primary_and_noncanonical_state_rejected(self):
        for offset, fmt, value in ((0, '<Q', 0), (0x58, '<Q', 0), (0x60, '<Q', 0), (0x68, '<B', 2)):
            with self.subTest(offset=offset):
                memory = Memory()
                memory.setter()
                memory.pack(memory.state + offset, fmt, value)
                with self.assertRaisesRegex(ValueError, 'state_|fixture_object_vtable_mismatch'):
                    memory.collect()

    def test_final_owned_reads_detect_value_change_and_packet_swap(self):
        for mode in ('value', 'packet'):
            with self.subTest(mode=mode):
                memory = Memory()
                memory.setter()
                def mutate(address, size, count):
                    if address == memory.interface and count == 2:
                        if mode == 'value':
                            memory.pack(memory.state + 0x68, '<B', 0)
                        else:
                            memory.packet_id += 1
                memory.on_read = mutate
                with self.assertRaisesRegex(ValueError, 'dependency_changed|native_packet_changed'):
                    memory.collect()

    def test_context_boundary_reads_one_owned_header_and_checked_slot(self):
        memory = Memory()
        result = memory.collect()
        self.assertEqual(result['context_boundary'], {'state': 'context_target_requires_review',
            'vtable_rva': hex(memory.context_vt), 'slot0_target_rva': hex(memory.context_target)})
        self.assertTrue(all(row[1:] == (8, memory.parent + 0x48, memory.context, 8)
                            for row in memory.requests if row[0] == memory.context))
        memory.pack(memory.context, '<Q', memory.module_base + memory.context_target)
        with self.assertRaisesRegex(ValueError, 'context_vtable_outside_reviewed_image'):
            memory.collect()

    def test_pending_pause_preserves_owners_and_reads_parent_without_publishing(self):
        memory = Memory()
        memory.vtable = module.PAUSE_VTABLE
        memory.pack(memory.activity, '<Q', memory.module_base+memory.vtable)
        memory.setter()
        memory.service_route()
        result = memory.collect(published=False)
        self.assertEqual(result['owners']['unique_receiver']['activity_class'], 'PauseMenuActivity')
        self.assertEqual(result['pending_parent']['state'], 'pending_owned_parent_observed')
        self.assertFalse(result['pending_parent']['parent_hash_read'])
        self.assertFalse(result['pending_parent']['active_or_published_membership_verified'])
        self.assertNotIn('published_parent', result)
        self.assertNotIn('local_state_byte_hex', result)
        self.assertIsNone(result['current_world'])
        self.assertEqual(result['context_boundary']['state'], 'leaf_result_slot20_requires_review')

    def test_unknown_or_unproved_pending_layout_keeps_owner_evidence(self):
        memory = Memory()
        original = memory.command_id
        result = memory.collect(published=False, unique=False)
        self.assertEqual(memory.command_id, original)
        self.assertEqual(result['owners']['receiver_count'], 1)
        self.assertIsNone(result['current_world'])
        memory = Memory()
        result = memory.collect(published=False, activity_class='UnknownTypedReceiver')
        self.assertEqual(result['pending_parent']['state'], 'pending_receiver_parent_layout_unsupported')
        self.assertNotIn('context_boundary', result)

    def test_pending_constructor_proof_and_owner_fields_must_recheck(self):
        memory = Memory()
        ctor = module._ACTIVITY_LAYOUT[memory.vtable][1]
        memory.modules[ctor] = b'changed'
        with self.assertRaisesRegex(ValueError, 'seed_same_this_activity_layout_changed'):
            memory.collect(published=False)

    def test_context_leaf_expands_to_actual_owned_returned_vptr_and_slot20_only(self):
        memory = Memory()
        context, returned = memory.service_route()
        result = memory.collect()
        route = result['context_boundary']
        self.assertEqual(route['state'], 'leaf_result_slot20_requires_review')
        self.assertEqual(route['provider_service_key_dword_hex'], '12000000')
        self.assertEqual(route['setter_lookup_key_dword_hex'], '17000000')
        self.assertEqual(route['leaf_result_slot20_target_rva'], '0x200000')
        self.assertFalse(route['method_execution_observed'])
        self.assertFalse(route['actual_service_resolution_observed'])
        self.assertIsNone(result['current_world'])
        self.assertGreaterEqual(memory.requests.count((context+8,8,memory.parent+0x48,context,16)),2)
        self.assertGreaterEqual(memory.requests.count((returned,8,context+8,returned,8)),2)

    def test_unknown_leaf_null_and_outside_returned_table_do_not_extend(self):
        for condition,state in (('changed_slot0','context_target_requires_review'),
                ('leaf_null','context_leaf_result_null'),
                ('returned_vtable','leaf_result_vtable_outside_reviewed_image'),
                ('foreign_slot20','leaf_result_slot20_outside_reviewed_text')):
            with self.subTest(condition=condition):
                memory=Memory()
                context,returned=memory.service_route()
                if condition=='changed_slot0':
                    memory.modules[module.CONTEXT_LEAF_TABLE] = struct.pack('<Q',memory.module_base+0x200000)
                elif condition=='leaf_null':
                    memory.pack(context+8, '<Q', 0)
                elif condition=='returned_vtable':
                    memory.pack(returned, '<Q', 0)
                else:
                    memory.modules[memory.returned_vt+0x20] = struct.pack('<Q',0)
                route=memory.collect()['context_boundary']
                self.assertEqual(route['state'],state)
                self.assertNotIn('leaf_result_slot20_prefix_hex',route)

    def test_context_instruction_and_late_owned_pointer_mutations_fail(self):
        memory=Memory()
        memory.service_route()
        memory.modules[module.CONTEXT_LEAF]=bytes(5)
        with self.assertRaisesRegex(ValueError,'reviewed_instruction_changed'):
            memory.collect()
        memory=Memory()
        context,returned=memory.service_route()
        def mutate(address,size,count):
            if address==context+8 and count==2:
                memory.pack(context+8, '<Q', 0)
        memory.on_read=mutate
        with self.assertRaisesRegex(ValueError,'dependency_changed'):
            memory.collect()

    def test_source_byte_and_wrong_phase_fail_before_unowned_walk(self):
        memory = Memory()
        memory.setter()
        memory.modules[0x1d7bdf0] = bytes(4)
        with self.assertRaisesRegex(ValueError, 'reviewed_instruction_changed'):
            memory.collect()
        memory.phase = 'discovery'
        with self.assertRaisesRegex(ValueError, 'phase_required'):
            memory.collect()
