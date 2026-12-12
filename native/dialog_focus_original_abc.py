"""Read original DialogButton focus bytecode before lazy translation.

This module never opens a process or invokes the VM. The optional CLI is a
coordinator-only research capture using the existing owned read session; it
does not inject input, initialize a method, send speech, or register a product
source. Unknown bytecode/namespace semantics remain explicitly unverified.
"""
from __future__ import annotations

import hashlib
import math
import struct
import time

from native.abc_original_body import BUILD_ID, OriginalABC, OriginalABCError, pointer, u30
from native.as3_catalog import catalog_slots, qualified_class_name
from native.dialog_focus_behavior import VT, GOTO_AND_PLAY_DESCRIPTOR_RVA


# Adobe's primary opcodes.tbl defines these original ABC opcodes. Current
# game translation consumes byte opcodes at 0x003955f2..00395630. This is a
# deliberately small decoder; unsupported instructions never become evidence.
OPS = {
    0x02: ("nop", ""), 0x09: ("label", ""), 0x10: ("jump", "s24"),
    0x11: ("iftrue", "s24"), 0x12: ("iffalse", "s24"),
    0x20: ("pushnull", ""), 0x29: ("pop", ""), 0x2c: ("pushstring", "u30"),
    0x30: ("pushscope", ""), 0x43: ("callmethod", "u30,u30"),
    0x46: ("callproperty", "u30,u30"), 0x47: ("returnvoid", ""),
    0x48: ("returnvalue", ""), 0x4f: ("callpropvoid", "u30,u30"),
    0x5d: ("findpropstrict", "u30"), 0x5e: ("findproperty", "u30"),
    0x60: ("getlex", "u30"), 0x62: ("getlocal", "u30"),
    0x63: ("setlocal", "u30"), 0x65: ("getscopeobject", "u8"),
    0x66: ("getproperty", "u30"), 0x6c: ("getslot", "u30"),
    0x82: ("coerce_a", ""), 0xd0: ("getlocal0", ""),
    0xef: ("debug", "u8,u30,u8,u30"), 0xf0: ("debugline", "u30"),
    0xf1: ("debugfile", "u30"),
}
MULTINAME_OPS = {"getproperty", "findpropstrict", "findproperty", "getlex", "callproperty", "callpropvoid"}


def decode_focus_instructions(code: bytes) -> list[dict]:
    if not isinstance(code, bytes) or not 1 <= len(code) <= 1024:
        raise OriginalABCError("invalid_original_code")
    offset, result = 0, []
    while offset < len(code):
        if len(result) >= 128:
            raise OriginalABCError("instruction_limit_exceeded")
        start, opcode = offset, code[offset]
        offset += 1
        if opcode not in OPS:
            raise OriginalABCError(f"unsupported_original_opcode:{opcode:#x}:{start}")
        name, formats = OPS[opcode]
        operands = []
        for fmt in formats.split(",") if formats else []:
            if fmt == "u30":
                value, offset = u30(code, offset)
            elif fmt == "u8":
                if offset >= len(code):
                    raise OriginalABCError("truncated_u8_operand")
                value, offset = code[offset], offset + 1
            else:
                if offset + 3 > len(code):
                    raise OriginalABCError("truncated_s24_operand")
                value = int.from_bytes(code[offset:offset + 3], "little")
                if value & 0x800000:
                    value -= 1 << 24
                offset += 3
            operands.append(value)
        item = {"offset": start, "end": offset, "opcode": hex(opcode), "name": name, "operands": operands}
        if formats == "s24":
            item["target"] = offset + operands[0]
        result.append(item)
    boundaries = {item["offset"] for item in result}
    if any(item.get("target", item["offset"]) not in boundaries for item in result):
        raise OriginalABCError("branch_target_not_instruction_boundary")
    return result


def verify_focus_control_flow(method_name: str, method: dict, goto_multiname: int) -> dict:
    """Verify the two complete normal-return paths, not string occurrence.

    The exact supported form pushes only this into the current scope, reads
    two properties, and sends one literal to that scope's native gotoAndPlay
    on either Boolean branch. Property resolution/value and exceptional exits
    are not advertised as a selectable/activation predicate proof.
    """
    if method_name not in ("focusOn", "focusOff"):
        raise OriginalABCError("unsupported_focus_method_name")
    instructions = method["instructions"]
    common = ["getlocal0", "pushscope", "getlocal0", "getproperty", "getproperty",
              "iffalse", "findpropstrict", "pushstring", "callpropvoid", "jump",
              "findpropstrict", "pushstring", "callpropvoid"]
    ending = ["getlocal0", "returnvalue"] if method_name == "focusOn" else ["returnvoid"]
    if [item["name"] for item in instructions] != common + ending:
        raise OriginalABCError("original_focus_cfg_structure_unverified")
    header = method["header"]
    if (header["max_stack"] != 2 or header["local_count"] != 1 or
            header["max_scope_depth"] != header["init_scope_depth"] + 1 or
            method["exceptions"] or method["trait_count"] != 0):
        raise OriginalABCError("original_focus_scope_or_exception_unverified")
    if (instructions[5].get("target") != instructions[10]["offset"] or
            instructions[9].get("target") != instructions[13]["offset"]):
        raise OriginalABCError("original_focus_branch_target_unverified")
    for index in (6, 10):
        if instructions[index]["operands"] != [goto_multiname]:
            raise OriginalABCError("original_focus_receiver_lookup_unverified")
    for index in (8, 12):
        if instructions[index]["operands"] != [goto_multiname, 1]:
            raise OriginalABCError("original_focus_call_target_or_arity_unverified")
    if (instructions[3]["multiname"]["string"]["text"] != "_data" or
            instructions[4]["multiname"]["string"]["text"] != "selectable"):
        raise OriginalABCError("original_focus_property_names_changed")
    expected = ["focus", "focusDisabled"] if method_name == "focusOn" else ["idle", "disabled"]
    labels = [instructions[index]["string"]["text"] for index in (7, 11)]
    if labels != expected:
        raise OriginalABCError("original_focus_literal_arguments_changed")
    # No additional push/pop scope or assignment is allowed by the exact
    # instruction sequence. findpropstrict searches the pushed this first
    # (0x003873f0..0x00387473); the caller separately proves the current QName
    # resolves to that this object's native method, before dynamic fallback.
    return {"exact_control_flow_verified": True,
        "receiver": "current_this_in_innermost_scope",
        "native_call_multiname": goto_multiname, "argument_count": 1,
        "normal_return_paths": [
            {"condition_to_boolean": True, "label": labels[0],
             "call_offset": instructions[8]["offset"]},
            {"condition_to_boolean": False, "label": labels[1],
             "call_offset": instructions[12]["offset"]}],
        "labels": labels, "predicate_property_meaning": None,
        "predicate_property_names": ["_data", "selectable"],
        "predicate_lookup_verified": False, "predicate_value": None,
        "activation_available": None,
        "scope": "current_metadata_normal_return_paths_not_an_execution_receipt"}


def read_dialog_original_focus(read, *, build_id, module_base, as3, as3_owner_slot,
                               expected_display=None, max_reads=3000, max_seconds=3.0):
    if build_id != BUILD_ID or not callable(read):
        raise OriginalABCError("unsupported_build_or_reader")
    for value, label, alignment in ((module_base, "module_base", 0x10000),
            (as3, "as3", 8), (as3_owner_slot, "as3_owner_slot", 8)):
        pointer(value, label, alignment)
    if expected_display is not None:
        pointer(expected_display, "expected_display")
    if type(max_reads) is not int or not 1 <= max_reads <= 3000:
        raise OriginalABCError("invalid_read_limit")
    if type(max_seconds) not in (int, float) or not math.isfinite(max_seconds) or not 0 < max_seconds <= 3.0:
        raise OriginalABCError("invalid_time_limit")
    started, observed, requests, count = time.monotonic(), {}, {}, 0

    def deadline():
        delta = time.monotonic() - started
        if delta < 0 or delta >= max_seconds:
            raise OriginalABCError("time_limit_exceeded")
        return delta

    def checked(address, size, slot, owner, span):
        nonlocal count
        deadline()
        pointer(address, "read_address", 1)
        pointer(slot, "owner_slot")
        pointer(owner, "owner", 1)
        if (type(size) is not int or not 1 <= size <= 4096 or type(span) is not int
                or not 1 <= span <= 1048576 or not owner <= address < address + size <= owner + span < 1 << 47):
            raise OriginalABCError("read_range_invalid")
        if count >= max_reads:
            raise OriginalABCError("read_limit_exceeded")
        count += 1
        raw = read(address, size, slot, owner, span)
        deadline()
        if not isinstance(raw, bytes) or len(raw) != size:
            raise OriginalABCError("short_or_nonbytes_read")
        for index, byte in enumerate(raw):
            if observed.setdefault(address + index, byte) != byte:
                raise OriginalABCError("observed_bytes_changed")
        requests.setdefault((address, size, slot, owner, span), raw)
        return raw

    def q(address, slot, owner, span):
        return struct.unpack("<Q", checked(address, 8, slot, owner, span))[0]

    def typed(owner, slot, span, kind):
        if q(owner, slot, owner, span) != module_base + VT[kind]:
            raise OriginalABCError(kind + "_vtable_mismatch")

    typed(as3, as3_owner_slot, 0x90, "instance")
    traits = pointer(q(as3 + 0x28, as3_owner_slot, as3, 0x90), "traits")
    display = pointer(q(as3 + 0x88, as3_owner_slot, as3, 0x90), "display")
    if expected_display is not None and display != expected_display:
        raise OriginalABCError("display_backlink_mismatch")
    typed(display, as3 + 0x88, 8, "display")
    typed(traits, as3 + 0x28, 0xf0, "traits")
    traits_type = struct.unpack("<I", checked(traits + 0x90, 4, as3 + 0x28, traits, 0xf0))[0]
    # 0x00371810 gives XML-like Traits type 0x17 a virtual QName override.
    # Current DialogButton has ordinary MovieClip native category 0x21.
    if traits_type != 0x21:
        raise OriginalABCError("dialog_native_traits_category_unverified")
    name = qualified_class_name(checked, build_id=build_id, module_base=module_base,
                               traits=traits, traits_owner_slot=as3 + 0x28)
    if name["qualified_name"] != "components::DialogButton":
        raise OriginalABCError("dialog_button_class_mismatch")
    catalog = catalog_slots(checked, build_id=build_id, instance=as3,
        instance_owner_slot=as3_owner_slot, traits=traits, max_depth=16,
        max_slots=256, include_methods=True, instance_span=4096)
    rows, previous = [], None
    for container in catalog["containers"]:
        if previous is not None and container["base_index"] + container["own_count"] != previous:
            raise OriginalABCError("slot_index_continuity_mismatch")
        previous = container["base_index"]
        rows.extend(container["slots"])
    if previous != 0:
        raise OriginalABCError("slot_chain_not_complete")

    def binding(label, kind):
        found = [row for row in rows if row["name"] == label]
        if not found or any(row["storage_kind"] != kind for row in found):
            raise OriginalABCError("method_or_field_binding_missing_or_wrong_storage")
        namespaces = [int(row["namespace_pointer"], 0) for row in found]
        if len(set(namespaces)) != len(namespaces):
            raise OriginalABCError("duplicate_binding_namespace")
        for ns in namespaces:
            pointer(ns, "binding_namespace")
        indices = {row["offset_or_index"] for row in found}
        files = {struct.unpack_from("<Q", bytes.fromhex(row["raw_hex"]), 40)[0] for row in found}
        if len(indices) != 1 or len(files) != 1 or (kind != 11 and len(found) != 1):
            raise OriginalABCError("ambiguous_binding")
        return found, indices.pop(), files.pop()

    data_rows, data_offset, _ = binding("_data", 2)
    if not 0x90 <= data_offset <= 4096 - 32:
        raise OriginalABCError("data_field_offset_outside_instance")
    goto_rows, goto_index, goto_file = binding("gotoAndPlay", 11)
    if goto_file:
        raise OriginalABCError("goto_and_play_not_native_binding")
    method_bindings = {key: binding(key, 11) for key in ("focusOn", "focusOff")}
    table = pointer(q(traits + 0xb8, as3 + 0x28, traits, 0xf0), "method_table")
    backlink, values, value_count = struct.unpack("<3Q", checked(table, 24, traits + 0xb8, table, 24))
    if backlink != traits or not 1 <= value_count <= 1024:
        raise OriginalABCError("method_table_header_invalid")
    pointer(values, "method_values")

    def value(index):
        if type(index) is not int or not 0 <= index < value_count:
            raise OriginalABCError("method_index_out_of_range")
        return checked(values + 32 * index, 32, table + 8, values, 32 * value_count)

    native = value(goto_index)
    if struct.unpack_from("<I", native)[0] != 5 or struct.unpack_from("<Q", native, 16)[0] != module_base + GOTO_AND_PLAY_DESCRIPTOR_RVA:
        raise OriginalABCError("goto_and_play_descriptor_mismatch")
    cls = pointer(q(traits + 0xe8, as3 + 0x28, traits, 0xf0), "class")
    typed(cls, traits + 0xe8, 0x30, "class")
    ct = pointer(q(cls + 0x28, traits + 0xe8, cls, 0x30), "class_traits")
    typed(ct, cls + 0x28, 0x108, "class_traits")
    file = pointer(q(ct + 0x100, cls + 0x28, ct, 0x108), "abc_file")
    view = OriginalABC(checked, build_id=build_id, module_base=module_base,
        abc_file=file, file_owner_slot=ct + 0x100, max_reads=max_reads,
        max_seconds=max_seconds)
    methods, body_indices = {}, set()
    for key, (bindings, index, row_file) in method_bindings.items():
        if row_file != file:
            raise OriginalABCError("method_file_binding_mismatch")
        raw_value = value(index)
        flags = struct.unpack_from("<I", raw_value)[0]
        method_id, upper, value_traits = struct.unpack_from("<IIQ", raw_value, 16)
        if flags != 6 or upper != 0xffffffff or value_traits != traits:
            raise OriginalABCError("method_value_kind_or_traits_mismatch")
        method = view.method(method_id, max_code_bytes=1024)
        if method["body_index"] in body_indices:
            raise OriginalABCError("duplicate_focus_method_body")
        body_indices.add(method["body_index"])
        instructions = decode_focus_instructions(bytes.fromhex(method["code_hex"]))
        for instruction in instructions:
            if instruction["name"] in ("pushstring", "debugfile"):
                instruction["string"] = view.string(instruction["operands"][0])
            elif instruction["name"] in MULTINAME_OPS:
                instruction["multiname"] = view.multiname(instruction["operands"][0])
        methods[key] = {**method, "method_index": index, "bindings": bindings,
                       "value_hex": raw_value.hex(), "instructions": instructions,
                       "behavior_mapping_verified": False,
                       "labels": [], "unknown_reasons": ["original_control_flow_and_target_namespace_not_yet_verified"]}
    # Join the current original QName to the exact current native binding.
    # This captures the missing namespace evidence only. CFG/lookup proof is
    # still deliberately false until the current bytecode is reviewed.
    goto_operands = [instruction["multiname"]
        for method in methods.values() for instruction in method["instructions"]
        if instruction["name"] in ("findpropstrict", "callpropvoid", "callproperty")
        and instruction["multiname"]["string"]["text"] == "gotoAndPlay"]
    if not goto_operands or len({item["index"] for item in goto_operands}) != 1:
        raise OriginalABCError("goto_multiname_missing_or_ambiguous")
    goto_operand = goto_operands[0]
    if goto_operand["kind"] != 0 or goto_operand["auxiliary"] != 0xffffffff:
        raise OriginalABCError("goto_multiname_not_supported_qname")
    original_namespace = view.namespace(goto_operand["namespace_id"])
    string_cache, string_count, string_capacity = view.array(0x58,
        owner=file, owner_slot=ct + 0x100, span=0x148, maximum=8192)
    string_id = goto_operand["string"]["index"]
    if not string_id < string_count:
        raise OriginalABCError("goto_runtime_name_id_out_of_range")
    goto_name_slot = string_cache + 8 * string_id
    goto_name_node = pointer(q(goto_name_slot, file + 0x58, string_cache,
                              8 * string_count), "goto_runtime_name_node")
    goto_name_header = checked(goto_name_node, 40, goto_name_slot, goto_name_node, 40)
    goto_name_data = pointer(struct.unpack_from("<Q", goto_name_header)[0], "goto_runtime_name_data", 1)
    goto_name_length = struct.unpack_from("<I", goto_name_header, 32)[0]
    if goto_name_length != len(b"gotoAndPlay"):
        raise OriginalABCError("goto_runtime_name_length_mismatch")
    if checked(goto_name_data, goto_name_length, goto_name_node, goto_name_data,
               goto_name_length) != b"gotoAndPlay":
        raise OriginalABCError("goto_runtime_name_bytes_mismatch")
    if any(int(row["name_node"], 0) != goto_name_node for row in goto_rows):
        raise OriginalABCError("goto_runtime_name_not_exact_binding_node")
    vm = pointer(q(file + 0x28, ct + 0x100, file, 0x148), "file_vm")
    default_namespace = pointer(q(vm + 0x1d8, file + 0x28, vm, 0x1e0), "default_namespace")
    default_header = checked(default_namespace, 64, vm + 0x1d8, default_namespace, 64)
    if struct.unpack_from("<Q", default_header)[0] != module_base + 0x04ea78a0:
        raise OriginalABCError("default_namespace_vtable_mismatch")
    uri_node = pointer(struct.unpack_from("<Q", default_header, 0x38)[0], "namespace_uri_node")
    uri_header = checked(uri_node, 40, default_namespace + 0x38, uri_node, 40)
    uri_length = struct.unpack_from("<I", uri_header, 32)[0]
    uri_data = struct.unpack_from("<Q", uri_header)[0]
    if uri_length > 128:
        raise OriginalABCError("runtime_namespace_uri_length_invalid")
    uri_bytes = b""
    if uri_length:
        pointer(uri_data, "runtime_namespace_uri", 1)
        uri_bytes = checked(uri_data, uri_length, uri_node, uri_data, uri_length)
    binding_namespaces = []
    for row in goto_rows:
        namespace = pointer(int(row["namespace_pointer"], 0), "binding_namespace")
        header = checked(namespace, 64, int(row["row_address"], 0) + 24, namespace, 64)
        if namespace != default_namespace or header != default_header:
            raise OriginalABCError("goto_binding_not_exact_default_namespace")
        binding_namespaces.append({"namespace": hex(namespace),
            "owner_slot": hex(int(row["row_address"], 0) + 24), "header_hex": header.hex()})
    if (original_namespace["native_kind"] != 0 or original_namespace["uri_length"] != 0
            or default_header[0x28] & 15 or uri_length != 0):
        raise OriginalABCError("goto_namespace_not_public_empty_uri")
    goto_namespace = {"multiname": goto_operand, "original": original_namespace,
        "vm": hex(vm), "default_namespace": hex(default_namespace),
        "default_owner_slot": hex(vm + 0x1d8), "default_header_hex": default_header.hex(),
        "uri_node": hex(uri_node), "uri_header_hex": uri_header.hex(),
        "uri_length": uri_length, "uri_bytes_hex": uri_bytes.hex(),
        "binding_namespaces": binding_namespaces, "exact_default_pointer_match": True,
        "public_empty_namespace_producer_matches": True,
        "runtime_name_node": hex(goto_name_node), "runtime_name_owner_slot": hex(goto_name_slot),
        "runtime_name_header_hex": goto_name_header.hex(), "exact_name_node_match": True,
        "lookup_semantics_verified": False}

    for key, method in methods.items():
        method["control_flow"] = verify_focus_control_flow(key, method, goto_operand["index"])
        method.update(behavior_mapping_verified=True, labels=method["control_flow"]["labels"],
                      unknown_reasons=[], predicate_property_meaning=None)
    goto_namespace["lookup_semantics_verified"] = True
    deadline()
    return {"schema": 1, "kind": "dialog_original_focus_bytecode_evidence", "build_id": build_id,
        "as3": as3, "owner_slot": as3_owner_slot, "traits": traits, "display": display,
        "class": name, "native_traits_category": traits_type,
        "methods": methods, "original_abc": view.evidence(),
        "data_binding": {"offset": data_offset, "rows": data_rows},
        "goto_and_play_bindings": goto_rows, "goto_and_play_method_index": goto_index,
        "goto_and_play_descriptor_rva": hex(GOTO_AND_PLAY_DESCRIPTOR_RVA),
        "goto_namespace": goto_namespace,
        "read_count": count, "elapsed_seconds": deadline(),
        "all_dependencies_rechecked": False, "caller_uncached_recheck_required": True,
        "caller_packet_end_required": True, "behavior_mapping_verified": True,
        "behavior_mapping_scope": "current_normal_return_paths_to_native_gotoAndPlay",
        "current_focus": None, "product_eligible": False, "atomic_snapshot": False,
        "aba_excluded": False, "object_lifetime": "unproven", "global_modal_order_verified": False}
