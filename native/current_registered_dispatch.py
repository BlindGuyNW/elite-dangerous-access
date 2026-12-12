"""Same-screen proof for the unlocked UI scheduler dispatch record."""

import struct

from native.as3_catalog import BUILD_ID
from native.current_text_fence import current_text_exact_ranges


def compile_dispatch_record(io, result, requests, *, scope):
    """Identify the original, unaliased dispatch group read for this screen."""
    from native.current_root_name_counter_fence import _same_cold_candidate
    from native.ui_scheduler_registry import DESCRIPTOR_RVA, MAX_VECTOR, REGISTRY_RVA, _lock, _pointer

    try:
        candidate = _same_cold_candidate(io, result)
        if (scope not in ('supported_home', 'supported_help', 'supported_options',
                          'supported_session_list', 'supported_session_action') or candidate is None
                or candidate.get('root_class') != 'MainMenuApp'
                or candidate.get('target_mask_and_gate_pass') is not True
                or candidate['details']['menu_state'] != scope
                or candidate['details']['named_and_content_focus_agree'] is not True):
            return None
        registry = result['registry']
        record, = registry['records']
        component, = registry['components']
        if (registry['kind'] != 'ui_scheduler_components_candidate' or registry['build_id'] != BUILD_ID
                or registry['module_base'] != hex(io.session.module_base)
                or registry['registry_rva'] != hex(REGISTRY_RVA) or registry['descriptor_rva'] != hex(DESCRIPTOR_RVA)
                or registry['all_group_pair_tables_read'] is not True
                or registry['dependency_recheck']['complete'] is not True
                or registry['dependency_recheck']['uncached_callbacks_required'] is not True
                or component['manager'] != candidate['chain']['manager']
                or component['registration_state'] != 'dispatch' or component['dispatch_membership_verified'] is not True
                or component['component_type_and_manager_backlinks_verified'] is not True
                or any(component[key] != record[key] for key in ('record', 'record_owner_slot', 'group_id'))):
            return None
        owner, slot = (_pointer(int(record[key], 16), key) for key in ('record', 'record_owner_slot'))
        group_id = record['group_id']
        group, = (row for row in registry['groups'] if row['group_id'] == group_id)
        pair_array, group_row = (int(group[key], 16) for key in ('pair_array', 'row_address'))
        pair_count = group['pair_count']
        span = pair_count * 16
        pair_offset = slot - pair_array - 8
        pairs = io.saved.get((pair_array, span, group_row + 0x20, pair_array, span))
        descriptor = io.session.module_base + DESCRIPTOR_RVA
        if (type(group_id) is not int or type(pair_count) is not int or type(pairs) is not bytes
                or len(pairs) != span or pair_offset % 16 or not 0 <= pair_offset < span
                or struct.unpack_from('<2Q', pairs, pair_offset) != (descriptor, owner)):
            return None
        key = (owner + 4, 0x4c, slot, owner, 0x50)
        raw = io.saved.get(key)
        if (type(raw) is not bytes or len(raw) != key[1]
                or struct.unpack_from('<i2Q', raw) != (group_id, descriptor, io.session.module_base + REGISTRY_RVA + 0x68)):
            return None
        pending, dispatch = struct.unpack_from('<2I', raw, 0x44)
        if record['locks'] != {'pending': _lock(pending, 'pending', readers_allowed=False),
                               'dispatch': _lock(dispatch, 'dispatch', readers_allowed=True)}:
            return None
        for name, offset in (('pending', 0x18), ('dispatch', 0x30)):
            capacity, count, pointer = struct.unpack_from('<3Q', raw, offset - 4)
            observed = record['vectors'][name]
            vector_slot = owner + offset + 16
            if (not 0 <= count <= capacity <= MAX_VECTOR
                    or (observed['capacity'], observed['count'], observed['address'], observed['owner_slot'])
                    != (capacity, count, hex(pointer), hex(vector_slot))):
                return None
        vector = record['vectors']['dispatch']
        index = component['vector_index']
        if type(index) is not int or not 0 <= index < vector['count']:
            return None
        vector_base, vector_slot, span = int(vector['address'], 16), int(vector['owner_slot'], 16), vector['count'] * 8
        handles = io.saved[(vector_base, span, vector_slot, vector_base, span)]
        if (_pointer(struct.unpack_from('<Q', handles, index * 8)[0], 'handle') != int(component['handle_address'], 16)
                or component['handle_owner_slot'] != hex(vector_base + index * 8)
                or vector['entries'][index]['component_type_verified'] is not True):
            return None
        counter, counter_end = owner + 0x4c, owner + 0x50
        for sample in io.saved:
            start, size, anchor, _, _ = sample
            if ((sample != key and start < counter_end and counter < start + size)
                    or (anchor < counter_end and counter < anchor + 8)):
                return None
        if any(start < counter_end and counter < end for start, end in current_text_exact_ranges(io)):
            return None
        row = ('read', key, raw, key[1])
        if requests.count(row) == 1:
            return row
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError, struct.error):
        return None
    return None


def same_dispatch_record(expected, current):
    """Match the owned record, allowing the live count of unlocked readers."""
    from native.ui_scheduler_registry import _lock

    if (type(expected) is not bytes or len(expected) != 0x4c
            or type(current) is not bytes or len(current) != 0x4c or current[:-4] != expected[:-4]):
        return False
    try:
        _lock(struct.unpack_from('<I', current, 0x48)[0], 'dispatch', readers_allowed=True)
    except ValueError:
        return False
    return True
