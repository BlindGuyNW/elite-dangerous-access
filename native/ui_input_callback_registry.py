"""Read the current build's native CommunicationManager callback registry.

Pure five-argument callback only. The Resource-owned native registry is distinct
from the display root's AS3 Traits catalog. On this build, 0x453d970 hashes the
Resource's 16-bit method handle and invokes each stored 48-byte GFx Value. This
reader preserves those Values without executing or guessing their AS3 receiver.

Static ownership: Resource constructor 0x44e4be0 -> interface constructor
0x44e6f10; CommunicationManager constructor 0x44e6ae0 -> base 0x44e7cf0.
Registration: 0x4531ce0 case 2 copies the Value into a 64-byte doubly linked node.
Consumption: 0x453d350 -> 0x453d970 -> Resource.vt+0x160 -> 0x76f9b0.
Caller must recheck every request and complete the native packet afterwards.
"""
from __future__ import annotations

import math
import struct
import time

from native.as3_catalog import BUILD_ID

RESOURCE_VTABLE = 0x05694d58
INTERFACE_VTABLE = 0x05694be0
REGISTRY_VTABLE = 0x056946e8
METHOD_FIELDS = (('OnInputButton', 0x648), ('ReceivingButtons', 0x64a))


class CallbackRegistryError(ValueError):
    pass


def pointer(value, label, alignment=8):
    if type(value) is not int or not 0x10000 <= value < 1 << 47 or value % alignment:
        raise CallbackRegistryError(label + '_invalid_pointer')
    return value


def handle_hash(handle):
    """Exact unsigned operations at 0x453d98a..0x453d9d8."""
    if type(handle) is not int or not 0 < handle <= 0xffff:
        raise CallbackRegistryError('method_handle_invalid')
    value = (handle * 0x1001) & 0xffffffff
    value ^= value >> 22
    value = (value * 0x11) & 0xffffffff
    value ^= value >> 9
    value = (value * 0x401) & 0xffffffff
    value ^= value >> 2
    value = (value * 0x81) & 0xffffffff
    return value ^ (value >> 12)


def read_input_callback_registry(read, *, build_id, module_base, resource, owner_slot,
                                 max_reads=1024, max_seconds=3.0):
    """Return native callback Values, never a current-focus or delivery claim.

    Every hash entry is bounded and counted, even though only the two current
    Resource handles' callback lists are traversed. Empty is accepted only with
    valid sentinels/count/hash placement; unknown or damaged structure raises.
    The live string-registry handle-to-name mapping is not independently read.
    """
    if build_id != BUILD_ID or not callable(read):
        raise CallbackRegistryError('unsupported_build_or_reader')
    pointer(module_base, 'module_base', 0x10000)
    pointer(resource, 'resource')
    pointer(owner_slot, 'owner_slot')
    if type(max_reads) is not int or not 1 <= max_reads <= 1024:
        raise CallbackRegistryError('invalid_read_limit')
    if type(max_seconds) not in (int, float) or not math.isfinite(max_seconds) or not 0 < max_seconds <= 3:
        raise CallbackRegistryError('invalid_time_limit')
    start, count, seen_bytes = time.monotonic(), 0, {}

    def elapsed():
        value = time.monotonic() - start
        if value < 0 or value >= max_seconds:
            raise CallbackRegistryError('callback_registry_time_limit')
        return value

    def checked(address, size, slot, owner, span):
        nonlocal count
        elapsed()
        pointer(address, 'read_address', 1)
        pointer(slot, 'read_owner_slot')
        pointer(owner, 'read_owner')
        if (type(size) is not int or not 1 <= size <= 4096 or type(span) is not int or
                not 1 <= span <= 1048576 or not owner <= address < address + size <= owner + span < 1 << 47):
            raise CallbackRegistryError('read_bounds_invalid')
        if count >= max_reads:
            raise CallbackRegistryError('callback_registry_read_limit')
        count += 1
        raw = read(address, size, slot, owner, span)
        elapsed()
        if type(raw) is not bytes or len(raw) != size:
            raise CallbackRegistryError('short_or_nonbytes_read')
        for index, byte in enumerate(raw):
            if seen_bytes.setdefault(address + index, byte) != byte:
                raise CallbackRegistryError('observed_bytes_changed')
        return raw

    def q(address, slot, owner, span):
        return struct.unpack('<Q', checked(address, 8, slot, owner, span))[0]

    if q(resource, owner_slot, resource, 8) != module_base + RESOURCE_VTABLE:
        raise CallbackRegistryError('resource_vtable_mismatch')
    interface = resource + 0x4e0
    if q(interface, owner_slot, resource, 0x4e8) != module_base + INTERFACE_VTABLE:
        raise CallbackRegistryError('resource_interface_vtable_mismatch')
    if q(interface + 0xe0, owner_slot, resource, 0x5c8) != resource:
        raise CallbackRegistryError('resource_interface_backlink_mismatch')
    registry_slot = resource + 0x600
    registry = pointer(q(registry_slot, owner_slot, resource, 0x608), 'registry')
    raw_header = checked(registry, 0x98, registry_slot, registry, 0x98)
    if struct.unpack_from('<Q', raw_header)[0] != module_base + REGISTRY_VTABLE:
        raise CallbackRegistryError('registry_vtable_mismatch')
    if struct.unpack_from('<Q', raw_header, 0x10)[0] != interface:
        raise CallbackRegistryError('registry_interface_owner_mismatch')
    buckets, bucket_count = struct.unpack_from('<2Q', raw_header, 0x30)
    declared_count = struct.unpack_from('<Q', raw_header, 0x48)[0]
    if not 1 <= bucket_count <= 257 or declared_count > 256:
        raise CallbackRegistryError('registry_count_limit')
    pointer(buckets, 'bucket_array')
    ready = raw_header[0x58]
    if ready not in (0, 1):
        raise CallbackRegistryError('registry_ready_flag_noncanonical')
    handle_raw = checked(resource + 0x648, 4, owner_slot, resource, 0x64c)
    handles = struct.unpack('<2H', handle_raw)
    if not all(handles) or handles[0] == handles[1]:
        raise CallbackRegistryError('resource_handles_invalid_or_duplicate')
    bucket_raw = checked(buckets, bucket_count * 8, registry + 0x30, buckets, bucket_count * 8)
    entries, entry_addresses = {}, set()
    for index in range(bucket_count):
        sentinel = buckets + 8 * index
        node = struct.unpack_from('<Q', bucket_raw, index * 8)[0]
        slot = sentinel
        while node != sentinel:
            pointer(node, 'hash_entry')
            if node in entry_addresses or len(entry_addresses) >= 256:
                raise CallbackRegistryError('hash_entry_cycle_duplicate_or_limit')
            entry_addresses.add(node)
            raw = checked(node, 0x20, slot, node, 0x20)
            following, handle = struct.unpack_from('<Q', raw)[0], struct.unpack_from('<H', raw, 8)[0]
            if handle in entries or handle_hash(handle) % bucket_count != index:
                raise CallbackRegistryError('hash_entry_key_duplicate_or_wrong_bucket')
            entries[handle] = {'address': node, 'owner_slot': slot, 'raw': raw,
                               'bucket': index, 'sentinel': sentinel}
            slot, node = node, following
    if len(entries) != declared_count:
        raise CallbackRegistryError('registry_entry_count_mismatch')
    methods, callback_nodes = {}, set()
    for (name, field), handle in zip(METHOD_FIELDS, handles):
        item = {'native_declared_name': name, 'resource_field': hex(resource + field),
                'method_handle': handle, 'handle_name_runtime_verified': False, 'callbacks': []}
        if handle not in entries:
            methods[name] = {**item, 'state': 'absent_in_validated_current_registry'}
            continue
        entry = entries[handle]
        sentinel = entry['address'] + 0x10
        head, tail = struct.unpack_from('<2Q', entry['raw'], 0x10)
        if (head == sentinel) != (tail == sentinel):
            raise CallbackRegistryError('callback_empty_list_inconsistent')
        previous, slot, node = sentinel, sentinel, head
        while node != sentinel:
            pointer(node, 'callback_node')
            if node in callback_nodes or len(callback_nodes) >= 64:
                raise CallbackRegistryError('callback_cycle_duplicate_or_limit')
            callback_nodes.add(node)
            raw = checked(node, 0x40, slot, node, 0x40)
            following, backlink = struct.unpack_from('<2Q', raw)
            if backlink != previous:
                raise CallbackRegistryError('callback_list_backlink_mismatch')
            value = raw[0x10:0x40]
            item['callbacks'].append({'node': hex(node), 'owner_slot': hex(slot),
                'next': hex(following), 'previous': hex(backlink), 'node_raw_hex': raw.hex(),
                'value_address': hex(node + 0x10), 'value_raw_hex': value.hex(),
                'object_interface_raw': hex(struct.unpack_from('<Q', value, 0x10)[0]),
                'type_raw': struct.unpack_from('<I', value, 0x18)[0],
                'payload_raw': hex(struct.unpack_from('<Q', value, 0x20)[0]),
                'aux_raw': hex(struct.unpack_from('<Q', value, 0x28)[0]),
                'as3_receiver': None, 'callback_semantics_verified': False})
            previous, slot, node = node, node, following
        if tail != previous:
            raise CallbackRegistryError('callback_list_tail_mismatch')
        methods[name] = {**item, 'state': 'stored_callback_values' if item['callbacks'] else 'empty_callback_list',
            'hash_entry': hex(entry['address']), 'hash_entry_owner_slot': hex(entry['owner_slot']),
            'hash_entry_raw_hex': entry['raw'].hex(), 'bucket': entry['bucket']}
    return {'schema': 1, 'kind': 'native_input_callback_registry', 'build_id': build_id,
        'resource': hex(resource), 'resource_owner_slot': hex(owner_slot), 'interface': hex(interface),
        'registry': hex(registry), 'registry_owner_slot': hex(registry_slot),
        'registry_header_hex': raw_header.hex(), 'ready_for_invokes': bool(ready),
        'bucket_array': hex(buckets), 'bucket_count': bucket_count, 'bucket_raw_hex': bucket_raw.hex(),
        'declared_entry_count': declared_count, 'observed_entry_count': len(entries),
        'entries': [{'method_handle': key, 'address': hex(entry['address']),
                     'owner_slot': hex(entry['owner_slot']), 'bucket': entry['bucket'],
                     'raw_hex': entry['raw'].hex()} for key, entry in entries.items()],
        'methods': methods, 'read_count': count, 'elapsed_seconds': elapsed(),
        'caller_uncached_recheck_required': True, 'caller_packet_end_required': True,
        'native_to_as3_receiver_verified': False, 'input_delivery_verified': False,
        'global_activity_verified': False, 'modal_order_verified': False,
        'object_lifetime': 'unproven', 'product_eligible': False}
