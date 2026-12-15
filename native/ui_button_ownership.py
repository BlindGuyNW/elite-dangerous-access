"""Research one Resource's UI Button processing candidates using a byte callback.

No process, input, game calls, output transport, cache or packet management lives
here. The caller verifies identity and anchors, rechecks every raw observation,
and completes its native packet. Membership, target masks and resource gates are
separate observations; none establishes modal priority or actual input delivery.
"""
from __future__ import annotations

import math
import struct
import time
from typing import Callable

from native.as3_catalog import BUILD_ID, IMAGE_SIZE, USER_LIMIT as _USER_LIMIT

RESOURCE_VTABLE_RVA = 0x5694D58
MANAGER_VTABLE_RVA = 0x5695150
COMPONENT_VTABLE_RVAS = ((0, 0x56C1CF0), (8, 0x56C1D20), (0x58, 0x56C1E20))
BUTTON_GROUP_VTABLE_RVA = 0x56946A8
MAX_NODES = 32
MAX_READS = 512
MAX_SECONDS = 3.0

ByteReader = Callable[[int, int, int, int, int], bytes]


class OwnershipError(ValueError):
    """A complete observation could not be made under this bounded contract."""


def _address(value: int, name: str, *, alignment: int = 8) -> int:
    if type(value) is not int or not 0 < value < _USER_LIMIT or value % alignment:
        raise OwnershipError(f"invalid_{name}")
    return value


def _end(address: int, size: int) -> int:
    if type(size) is not int or size < 1 or address + size > _USER_LIMIT:
        raise OwnershipError("read_range_overflow")
    return address + size


def _q(raw: bytes, offset: int = 0) -> int:
    return struct.unpack_from("<Q", raw, offset)[0]


def read_ui_button_ownership(
    read: ByteReader, *, build_id: str, module_base: int,
    resource: int, owner_slot: int, deadline: float,
    expected_wrapper_interface: int | None = None,
    clock: Callable[[], float] = time.monotonic,
    max_nodes: int = MAX_NODES, max_reads: int = MAX_READS,
) -> dict:
    """Return provisional research diagnostics or raise without partial output.

    ``deadline`` is an absolute timestamp in ``clock``'s monotonic domain. Every
    callback is checked before and after it returns, using the earlier of that
    deadline and start+3 seconds. The caller must bound a blocked reader itself;
    this synchronous pure function cannot interrupt a callback that never returns.

    ``read(address,size,owner_slot,expected_owner,span)`` must return exact bytes
    after checking the real pointer anchor. No invented module owner is used.
    ``expected_wrapper_interface`` is optional, caller-verified *in this packet*,
    and compared to C+0x58; passing it does not prove the wrapper's own lifetime.

    Target count disagreement, unknown types, broken lists, changed duplicated
    observations and limits fail closed. A consistent dirty list can be returned
    with ``group.settled=False``. All raw values remain subject to caller recheck
    and packet completion even when ``group.settled=True``.
    """
    if build_id != BUILD_ID:
        raise OwnershipError("unsupported_build")
    if not callable(read) or not callable(clock):
        raise OwnershipError("reader_or_clock_not_callable")
    if type(max_nodes) is not int or not 1 <= max_nodes <= MAX_NODES:
        raise OwnershipError("invalid_node_limit")
    if type(max_reads) is not int or not 1 <= max_reads <= MAX_READS:
        raise OwnershipError("invalid_read_limit")
    if type(deadline) not in (int, float) or not math.isfinite(deadline):
        raise OwnershipError("invalid_deadline")
    _address(module_base, "module_base", alignment=0x10000)
    _end(module_base, IMAGE_SIZE)
    _address(resource, "resource")
    _address(owner_slot, "owner_slot")
    if expected_wrapper_interface is not None:
        _address(expected_wrapper_interface, "wrapper_interface")

    def now() -> float:
        value = clock()
        if type(value) not in (int, float) or not math.isfinite(value):
            raise OwnershipError("invalid_clock_value")
        return float(value)

    started = last_time = now()
    effective_deadline = min(float(deadline), started + MAX_SECONDS)
    read_count = 0

    def check_time():
        nonlocal last_time
        current = now()
        if current < last_time:
            raise OwnershipError("clock_moved_backwards")
        last_time = current
        if current >= effective_deadline:
            raise OwnershipError("observation_deadline_exceeded")

    def anchored(address: int, size: int, slot: int, owner: int, span: int) -> bytes:
        nonlocal read_count
        _address(address, "read_address", alignment=1)
        _address(slot, "owner_slot")
        _address(owner, "owner")
        _end(slot, 8)
        stop, owner_end = _end(address, size), _end(owner, span)
        if size > 4096 or span > 1048576 or address < owner or stop > owner_end:
            raise OwnershipError("forward_owner_span_required")
        check_time()
        if read_count >= max_reads:
            raise OwnershipError("observation_read_limit")
        read_count += 1
        raw = read(address, size, slot, owner, span)
        check_time()  # A late final callback never yields an accepted result.
        if not isinstance(raw, bytes) or len(raw) != size:
            raise OwnershipError("short_or_nonbytes_read")
        return raw

    def snapshot(item: int, slot: int) -> dict:
        _address(item, "resource")
        vptr = anchored(item, 8, slot, item, 0x488)
        if _q(vptr) != module_base + RESOURCE_VTABLE_RVA:
            raise OwnershipError("resource_vtable_mismatch")
        links = anchored(item + 0x100, 16, slot, item, 0x488)
        flags = anchored(item + 0xE0, 8, slot, item, 0x488)
        gates = anchored(item + 0x478, 16, slot, item, 0x488)
        manager, metadata = _q(links), _q(links, 8)
        _address(manager, "manager")
        _address(metadata, "metadata")
        header = anchored(metadata, 0x1C, item + 0x108, metadata, 0x1C)
        priority = struct.unpack_from("<h", header, 0x14)[0]
        tie_break = struct.unpack_from("<f", header, 0x18)[0]
        if not math.isfinite(tie_break):
            raise OwnershipError("metadata_priority_nonfinite")
        return {
            "resource": hex(item), "manager": hex(manager), "metadata": hex(metadata),
            "priority": priority, "tie_break": tie_break,
            "target_mask_set": bool(_q(flags) & 0x08),
            "passes_resource_dispatch_gate": gates[0] != 0 and gates[4] == 0,
            "raw": {"vptr_hex": vptr.hex(), "links_hex": links.hex(),
                    "flags_hex": flags.hex(), "gates_hex": gates.hex(),
                    "metadata_hex": header.hex()},
        }

    current = snapshot(resource, owner_slot)
    manager = int(current["manager"], 0)
    manager_vptr = anchored(manager, 8, resource + 0x100, manager, 0x798)
    if _q(manager_vptr) != module_base + MANAGER_VTABLE_RVA:
        raise OwnershipError("manager_vtable_mismatch")
    component_raw = anchored(manager + 0x760, 8, resource + 0x100, manager, 0x798)
    component = _q(component_raw)
    _address(component, "component")
    component_headers = {}
    for offset, vtable in COMPONENT_VTABLE_RVAS:
        raw = anchored(component + offset, 8, manager + 0x760, component, 0x158)
        if _q(raw) != module_base + vtable:
            raise OwnershipError("component_vtable_mismatch")
        component_headers[hex(offset)] = raw.hex()
    backlink = anchored(component + 0x150, 8, manager + 0x760, component, 0x158)
    if _q(backlink) != manager:
        raise OwnershipError("component_manager_backlink_mismatch")
    component_headers["0x150"] = backlink.hex()
    interface = anchored(manager + 0x790, 8, resource + 0x100, manager, 0x798)
    if _q(interface) != component + 0x58:
        raise OwnershipError("manager_component_interface_mismatch")
    if expected_wrapper_interface is not None and expected_wrapper_interface != component + 0x58:
        raise OwnershipError("supplied_wrapper_interface_mismatch")

    group_address = manager + 0x5B0
    group_raw = anchored(group_address, 0x60, resource + 0x100, manager, 0x798)
    if _q(group_raw) != module_base + BUTTON_GROUP_VTABLE_RVA:
        raise OwnershipError("button_group_vtable_mismatch")
    if [_q(group_raw, offset) for offset in (8, 16, 24, 32)] != [1, 2, 4, 8]:
        raise OwnershipError("button_group_masks_mismatch")
    sentinel = group_address + 0x28
    first, last = _q(group_raw, 0x28), _q(group_raw, 0x30)
    node, previous, slot = first, sentinel, sentinel
    seen_nodes, seen_resources, resources = set(), set(), []
    while node != sentinel:
        check_time()
        if len(resources) >= max_nodes:
            raise OwnershipError("button_node_limit")
        _address(node, "button_node")
        if node in seen_nodes:
            raise OwnershipError("button_node_cycle")
        seen_nodes.add(node)
        node_raw = anchored(node, 24, slot, node, 24)
        following, prior, item = (_q(node_raw, offset) for offset in (0, 8, 16))
        if prior != previous:
            raise OwnershipError("button_node_previous_mismatch")
        _address(item, "list_resource")
        if item in seen_resources:
            raise OwnershipError("duplicate_list_resource")
        seen_resources.add(item)
        row = snapshot(item, node + 16)
        if int(row["manager"], 0) != manager:
            raise OwnershipError("list_resource_manager_mismatch")
        if item == resource and row != current:
            raise OwnershipError("current_resource_observation_changed")
        row.update(node=hex(node), next=hex(following), previous=hex(prior),
                   node_raw_hex=node_raw.hex(), current_resource=item == resource)
        resources.append(row)
        previous, slot, node = node, node, following
    if previous != last:
        raise OwnershipError("button_list_tail_mismatch")
    observed_target_count = sum(row["target_mask_set"] for row in resources)
    stored_target_count = struct.unpack_from("<I", group_raw, 0x3C)[0]
    if observed_target_count != stored_target_count:
        raise OwnershipError("button_target_count_mismatch")
    check_time()
    current = {**current, "in_button_list": resource in seen_resources,
               "membership_count": int(resource in seen_resources)}
    return {
        "schema": 1, "kind": "ui_button_processing_candidates", "build_id": build_id,
        "resource": hex(resource), "manager": hex(manager), "component": hex(component),
        "component_headers_hex": component_headers,
        "manager_vptr_hex": manager_vptr.hex(), "component_pointer_hex": component_raw.hex(),
        "manager_interface_hex": interface.hex(),
        "supplied_wrapper_interface_matches": True if expected_wrapper_interface is not None else None,
        "current_resource": current, "resources": resources,
        "group": {"address": hex(group_address), "sentinel": hex(sentinel),
                  "raw_hex": group_raw.hex(), "dirty_byte": group_raw[0x38],
                  "tie_policy_byte": group_raw[0x39], "target_count": stored_target_count,
                  "observed_target_count": observed_target_count, "target_count_consistent": True,
                  "settled": group_raw[0x38] == 0},
        "read_count": read_count, "elapsed_seconds": last_time - started,
        "caller_recheck_required": True, "packet_completion_required": True,
        "global_uniqueness": None, "modal_order": None, "actual_event_delivery": None,
        "input_reaction": None, "runtime_semantics": None, "object_lifetime": "unproven",
        "product_eligible": False, "atomic_snapshot": False, "aba_excluded": False,
    }
