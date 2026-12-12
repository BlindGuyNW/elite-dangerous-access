"""Bounded current EventDispatcher storage observations, without process access.

Only the current-build custom InputManager whose native parent is EventDispatcher
is supported. The caller supplies freshly validated bound-callback metadata, and
this helper rechecks the tagged owner, exact native type, Traits, parent and class.
Registered listener Values are raw evidence, not execution or modal authority.
The caller must recheck all reads and finish its native packet successfully.
"""
from __future__ import annotations

import math
import struct
import time

from native.abc_original_body import BUILD_ID, pointer
from native.as3_catalog import qualified_class_name

INSTANCE = 0x04eb8890
CUSTOM_TRAITS = 0x04eaa570
PARENT_TRAITS = 0x04eb8960


class EventListenerError(ValueError):
    pass


def read_event_listener_storage(read, object_read, *, build_id, module_base, target,
                                max_reads=512, max_seconds=3.0, _receiver_type_fields_only=False):
    if (build_id != BUILD_ID or not callable(read) or not callable(object_read)
            or type(_receiver_type_fields_only) is not bool):
        raise EventListenerError('listener_build_or_reader_invalid')
    pointer(module_base, 'module_base', 65536)
    if type(max_reads) is not int or not 1 <= max_reads <= 512:
        raise EventListenerError('listener_read_limit_invalid')
    if (type(max_seconds) not in (int, float) or not math.isfinite(max_seconds) or
            not 0 < max_seconds <= 3):
        raise EventListenerError('listener_time_limit_invalid')
    try:
        receiver = pointer(int(target['receiver'], 0), 'receiver')
        payload = int(target['tagged_payload'], 0)
        slot = pointer(int(target['payload_owner_slot'], 0), 'payload_owner_slot')
        traits = pointer(int(target['traits'], 0), 'traits')
        if (target['registered_receiver_metadata_verified'] is not True or
                target['class']['qualified_name'] != 'core.input::InputManager' or
                int(target['object_vtable_rva'], 0) != INSTANCE or payload != receiver + 2):
            raise ValueError('source')
    except (KeyError, TypeError, ValueError) as error:
        raise EventListenerError('listener_current_source_invalid') from error
    start, reads, byte_count, total_listeners = time.monotonic(), 0, 0, 0
    observed = {}

    def elapsed():
        value = time.monotonic() - start
        if value < 0 or value >= max_seconds:
            raise EventListenerError('listener_time_limit')
        return value

    def remember(address, raw):
        for offset, byte in enumerate(raw):
            if observed.setdefault(address + offset, byte) != byte:
                raise EventListenerError('listener_observed_bytes_changed')

    def budget(size):
        nonlocal reads, byte_count
        elapsed()
        if reads >= max_reads or byte_count + size > 65536:
            raise EventListenerError('listener_read_or_byte_limit')
        reads += 1
        byte_count += size

    def block(address, size, anchor, owner, span):
        pointer(address, 'address', 1)
        pointer(anchor, 'anchor')
        pointer(owner, 'owner', 1)
        if (type(size) is not int or not 1 <= size <= 4096 or type(span) is not int or
                not 1 <= span <= 65536 or not owner <= address < address + size <= owner + span < 1 << 47):
            raise EventListenerError('listener_read_bounds')
        budget(size)
        raw = read(address, size, anchor, owner, span)
        elapsed()
        if type(raw) is not bytes or len(raw) != size:
            raise EventListenerError('listener_short_read')
        remember(address, raw)
        return raw

    prefix = block(receiver + 0x28, 0x58, slot, payload, 0x7e)
    if struct.unpack_from('<Q', prefix)[0] != traits:
        raise EventListenerError('listener_current_traits_changed')
    fields = ((0, 8), (0x28, 8))
    budget(16)
    snap = object_read(receiver, INSTANCE, fields)
    elapsed()
    if (type(snap) is not dict or set(snap) != set(fields) or
            snap[(0, 8)] != struct.pack('<Q', module_base + INSTANCE) or
            snap[(0x28, 8)] != struct.pack('<Q', traits)):
        raise EventListenerError('listener_native_type_or_traits_mismatch')
    for (offset, size), raw in snap.items():
        if type(raw) is not bytes or len(raw) != size:
            raise EventListenerError('listener_object_snapshot_shape')
        remember(receiver + offset, raw)
    if _receiver_type_fields_only:
        # Use the same owned fields as the bound callback type proof.
        traits_vptr = block(traits, 8, receiver + 0x28, traits, 0xf0)
        parent_raw = block(traits + 0xb0, 8, receiver + 0x28, traits, 0xf0)
    else:
        trait_raw = block(traits, 0xb8, receiver + 0x28, traits, 0xb8)
        traits_vptr, parent_raw = trait_raw[:8], trait_raw[0xb0:0xb8]
    if struct.unpack('<Q', traits_vptr)[0] != module_base + CUSTOM_TRAITS:
        raise EventListenerError('listener_custom_traits_type')
    parent = pointer(struct.unpack('<Q', parent_raw)[0], 'parent_traits')
    if block(parent, 8, traits + 0xb0, parent, 8) != struct.pack('<Q', module_base + PARENT_TRAITS):
        raise EventListenerError('listener_native_parent_type')
    name = qualified_class_name(block, build_id=build_id, module_base=module_base,
                               traits=traits, traits_owner_slot=receiver + 0x28)
    if name['qualified_name'] != 'core.input::InputManager':
        raise EventListenerError('listener_current_class_changed')
    vm, storage = struct.unpack_from('<2Q', prefix, 0x18)
    delegated = struct.unpack_from('<Q', prefix, 0x30)[0]
    pointer(vm, 'vm')
    if delegated:
        pointer(delegated, 'delegated_target')
    result = {'schema': 1, 'build_id': build_id, 'kind': 'current_event_dispatcher_storage',
        'receiver': hex(receiver), 'payload_owner_slot': hex(slot), 'tagged_payload': hex(payload),
        'traits': hex(traits), 'class': name, 'native_vtable_rva': hex(INSTANCE),
        'prefix_address': hex(receiver + 0x28), 'prefix_hex': prefix.hex(), 'vm': hex(vm),
        'storage': hex(storage), 'delegated_target': hex(delegated),
        'dispatch_delegation_present': bool(delegated), 'delegated_target_semantics': None,
        'registered_event_storage_verified': True, 'actual_event_delivery_verified': False,
        'prevent_default_execution_verified': False, 'current_input_exclusivity_verified': False,
        'modal_order_verified': False, 'product_eligible': False, 'atomic_snapshot': False,
        'aba_excluded': False, 'object_lifetime': 'unproven',
        'caller_uncached_recheck_required': True, 'caller_packet_end_required': True,
        'tables': {}}

    def event_name(node, anchor):
        pointer(node, 'event_name_node')
        raw = block(node, 40, anchor, node, 40)
        chars = pointer(struct.unpack_from('<Q', raw)[0], 'event_name_chars', 1)
        hash_value, length = struct.unpack_from('<2I', raw, 0x1c)
        if length > 256:
            raise EventListenerError('listener_event_name_too_long')
        data = block(chars, length, node, chars, length) if length else b''
        if b'\0' in data:
            raise EventListenerError('listener_event_name_embedded_nul')
        return {'node': hex(node), 'node_owner_slot': hex(anchor), 'node_hex': raw.hex(),
                'bytes_hex': data.hex(), 'name': data.decode('utf-8', 'strict'), 'hash': hash_value}

    def listener_array(array, anchor):
        nonlocal total_listeners
        pointer(array, 'listener_array')
        raw = block(array, 24, anchor, array, 24)
        data, count, capacity = struct.unpack('<3Q', raw)
        if not 0 <= count <= capacity <= 64:
            raise EventListenerError('listener_array_bounds')
        if (not data and capacity) or (data and data % 8):
            raise EventListenerError('listener_array_data_invalid')
        total_listeners += count
        if total_listeners > 128:
            raise EventListenerError('listener_total_count_limit')
        body = block(data, count * 40, array, data, capacity * 40) if count else b''
        rows = []
        for index in range(count):
            row = body[index * 40:(index + 1) * 40]
            priority = struct.unpack_from('<i', row)[0]
            value = row[8:40]
            flags = struct.unpack_from('<I', value)[0]
            rows.append({'index': index, 'address': hex(data + index * 40),
                'priority': priority, 'raw_hex': row.hex(), 'value_address': hex(data + index * 40 + 8),
                'value_hex': value.hex(), 'value_kind_raw': flags & 31,
                'weak_flag_raw': bool(flags & 0x200), 'callable_semantics_verified': False})
        if any(rows[index]['priority'] < rows[index + 1]['priority'] for index in range(len(rows) - 1)):
            raise EventListenerError('listener_priority_order_changed_or_unsupported')
        return {'address': hex(array), 'owner_slot': hex(anchor), 'header_hex': raw.hex(),
                'data': hex(data), 'count': count, 'capacity': capacity, 'listeners': rows}

    if storage:
        pointer(storage, 'listener_storage')
        storage_raw = block(storage, 24, receiver + 0x48, storage, 24)
        result['storage_header_hex'] = storage_raw.hex()
        for offset, phase in ((0, 'capture'), (8, 'noncapture')):
            table = struct.unpack_from('<Q', storage_raw, offset)[0]
            if not table:
                result['tables'][phase] = {'state': 'null_table', 'events': []}
                continue
            pointer(table, 'event_table')
            header = block(table, 16, storage + offset, table, 16)
            count, mask = struct.unpack('<2Q', header)
            capacity = mask + 1
            if not 1 <= capacity <= 64 or capacity & mask or count > capacity:
                raise EventListenerError('listener_hash_header_bounds')
            raw = block(table + 16, capacity * 24, storage + offset, table, 16 + capacity * 24)
            used, nodes = {}, set()
            for index in range(capacity):
                bucket = raw[index * 24:(index + 1) * 24]
                link, node, array = struct.unpack('<qQQ', bucket)
                if link == -2:
                    continue
                if link < -1 or link >= capacity:
                    raise EventListenerError('listener_hash_link_outside_table')
                if node in nodes:
                    raise EventListenerError('listener_duplicate_event_node')
                nodes.add(node)
                address = table + 16 + index * 24
                event = event_name(node, address + 8)
                used[index] = {'bucket_index': index, 'bucket_address': hex(address),
                    'bucket_hex': bucket.hex(), 'next': link, 'event': event,
                    'listeners': listener_array(array, address + 16)}
            if len(used) != count:
                raise EventListenerError('listener_hash_count_mismatch')
            visited = set()
            for home in {item['event']['hash'] & mask for item in used.values()}:
                chain, index = set(), home
                while index != -1:
                    if index in chain or index not in used:
                        raise EventListenerError('listener_hash_chain_cycle_or_empty')
                    item = used[index]
                    if item['event']['hash'] & mask != home:
                        raise EventListenerError('listener_hash_wrong_home_chain')
                    chain.add(index)
                    index = item['next']
                if visited & chain:
                    raise EventListenerError('listener_hash_overlapping_chains')
                visited.update(chain)
            if visited != set(used):
                raise EventListenerError('listener_hash_unreachable_entry')
            names = [item['event']['name'] for item in used.values()]
            if len(set(names)) != len(names):
                raise EventListenerError('listener_duplicate_event_name')
            result['tables'][phase] = {'state': 'complete_own_storage', 'address': hex(table),
                'owner_slot': hex(storage + offset), 'header_hex': header.hex(), 'buckets_hex': raw.hex(),
                'count': count, 'capacity': capacity, 'events': list(used.values())}
    result.update(read_count=reads, bytes_read=byte_count, elapsed_seconds=elapsed(),
                  total_listeners=total_listeners)
    return result
