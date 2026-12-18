"""Verify current DialogButton focus methods using an injected byte reader.

This is a build-specific research contract, not a VM, process reader, focus
selector, or speech source. The caller must supply a current owner path and
finish its all-read recheck and native packet before consuming this evidence.
An optional proof resolves the predicate's property name without calling the VM.
"""
from __future__ import annotations

import hashlib
import struct
from typing import Callable

from native.as3_catalog import BUILD_ID, USER_LIMIT, catalog_slots, qualified_class_name

Reader = Callable[[int, int, int, int, int], bytes]
VT = {"instance": 0x04ec3fe0, "display": 0x04e9d4c8, "traits": 0x04eaa590,
      "class": 0x04eaa310, "class_traits": 0x04eaa518,
      "file": 0x04ea0118, "abc": 0x04ea1ff8}
GOTO_AND_PLAY_DESCRIPTOR_RVA = 0x04ebc920


class FocusBehaviorError(ValueError):
    """No behavior evidence is returned when a current dependency is invalid."""


def _pointer(value: int, name: str, alignment: int = 8) -> int:
    if type(value) is not int or not 0 < value < USER_LIMIT or value % alignment:
        raise FocusBehaviorError("invalid_" + name)
    return value


def _q(raw: bytes, offset: int = 0) -> int:
    return struct.unpack_from("<Q", raw, offset)[0]


def read_dialog_focus_behavior(
    read: Reader, *, build_id: str, module_base: int, as3: int,
    as3_owner_slot: int, expected_display: int | None = None,
    max_traits_depth: int = 16, max_slots: int = 256,
    max_bodies: int = 4096, max_method_ids: int = 8192,
    max_reads: int = 3000,
    include_predicate: bool = False,
) -> dict:
    """Return verified method-to-label evidence; do not infer current focus.

    Reads have the normal (address, size, owner_slot, expected_owner, span)
    signature. The callback must check the owner; this module checks bounds,
    current types, names, row membership, method owners, code and string data.
    Every byte observed here is checked again before return, but a caching
    caller still must perform its own uncached recheck and packet end.

    Distinct namespace aliases are accepted only when they name exactly the
    same method index and ABC file. Duplicate namespaces or conflicting
    bindings fail. No namespace alias is silently discarded.
    """
    if build_id != BUILD_ID:
        raise FocusBehaviorError("unsupported_build")
    if not callable(read):
        raise FocusBehaviorError("reader_not_callable")
    if type(include_predicate) is not bool:
        raise FocusBehaviorError("predicate_option_not_boolean")
    _pointer(module_base, "module_base", 0x10000)
    _pointer(as3, "as3")
    _pointer(as3_owner_slot, "as3_owner_slot")
    if expected_display is not None:
        _pointer(expected_display, "expected_display")
    for value, maximum in ((max_traits_depth, 16), (max_slots, 256),
                           (max_bodies, 4096), (max_method_ids, 8192), (max_reads, 3000)):
        if type(value) is not int or not 1 <= value <= maximum:
            raise FocusBehaviorError("invalid_limit")

    requests: dict[tuple[int, ...], bytes] = {}
    bytes_seen: dict[int, int] = {}
    read_count = 0

    def checked(address, size, slot, owner, span):
        nonlocal read_count
        _pointer(address, "read_address", 1)
        _pointer(slot, "owner_slot")
        _pointer(owner, "owner", 1)
        if (type(size) is not int or not 1 <= size <= 4096 or type(span) is not int or
                not 1 <= span <= 1048576 or address < owner or address + size > owner + span or
                owner + span > USER_LIMIT or slot + 8 > USER_LIMIT):
            raise FocusBehaviorError("read_range_invalid")
        if read_count >= max_reads:
            raise FocusBehaviorError("read_limit_exceeded")
        read_count += 1
        raw = read(address, size, slot, owner, span)
        if not isinstance(raw, bytes) or len(raw) != size:
            raise FocusBehaviorError("short_or_nonbytes_read")
        for offset, value in enumerate(raw):
            previous = bytes_seen.setdefault(address + offset, value)
            if previous != value:
                raise FocusBehaviorError("observed_bytes_changed")
        requests.setdefault((address, size, slot, owner, span), raw)
        return raw

    def block(address, size, slot, owner, span):
        return checked(address, size, slot, owner, span)

    def pointer_field(owner, offset, slot, span):
        return _pointer(_q(block(owner + offset, 8, slot, owner, span)), "linked_pointer")

    def typed(owner, slot, span, kind):
        if _q(block(owner, 8, slot, owner, span)) != module_base + VT[kind]:
            raise FocusBehaviorError(kind + "_vtable_mismatch")

    typed(as3, as3_owner_slot, 0x90, "instance")
    traits = pointer_field(as3, 0x28, as3_owner_slot, 0x90)
    display = pointer_field(as3, 0x88, as3_owner_slot, 0x90)
    if expected_display is not None and display != expected_display:
        raise FocusBehaviorError("display_backlink_mismatch")
    typed(display, as3 + 0x88, 8, "display")
    typed(traits, as3 + 0x28, 0xf0, "traits")
    class_name = qualified_class_name(checked, build_id=BUILD_ID, module_base=module_base,
                                     traits=traits, traits_owner_slot=as3 + 0x28)
    if class_name["qualified_name"] != "components::DialogButton":
        raise FocusBehaviorError("dialog_button_class_mismatch")
    catalog = catalog_slots(checked, build_id=BUILD_ID, instance=as3,
        instance_owner_slot=as3_owner_slot, traits=traits, max_depth=max_traits_depth,
        max_slots=max_slots, include_methods=True, instance_span=4096)
    rows = [row for container in catalog["containers"] for row in container["slots"]]
    previous_base = None
    for container in catalog["containers"]:
        if previous_base is not None and container["base_index"] + container["own_count"] != previous_base:
            raise FocusBehaviorError("slot_index_continuity_mismatch")
        previous_base = container["base_index"]
    if previous_base != 0:
        raise FocusBehaviorError("slot_chain_not_complete")

    def binding(name, kind):
        matches = [row for row in rows if row["name"] == name]
        if not matches or any(row["storage_kind"] != kind for row in matches):
            raise FocusBehaviorError("method_or_field_binding_missing_or_wrong_storage")
        namespaces = [row["namespace_pointer"] for row in matches]
        if len(set(namespaces)) != len(namespaces):
            raise FocusBehaviorError("duplicate_binding_namespace")
        if any(not int(namespace, 0) or int(namespace, 0) & 7 for namespace in namespaces):
            raise FocusBehaviorError("invalid_binding_namespace")
        indices = {row["offset_or_index"] for row in matches}
        files = {struct.unpack_from("<Q", bytes.fromhex(row["raw_hex"]), 40)[0] for row in matches}
        if len(indices) != 1 or len(files) != 1 or (kind != 11 and len(matches) != 1):
            raise FocusBehaviorError("ambiguous_binding")
        return matches, indices.pop(), files.pop()

    data_rows, data_offset, _ = binding("_data", 2)
    if not 0x90 <= data_offset <= 4096 - 32:
        raise FocusBehaviorError("data_field_offset_outside_instance")
    getter_rows, getter_index, getter_file = binding("gotoAndPlay", 11)
    if getter_file:
        raise FocusBehaviorError("goto_and_play_not_native_binding")
    method_bindings = {name: binding(name, 11) for name in ("focusOn", "focusOff")}

    method_table = pointer_field(traits, 0xb8, as3 + 0x28, 0xf0)
    header = block(method_table, 24, traits + 0xb8, method_table, 24)
    if _q(header) != traits:
        raise FocusBehaviorError("method_table_traits_backlink_mismatch")
    values, value_count = _q(header, 8), _q(header, 16)
    _pointer(values, "method_values")
    if not 1 <= value_count <= 1024:
        raise FocusBehaviorError("method_table_count_invalid")

    def method_value(index):
        if type(index) is not int or not 0 <= index < value_count:
            raise FocusBehaviorError("method_index_out_of_range")
        return block(values + 32 * index, 32, method_table + 8, values, 32 * value_count)

    native_value = method_value(getter_index)
    if struct.unpack_from("<I", native_value)[0] != 5 or _q(native_value, 16) != module_base + GOTO_AND_PLAY_DESCRIPTOR_RVA:
        raise FocusBehaviorError("goto_and_play_native_descriptor_mismatch")

    cls = pointer_field(traits, 0xe8, as3 + 0x28, 0xf0)
    typed(cls, traits + 0xe8, 0x30, "class")
    class_traits = pointer_field(cls, 0x28, traits + 0xe8, 0x30)
    typed(class_traits, cls + 0x28, 0x108, "class_traits")
    file = pointer_field(class_traits, 0x100, cls + 0x28, 0x108)
    typed(file, class_traits + 0x100, 0x148, "file")
    abc = pointer_field(file, 0xa0, class_traits + 0x100, 0x148)
    typed(abc, file + 0xa0, 0xb8, "abc")
    mapping, mapping_count = struct.unpack("<2Q", block(abc + 0xa8, 16, file + 0xa0, abc, 0xb8))
    _pointer(mapping, "method_map")
    bodies, body_count, body_capacity = struct.unpack("<3Q", block(file + 0x130, 24, class_traits + 0x100, file, 0x148))
    _pointer(bodies, "body_array")
    if not 1 <= mapping_count <= max_method_ids or not 1 <= body_count <= body_capacity <= max_bodies:
        raise FocusBehaviorError("method_or_body_bounds_invalid")

    def operand_text(node, slot):
        _pointer(node, "string_node")
        raw = block(node, 40, slot, node, 40)
        pointer, length = _q(raw), struct.unpack_from("<I", raw, 32)[0]
        _pointer(pointer, "string_data", 1)
        if not 1 <= length <= 128:
            raise FocusBehaviorError("operand_string_length_invalid")
        text = block(pointer, length, node, pointer, length).decode("utf-8", "strict")
        if "\0" in text:
            raise FocusBehaviorError("operand_string_embedded_null")
        return text

    evidence = {}
    for name, (bindings, method_index, row_file) in method_bindings.items():
        if row_file != file:
            raise FocusBehaviorError("method_row_file_owner_mismatch")
        raw_value = method_value(method_index)
        flags, method_id, upper = struct.unpack_from("<I", raw_value)[0], *struct.unpack_from("<II", raw_value, 16)
        if flags != 6 or upper != 0xffffffff or _q(raw_value, 24) != traits:
            raise FocusBehaviorError("method_value_kind_or_traits_mismatch")
        if method_id >= mapping_count:
            raise FocusBehaviorError("method_id_out_of_range")
        body_index = struct.unpack("<I", block(mapping + 4 * method_id, 4, abc + 0xa8, mapping, 4 * mapping_count))[0]
        if body_index >= body_count:
            raise FocusBehaviorError("method_body_index_out_of_range")
        body = bodies + 80 * body_index
        raw_body = block(body, 80, file + 0x130, bodies, 80 * body_count)
        code, count, capacity = struct.unpack_from("<3Q", raw_body, 56)
        _pointer(code, "wordcode")
        expected_count = 37 if name == "focusOn" else 36
        if count != expected_count or not count <= capacity <= 128:
            raise FocusBehaviorError("wordcode_count_or_capacity_invalid")
        code_bytes = block(code, count * 8, body + 0x38, code, count * 8)
        words = list(struct.unpack("<" + "Q" * count, code_bytes))
        # Current interpreter-derived template. Branch operand counts are in
        # QWORD instructions; 0x66's property identifier is not given a name.
        expected = [0xd0, 0x30, 0xd0, 0xb6, data_rows[0]["index"] + 1,
            0x66, 0x38e, 0, 0, 0, 0, 0x12, 12, 0x65, 0,
            0x2c, words[16], 0x20, 0x43, getter_index, 2, 1, 0x29,
            0x10, 10, 0x65, 0, 0x2c, words[28], 0x20,
            0x43, getter_index, 2, 1, 0x29]
        expected += [0xd0, 0x48] if name == "focusOn" else [0x47]
        if words != expected:
            raise FocusBehaviorError("wordcode_structure_unverified")
        first = operand_text(words[16], code + 16 * 8)
        second = operand_text(words[28], code + 28 * 8)
        wanted = ("focus", "focusDisabled") if name == "focusOn" else ("idle", "disabled")
        if (first, second) != wanted:
            raise FocusBehaviorError("method_label_mapping_mismatch")
        evidence[name] = {"method_index": method_index, "method_id": method_id,
            "body_index": body_index, "body": hex(body), "wordcode": hex(code),
            "word_count": count, "wordcode_sha256": hashlib.sha256(code_bytes).hexdigest(),
            "bindings": bindings, "labels": [first, second],
            "predicate_true_label": first, "predicate_false_label": second,
            "predicate_property_id": "0x38e", "predicate_property_meaning": None,
            "target_method": "gotoAndPlay", "argument_count": 2}

    predicate = None
    if include_predicate:
        from native.dialog_predicate_name import read_dialog_predicate_name
        predicate = read_dialog_predicate_name(checked, build_id=BUILD_ID,
            module_base=module_base, abc_file=file, file_owner_slot=class_traits + 0x100)
        for item in evidence.values():
            item['predicate_property_meaning'] = predicate['property_name']

    # Returning evidence is all-or-nothing. This detects observed changes;
    # packet-level uncached rechecks remain mandatory for cached callbacks.
    for request, expected in list(requests.items()):
        if checked(*request) != expected:
            raise FocusBehaviorError("dependency_changed")
    result = {"schema": 1, "kind": "dialog_focus_behavior_evidence", "build_id": BUILD_ID,
        "as3": as3, "owner_slot": as3_owner_slot, "traits": traits, "display": display,
        "class": class_name, "method_table": hex(method_table), "abc_file": hex(file),
        "abc": hex(abc), "goto_and_play_bindings": getter_rows,
        "goto_and_play_descriptor_rva": hex(GOTO_AND_PLAY_DESCRIPTOR_RVA),
        "methods": evidence, "all_dependencies_rechecked": True,
        "read_count": read_count, "packet_validation": "caller_required",
        "current_focus": None, "product_eligible": False, "runtime_semantics": None,
        "atomic_snapshot": False, "aba_excluded": False, "object_lifetime": "unproven",
        "global_modal_order_verified": False}
    if predicate is not None:
        result['predicate'] = predicate
        result['data_binding'] = {'offset': data_offset, 'rows': data_rows}
    return result
