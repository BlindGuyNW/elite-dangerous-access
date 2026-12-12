"""Bounded same-packet diagnostic of the native registered Button route.

No addresses are supplied by the caller. The native host still owns packet
begin/end, coordinator identity and source checks. Candidate rows express
the consumer's conditions on current bytes, never delivery or modal order.
"""
from hashlib import sha256
import struct
from types import SimpleNamespace

from native.current_activity_owners import _Reads, _module_slot
from native.current_menu_probe import BUILD_ID, number
from native.registered_ui import RegisteredResourceChain, pointer, read_registered_buttons
from native.ui_scheduler_discovery import read_ui_scheduler_components


PHASE = 'current_button_dispatch'
MAX_READS = 2048
MAX_SECONDS = 3
MAX_ROWS = 32
_SLOTS = ((0x55dbe98, 0x08, 0x454f480), (0x55dbe98, 0x10, 0x4559ae0),
          (0x55dc548, 0x98, 0x4559680), (0x55dc548, 0xb8, 0x453d8b0),
          (0x55dc548, 0xd0, 0x2f50e10), (0x55dc548, 0xf0, 0x453ddf0),
          (0x55dc548, 0xf8, 0x453dae0))
_CODE = (
    (0x44f7482, 20, '401697d0e31e4631cebfb34bf79fa76b79f1b3c179a65f52a54677b0dfcb9d53'),
    (0x455a665, 29, '450d629253de063cf22e37d29c6b62d2c04f8597b65316da0c0d1387304befb7'),
    (0x4559ae0, 353, 'bef2804c06a12710617fdc1b763b7abcb5a0a9d1701dfd5fc55129fb10f1ae0c'),
    (0x454f480, 154, 'f276c9b2358099930320b653fbb34a9b9ab143477ae8c6c41bcae8480b6f8073'),
    (0x2f50e10, 8, '3e55e87d3b97e82789e6a96e520cc03434ee02f39d58904c50dc671b8b9f6421'),
    (0x453d47d, 50, '8464e171a54929feb34003d8bb787adad90bda692a9391249df5e33ef55a453a'),
)


def _fail(reason):
    raise ValueError('current_button_dispatch_' + reason)


def _action_rows(reads, manager, manager_slot, prior):
    group = manager + 0x5b0
    header = reads.read(group, 0x61, manager_slot, manager, 0x798)
    if header[:0x60] != prior:
        _fail('button_group_changed')
    count, array = struct.unpack_from('<2Q', header, 0x50)
    if count > MAX_ROWS:
        _fail('action_row_limit')
    rows = []
    if count:
        pointer(array, 'button_action_array')
        raw = reads.read(array, count * 0x18, group + 0x58, array, count * 0x18)
        for index, (action, state, repeats) in enumerate(struct.iter_unpack('<H6xQI4x', raw)):
            pointer(state, 'button_action_state')
            slot = array + index * 0x18 + 8
            first = reads.read(state + 0x24, 1, slot, state, 0x35)[0]
            second = reads.read(state + 0x34, 1, slot, state, 0x35)[0]
            rows.append({'index': index, 'raw_action_id': action, 'repeat_count': repeats,
                         'state_24': first, 'state_34': second,
                         'repeat_condition': repeats != 0, 'state_condition': first == 0 and second != 0})
    return {'action_row_count': count, 'repeat_update_gate_raw': header[0x60],
            'eligible_action_rows': [row for row in rows if row['repeat_condition'] or row['state_condition']],
            'all_action_rows': rows}


def read_current_button_dispatch(io):
    """Observe every current registered manager and only a unique gated route."""
    session = io.session
    if io.phase != PHASE or session.build_id != BUILD_ID:
        _fail('current_uncached_phase_required')
    reads = _Reads(io, MAX_READS, MAX_SECONDS)
    base = session.module_base
    owned = SimpleNamespace(read=reads.read, module_read=reads.module_read, object_fields=reads.object_fields,
                            started=io.started, limits=io.limits)
    registry = read_ui_scheduler_components(owned.read, owned.module_read,
        build_id=BUILD_ID, module_base=base, max_reads=MAX_READS, max_seconds=MAX_SECONDS)
    selected, seen = [], set()
    for component in registry['components']:
        group = read_registered_buttons(owned, base, component)
        if group['settled'] is not True:
            _fail('button_group_unsettled')
        for row in group['resources']:
            resource = pointer(number(row['resource']), 'registered_resource')
            if resource in seen:
                _fail('duplicate_registered_resource')
            seen.add(resource)
            if row['target_mask_set'] is True and row['passes_resource_dispatch_gate'] is True:
                selected.append((component, group, row))
    result = {'kind': 'current_registered_button_dispatch_research',
              'build_id': BUILD_ID, 'native_packet_id': reads.packet_id,
              'manager_count': len(registry['components']), 'registered_resource_count': len(seen),
              'gated_route_count': len(selected), 'state': 'registered_route_not_unique',
              'route': None, 'actual_event_delivery': None, 'modal_order': None, 'object_lifetime': 'unproven',
              'product_eligible': False, 'caller_native_end_required': True,
              'caller_coordinator_recheck_required': True}
    if len(selected) == 1:
        for table, offset, target in _SLOTS:
            _module_slot(reads, base, table, offset, target)
        for rva, size, digest in _CODE:
            if sha256(reads.module_read(rva, size)).hexdigest() != digest:
                _fail('reviewed_consumer_code_changed')
        component, group, row = selected[0]
        manager, manager_slot = (pointer(number(component[key]), key)
                                 for key in ('manager', 'manager_owner_slot'))
        resource, node = (pointer(number(row[key]), key) for key in ('resource', 'node'))
        resource_slot = node + 0x10
        chain = RegisteredResourceChain(owned, base, []).chain(resource, resource_slot, manager)
        gates = reads.read(resource + 0x478, 16, resource_slot, resource, 0x488)
        if gates.hex() != row['raw']['gates_hex'] or gates[0] == 0 or gates[4] != 0:
            _fail('selected_resource_gates_changed')
        handle = struct.unpack_from('<H', reads.read(resource + 0x648, 4, resource_slot, resource, 0x64c))[0]
        event_rows = _action_rows(reads, manager, manager_slot,
                                  bytes.fromhex(group['ownership']['group']['raw_hex']))
        result.update(state='one_gated_registered_route_observed', route={
            'chain': chain, 'component': component['component'],
            'resource_gates_hex': gates.hex(), 'native_declared_button_handle': handle,
            'button_handle_name_runtime_verified': False,
            'resource_queue_gate_if_reached': gates[9] != 0, **event_rows})
    reads.finish()
    if io.phase != PHASE:
        _fail('current_uncached_phase_required')
    result.update(read_count=reads.count, all_dependencies_rechecked=True)
    return result
