"""Read-only diagnostic of one currently owned IsInGameActivity route.

The caller supplies its current registered Resource chain, an uncached
packet IO, and the ordinary outer native-end/coordinator/source checks.
Neither a saved result nor a manually selected Activity address is accepted.
"""
from types import SimpleNamespace
import hashlib
import struct

from native.activity_lifecycle import (
    ACTIVITY_TYPES, PARENT_SIZE, PARENT_VTABLES, SEED_FIELDS, read_activity_lifecycle,
)
from native.current_activity_owners import _Reads, _module_slot, _pointer, _q, read_current_activity_owners
from native.current_menu_probe import BUILD_ID


PHASE = 'current_world_activity'
SETTER_VTABLE = 0x5235e88
STATE_VTABLE = 0x523d650
WRITER_VTABLE = 0x523d780
READER_VTABLE = 0x523d7a0
CONTEXT_VTABLE = 0x512fae8
CONTEXT_LEAF_TABLE = 0x5239e60
CONTEXT_LEAF = 0x541c70
CONTEXT_RESULT_TABLE = 0x512aa40
CONTEXT_RESULT_SLOT20 = 0x8c51e0
CONTEXT_RESULT_SLOT20_CODE = bytes.fromhex('488b8138010000c3')
CONTEXT_RESULT_LOOKUP_OFFSET = 0x138
LOOKUP_TABLE = 0x4ddf490
LOOKUP_SLOT0 = 0x5299d0
LOOKUP_CODE_BYTES = 107
LOOKUP_CODE_SHA256 = 'b5c15648a0ec15a8ed2e6f01f096e2f9402f2453e5834c92a8a26d44144ce2d2'
MAX_LOOKUP_BUCKETS = 4096
MAX_LOOKUP_CHAIN = 16
SERVICE_QUERY = 0x869fc0
SERVICE_ROOT_TABLE = 0x4ddf5b0
SERVICE_ROOT_SLOT0 = 0x1f2600
SERVICE_ROOT_SLOT18 = 0x1f3150
SERVICE_ROOT_NAME_SLOT38 = 0x1f3190
SERVICE_ROOT_NAME_LITERAL = 0x4de00d8
SERVICE_ROOT_NAME = b'Win64/Root\0'
SERVICE_ROOT_HOLDER_OFFSET = 0x568
SERVICE_HOLDER_GET = 0x647e90
SERVICE_HOLDER_RESULT_OFFSET = 0xc8
SERVICE_SLOT18_RETURN_ADJUSTMENT = 0x30
SERVICE_QUERY_RECEIVER_OFFSET = 0x38
SERVICE_SIBLING_TABLE = 0x512a9f8
SERVICE_SIBLING_SLOT0 = 0x8c6ff0
SERVICE_SIBLING_BODY = 0x9c84a0
SERVICE_COMPLETE_TABLE = 0x512a940
SERVICE_STORED_TABLE = 0x512a960
SERVICE_CONTEXT_OFFSET = 0x288
SERVICE_TABLE_KEY_HIGH_WATER = 0x5e66010
SERVICE_RESULT_POOL_TABLE = 0x4ddef30
MAX_SERVICE_DENSE_COUNT = 4096
MAX_SERVICE_SPARSE_KEY = 4095
SERVICE_PROVIDER_KEY = 0x5f05ab8
SETTER_LOOKUP_KEY = 0x5f8573c
PAUSE_VTABLE = 0x5616958
COCKPIT_RECEIVER_VTABLE = 0x5337120
# Final constructor stores at 0x2e2ddaa and 0x2e2ddc3. The earlier
# stores at 0x2e2dbe8 and 0x2e2dbfa install base-phase tables.
COCKPIT_COMPLETE_VTABLE = 0x53369f0
COCKPIT_CONTEXT_VTABLE = 0x5336a20
COCKPIT_RECEIVER_OFFSET = 0xb8
COCKPIT_ADJUST_THUNK = 0x2e3aa30
COCKPIT_CTOR = 0x2e2db40
COCKPIT_CTOR_SIZE = 0x10d3
COCKPIT_CTOR_SHA256 = 'f67360d5173d7dd2a681d3e9b3c7f45269076cc8dcf705a7a707e3215b1b3063'
TEXT_START, TEXT_END = 0x1000, 0x4db598e
RDATA_START, RDATA_END = 0x4db6000, 0x5e655e4
MAX_READS = 2048
MAX_SECONDS = 3.0

# Exact verified instructions at the call sites and interface implementations.
_CODE = {
    0x4c90c80: '488d05c127de0048895108488901488bc14c894110c7411802000000c6411c00c3',
    0x1d3646d: ('488d7d404c897620488d4e20448b05bcf22404488bd7490f44d6e8343bb3fe'
                '48894620'),
    0x1d5bbb0: ('48895c24084889742410574883ec20488b02488d59f8488bfa4c8d43588b15699b220433f6'
                '4885db488bcf4c0f44c6ff10488b074c8d43608b155a2c22044885db488bcf4c0f44c6ff10'
                '488b5c2430488b7424384883c4205fc3'),
    0x1d84c00: ('40534883ec20488bd9488b4920488b43104c8b01807808000f95c241ff5018488b4b28ba36000000'
                '488b43104c8b0980780800410f94c04883c4205b49ff6128'),
    0x1d7bdf0: '885110c3',
    0xf85d80: '0fb64108c3',
    0x6f1580: '488b4908488b0148ff20',
    CONTEXT_LEAF: '488b4108c3',
    COCKPIT_ADJUST_THUNK: '4881e9b8000000e9341d0000',
    SERVICE_ROOT_SLOT0: '8b05b234d1058902488bc2c3',
    SERVICE_ROOT_SLOT18: '4883ec284881c168050000e8304d45004885c074094883c0d04883c428c34883c428c3',
    SERVICE_HOLDER_GET: '488b014885c07408488b80c8000000c3c3',
    SERVICE_SIBLING_BODY: '488b41108bd24803d2488b4030488b14d0488b4118488b04d0c3',
    SERVICE_ROOT_NAME_SLOT38: (
        '40534883ec20b91f00000048c70200000000488bdae8d6e13400488903c740100100000048c7000a000000'
        '48c740080a000000f20f10050dcfbe04f20f1140140fb70d09cfbe046689481c0fb60d00cfbe0488481e'
        '488bc34883c4205bc3'),
    SERVICE_QUERY: ('40534883ec20488b02488bca418bd8ff10488bc8488b10ff52208b15d8ba6905488b084c8b01488bc841ffd0'
                    '488bc8488b10ff52184885c07411488d48388bd3488b014883c4205b48ff204883c4205bc3'),
}

_SERVICE_SIBLING_PREFIX = bytes.fromhex('4883c1c8e9a7141000cccccccccccccc48895c2408574883')
_SERVICE_SIBLING_LAYOUT_CODE = (
    (0x8c2a80, 382, '35e20211a5bd74782ab4767813c1199454b86ec6eaf8e870730aa676ed9f66e4'),
    (0x9c76c0, 214, '1975be83998ed7cf357f68776043b62294cb5a82979bbb31798b961360667e6a'),
    (0x9c7f60, 784, '589eb4b4787d1bfc0cd8faec648d2a9966dc8c0c77e8e4906452f3fc9fccdb38'),
)
_SERVICE_RESULT_POOL_CODE = (
    (0x1e3d20, 248, '788c248ae729eedebc6d3d69df80a5f691a0144ab47e17177b7139c5afefc4e8'),
    (0x536c60, 454, 'd9b2377c9936709f9d7f54a75293248a01a2acfd158ab4cd301ff474c9353671'),
    (0x1ebfc0, 406, '8f7f583ba93d1a37ee4a6636cbe49c1a5f591430c07cda490927b28fa168caac'),
)


# Code windows cover the full path from the original unadjusted this
# through the common base call and both derived vptr stores.
_ACTIVITY_LAYOUT = {
    0x5615010: (0x56150d0, 0x4782474, 364,
        'b6fe198a97506dc136be2962cb69c2433babb0f3574a37592b61f0a6a470d4a2', 0x4804850, '488d050109e100c3', 0x5615158),
    0x5616958: (0x5616a18, 0x4783de6, 318,
        '5d7f95b2145ff998839ee1a7525c6c5acff489f3dcb11e6b040ae01cb601d72f', 0x48048e0, '488d05a121e100c3', 0x5616a88),
}


def _fail(reason):
    raise ValueError('current_world_activity_' + reason)


def _code(reads, rva):
    expected = bytes.fromhex(_CODE[rva])
    if reads.module_read(rva, len(expected)) != expected:
        _fail('reviewed_instruction_changed')


def _vtable_rva(raw, base, offset=0):
    rva = raw - base
    if rva % 8 or not RDATA_START <= rva <= RDATA_END - offset - 8:
        return None
    return rva


def _target_rva(reads, base, table, offset):
    raw = struct.unpack('<Q', reads.module_read(table + offset, 8))[0]
    rva = raw - base
    return rva if TEXT_START <= rva < TEXT_END else None


def _service_bucket(key, count):
    # EAX arithmetic wraps at 32 bits; the final DIV uses an unsigned QWORD.
    value = (key * 0x1001) & 0xffffffff
    value = (((value >> 22) ^ value) * 0x11) & 0xffffffff
    value = (((value >> 9) ^ value) * 0x401) & 0xffffffff
    value = (((value >> 2) ^ value) * 0x81) & 0xffffffff
    return ((value >> 12) ^ value) % count


def _service_sibling_result(reads, base, result, *, key, index, descriptor, sparse, array,
                            array_slot, pool, dense_rows, dense_count, prefix_count, reserve):
    # The reviewed producer counts the original keys in a scratch array with
    # the same historical size as the sparse allocation. It emits these dense
    # rows only after building the sparse intervals. Require the observed
    # shape of that producer and bound only the requested historical entry.
    if (not 0 <= key <= MAX_SERVICE_SPARSE_KEY or not pool
            or len(dense_rows) != dense_count - 1
            or any(row_key == 0xffffffff or row_index != i
                   for i, (row_key, row_index) in enumerate(sorted(dense_rows), 1))):
        result['service_sibling_result_gate'] = 'reviewed_dense_producer_shape_and_pool_required'
        return result

    for rva, size, digest in _SERVICE_RESULT_POOL_CODE:
        if hashlib.sha256(reads.module_read(rva, size)).hexdigest() != digest:
            _fail('reviewed_service_result_pool_code_changed')
    pool_slot = descriptor + 0x40
    reserve(pool, 0x70)
    table = _q(reads, pool, pool_slot, pool, 0x70)
    stride = _q(reads, pool + 0x68, pool_slot, pool, 0x70)
    result.update(state='service_sibling_result_pool_unverified',
                  service_sibling_result_pool=hex(pool), service_sibling_result_pool_owner_slot=hex(pool_slot),
                  service_sibling_result_pool_stride=stride)
    if table != base + SERVICE_RESULT_POOL_TABLE or stride != (prefix_count + dense_count) * 8:
        return result

    sparse_extent = (key + 1) * 16
    if sparse_extent > 16:
        reserve(sparse + 16, sparse_extent - 16)  # The first 16 bytes were already reserved.
    sparse_slot = descriptor + 0x30
    first, stop = struct.unpack('<2Q', reads.read(sparse + key * 16, 16, sparse_slot, sparse, sparse_extent))
    result.update(state='service_sibling_sparse_interval_disagrees',
                  service_sibling_sparse_producer_min_bytes=sparse_extent,
                  service_sibling_sparse_extent_basis='reviewed_producer_current_dense_key_lower_bound',
                  service_sibling_sparse_exact_extent_verified=False,
                  service_sibling_sparse_entry_owner_slot=hex(sparse_slot),
                  service_sibling_sparse_interval=[first, stop])
    if (first, stop) != (index, index + 1):
        return result

    result_slot = array + first * 8
    pointer = _q(reads, result_slot, array_slot, array, dense_count * 8)
    result.update(state='service_sibling_result_null', service_sibling_result_owner_slot=hex(result_slot))
    if not pointer:
        return result
    result['service_sibling_slot0_model_result'] = hex(pointer)
    reserve(pointer, 8)
    vtable = _vtable_rva(_q(reads, pointer, result_slot, pointer, 8), base, 0x18)
    result['state'] = 'service_sibling_result_vtable_outside_reviewed_image'
    if vtable is None:
        return result
    result.update(state='service_sibling_result_targets_outside_reviewed_text',
                  service_sibling_result_vtable_rva=hex(vtable), service_sibling_result_targets={})
    for slot in (0, 0x18):
        target = _target_rva(reads, base, vtable, slot)
        if target is not None:
            prefix = reads.module_read(target, min(24, TEXT_END - target))
            result['state'] = 'service_sibling_result_original_targets_observed'
            result['service_sibling_result_targets'][hex(slot)] = {
                'rva': hex(target), 'prefix_hex': prefix.hex(), 'prefix_sha256': hashlib.sha256(prefix).hexdigest()}
    if vtable != WRITER_VTABLE:
        return result
    _module_slot(reads, base, SETTER_VTABLE, 0x60, 0x1d84c00)
    _module_slot(reads, base, WRITER_VTABLE, 0x18, 0x1d7bdf0)
    _module_slot(reads, base, READER_VTABLE, 0x18, 0xf85d80)
    for rva in (0x1d3646d, 0x1d84c00, 0x1d7bdf0, 0xf85d80):
        _code(reads, rva)
    reserve(pointer + 8, 16)
    reader_vptr, raw = struct.unpack('<QB', reads.read(pointer + 8, 9, result_slot, pointer, 0x18))
    if reader_vptr != base + READER_VTABLE or raw not in (0, 1):
        _fail('service_sibling_result_writer_layout_disagrees')
    result.update(state='service_sibling_result_world_writer_layout_observed',
                  service_sibling_result_writer_state_byte_raw=raw,
                  service_sibling_result_world_writer_execution_verified=False)
    return result


def _service_sibling_boundary(reads, base, result, adjusted, stored, stored_slot, prefix, reserve):
    if prefix != _SERVICE_SIBLING_PREFIX:
        _fail('reviewed_service_sibling_thunk_changed')
    _code(reads, SERVICE_SIBLING_BODY)
    for rva, size, digest in _SERVICE_SIBLING_LAYOUT_CODE:
        if hashlib.sha256(reads.module_read(rva, size)).hexdigest() != digest:
            _fail('reviewed_service_sibling_layout_changed')
    result.update(state='service_sibling_original_base_unverified',
                  service_sibling_slot0_model_executed=False, service_sibling_slot0_model_result=None,
                  service_sibling_dense_index_candidate=None,
                  service_sibling_previous_context_matches_service_subobject=None)
    if _q(reads, stored, stored_slot, stored, 16) != base + SERVICE_STORED_TABLE:
        return result

    # The thunk uses the complete object below the stored interface. A current
    # positive-offset self pointer is required to own those earlier fields.
    self_slots = (adjusted + 0x3e8, adjusted + 0x3f8)
    storage_slot = adjusted + 0x3d0
    span = self_slots[-1] + 8 - stored
    reserve(adjusted, 0x28)
    reserve(storage_slot, 8)
    for slot in self_slots:
        reserve(slot, 8)
    self_values = tuple(_q(reads, slot, stored_slot, stored, span) for slot in self_slots)
    result.update(service_sibling_base_self_slots=list(map(hex, self_slots)),
                  service_sibling_base_self_values=list(map(hex, self_values)))
    if self_values != (adjusted, adjusted):
        return result
    base_slot = self_slots[0]
    if _q(reads, adjusted, base_slot, adjusted, 0x28) != base + SERVICE_COMPLETE_TABLE:
        return result
    # The reviewed caller uses the slot-18 result plus 0x38 for its next
    # virtual call. The earlier context leaf may belong to another object.
    result['service_sibling_previous_context_matches_service_subobject'] = (
        int(result['leaf_result_pointer'], 0) == adjusted + SERVICE_CONTEXT_OFFSET)
    descriptor_slot, array_slot = adjusted + 0x10, adjusted + 0x18
    descriptor, array, marker = struct.unpack('<3Q', reads.read(descriptor_slot, 24, base_slot, adjusted, 0x28))
    storage = _q(reads, storage_slot, stored_slot, stored, span)
    result.update(state='service_sibling_table_header_unmaterialized',
                  service_sibling_complete_owner_slot=hex(base_slot),
                  service_sibling_complete_vtable_rva=hex(SERVICE_COMPLETE_TABLE),
                  service_sibling_descriptor=hex(descriptor), service_sibling_descriptor_owner_slot=hex(descriptor_slot),
                  service_sibling_result_array=hex(array), service_sibling_result_array_owner_slot=hex(array_slot),
                  service_sibling_backing_storage=hex(storage), service_sibling_materialization_word=marker)
    if not descriptor or not array or not storage or marker != 0:
        return result
    reserve(descriptor, 0x50)
    prefix_count, = struct.unpack('<I', reads.read(descriptor + 0x18, 4, descriptor_slot, descriptor, 0x50))
    sparse, dense, pool, dense_count, _ = struct.unpack('<3Q2I',
        reads.read(descriptor + 0x30, 32, descriptor_slot, descriptor, 0x50))
    result.update(state='service_sibling_table_bounds_unverified', service_sibling_prefix_count=prefix_count,
                  service_sibling_sparse_table=hex(sparse), service_sibling_dense_table=hex(dense),
                  service_sibling_dense_count=dense_count)
    if (not sparse or not dense or not 1 <= dense_count <= MAX_SERVICE_DENSE_COUNT
            or prefix_count > MAX_SERVICE_DENSE_COUNT or array != storage + prefix_count * 8):
        return result
    reserve(storage, (prefix_count + dense_count) * 8)
    reserve(sparse, 16)  # Pointer sanity only. The sparse extent is still unknown.
    reserve(dense, dense_count * 16)
    high_water, = struct.unpack('<I', reads.module_read(SERVICE_TABLE_KEY_HIGH_WATER, 4))
    result['service_sibling_current_key_high_water'] = high_water
    key = result['later_subobject_lookup_key']
    matches, dense_rows = [], []
    for offset in range(0, dense_count * 16, 4096):
        raw = reads.read(dense + offset, min(4096, dense_count * 16 - offset),
                         descriptor + 0x38, dense, dense_count * 16)
        if offset == 0 and struct.unpack_from('<I', raw)[0] != 0xffffffff:
            _fail('service_sibling_dense_sentinel_changed')
        rows = list(struct.iter_unpack('<I4xQ', raw))
        dense_rows.extend(rows[1:] if offset == 0 else rows)
        matches.extend(index for row_key, index in rows if row_key == key)
    if not matches:
        result['state'] = 'service_sibling_dense_key_absent'
    elif len(matches) != 1 or not 0 < matches[0] < dense_count:
        result['state'] = 'service_sibling_dense_index_ambiguous_or_outside'
    else:
        result.update(state='service_sibling_dense_index_observed_sparse_extent_unverified',
                      service_sibling_dense_index_candidate=matches[0])
        return _service_sibling_result(reads, base, result, key=key, index=matches[0],
            descriptor=descriptor, sparse=sparse, array=array, array_slot=array_slot, pool=pool,
            dense_rows=dense_rows, dense_count=dense_count, prefix_count=prefix_count, reserve=reserve)
    return result


def _root_service_boundary(reads, base, result, service, service_slot, protected):
    # Slot18 forwards [service+0x568] to the holder load, then adjusts a
    # nonnull returned subobject by -0x30. The caller's +0x38 points at
    # the sibling vptr at stored+8. Do not read an unanchored adjusted base.
    _code(reads, SERVICE_ROOT_SLOT18)
    if result['service_lookup_result_slot18_prefix_hex'] != _CODE[SERVICE_ROOT_SLOT18][:48]:
        _fail('reviewed_service_slot18_prefix_changed')
    _code(reads, SERVICE_HOLDER_GET)
    _module_slot(reads, base, SERVICE_ROOT_TABLE, 0, SERVICE_ROOT_SLOT0)
    _code(reads, SERVICE_ROOT_SLOT0)
    _module_slot(reads, base, SERVICE_ROOT_TABLE, 0x38, SERVICE_ROOT_NAME_SLOT38)
    _code(reads, SERVICE_ROOT_NAME_SLOT38)
    if reads.module_read(SERVICE_ROOT_NAME_LITERAL, len(SERVICE_ROOT_NAME)) != SERVICE_ROOT_NAME:
        _fail('reviewed_service_name_literal_changed')
    result.update(service_lookup_result_reviewed_name='Win64/Root',
                  service_slot18_method_executed=False, service_slot18_model_result=None,
                  service_slot18_holder_type=None, service_slot18_result_type=None)

    occupied = list(protected)

    def reserve(pointer, size):
        _pointer(pointer)
        end = pointer + size
        if end >= 1 << 47 or any(pointer < stop and start < end for start, stop in occupied):
            _fail('service_slot18_model_range_alias_or_outside')
        occupied.append((pointer, end))

    service_span = SERVICE_ROOT_HOLDER_OFFSET + 8
    reserve(service, service_span)
    holder_slot = service + SERVICE_ROOT_HOLDER_OFFSET
    holder = _q(reads, holder_slot, service_slot, service, service_span)
    result.update(state='service_slot18_holder_null', service_slot18_holder=hex(holder),
                  service_slot18_holder_owner_slot=hex(holder_slot))
    if not holder:
        return result
    holder_span = SERVICE_HOLDER_RESULT_OFFSET + 8
    reserve(holder, holder_span)
    stored_slot = holder + SERVICE_HOLDER_RESULT_OFFSET
    stored = _q(reads, stored_slot, holder_slot, holder, holder_span)
    result.update(state='service_slot18_stored_result_null', service_slot18_stored_result=hex(stored),
                  service_slot18_stored_result_owner_slot=hex(stored_slot))
    if not stored:
        return result
    adjusted = _pointer(stored - SERVICE_SLOT18_RETURN_ADJUSTMENT)
    receiver = adjusted + SERVICE_QUERY_RECEIVER_OFFSET
    receiver_span = receiver + 8 - stored
    reserve(stored, receiver_span)
    vtable = _vtable_rva(_q(reads, receiver, stored_slot, stored, receiver_span), base)
    result.update(state='service_slot18_sibling_vtable_outside_reviewed_image',
                  service_slot18_model_result=hex(adjusted),
                  service_slot18_sibling_vptr_address=hex(receiver))
    if vtable is None:
        return result
    target = _target_rva(reads, base, vtable, 0)
    result.update(state='service_slot18_sibling_slot0_outside_reviewed_text',
                  service_slot18_sibling_vtable_rva=hex(vtable),
                  service_slot18_sibling_slot0_target_rva=hex(target) if target is not None else None)
    if target is None:
        return result
    prefix = reads.module_read(target, min(24, TEXT_END - target))
    result.update(state='service_slot18_sibling_slot0_requires_review',
                  service_slot18_sibling_slot0_prefix_hex=prefix.hex(),
                  service_slot18_sibling_slot0_prefix_sha256=hashlib.sha256(prefix).hexdigest())
    if (vtable, target) == (SERVICE_SIBLING_TABLE, SERVICE_SIBLING_SLOT0):
        return _service_sibling_boundary(reads, base, result, adjusted, stored, stored_slot, prefix, reserve)
    return result


def _lookup_boundary(reads, base, result, lookup, lookup_slot, protected):
    """Model only the reviewed read-only slot-0 path for the observed keys."""
    code = reads.module_read(LOOKUP_SLOT0, LOOKUP_CODE_BYTES)
    if (hashlib.sha256(code).hexdigest() != LOOKUP_CODE_SHA256 or
            code[:24].hex() != result['lookup_slot0_prefix_hex']):
        _fail('reviewed_lookup_slot0_instruction_changed')
    if (result['provider_service_key_dword_hex'], result['setter_lookup_key_dword_hex']) != (
            '01000000', '6e060000'):
        result['state'] = 'service_lookup_key_pair_unreviewed'
        return result

    raw = reads.read(lookup + 0x20, 16, lookup_slot, lookup, 0x30)
    buckets, count = struct.unpack('<2Q', raw)
    result.update(service_lookup_key=1, later_subobject_lookup_key=0x66e,
                  service_lookup_bucket_count=count, service_lookup_chain=[],
                  service_lookup_method_executed=False, service_lookup_model_result=None)
    if not 0 < count <= MAX_LOOKUP_BUCKETS:
        result['state'] = 'service_lookup_bucket_count_outside_review'
        return result
    def overlaps(address, size):
        return any(address < end and start < address + size for start, end in protected)

    _pointer(buckets)
    limit = buckets + count * 8
    if limit >= 1 << 47 or overlaps(buckets, count * 8):
        _fail('service_lookup_bucket_array_invalid')
    index = _service_bucket(1, count)
    sentinel = buckets + index * 8
    node = _q(reads, sentinel, lookup + 0x20, buckets, count * 8)
    owner_slot = sentinel
    seen = set()
    result.update(service_lookup_bucket_index=index, service_lookup_bucket_sentinel=hex(sentinel))
    while node != sentinel:
        _pointer(node)
        if (node in seen or overlaps(node, 24) or (node < limit and buckets < node + 24)
                or any(node < previous + 24 and previous < node + 24 for previous in seen)
                or node + 24 >= 1 << 47):
            _fail('service_lookup_node_cycle_or_alias')
        if len(seen) >= MAX_LOOKUP_CHAIN:
            result['state'] = 'service_lookup_chain_bound'
            return result
        seen.add(node)
        raw = reads.read(node, 12, owner_slot, node, 24)
        following, key = struct.unpack('<QI', raw)
        result['service_lookup_chain'].append({'node': hex(node), 'node_owner_slot': hex(owner_slot),
                                               'key': key, 'next': hex(following)})
        if key != 1:
            owner_slot, node = node, following
            continue
        service_slot = node + 0x10
        service = _q(reads, service_slot, owner_slot, node, 24)
        result.update(service_lookup_model_result=hex(service), service_lookup_result_owner_slot=hex(service_slot))
        if not service:
            result['state'] = 'service_lookup_matching_result_null'
            return result
        _pointer(service)
        if (overlaps(service, 8) or service < limit and buckets < service + 8
                or any(service < previous + 24 and previous < service + 8 for previous in seen)):
            _fail('service_lookup_result_alias')
        vtable = _vtable_rva(_q(reads, service, service_slot, service, 8), base, 0x18)
        if vtable is None:
            result['state'] = 'service_lookup_result_vtable_outside_reviewed_image'
            return result
        target = _target_rva(reads, base, vtable, 0x18)
        result.update(service_lookup_result_vtable_rva=hex(vtable),
                      service_lookup_result_slot18_target_rva=hex(target) if target is not None else None)
        if target is None:
            result['state'] = 'service_lookup_result_slot18_outside_reviewed_text'
            return result
        prefix = reads.module_read(target, min(24, TEXT_END-target))
        result.update(state='service_lookup_result_slot18_requires_review',
                      service_lookup_result_slot18_prefix_hex=prefix.hex(),
                      service_lookup_result_slot18_prefix_sha256=hashlib.sha256(prefix).hexdigest())
        if (vtable, target) == (SERVICE_ROOT_TABLE, SERVICE_ROOT_SLOT18):
            occupied = (*protected, (buckets, limit), *((item, item + 24) for item in seen))
            return _root_service_boundary(reads, base, result, service, service_slot, occupied)
        return result
    result['state'] = 'service_lookup_key_absent_in_observed_bucket'
    return result


def _context_boundary(reads, base, parent, slot):
    _module_slot(reads, base, CONTEXT_VTABLE, 0, 0x6f1580)
    _code(reads, 0x6f1580)
    context_slot = parent + 0x48
    context = _q(reads, context_slot, slot, parent, PARENT_SIZE)
    if not context:
        return {'state': 'context_pointer_null'}
    _pointer(context)
    if context == parent:
        _fail('context_self_alias')
    vptr = _vtable_rva(_q(reads, context, context_slot, context, 8), base)
    if vptr is None:
        _fail('context_vtable_outside_reviewed_image')
    slot0 = _target_rva(reads, base, vptr, 0)
    if slot0 is None:
        _fail('context_virtual_target_outside_reviewed_text')
    result = {'state': 'context_target_requires_review', 'vtable_rva': hex(vptr),
              'slot0_target_rva': hex(slot0)}
    if (vptr, slot0) != (CONTEXT_LEAF_TABLE, CONTEXT_LEAF):
        return result
    result.update(context=hex(context), context_owner_slot=hex(context_slot))

    _read_service_query_profile(reads, result)
    # The leaf returns the contents of the real owning slot.
    returned_slot = context + 8
    returned = _q(reads, returned_slot, context_slot, context, 16)
    protected = ((parent, parent + PARENT_SIZE), (context, context + 16))
    return _context_result_boundary(reads, base, result, returned, returned_slot,
                                    protected, aliases=(context, parent))


def _read_service_query_profile(reads, result):
    _code(reads, CONTEXT_LEAF)
    _code(reads, SERVICE_QUERY)
    _code(reads, 0x1d3646d)
    ids = {name: reads.module_read(rva, 4).hex() for name, rva in
           (('provider_service_key_dword_hex', SERVICE_PROVIDER_KEY), ('setter_lookup_key_dword_hex', SETTER_LOOKUP_KEY))}
    result.update(ids, static_query_rva=hex(SERVICE_QUERY),
                  later_call_sequence='lookup_slot0_then_result_slot18_then_subobject38_slot0',
                  method_execution_observed=False, actual_service_resolution_observed=False)


def _overlaps(address, size, ranges):
    return any(address < end and start < address + size for start, end in ranges)


def _context_result_boundary(reads, base, result, returned, returned_slot, protected, *,
                             aliases=(), strict_extent=False):
    result.update(state='context_leaf_result_null', leaf_result_pointer=hex(returned),
                  leaf_result_owner_slot=hex(returned_slot))
    if not returned:
        return result
    _pointer(returned)
    result_span = CONTEXT_RESULT_LOOKUP_OFFSET + 8
    if returned in aliases or (strict_extent and (
            returned + result_span >= 1 << 47 or _overlaps(returned, result_span, protected))):
        _fail('context_leaf_result_alias')
    result_vptr = _vtable_rva(_q(reads, returned, returned_slot, returned, 8), base, 0x20)
    if result_vptr is None:
        result['state'] = 'leaf_result_vtable_outside_reviewed_image'
        return result
    target = _target_rva(reads, base, result_vptr, 0x20)
    result.update(state='leaf_result_slot20_requires_review',
                  leaf_result_vtable_rva=hex(result_vptr),
                  leaf_result_slot20_target_rva=hex(target) if target is not None else None)
    if target is None:
        result['state'] = 'leaf_result_slot20_outside_reviewed_text'
        return result
    count = min(24, TEXT_END-target)
    code = reads.module_read(target, count)
    result.update(leaf_result_slot20_prefix_size=count,
                  leaf_result_slot20_prefix_hex=code.hex(),
                  leaf_result_slot20_prefix_sha256=hashlib.sha256(code).hexdigest())
    if (result_vptr, target) != (CONTEXT_RESULT_TABLE, CONTEXT_RESULT_SLOT20):
        return result
    if not code.startswith(CONTEXT_RESULT_SLOT20_CODE):
        _fail('reviewed_leaf_result_slot20_instruction_changed')

    # Exact MOV RAX,[RCX+0x138]; RET. The real slot owns the next
    # header. The later virtual lookup is not executed or interpreted.
    lookup_slot = returned + CONTEXT_RESULT_LOOKUP_OFFSET
    lookup = _q(reads, lookup_slot, returned_slot, returned, result_span)
    result.update(state='leaf_result_lookup_pointer_null', lookup_object_pointer=hex(lookup),
                  lookup_object_owner_slot=hex(lookup_slot))
    if not lookup:
        return result
    _pointer(lookup)
    result_extent = (returned, returned + result_span)
    if lookup in (*aliases, returned) or (strict_extent and (
            lookup + 0x30 >= 1 << 47 or _overlaps(lookup, 0x30, (*protected, result_extent)))):
        _fail('leaf_result_lookup_object_alias')
    lookup_vptr = _vtable_rva(_q(reads, lookup, lookup_slot, lookup, 8), base)
    if lookup_vptr is None:
        result['state'] = 'leaf_result_lookup_vtable_outside_reviewed_image'
        return result
    lookup_target = _target_rva(reads, base, lookup_vptr, 0)
    result.update(state='leaf_result_lookup_slot0_outside_reviewed_text',
                  lookup_object_vtable_rva=hex(lookup_vptr),
                  lookup_slot0_target_rva=hex(lookup_target) if lookup_target is not None else None)
    if lookup_target is None:
        return result
    lookup_count = min(24, TEXT_END-lookup_target)
    lookup_code = reads.module_read(lookup_target, lookup_count)
    result.update(state='leaf_result_lookup_slot0_requires_review',
                  lookup_slot0_prefix_size=lookup_count, lookup_slot0_prefix_hex=lookup_code.hex(),
                  lookup_slot0_prefix_sha256=hashlib.sha256(lookup_code).hexdigest())
    if (lookup_vptr, lookup_target) != (LOOKUP_TABLE, LOOKUP_SLOT0):
        return result
    return _lookup_boundary(reads, base, result, lookup, lookup_slot,
                            (*protected, result_extent, (lookup, lookup + 0x30)))


def _cockpit_context_boundary(reads, base, owners, row):
    # The Resource list owns the receiver interior pointer. The constructor
    # and the adjusting thunk establish the same-this bridge to the exact
    # complete type; the complete prefix never borrows a fake pointer slot.
    receiver = _pointer(row['receiver'])
    receiver_slot = _pointer(row['receiver_owner_slot'])
    complete = _pointer(receiver - COCKPIT_RECEIVER_OFFSET)
    resource = _pointer(owners['resource'])
    resource_slot = _pointer(owners['chain']['resource_owner_slot'])
    occupied = [(resource, resource + 0x3b0), (resource_slot, resource_slot + 8)]
    for item in owners['receivers']:
        node = _pointer(item['node'])
        occupied.append((node, node + 24))
        if item is not row:
            other = _pointer(item['receiver'])
            occupied.append((other, other + 8))
    for listing in owners['receiver_lists'].values():
        for item in listing['tombstones']:
            node = _pointer(item['node'])
            occupied.append((node, node + 24))
    prefix_size = COCKPIT_RECEIVER_OFFSET + 8
    if (receiver_slot != _pointer(row['node']) + 0x10 or complete + prefix_size >= 1 << 47
            or _overlaps(complete, prefix_size, occupied)):
        _fail('cockpit_complete_range_or_owner_disagrees')
    _module_slot(reads, base, COCKPIT_RECEIVER_VTABLE, 0, COCKPIT_ADJUST_THUNK)
    _code(reads, COCKPIT_ADJUST_THUNK)
    ctor = reads.module_read(COCKPIT_CTOR, 4096) + reads.module_read(COCKPIT_CTOR + 4096, COCKPIT_CTOR_SIZE - 4096)
    if hashlib.sha256(ctor).hexdigest() != COCKPIT_CTOR_SHA256:
        _fail('cockpit_constructor_changed')
    _module_slot(reads, base, COCKPIT_CONTEXT_VTABLE, 0, CONTEXT_LEAF)
    fields = reads.object_fields(complete, COCKPIT_COMPLETE_VTABLE,
                                 ((8, 8), (0x10, 8), (COCKPIT_RECEIVER_OFFSET, 8)))
    expected_receiver = base + COCKPIT_RECEIVER_VTABLE
    if (fields[8, 8] != struct.pack('<Q', base + COCKPIT_CONTEXT_VTABLE)
            or fields[COCKPIT_RECEIVER_OFFSET, 8] != struct.pack('<Q', expected_receiver)
            or _q(reads, receiver, receiver_slot, receiver, 8) != expected_receiver):
        _fail('cockpit_receiver_and_context_layout_disagrees')
    result = {'state': 'cockpit_embedded_context_observed',
              'vtable_rva': hex(COCKPIT_CONTEXT_VTABLE), 'slot0_target_rva': hex(CONTEXT_LEAF),
              'context': hex(complete + 8), 'context_storage': 'same_complete_object_inline',
              'cockpit_complete': hex(complete), 'cockpit_complete_vtable_rva': hex(COCKPIT_COMPLETE_VTABLE),
              'cockpit_receiver': hex(receiver), 'cockpit_receiver_owner_slot': hex(receiver_slot),
              'cockpit_constructor_executed': False}
    _read_service_query_profile(reads, result)
    returned, = struct.unpack('<Q', fields[0x10, 8])
    return _context_result_boundary(reads, base, result, returned, complete + 0x10,
                                    (*occupied, (complete, complete + prefix_size)), strict_extent=True)


def _prove_seed_layout(reads, base, seed, vtable):
    profile = _ACTIVITY_LAYOUT.get(vtable)
    if profile is None:
        return False
    secondary, ctor, size, digest, name_getter, getter_code, literal = profile
    if int(seed['receiver_vtable_rva'], 0) != secondary:
        _fail('seed_receiver_vtable_disagrees')
    _code(reads, 0x4c90c80)
    _module_slot(reads, base, vtable, 8, name_getter)
    name = ACTIVITY_TYPES[vtable].encode('ascii') + b'\0'
    if (hashlib.sha256(reads.module_read(ctor,size)).hexdigest() != digest or
            reads.module_read(name_getter, len(bytes.fromhex(getter_code))).hex() != getter_code or
            reads.module_read(literal,len(name)) != name):
        _fail('seed_same_this_activity_layout_changed')
    return True


def _pending_parent(reads, base, seed, activity, vtable):
    if not _prove_seed_layout(reads, base, seed, vtable):
        return {'state': 'pending_receiver_parent_layout_unsupported'}
    # Keep the list/receiver ownership already validated in owners. The
    # backward bridge follows the typed complete Activity exactly as the
    # existing lifecycle reader. Its parent remains diagnostic only.
    fields = reads.object_fields(activity, vtable, SEED_FIELDS)
    started, = fields[0x1c,1]
    if started not in (0,1):
        _fail('pending_seed_started_flag_noncanonical')
    parent, = struct.unpack('<Q', fields[8,8])
    if not parent:
        return {'state': 'pending_receiver_parent_null', 'seed_started_flag_raw': started}
    _pointer(parent)
    slot = activity + 8
    header = reads.read(parent, PARENT_SIZE, slot, parent, PARENT_SIZE)
    if any(struct.unpack_from('<Q', header, off)[0] != base + rva for off,rva in PARENT_VTABLES.items()):
        return {'state': 'pending_receiver_parent_type_unverified', 'seed_started_flag_raw': started}
    return {'state': 'pending_owned_parent_observed', 'parent': hex(parent), 'parent_owner_slot': hex(slot),
            'seed_started_flag_raw': started, 'parent_hash_read': False,
            'active_or_published_membership_verified': False}


def _state_from_setter(reads, base, row):
    for rva in (0x4c90c80, 0x1d3646d, 0x1d5bbb0, 0x1d84c00, 0x1d7bdf0, 0xf85d80):
        _code(reads, rva)
    _module_slot(reads, base, SETTER_VTABLE, 8, 0x1d4e660)
    _module_slot(reads, base, SETTER_VTABLE, 0x60, 0x1d84c00)
    _module_slot(reads, base, 0x523d680, 0x48, 0x1d5bbb0)
    _module_slot(reads, base, WRITER_VTABLE, 0x18, 0x1d7bdf0)
    _module_slot(reads, base, READER_VTABLE, 0x18, 0xf85d80)
    if (reads.module_read(0x1d4e660, 8) != bytes.fromhex('488d0591784e03c3') or
            reads.module_read(0x5235ef8, 17) != b'IsInGameActivity\0'):
        _fail('reviewed_activity_type_name_changed')
    activity, owner_slot = (_pointer(row[key]) for key in ('object', 'object_owner_slot'))
    prefix = reads.read(activity, 0x30, owner_slot, activity, 0x30)
    if prefix[:0x20].hex() != row['raw_fields']['prefix_20_hex'] or prefix[0x1c] != 1:
        _fail('setter_member_changed_or_not_entered')
    config, interface = (_pointer(struct.unpack_from('<Q', prefix, off)[0]) for off in (0x10, 0x20))
    config_byte = reads.read(config + 8, 1, activity + 0x10, config, 9)
    body = reads.read(interface, 0x11, activity + 0x20, interface, 0x18)
    if struct.unpack_from('<2Q', body) != (base + WRITER_VTABLE, base + READER_VTABLE):
        _fail('state_interface_layout_disagrees')
    if body[0x10] not in (0, 1):
        _fail('state_byte_noncanonical')
    state = _pointer(interface - 0x58)
    # The only backward bridge is typed and rejoined to the owned interface.
    # Do not read state-0x58 using the interior pointer as a fake owner.
    fields = reads.object_fields(state, STATE_VTABLE,
        ((8, 8), (0x10, 8), (0x50, 8), (0x58, 8), (0x60, 8), (0x68, 1)))
    if (fields[8, 8] != struct.pack('<Q', base + 0x523d680) or
            fields[0x58, 8] + fields[0x60, 8] + fields[0x68, 1] != body):
        _fail('state_complete_object_disagrees')
    return {'state': 'same_parent_entered_setter_receiver_observed',
            'activity': hex(activity), 'activity_owner_slot': hex(owner_slot),
            'configuration': hex(config), 'configuration_byte_hex': config_byte.hex(),
            'configured_argument': config_byte != b'\0',
            'writer_interface': hex(interface), 'writer_owner_slot': hex(activity + 0x20),
            'state_object': hex(state), 'local_state_byte_hex': fields[0x68, 1].hex(),
            'constructor_rdx_slot_hex': fields[0x10, 8].hex(),
            'constructor_r8_slot_hex': fields[0x50, 8].hex()}


def read_current_world_activity(io, *, chain):
    """Return a pending research observation from one live caller-owned IO."""
    session = io.session
    if io.phase != PHASE or session.build_id != BUILD_ID:
        _fail('current_uncached_world_activity_phase_required')
    reads = _Reads(io, MAX_READS, MAX_SECONDS)
    base = session.module_base
    owned_io = SimpleNamespace(session=session, phase=PHASE, limits=io.limits,
                              read=reads.read, module_read=reads.module_read,
                              object_fields=reads.object_fields)
    owners = read_current_activity_owners(owned_io, build_id=BUILD_ID, module_base=base, chain=chain)
    result = {'kind': 'current_owned_world_activity_research', 'build_id': BUILD_ID,
              'native_packet_id': reads.packet_id, 'state': 'unique_published_activity_unverified',
              'owners': owners, 'current_world': None, 'actual_writer_execution_verified': False,
              'product_eligible': False, 'caller_native_end_required': True,
              'caller_coordinator_recheck_required': True}
    seed = owners['unique_receiver']
    cockpit = [row for row in owners['receivers']
               if row['receiver_vtable_rva'] == hex(COCKPIT_RECEIVER_VTABLE)]
    if cockpit:
        if len(cockpit) != 1 or any(row['activity_class'] is not None for row in owners['receivers']):
            _fail('cockpit_receiver_ambiguous')
        if cockpit[0]['list'] == 'published':
            result['state'] = 'cockpit_published_receiver_context_observed'
            result['context_boundary'] = _cockpit_context_boundary(reads, base, owners, cockpit[0])
        else:
            result['state'] = 'cockpit_receiver_not_published'
    elif seed is not None:
        activity, vtable = (_pointer(seed['activity']), int(seed['activity_vtable_rva'], 0))
        supported = ACTIVITY_TYPES.get(vtable) == seed['activity_class']
        if seed['list'] == 'pending':
            result['state'] = 'unique_typed_receiver_pending'
            if supported:
                parent = _pending_parent(reads, base, seed, activity, vtable)
                result['pending_parent'] = parent
                if parent['state'] == 'pending_owned_parent_observed':
                    result['context_boundary'] = _context_boundary(reads, base,
                        _pointer(parent['parent']), _pointer(parent['parent_owner_slot']))
            else:
                result['pending_parent'] = {'state': 'pending_receiver_parent_layout_unsupported'}
        elif seed['list'] == 'published':
            if not supported:
                result['state'] = 'published_activity_type_not_supported'
            else:
                if vtable == PAUSE_VTABLE:
                    _prove_seed_layout(reads, base, seed, vtable)
                lifecycle = read_activity_lifecycle(reads.read, object_fields=reads.object_fields,
                    build_id=BUILD_ID, module_base=base, activity=activity, activity_vtable=vtable,
                    max_reads=MAX_READS, max_seconds=MAX_SECONDS)
                parent, slot = (_pointer(lifecycle[key]) for key in ('parent', 'parent_owner_slot'))
                result['published_parent'] = {key: lifecycle[key] for key in (
                    'parent','parent_owner_slot','parent_vtable_rva','seed_in_hash','seed_started_flag','entry_count')}
                result['context_boundary'] = _context_boundary(reads, base, parent, slot)
                result['state'] = 'published_activity_not_entered_parent_member'
                if lifecycle['seed_in_hash'] and lifecycle['seed_started_flag']:
                    rows = [row for row in lifecycle['entries'] if int(row['vtable_rva'], 0) == SETTER_VTABLE]
                    result['state'] = 'setter_not_in_current_parent_hash'
                    if len(rows) > 1:
                        _fail('current_setter_ambiguous')
                    if rows:
                        flag = rows[0]['raw_fields']['offset_1c']
                        if flag not in (0, 1):
                            _fail('setter_lifecycle_byte_noncanonical')
                        result['state'] = 'setter_not_entered'
                        if flag:
                            result.update(_state_from_setter(reads, base, rows[0]))
                            boundary = result['context_boundary']
                            if boundary['state'] == 'service_sibling_result_world_writer_layout_observed':
                                if (boundary['service_sibling_slot0_model_result'] != result['writer_interface']
                                        or boundary['service_sibling_result_writer_state_byte_raw'] !=
                                        int(result['local_state_byte_hex'], 16)):
                                    _fail('current_setter_and_service_writer_disagree')
                                boundary['service_sibling_result_matches_entered_setter'] = True
        else:
            _fail('receiver_list_role_unverified')
    reads.finish()
    if cockpit and cockpit[0]['list'] == 'published':
        # The owner read also occurs in the registry prefix. Repeat it after
        # the complete-object dependency recheck, before outer native end.
        receiver = _pointer(cockpit[0]['receiver'])
        _q(reads, receiver, _pointer(cockpit[0]['receiver_owner_slot']), receiver, 8)
    if io.phase != PHASE:
        _fail('current_uncached_world_activity_phase_required')
    result.update(read_count=reads.count, all_dependencies_rechecked=True)
    return result
