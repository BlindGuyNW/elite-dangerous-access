"""Read native Object storage's own dynamic property through a callback.

This build-specific research reader implements the table lookup consumed by
RVA 0x00374090. It does not resolve namespaces, prototypes, getters, or input
routing, and never invokes VM code. The caller owns the enclosing field/name
bindings, uncached packet recheck, and native packet end.
"""
from __future__ import annotations

import math
import struct
import time

from native.as3_catalog import BUILD_ID, Reader, USER_LIMIT

OBJECT_VTABLE_RVA = 0x04ea6dd0
BUILTIN_OBJECT_TRAITS_RVA = 0x04ea6e90
EMPTY_TABLE_RVA = 0x05f2cfb0


class DynamicPropertyError(ValueError):
    """Current own-property evidence could not be established."""


def _pointer(value, name, alignment=8):
    if type(value) is not int or not 0 < value < USER_LIMIT or value % alignment:
        raise DynamicPropertyError('invalid_' + name)
    return value


def _q(raw, offset=0):
    return struct.unpack_from('<Q', raw, offset)[0]


def _u(raw, offset=0):
    return struct.unpack_from('<I', raw, offset)[0]


def read_dynamic_property(
    read: Reader, *, build_id: str, module_base: int,
    object_address: int, object_owner_slot: int,
    name_node: int, name_owner_slot: int, expected_name: str,
    max_capacity: int = 64, max_buckets: int = 64,
    max_reads: int = 256, max_seconds: float = 3.0,
) -> dict:
    """Return a named own dynamic Value, without an activation judgement.

    ``read(address, size, owner_slot, expected_owner, span)`` must validate
    the actual owner slot on every read. The caller first verifies the parent
    field's current binding/Value kind and the current source of name_node.
    Only strong, untagged pointers and the verified builtin Traits storage
    layout are in scope. Both native vtables are shared implementations:
    they do not identify an exact AS3 qualified class. Custom Traits using a
    different native implementation are outside this contract.

    Every used read is repeated here, with byte-overlap consistency and a
    deadline checked before and after each callback. This is not a native
    atomic snapshot or an ABA guarantee. A cached caller must still perform
    its complete uncached recheck and matching native packet end.
    """
    if build_id != BUILD_ID:
        raise DynamicPropertyError('unsupported_build')
    if not callable(read):
        raise DynamicPropertyError('reader_not_callable')
    for value, name in ((object_address, 'object_address'),
                        (object_owner_slot, 'object_owner_slot'),
                        (name_node, 'name_node'), (name_owner_slot, 'name_owner_slot')):
        _pointer(value, name)
    _pointer(module_base, 'module_base', 0x10000)
    if (not isinstance(expected_name, str) or not expected_name or '\0' in expected_name
            or len(expected_name.encode('utf-8')) > 256):
        raise DynamicPropertyError('invalid_expected_name')
    for limit, maximum in ((max_capacity, 64), (max_buckets, 64), (max_reads, 256)):
        if type(limit) is not int or not 1 <= limit <= maximum:
            raise DynamicPropertyError('invalid_limit')
    if (type(max_seconds) not in (int, float) or not math.isfinite(max_seconds)
            or not 0 < max_seconds <= 3.0):
        raise DynamicPropertyError('invalid_limit')

    started = time.monotonic()
    requests = {}
    seen_bytes = {}
    read_count = 0

    def deadline():
        elapsed = time.monotonic() - started
        if elapsed < 0 or elapsed > max_seconds:
            raise DynamicPropertyError('dynamic_property_deadline_exceeded')
        return elapsed

    def block(address, size, slot, owner, span):
        nonlocal read_count
        deadline()
        _pointer(address, 'read_address', 1)
        _pointer(slot, 'owner_slot')
        _pointer(owner, 'owner', 1)
        if (type(size) is not int or not 1 <= size <= 4096 or
                type(span) is not int or not 1 <= span <= 1048576 or
                not owner <= address < address + size <= owner + span <= USER_LIMIT or
                slot + 8 > USER_LIMIT):
            raise DynamicPropertyError('dynamic_property_read_range_invalid')
        if read_count >= max_reads:
            raise DynamicPropertyError('dynamic_property_read_limit_exceeded')
        read_count += 1
        raw = read(address, size, slot, owner, span)
        deadline()  # A slow final callback must not produce a usable result.
        if not isinstance(raw, bytes) or len(raw) != size:
            raise DynamicPropertyError('dynamic_property_short_or_nonbytes_read')
        for offset, value in enumerate(raw):
            if seen_bytes.setdefault(address + offset, value) != value:
                raise DynamicPropertyError('dynamic_property_observed_bytes_changed')
        requests.setdefault((address, size, slot, owner, span), raw)
        return raw

    def node_header(node, slot):
        _pointer(node, 'interned_name_node')
        return block(node, 40, slot, node, 40)

    # The callback checks each current field owner rather than trusting an
    # absolute address supplied by a previous capture.
    object_header = block(object_address, 0x38, object_owner_slot, object_address, 0x38)
    if _q(object_header) != module_base + OBJECT_VTABLE_RVA:
        raise DynamicPropertyError('dynamic_object_type_unverified')
    traits = _pointer(_q(object_header, 0x28), 'traits')
    if _q(block(traits, 8, object_address + 0x28, traits, 0x98)) != module_base + BUILTIN_OBJECT_TRAITS_RVA:
        raise DynamicPropertyError('dynamic_object_traits_type_unverified')
    traits_gate = block(traits + 0x88, 16, object_address + 0x28, traits, 0x98)
    if not traits_gate[0] & 2:
        raise DynamicPropertyError('dynamic_object_lookup_flag_absent')

    requested_header = node_header(name_node, name_owner_slot)
    name_size = _u(requested_header, 0x20)
    if not 1 <= name_size <= 256:
        raise DynamicPropertyError('dynamic_property_name_length_invalid')
    chars = _pointer(_q(requested_header), 'name_bytes', 1)
    name_bytes = block(chars, name_size, name_node, chars, name_size)
    try:
        current_name = name_bytes.decode('utf-8', errors='strict')
    except UnicodeDecodeError as error:
        raise DynamicPropertyError('dynamic_property_name_encoding_invalid') from error
    if current_name != expected_name:
        raise DynamicPropertyError('dynamic_property_name_mismatch')
    name_hash = _u(requested_header, 0x1c) & 0xffffff

    table = _pointer(_q(object_header, 0x30), 'dynamic_table')
    header = block(table, 64, object_address + 0x30, table, 64)
    count, next_free, bitmap_end, capacity = _u(header, 8), _u(header, 12), _q(header, 16), _u(header, 24)
    keys, values, mask, buckets = _q(header, 32), _q(header, 40), _u(header, 48), _q(header, 56)
    result = {
        'schema': 1, 'kind': 'as3_own_dynamic_property_evidence', 'build_id': BUILD_ID,
        'object_address': object_address, 'object_owner_slot': object_owner_slot,
        'traits': traits, 'qualified_class_name': None,
        'name_node': name_node, 'name_owner_slot': name_owner_slot,
        'name': current_name, 'name_hash': name_hash, 'table': table,
        'entry_count': count, 'entry_capacity': capacity, 'bucket_count': mask + 1,
        'state': 'absent', 'entry_index': None, 'value_address': None,
        'value_raw_hex': None, 'value_kind': None, 'boolean_value': None,
        'lookup_steps': [], 'namespace_verified': None, 'prototype_lookup_performed': False,
        'activation_available': None, 'product_eligible': False, 'runtime_semantics': None,
        'atomic_snapshot': False, 'aba_excluded': False, 'object_lifetime': 'unproven',
        'caller_recheck_required': True, 'packet_validation': 'caller_required',
        'parent_binding_validation': 'caller_required',
    }
    if table == module_base + EMPTY_TABLE_RVA:
        if (count or next_free or capacity or keys or values or mask or buckets
                or bitmap_end != table + 0x40):
            raise DynamicPropertyError('canonical_empty_table_changed')
        result['bucket_count'] = 0
    else:
        bucket_count = mask + 1
        if (not 8 <= bucket_count <= max_buckets or bucket_count & (bucket_count - 1)
                or not 1 <= capacity <= max_capacity or capacity != bucket_count * 4 // 5
                or count > capacity or next_free > capacity):
            raise DynamicPropertyError('dynamic_table_bounds_invalid')
        bitmap_size = ((capacity + 64) // 64) * 8
        # The allocator at 0x003ccc50 packs the bitmap/free slots, keys,
        # Values and buckets in one allocation with these alignments.
        if (bitmap_end != table + 0x40 + bitmap_size or
                keys != (bitmap_end + capacity * 8 + 15) & ~15 or
                values != (keys + capacity * 16 + 31) & ~31 or
                buckets != (values + capacity * 32 + 15) & ~15):
            raise DynamicPropertyError('dynamic_table_layout_unverified')
        bitmap = block(table + 0x40, bitmap_size, object_address + 0x30,
                       table, 0x40 + bitmap_size)
        bits = int.from_bytes(bitmap, 'little')
        if bits >> capacity or bits.bit_count() != count:
            raise DynamicPropertyError('dynamic_bitmap_count_mismatch')
        occupied = {i for i in range(capacity) if bits & (1 << i)}
        key_rows = block(keys, capacity * 16, table + 0x20, keys, capacity * 16)
        bucket_rows = block(buckets, bucket_count * 16, table + 0x38, buckets, bucket_count * 16)
        key_nodes = {}
        for entry in occupied:
            if _u(key_rows, entry * 16) not in (0, 1):
                raise DynamicPropertyError('dynamic_key_attributes_unverified')
            key = _pointer(_q(key_rows, entry * 16 + 8), 'interned_key_node')
            if key in key_nodes.values():
                raise DynamicPropertyError('duplicate_dynamic_interned_key')
            key_nodes[entry] = key
        chains = [struct.unpack_from('<qq', bucket_rows, i * 16) for i in range(bucket_count)]
        referenced = []
        incoming = {}
        for bucket, (entry, successor) in enumerate(chains):
            if entry == -1:
                if successor != -1:
                    raise DynamicPropertyError('empty_bucket_has_link')
                continue
            if entry not in occupied:
                raise DynamicPropertyError('bucket_entry_not_occupied')
            referenced.append(entry)
            if successor != -1:
                if not 0 <= successor < bucket_count or chains[successor][0] == -1:
                    raise DynamicPropertyError('bucket_link_out_of_range_or_empty')
                incoming[successor] = incoming.get(successor, 0) + 1
                if incoming[successor] > 1:
                    raise DynamicPropertyError('bucket_link_has_multiple_predecessors')
        if len(referenced) != count or set(referenced) != occupied:
            raise DynamicPropertyError('bucket_entry_membership_mismatch')
        for start, (entry, _) in enumerate(chains):
            if entry == -1:
                continue
            visited, cursor = set(), start
            while cursor != -1:
                if cursor in visited:
                    raise DynamicPropertyError('bucket_collision_cycle')
                visited.add(cursor)
                cursor = chains[cursor][1]

        home = name_hash & mask
        cursor, found = home, None
        while chains[cursor][0] != -1:
            entry, successor = chains[cursor]
            key = key_nodes[entry]
            raw_key = node_header(key, keys + entry * 16 + 8)
            key_hash = _u(raw_key, 0x1c) & 0xffffff
            result['lookup_steps'].append({'bucket': cursor, 'entry': entry,
                'key_node': key, 'key_hash': key_hash, 'next': successor})
            if cursor == home and key_hash & mask != home:
                break
            if key_hash == name_hash and key == name_node:
                found = entry
                break
            if successor == -1:
                break
            cursor = successor
        # A matching interned key elsewhere in the table makes an absent
        # lookup structurally inconsistent; never turn it into "disabled".
        expected_entries = [i for i, node in key_nodes.items() if node == name_node]
        if (found is None and expected_entries or
                found is not None and expected_entries != [found]):
            raise DynamicPropertyError('named_key_unreachable_from_hash_bucket')
        if found is not None:
            value_address = values + found * 32
            raw_value = block(value_address, 32, table + 0x28, values, capacity * 32)
            flags = _u(raw_value)
            kind = flags & 0x1f
            boolean = None
            if kind == 1:
                if flags & 0x200 or raw_value[0x10] not in (0, 1):
                    raise DynamicPropertyError('boolean_value_representation_unverified')
                # The rest of this union is not meaningful for Boolean.
                boolean = bool(raw_value[0x10])
            result.update(state='found', entry_index=found, value_address=value_address,
                          value_raw_hex=raw_value.hex(), value_kind=kind, boolean_value=boolean)

    # This callback-level recheck does not replace caller/native validation.
    for request, expected in list(requests.items()):
        if block(*request) != expected:
            raise DynamicPropertyError('dynamic_property_dependency_changed')
    result.update(read_count=read_count, elapsed_seconds=deadline(),
                  helper_recheck='all_used_callback_reads',
                  helper_recheck_uncached_guarantee=False)
    return result
