"""Bounded Activity-container research from caller-supplied native bytes.

No process access or effects. The returned graph is a consistent byte-reading
candidate, not proof of an active input receiver, topmost UI or modal lifetime.
The caller must verify identity, finish the native packet and recheck its owner.
"""
from __future__ import annotations

import math
import struct
import time

from native.as3_catalog import BUILD_ID, IMAGE_SIZE, USER_LIMIT

PARENT_SIZE = 0xd0
PARENT_VTABLES = {0: 0x05a734d8, 8: 0x05a734e8, 0x10: 0x04ddf5a8, 0x40: 0x0512fae8}
SEED_FIELDS = ((8, 8), (0x10, 8), (0x1c, 1))
ACTIVITY_TYPES = {
    0x05615010: 'MainMenuActivity',
    0x05616958: 'PauseMenuActivity',  # Exact same-this 0x4783dec -> 0x4c90c80.
    0x0560e3b0: 'ControlOptionsActivity',
    # The current native literal intentionally retains the game's spelling.
    0x0528dcb8: 'ResyncVistedStarsCache',
    # Each exact primary vtable has a same-this 0x04c90c80 base call and
    # slot+8 literal getter. See the frozen observed-member-type-proof.json
    # under runtime/plans/phase1-activity-static; this is no input/UI catalog.
    0x0511d688: 'AudioState',
    0x0511d848: 'AudioPostGlobalEvent',
    0x0512e4b8: 'ControlInputScheme',
    0x0513bba0: 'SetTargetStateConditional',
    0x052339a0: 'PlayMovie',
    0x05331ba8: 'TrapMouse',
    0x0560e860: 'ControlOptionsReload',
    0x05615730: 'MenuBackgroundModelActivity',
    0x05615a90: 'MouseCursorActivity',
    0x056188f0: 'SetCommanderMenuDataActivity',
}


class ActivityLifecycleError(ValueError):
    pass


def pointer(value, label, alignment=8):
    if type(value) is not int or not 0 < value < USER_LIMIT or value % alignment:
        raise ActivityLifecycleError('invalid_' + label)
    return value


def qword(raw, offset=0):
    return struct.unpack_from('<Q', raw, offset)[0]


def descriptor_bucket(value, count):
    """Current 0x04c90ae0 insertion / 0x04c92420 lookup hash, modulo count."""
    mask = (1 << 64) - 1
    mixed = (((value << 18) & mask) + ((~value) & mask)) & mask
    mixed ^= mixed >> 31
    mixed = (mixed * 21) & mask
    mixed ^= mixed >> 11
    mixed = (mixed * 65) & mask
    mixed ^= mixed >> 22
    return (mixed & 0xffffffff) % count


def read_activity_lifecycle(
    read, *, object_fields, build_id, module_base, activity, activity_vtable,
    max_reads=2048, max_seconds=3.0, max_buckets=512, max_entries=256,
):
    """Read/recheck one owned container, allowing explicitly unknown raw types.

    ``read(address,size,owner_slot,expected_owner,span)`` must enforce the owner
    pointer. ``object_fields(address,vtable_rva,fields)`` must enforce the seed
    vtable before/after each field. All dependencies are reread here; a caching
    caller must additionally force its own uncached recheck before packet end.
    The deadline cannot interrupt a blocking caller but rejects its late return.
    Unknown entries expose raw bytes/equalities only, never Activity semantics.
    """
    if build_id != BUILD_ID:
        raise ActivityLifecycleError('unsupported_build')
    if not callable(read) or not callable(object_fields):
        raise ActivityLifecycleError('invalid_reader')
    pointer(module_base, 'module_base', 0x10000)
    if module_base + IMAGE_SIZE > USER_LIMIT:
        raise ActivityLifecycleError('module_range_overflow')
    pointer(activity, 'seed_activity')
    if type(activity_vtable) is not int or activity_vtable not in ACTIVITY_TYPES:
        raise ActivityLifecycleError('seed_activity_type_unsupported')
    if (type(max_reads) is not int or not 1 <= max_reads <= 4096 or
            type(max_buckets) is not int or not 1 <= max_buckets <= 512 or
            type(max_entries) is not int or not 1 <= max_entries <= 256 or
            type(max_seconds) not in (int, float) or not math.isfinite(max_seconds) or
            not 0 < max_seconds <= 10):
        raise ActivityLifecycleError('invalid_limits')

    started, count = time.monotonic(), 0
    requests, observed = {}, {}

    def elapsed():
        delta = time.monotonic() - started
        if delta < 0 or delta >= max_seconds:
            raise ActivityLifecycleError('activity_deadline_exceeded')
        return delta

    def reserve():
        nonlocal count
        elapsed()
        if count >= max_reads:
            raise ActivityLifecycleError('activity_read_budget_exceeded')
        count += 1

    def remember(address, raw):
        for offset, byte in enumerate(raw):
            if observed.setdefault(address + offset, byte) != byte:
                raise ActivityLifecycleError('activity_observed_bytes_changed')

    def checked(address, size, slot, owner, span):
        pointer(address, 'read_address', 1)
        pointer(slot, 'owner_slot')
        pointer(owner, 'owner')
        if (type(size) is not int or type(span) is not int or
                not 1 <= size <= 4096 or not 1 <= span <= 4096 or address < owner or
                address + size > owner + span or max(owner + span, slot + 8) > USER_LIMIT):
            raise ActivityLifecycleError('activity_read_range_invalid')
        reserve()
        raw = read(address, size, slot, owner, span)
        elapsed()
        if not isinstance(raw, bytes) or len(raw) != size:
            raise ActivityLifecycleError('activity_short_or_nonbytes_read')
        remember(address, raw)
        requests.setdefault((address, size, slot, owner, span), raw)
        return raw

    def seed_fields():
        reserve()
        values = object_fields(activity, activity_vtable, SEED_FIELDS)
        elapsed()
        if not isinstance(values, dict) or set(values) != set(SEED_FIELDS):
            raise ActivityLifecycleError('seed_field_shape_invalid')
        for (offset, size), raw in values.items():
            if not isinstance(raw, bytes) or len(raw) != size:
                raise ActivityLifecycleError('seed_field_shape_invalid')
            remember(activity + offset, raw)
        return values

    seed = seed_fields()
    parent = pointer(qword(seed[(8, 8)]), 'parent')
    seed_descriptor = pointer(qword(seed[(0x10, 8)]), 'seed_descriptor')
    seed_flag = seed[(0x1c, 1)][0]
    if seed_flag not in (0, 1):
        raise ActivityLifecycleError('seed_started_flag_noncanonical')
    header = checked(parent, PARENT_SIZE, activity + 8, parent, PARENT_SIZE)
    for offset, expected in PARENT_VTABLES.items():
        if qword(header, offset) != module_base + expected:
            raise ActivityLifecycleError('parent_vtable_mismatch')
    buckets, bucket_count, declared_size = (qword(header, offset) for offset in (0x90, 0x98, 0xa8))
    if not 1 <= bucket_count <= max_buckets or declared_size > max_entries:
        raise ActivityLifecycleError('activity_hash_dimensions_invalid')
    pointer(buckets, 'buckets')
    byte_count = bucket_count * 8
    table = checked(buckets, byte_count, parent + 0x90, buckets, byte_count)
    entries, seen_nodes, seen_objects, seen_keys = [], set(), set(), set()
    for index in range(bucket_count):
        sentinel = buckets + index * 8
        node, slot = qword(table, index * 8), sentinel
        chain = set()
        while node != sentinel:
            pointer(node, 'hash_node')
            if buckets <= node < buckets + byte_count:
                raise ActivityLifecycleError('activity_foreign_bucket_sentinel')
            if node in chain:
                raise ActivityLifecycleError('activity_hash_cycle')
            if node in seen_nodes:
                raise ActivityLifecycleError('activity_duplicate_hash_node')
            if len(entries) >= max_entries or len(entries) >= declared_size:
                raise ActivityLifecycleError('activity_hash_count_exceeded')
            chain.add(node); seen_nodes.add(node)
            row = checked(node, 0x18, slot, node, 0x18)
            next_node, descriptor, member = struct.unpack('<3Q', row)
            pointer(descriptor, 'descriptor'); pointer(member, 'member')
            if descriptor in seen_keys or member in seen_objects:
                raise ActivityLifecycleError('activity_duplicate_descriptor_or_member')
            if descriptor_bucket(descriptor, bucket_count) != index:
                raise ActivityLifecycleError('activity_descriptor_bucket_mismatch')
            seen_keys.add(descriptor); seen_objects.add(member)
            fields = checked(member, 0x20, node + 0x10, member, 0x20)
            vptr, raw_parent, raw_descriptor = struct.unpack_from('<3Q', fields)
            rva = vptr - module_base
            if not 0 < rva <= IMAGE_SIZE - 0x70 or rva % 8:
                raise ActivityLifecycleError('activity_dangling_or_foreign_vtable')
            # Unknown layouts remain raw. These equalities are structural gates,
            # not claims that offsets in an unknown class have Activity meaning.
            if raw_parent != parent or raw_descriptor != descriptor:
                raise ActivityLifecycleError('activity_raw_parent_or_descriptor_mismatch')
            known = rva in ACTIVITY_TYPES
            raw_flag = fields[0x1c]
            if known and raw_flag not in (0, 1):
                raise ActivityLifecycleError('activity_started_flag_noncanonical')
            entries.append({
                'bucket_index': index, 'bucket_slot': hex(sentinel), 'node': hex(node),
                'node_owner_slot': hex(slot), 'next': hex(next_node),
                'descriptor': hex(descriptor), 'object': hex(member),
                'object_owner_slot': hex(node + 0x10), 'vtable_rva': hex(rva),
                'type_status': 'known_activity_type' if known else 'unknown_type',
                'native_type_name': ACTIVITY_TYPES.get(rva),
                'raw_fields': {'offset_08': hex(raw_parent), 'offset_10': hex(raw_descriptor),
                               'offset_1c': raw_flag, 'prefix_20_hex': fields.hex()},
                'raw_parent_equals_container': True, 'raw_descriptor_equals_key': True,
                'started_flag': bool(raw_flag) if known else None,
                'lifecycle_candidate': 'hash_member_started' if known and raw_flag else
                                       ('hash_member_not_started' if known else None),
                'product_eligible': False,
            })
            node, slot = next_node, node
    if len(entries) != declared_size:
        raise ActivityLifecycleError('activity_hash_count_mismatch')

    # Native owner checks remain necessary during these uncached comparisons.
    for request in tuple(requests):
        checked(*request)
    seed_fields()
    checked(parent, PARENT_SIZE, activity + 8, parent, PARENT_SIZE)
    elapsed()
    seed_row = next((row for row in entries if int(row['object'], 0) == activity), None)
    if seed_row is not None and (int(seed_row['vtable_rva'], 0) != activity_vtable or
                                 int(seed_row['descriptor'], 0) != seed_descriptor):
        raise ActivityLifecycleError('seed_membership_type_or_descriptor_mismatch')
    all_known = all(row['type_status'] == 'known_activity_type' for row in entries)
    return {
        'schema': 1, 'kind': 'activity_container_raw_candidate', 'source': 'native_research',
        'build_id': BUILD_ID, 'seed': hex(activity), 'seed_vtable_rva': hex(activity_vtable),
        'seed_native_type_name': ACTIVITY_TYPES[activity_vtable], 'seed_started_flag': bool(seed_flag),
        'seed_in_hash': seed_row is not None, 'parent': hex(parent),
        'parent_owner_slot': hex(activity + 8), 'parent_vtable_rva': hex(PARENT_VTABLES[0]),
        'parent_bytes': PARENT_SIZE, 'buckets': hex(buckets), 'bucket_count': bucket_count,
        'declared_size': declared_size, 'entry_count': len(entries), 'entries': entries,
        'all_activity_types_verified': all_known,
        'unknown_type_count': sum(row['type_status'] == 'unknown_type' for row in entries),
        'started_activities_verified': False, 'read_dependencies_rechecked': True,
        'read_count': count, 'elapsed_seconds': elapsed(), 'product_eligible': False,
        'topmost_verified': False, 'input_receiver_verified': False, 'modal_order_verified': False,
        'atomic_snapshot': False, 'aba_excluded': False, 'object_lifetime': 'unproven',
        'caller_native_end_required': True, 'caller_coordinator_recheck_required': True,
        'provenance': {'base_ctor_rva': '0x04c90c80', 'parent_ctor_rva': '0x04c90e00',
                       'hash_insert_rva': '0x04c90ae0', 'hash_lookup_rva': '0x04c92420',
                       'start_rva': '0x04c93650', 'stop_rva': '0x04c93b90'},
    }
