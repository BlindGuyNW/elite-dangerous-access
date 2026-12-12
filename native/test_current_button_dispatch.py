"""Owned synthetic arrays and real registered-button list parsing."""
from hashlib import sha256
from struct import pack, unpack
import time
import unittest
from unittest.mock import patch

from native import current_button_dispatch as module
from native.current_menu_probe import Limits
from native.test_ui_button_ownership import Memory


class Fixture(Memory):
    def __init__(self):
        super().__init__()
        self.phase, self.session, self.packet_id = module.PHASE, self, 1
        self.build_id, self.module_base = module.BUILD_ID, self.base
        self.limits, self.started = Limits(), time.monotonic()
        self.manager_slot, self.array, self.holder = 0x11000, 0xa0000, 0xb0000
        self.q(self.manager_slot, self.manager)
        self.q(self.group + 0x50, 3)
        self.q(self.group + 0x58, self.array)
        self.put(self.group + 0x60, b'\1')
        self.put(self.resource + 0x481, b'\1')
        self.q(self.resource + 0x3a8, self.holder)
        self.put(self.resource + 0x648, pack('<2H', 0x300, 0x301))
        self.states = [0xc0000 + index * 0x100 for index in range(3)]
        for index, (first, second, repeats) in enumerate(((1, 1, 0), (1, 0, 2), (0, 1, 0))):
            row = self.array + index * 0x18
            state = self.states[index]
            self.put(row, pack('<H6xQI4x', index + 7, state, repeats))
            self.put(state + 0x24, bytes([first]))
            self.put(state + 0x34, bytes([second]))
        self.modules = {table + offset: pack('<Q', self.base + target)
                        for table, offset, target in module._SLOTS}
        self.modules[0x4559ae0] = b'reviewed-fixture'

    def module_read(self, rva, size):
        value = self.modules[rva]
        assert len(value) == size
        return value

    def capture(self, *, expected_code=b'reviewed-fixture'):
        component = {'manager': hex(self.manager), 'manager_owner_slot': hex(self.manager_slot),
                     'component': hex(self.component)}
        def read_chain(resource, slot, manager):
            assert manager == self.manager
            owner_io = chain.call_args.args[0]
            pointer, = unpack('<Q', owner_io.read(resource + 0x3a8, 8, slot, resource, 0x488))
            return {'resource': hex(resource), 'resource_owner_slot': hex(slot), 'holder': hex(pointer)}
        with patch.object(module, 'read_ui_scheduler_components', return_value={'components': [component]}), \
                patch.object(module, 'RegisteredResourceChain') as chain, \
                patch.object(module, '_CODE', ((0x4559ae0, len(expected_code),
                    sha256(expected_code).hexdigest()),)):
            chain.return_value.chain.side_effect = read_chain
            return module.read_current_button_dispatch(self)


class CurrentButtonDispatchTests(unittest.TestCase):
    def test_registered_candidate_uses_both_action_conditions_without_delivery_claim(self):
        result = Fixture().capture()
        self.assertEqual(result['gated_route_count'], 1)
        self.assertEqual(result['route']['native_declared_button_handle'], 0x300)
        self.assertTrue(result['route']['resource_queue_gate_if_reached'])
        self.assertEqual([r['index'] for r in result['route']['eligible_action_rows']], [1, 2])
        self.assertEqual([r['repeat_count'] for r in result['route']['eligible_action_rows']], [2, 0])
        self.assertIsNone(result['actual_event_delivery'])
        self.assertIsNone(result['modal_order'])
        self.assertFalse(result['product_eligible'])

    def test_only_structure_does_not_invent_a_button_or_ready_queue(self):
        fixture = Fixture()
        fixture.q(fixture.group + 0x50, 0)
        fixture.put(fixture.resource + 0x481, b'\0')
        result = fixture.capture()
        self.assertEqual(result['route']['eligible_action_rows'], [])
        self.assertFalse(result['route']['resource_queue_gate_if_reached'])
        self.assertIsNone(result['actual_event_delivery'])

    def test_duplicate_targets_are_preserved_without_arbitrary_route_selection(self):
        fixture = Fixture()
        fixture.q(fixture.resources[1] + 0xe0, 8)
        fixture.put(fixture.group + 0x3c, pack('<I', 2))
        result = fixture.capture()
        self.assertEqual(result['gated_route_count'], 2)
        self.assertIsNone(result['route'])

    def test_bounds_and_unsettled_group_stop_before_array_read(self):
        for mode in ('limit', 'dirty'):
            with self.subTest(mode=mode):
                fixture = Fixture()
                if mode == 'limit':
                    fixture.q(fixture.group + 0x50, module.MAX_ROWS + 1)
                else:
                    fixture.put(fixture.group + 0x38, b'\1')
                with self.assertRaisesRegex(ValueError, 'action_row_limit|button_group_unsettled'):
                    fixture.capture()
                self.assertFalse(any(request[0] == fixture.array for request in fixture.requests))

    def test_holder_and_action_owner_changes_invalidate_the_same_packet(self):
        for mode in ('holder', 'event'):
            with self.subTest(mode=mode):
                fixture = Fixture()
                def after(request):
                    if request[0] == fixture.states[2] + 0x34:
                        if mode == 'holder':
                            fixture.q(fixture.resource + 0x3a8, fixture.holder + 8)
                        else:
                            fixture.q(fixture.array + 2 * 0x18 + 8, fixture.states[0])
                fixture.after = after
                with self.assertRaisesRegex(ValueError, 'dependency_changed'):
                    fixture.capture()

    def test_changed_binary_gate_or_packet_is_rejected(self):
        fixture = Fixture()
        fixture.modules[0x4559ae0] = b'unreviewed-bytes'
        with self.assertRaisesRegex(ValueError, 'consumer_code_changed'):
            fixture.capture()
        fixture = Fixture()
        fixture.after = lambda request: setattr(fixture, 'packet_id', 2)
        with self.assertRaisesRegex(ValueError, 'native_packet_changed'):
            fixture.capture()
