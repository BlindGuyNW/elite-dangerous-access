"""Resolve Dialog's supported property operand from current ABC bytes only.

No process access, VM calls, file loading, output transport or live cache. The
caller supplies identity-checked, owner-anchored reads and must finish its own
uncached recheck and successful packet end before consuming this evidence.
"""
from __future__ import annotations

import hashlib
import math
import struct
import time
from typing import Callable

from native.as3_catalog import BUILD_ID, IMAGE_SIZE, USER_LIMIT

PROPERTY_ID = 0x38e
VT = {"file": 0x04ea0118, "abc": 0x04ea1ff8,
      "namespace_set": 0x04e9fb98, "namespace": 0x04ea78c0}
Reader = Callable[[int, int, int, int, int], bytes]


class PredicateNameError(ValueError):
    """No partial predicate/name proof is returned on failure."""


def _pointer(value: int, label: str, alignment: int = 8) -> int:
    if type(value) is not int or not 0 < value < USER_LIMIT or value % alignment:
        raise PredicateNameError("invalid_" + label)
    return value


def _end(address: int, size: int) -> int:
    if type(size) is not int or size < 1 or address + size > USER_LIMIT:
        raise PredicateNameError("read_range_overflow")
    return address + size


def _q(raw: bytes, offset: int = 0) -> int:
    return struct.unpack_from("<Q", raw, offset)[0]


def read_dialog_predicate_name(
    read: Reader, *, build_id: str, module_base: int, abc_file: int,
    file_owner_slot: int, max_reads: int = 128, max_seconds: float = 3.0,
) -> dict:
    """Resolve operand 0x38e to exact 'selectable' and a current namespace.

    The string and namespace IDs come from the current 16-byte multiname row;
    neither the observed example string ID 1264 nor namespace ID 26 is fixed.
    Only kind 2 and direct membership of this VM's default namespace object
    are supported. Equivalent URI text in a different object is not accepted.

    ``read(address, size, owner_slot, expected_owner, span)`` must check process
    identity and the owner pointer. This module checks every byte dependency
    again before return. A caching callback still requires the caller's final
    uncached recheck and packet completion. The deadline is checked before and
    after callbacks and at return; it cannot interrupt a blocked callback.
    """
    if build_id != BUILD_ID:
        raise PredicateNameError("unsupported_build")
    if not callable(read):
        raise PredicateNameError("reader_not_callable")
    _pointer(module_base, "module_base", 0x10000)
    _end(module_base, IMAGE_SIZE)
    _pointer(abc_file, "abc_file")
    _pointer(file_owner_slot, "file_owner_slot")
    if type(max_reads) is not int or not 1 <= max_reads <= 128:
        raise PredicateNameError("invalid_read_limit")
    if (type(max_seconds) not in (int, float) or not math.isfinite(max_seconds) or
            not 0 < max_seconds <= 3.0):
        raise PredicateNameError("invalid_time_limit")

    started = time.monotonic()
    requests: dict[tuple[int, int, int, int, int], bytes] = {}
    observed: dict[int, int] = {}
    read_count = 0

    def elapsed():
        delta = time.monotonic() - started
        if delta < 0 or delta >= max_seconds:
            raise PredicateNameError("time_limit_exceeded")
        return delta

    def checked(address, size, slot, owner, span):
        nonlocal read_count
        elapsed()
        _pointer(address, "read_address", 1)
        _pointer(slot, "owner_slot")
        _pointer(owner, "owner", 1)
        _end(slot, 8)
        end, owner_end = _end(address, size), _end(owner, span)
        if size > 4096 or span > 1048576 or address < owner or end > owner_end:
            raise PredicateNameError("read_range_invalid")
        if read_count >= max_reads:
            raise PredicateNameError("read_limit_exceeded")
        read_count += 1
        raw = read(address, size, slot, owner, span)
        elapsed()
        if not isinstance(raw, bytes) or len(raw) != size:
            raise PredicateNameError("short_or_nonbytes_read")
        for offset, byte in enumerate(raw):
            if observed.setdefault(address + offset, byte) != byte:
                raise PredicateNameError("observed_bytes_changed")
        requests.setdefault((address, size, slot, owner, span), raw)
        return raw

    def typed(address, slot, span, kind):
        if _q(checked(address, 8, slot, address, span)) != module_base + VT[kind]:
            raise PredicateNameError(kind + "_vtable_mismatch")

    def array_header(address, slot, owner, span, minimum, maximum=8192):
        raw = checked(address, 24, slot, owner, span)
        pointer, count, capacity = struct.unpack("<3Q", raw)
        _pointer(pointer, "array_pointer")
        if not minimum <= count <= capacity <= maximum:
            raise PredicateNameError("array_count_or_capacity_invalid")
        return pointer, count, capacity

    typed(abc_file, file_owner_slot, 0xb0, "file")
    abc = _pointer(_q(checked(abc_file + 0xa0, 8, file_owner_slot, abc_file, 0xb0)), "abc")
    typed(abc, abc_file + 0xa0, 0x160, "abc")
    pool, pool_count, pool_capacity = array_header(abc + 0x148, abc_file + 0xa0, abc, 0x160, PROPERTY_ID + 1)
    row_address = pool + 16 * PROPERTY_ID
    row = checked(row_address, 16, abc + 0x148, pool, 16 * pool_count)
    namespace_id, reserved, string_id, kind = struct.unpack("<4I", row)
    if kind != 2:
        raise PredicateNameError("unsupported_multiname_kind")

    cache, cache_count, cache_capacity = array_header(abc_file + 0x58, file_owner_slot, abc_file, 0xb0, 1)
    if string_id >= cache_count:
        raise PredicateNameError("string_id_out_of_range")
    name_owner_slot = cache + 8 * string_id
    name_node = _pointer(_q(checked(name_owner_slot, 8, abc_file + 0x58, cache, 8 * cache_count)), "name_node")
    string_header = checked(name_node, 40, name_owner_slot, name_node, 40)
    name_data, name_length = _q(string_header), struct.unpack_from("<I", string_header, 32)[0]
    _pointer(name_data, "name_data", 1)
    if not 1 <= name_length <= 128:
        raise PredicateNameError("name_byte_length_invalid")
    name_bytes = checked(name_data, name_length, name_node, name_data, name_length)
    try:
        property_name = name_bytes.decode("utf-8", "strict")
    except UnicodeDecodeError as error:
        raise PredicateNameError("name_invalid_utf8") from error
    if property_name != "selectable":
        raise PredicateNameError("predicate_property_name_mismatch")

    ns_cache, ns_count, ns_capacity = array_header(abc_file + 0x40, file_owner_slot, abc_file, 0xb0, 1)
    if namespace_id >= ns_count:
        raise PredicateNameError("namespace_id_out_of_range")
    ns_owner_slot = ns_cache + 8 * namespace_id
    ns_set = _pointer(_q(checked(ns_owner_slot, 8, abc_file + 0x40, ns_cache, 8 * ns_count)), "namespace_set")
    ns_header = checked(ns_set, 0x40, ns_owner_slot, ns_set, 0x40)
    if _q(ns_header) != module_base + VT["namespace_set"]:
        raise PredicateNameError("namespace_set_vtable_mismatch")
    ns_array, ns_used, ns_cap = struct.unpack_from("<3Q", ns_header, 0x28)
    _pointer(ns_array, "namespace_set_array")
    if not 1 <= ns_used <= ns_cap <= 64:
        raise PredicateNameError("namespace_set_count_or_capacity_invalid")
    ns_entries = checked(ns_array, 8 * ns_used, ns_set + 0x28, ns_array, 8 * ns_used)
    members = list(struct.unpack("<" + "Q" * ns_used, ns_entries))
    for pointer in members:
        _pointer(pointer, "namespace_member")

    vm = _pointer(_q(checked(abc_file + 0x28, 8, file_owner_slot, abc_file, 0xb0)), "vm")
    default_ns = _pointer(_q(checked(vm + 0x1d8, 8, abc_file + 0x28, vm, 0x1e0)), "default_namespace")
    indices = [index for index, pointer in enumerate(members) if pointer == default_ns]
    if not indices:
        raise PredicateNameError("default_namespace_not_direct_member")
    default_header = checked(default_ns, 0x40, vm + 0x1d8, default_ns, 0x40)
    if _q(default_header) != module_base + VT["namespace"]:
        raise PredicateNameError("default_namespace_vtable_mismatch")
    kind_low4 = default_header[0x28] & 0xf
    if kind_low4 != 0:
        raise PredicateNameError("unsupported_default_namespace_kind")
    uri_node = _pointer(_q(default_header, 0x38), "namespace_uri_node")
    # Read through a current NsSet entry as well as the VM's current default
    # slot. No distinct namespace is accepted based only on a matching URI.
    member_owner_slot = ns_array + 8 * indices[0]
    if checked(default_ns, 0x40, member_owner_slot, default_ns, 0x40) != default_header:
        raise PredicateNameError("namespace_header_changed")

    for request, expected in reversed(list(requests.items())):
        if checked(*request) != expected:
            raise PredicateNameError("dependency_changed")
    dependencies = [{"address": hex(address), "size": size, "owner_slot": hex(slot),
        "expected_owner": hex(owner), "span": span, "bytes_hex": raw.hex(),
        "sha256": hashlib.sha256(raw).hexdigest()}
        for (address, size, slot, owner, span), raw in requests.items()]
    seconds = elapsed()  # Includes the last callback, rechecks and result proof.
    return {"schema": 1, "kind": "dialog_predicate_name_evidence", "build_id": BUILD_ID,
        "module_base": hex(module_base), "abc_file": hex(abc_file), "file_owner_slot": hex(file_owner_slot),
        "abc": hex(abc), "property_id": hex(PROPERTY_ID), "property_name": property_name,
        "name_node": hex(name_node), "name_owner_slot": hex(name_owner_slot), "name_data": hex(name_data),
        "string_id": string_id, "multiname_kind": kind,
        "multiname": {"row": hex(row_address), "raw_hex": row.hex(), "reserved_dword": reserved,
            "pool": hex(pool), "count": pool_count, "capacity": pool_capacity},
        "string_cache": {"pointer": hex(cache), "count": cache_count, "capacity": cache_capacity},
        "namespace": {"id": namespace_id, "cache": hex(ns_cache), "cache_count": ns_count,
            "cache_capacity": ns_capacity, "set": hex(ns_set), "set_owner_slot": hex(ns_owner_slot),
            "array": hex(ns_array), "count": ns_used, "capacity": ns_cap,
            "members": [hex(pointer) for pointer in members], "vm": hex(vm),
            "default_namespace": hex(default_ns), "default_owner_slot": hex(vm + 0x1d8),
            "member_owner_slot": hex(member_owner_slot), "member_indices": indices,
            "direct_pointer_membership": True, "kind_low4": kind_low4, "uri_node": hex(uri_node),
            "kind_and_uri_same_object": True, "uri_text": None, "uri_node_contents_read": False},
        "dependencies": dependencies, "all_dependencies_rechecked": True,
        "read_count": read_count, "elapsed_seconds": seconds,
        "caller_identity_validation": "required", "caller_method_file_binding_validation": "required",
        "caller_recheck_required": True,
        "packet_validation": "caller_required", "runtime_semantics": None,
        "current_focus": None, "active_view_verified": False, "product_eligible": False,
        "atomic_snapshot": False, "aba_excluded": False, "object_lifetime": "unproven"}
