"""Current registered input callback -> bound AS3 receiver metadata, read only.

This is not a delivery receipt or an active/global/modal focus proof. For this
build 0x76f9b0 passes GFx Value+0x20/+0x28 to 0x3a35c0, which strips bit 1 of
the payload and creates AS3 Value kind 0xe. Its dispatcher case (0x390e22)
loads receiver+0x28 Traits and indexes the current 32-byte method Value table.

The actual tagged owner is retained in every native read. The object's first
vptr lies below that tagged anchor, so it is independently checked with the
collector's object_fields diagnostic. That diagnostic is not lifetime proof.
"""
from __future__ import annotations

import math
import struct
import time

from native.abc_original_body import OriginalABC
from native.abc_input_instructions import read_input_instruction_symbols
from native.as3_catalog import catalog_slots, qualified_class_name
from native.ui_input_callback_registry import BUILD_ID, CallbackRegistryError, pointer

GENERIC_VTABLE = 0x04ea6df0
CUSTOM_TRAITS_VTABLE = 0x04eaa590
EVENT_DISPATCHER_TRAITS_VTABLE = 0x04eb8980
EVENT_DISPATCHER_VTABLE = 0x04eb88b0


def read_bound_callback_types(read, *, build_id, module_base, callback,
                              max_reads=32, max_seconds=3.0):
    """Current tagged receiver/Traits prefixes before choosing a type parser.

    No generic-instance or class-object vtable is presumed. The receiver's
    first two vptr bytes are below the tagged anchor and are NOT fabricated.
    The raw suffix and Traits prefix are diagnostic evidence only. A current
    custom InstanceTraits vptr permits its own qualified-name parser without
    presuming the receiver's native vptr or its input delivery semantics.
    """
    if build_id != BUILD_ID or not callable(read):
        raise CallbackRegistryError('bound_type_build_or_reader_invalid')
    pointer(module_base, 'module_base', 0x10000)
    if type(max_reads) is not int or not 1 <= max_reads <= 32:
        raise CallbackRegistryError('bound_type_read_limit_invalid')
    if type(max_seconds) not in (int, float) or not math.isfinite(max_seconds) or not 0 < max_seconds <= 3:
        raise CallbackRegistryError('bound_type_time_limit_invalid')
    try:
        node = pointer(int(callback['node'], 0), 'callback_node')
        slot = pointer(int(callback['owner_slot'], 0), 'callback_owner_slot')
        original = bytes.fromhex(callback['node_raw_hex'])
        value_address = int(callback['value_address'], 0)
    except (KeyError, TypeError, ValueError) as error:
        raise CallbackRegistryError('bound_type_callback_invalid') from error
    if len(original) != 64 or value_address != node + 16:
        raise CallbackRegistryError('bound_type_callback_shape_invalid')
    start, count, observed = time.monotonic(), 0, {}

    def elapsed():
        value = time.monotonic() - start
        if value < 0 or value >= max_seconds:
            raise CallbackRegistryError('bound_type_time_limit')
        return value

    def block(address, size, owner_slot, owner, span):
        nonlocal count
        elapsed()
        if count >= max_reads:
            raise CallbackRegistryError('bound_type_read_limit')
        count += 1
        pointer(address, 'address', 1)
        pointer(owner_slot, 'owner_slot')
        pointer(owner, 'owner', 1)
        if (type(size) is not int or not 1 <= size <= 4096 or type(span) is not int or
                not 1 <= span <= 1048576 or not owner <= address < address + size <= owner + span < 1 << 47):
            raise CallbackRegistryError('bound_type_bounds_invalid')
        raw = read(address, size, owner_slot, owner, span)
        elapsed()
        if type(raw) is not bytes or len(raw) != size:
            raise CallbackRegistryError('bound_type_short_read')
        for index, byte in enumerate(raw):
            if observed.setdefault(address + index, byte) != byte:
                raise CallbackRegistryError('bound_type_bytes_changed')
        return raw

    current = block(node, 64, slot, node, 64)
    if current != original:
        raise CallbackRegistryError('bound_type_callback_changed')
    flags = struct.unpack_from('<I', current, 0x28)[0]
    payload, index = struct.unpack_from('<2Q', current, 0x30)
    if flags != 0x4b or payload & 7 != 2 or index >= 2048:
        raise CallbackRegistryError('bound_type_representation_unverified')
    receiver = pointer(payload & ~2, 'receiver')
    payload_slot = value_address + 0x20
    vptr_suffix = block(payload, 6, payload_slot, payload, 6)
    prefix = block(receiver + 8, 0x28, payload_slot, payload, 0x40)
    traits = pointer(struct.unpack_from('<Q', prefix, 0x20)[0], 'traits')
    trait_prefix = block(traits, 0x108, receiver + 0x28, traits, 0x108)
    vt = struct.unpack_from('<Q', trait_prefix)[0]
    name, parent = None, None
    if vt == module_base + CUSTOM_TRAITS_VTABLE:
        name = qualified_class_name(block, build_id=build_id, module_base=module_base,
                                    traits=traits, traits_owner_slot=receiver + 0x28)
        parent_pointer = struct.unpack_from('<Q', trait_prefix, 0xb0)[0]
        if parent_pointer:
            parent_pointer = pointer(parent_pointer, 'parent_traits')
            parent_raw = block(parent_pointer, 0x40, traits + 0xb0, parent_pointer, 0x40)
            parent_vt = struct.unpack_from('<Q', parent_raw)[0]
            parent = {'address': hex(parent_pointer), 'owner_slot': hex(traits + 0xb0),
                      'prefix_hex': parent_raw.hex(), 'vptr_raw': hex(parent_vt),
                      'vptr_rva_candidate': hex(parent_vt - module_base)
                      if module_base <= parent_vt < module_base + 104906752 else None,
                      'class': None, 'semantics': 'uninterpreted_parent_traits_prefix'}
    if block(node, 64, slot, node, 64) != current:
        raise CallbackRegistryError('bound_type_callback_changed_at_end')
    if block(receiver + 0x28, 8, payload_slot, payload, 0x40) != struct.pack('<Q', traits):
        raise CallbackRegistryError('bound_type_traits_changed_at_end')
    return {'schema': 1, 'kind': 'registered_callback_type_diagnostic', 'build_id': build_id,
        'receiver_candidate': hex(receiver), 'tagged_payload': hex(payload), 'payload_owner_slot': hex(payload_slot),
        'method_index_raw': index, 'receiver_vptr_upper_six_bytes_hex': vptr_suffix.hex(),
        'receiver_vptr_low_two_bytes': None, 'receiver_prefix_after_vptr_hex': prefix.hex(),
        'traits_candidate': hex(traits), 'traits_owner_slot': hex(receiver + 0x28),
        'traits_prefix_hex': trait_prefix.hex(), 'traits_vptr_raw': hex(vt),
        'traits_vptr_rva_candidate': hex(vt - module_base) if module_base <= vt < module_base + 104906752 else None,
        'class': name, 'parent_traits_diagnostic': parent,
        'class_source': 'current_custom_instance_traits' if name is not None else None,
        'receiver_native_type_verified': False,
        'receiver_semantics': 'unknown', 'registered_receiver_metadata_verified': False,
        'actual_event_delivery_verified': False, 'product_eligible': False,
        'read_count': count, 'elapsed_seconds': elapsed(), 'object_lifetime': 'unproven',
        'caller_uncached_recheck_required': True, 'caller_packet_end_required': True}


def read_bound_callback_target(read, object_read, *, build_id, module_base, callback,
                               max_reads=2500, max_seconds=3.0,
                               include_original_abc=True, read_field_values=False,
                               include_symbols=False, _receiver_type_fields_only=False):
    """Read exact current class/catalog/method for one current registered Value.

    ``callback`` must come from the same packet's validated registry traversal.
    Its node/Value bytes are independently reread here. Caller must recheck the
    entire enclosing registry/Resource path and every request before packet end.
    Only managed method-closure GFx type 0x4b and tag exactly 2 are supported.
    ``include_original_abc=False`` completes the current metadata contract
    without decoding a body. Optional values remain named storage diagnostics.
    """
    if build_id != BUILD_ID or not callable(read) or not callable(object_read):
        raise CallbackRegistryError('bound_callback_build_or_reader_invalid')
    if (type(include_original_abc) is not bool or type(read_field_values) is not bool or
            type(include_symbols) is not bool or type(_receiver_type_fields_only) is not bool or
            (include_symbols and not include_original_abc)):
        raise CallbackRegistryError('bound_callback_options_invalid')
    pointer(module_base, 'module_base', 0x10000)
    if type(max_reads) is not int or not 1 <= max_reads <= 2500:
        raise CallbackRegistryError('bound_callback_read_limit_invalid')
    if type(max_seconds) not in (int, float) or not math.isfinite(max_seconds) or not 0 < max_seconds <= 3:
        raise CallbackRegistryError('bound_callback_time_limit_invalid')
    try:
        node = pointer(int(callback['node'], 0), 'callback_node')
        slot = pointer(int(callback['owner_slot'], 0), 'callback_owner_slot')
        prior = bytes.fromhex(callback['node_raw_hex'])
        value_address = int(callback['value_address'], 0)
    except (KeyError, TypeError, ValueError) as error:
        raise CallbackRegistryError('bound_callback_source_invalid') from error
    if len(prior) != 64 or value_address != node + 0x10:
        raise CallbackRegistryError('bound_callback_node_shape_invalid')
    started, count, observed = time.monotonic(), 0, {}

    def elapsed():
        value = time.monotonic() - started
        if value < 0 or value >= max_seconds:
            raise CallbackRegistryError('bound_callback_time_limit')
        return value

    def budget():
        nonlocal count
        elapsed()
        if count >= max_reads:
            raise CallbackRegistryError('bound_callback_read_limit')
        count += 1

    def remember(address, raw):
        for index, byte in enumerate(raw):
            if observed.setdefault(address + index, byte) != byte:
                raise CallbackRegistryError('bound_callback_bytes_changed')

    def block(address, size, owner_slot, owner, span):
        budget()
        pointer(address, 'address', 1)
        pointer(owner_slot, 'owner_slot')
        pointer(owner, 'owner', 1)
        if (type(size) is not int or not 1 <= size <= 4096 or type(span) is not int or
                not 1 <= span <= 1048576 or not owner <= address < address + size <= owner + span < 1 << 47):
            raise CallbackRegistryError('bound_callback_read_bounds')
        raw = read(address, size, owner_slot, owner, span)
        elapsed()
        if type(raw) is not bytes or len(raw) != size:
            raise CallbackRegistryError('bound_callback_short_read')
        remember(address, raw)
        return raw

    def q(address, owner_slot, owner, span):
        return struct.unpack('<Q', block(address, 8, owner_slot, owner, span))[0]

    def typed(item, owner_slot, expected, span):
        if q(item, owner_slot, item, span) != module_base + expected:
            raise CallbackRegistryError('bound_callback_type_mismatch')

    current = block(node, 64, slot, node, 64)
    if current != prior:
        raise CallbackRegistryError('bound_callback_registry_value_changed')
    value = current[16:]
    flags = struct.unpack_from('<I', value, 0x18)[0]
    payload, index = struct.unpack_from('<2Q', value, 0x20)
    if flags != 0x4b or payload & 7 != 2 or not 0 <= index < 2048:
        raise CallbackRegistryError('bound_callback_representation_unverified')
    receiver, payload_slot = pointer(payload & ~2, 'receiver'), value_address + 0x20
    if _receiver_type_fields_only:
        traits_raw = block(receiver + 0x28, 8, payload_slot, payload, 0x40)
    else:
        prefix = block(receiver + 8, 0x28, payload_slot, payload, 0x40)
        traits_raw = prefix[0x20:0x28]
    traits = pointer(struct.unpack('<Q', traits_raw)[0], 'traits')
    typed(traits, receiver + 0x28, CUSTOM_TRAITS_VTABLE, 0xf0)
    parent = q(traits + 0xb0, receiver + 0x28, traits, 0xf0)
    native_vtable, native_base = GENERIC_VTABLE, {'kind': 'custom_traits_no_parent', 'parent': None}
    if parent:
        parent = pointer(parent, 'parent_traits')
        # For the current product route, only the parent vtable is consumed.
        # The full prefix remains available to receiver diagnostics.
        parent_size = 8 if _receiver_type_fields_only else 0x40
        parent_raw = block(parent, parent_size, traits + 0xb0, parent, parent_size)
        if struct.unpack_from('<Q', parent_raw)[0] != module_base + EVENT_DISPATCHER_TRAITS_VTABLE:
            raise CallbackRegistryError('bound_callback_native_parent_unverified')
        native_vtable = EVENT_DISPATCHER_VTABLE
        native_base = {'kind': 'current_native_parent', 'parent': hex(parent),
            'owner_slot': hex(traits + 0xb0),
            ('traits_vptr_hex' if _receiver_type_fields_only else 'prefix_hex'): parent_raw.hex(),
            'traits_vptr_rva': hex(EVENT_DISPATCHER_TRAITS_VTABLE),
            'native_base_class': 'flash.events::EventDispatcher',
            'factory_rva': '0x458bf0', 'custom_factory_delegate_rva': '0x37beb0'}
    fields = ((0, 8), (0x28, 8))
    budget()
    snap = object_read(receiver, native_vtable, fields)
    elapsed()
    if (type(snap) is not dict or set(snap) != set(fields) or any(type(raw) is not bytes or len(raw) != size
            for (offset, size), raw in snap.items())):
        raise CallbackRegistryError('bound_callback_object_shape_invalid')
    if (snap[(0, 8)] != struct.pack('<Q', module_base + native_vtable) or
            snap[(0x28, 8)] != struct.pack('<Q', traits)):
        raise CallbackRegistryError('bound_callback_object_type_or_traits_mismatch')
    for (offset, _), raw in snap.items():
        remember(receiver + offset, raw)
    name = qualified_class_name(block, build_id=build_id, module_base=module_base,
                               traits=traits, traits_owner_slot=receiver + 0x28)

    def tagged_catalog_read(address, size, owner_slot, owner, span):
        # Only the already proven receiver anchor is translated. The actual
        # native request retains the raw tagged payload, never a fake S anchor.
        if owner_slot == payload_slot and owner == receiver:
            if address < payload or span <= 2:
                raise CallbackRegistryError('bound_callback_catalog_below_tagged_anchor')
            return block(address, size, owner_slot, payload, span - 2)
        return block(address, size, owner_slot, owner, span)

    catalog = catalog_slots(tagged_catalog_read, build_id=build_id, instance=receiver,
        instance_owner_slot=payload_slot, traits=traits, max_depth=16, max_slots=1024,
        include_methods=True, instance_span=4096, read_values=read_field_values)
    rows, containers, prior_base = [], set(), None
    for container in catalog['containers']:
        if prior_base is not None and container['base_index'] + container['own_count'] != prior_base:
            raise CallbackRegistryError('bound_callback_catalog_discontinuity')
        prior_base = container['base_index']
        containers.add(int(container['address'], 0))
        rows.extend(container['slots'])
    if prior_base != 0:
        raise CallbackRegistryError('bound_callback_catalog_incomplete')
    bindings = [row for row in rows if row['storage_kind'] == 11 and row['offset_or_index'] == index]
    if not bindings:
        raise CallbackRegistryError('bound_callback_method_binding_absent')
    names = {row['name'] for row in bindings}
    files = {struct.unpack_from('<Q', bytes.fromhex(row['raw_hex']), 40)[0] for row in bindings}
    namespaces = [int(row['namespace_pointer'], 0) for row in bindings]
    if (len(names) != 1 or not next(iter(names)) or len(files) != 1 or
            len(set(namespaces)) != len(namespaces)):
        raise CallbackRegistryError('bound_callback_method_binding_ambiguous')
    for namespace in namespaces:
        pointer(namespace, 'method_namespace')
    table = pointer(q(traits + 0xb8, receiver + 0x28, traits, 0xf0), 'method_table')
    backlink, values, value_count = struct.unpack('<3Q', block(table, 24, traits + 0xb8, table, 24))
    if backlink != traits or not 1 <= value_count <= 2048 or index >= value_count:
        raise CallbackRegistryError('bound_callback_method_table_invalid')
    pointer(values, 'method_values')
    method_address = values + index * 32
    method_raw = block(method_address, 32, table + 8, values, value_count * 32)
    method_kind = struct.unpack_from('<I', method_raw)[0]
    row_file = files.pop()
    method = {'name': names.pop(), 'index': index, 'bindings': bindings,
              'value_address': hex(method_address), 'value_hex': method_raw.hex()}
    if method_kind == 5 and row_file == 0:
        descriptor = struct.unpack_from('<Q', method_raw, 16)[0]
        if not module_base <= descriptor < module_base + 104906752:
            raise CallbackRegistryError('bound_callback_native_descriptor_invalid')
        method.update(state='native_descriptor', descriptor_rva=hex(descriptor - module_base))
    elif method_kind == 6 and row_file:
        method_id, upper, declaring = struct.unpack_from('<IIQ', method_raw, 16)
        if upper != 0xffffffff or declaring + 0x28 not in containers:
            raise CallbackRegistryError('bound_callback_declaring_traits_invalid')
        pointer(declaring, 'declaring_traits')
        declaration_slot = method_address + 24
        typed(declaring, declaration_slot, CUSTOM_TRAITS_VTABLE, 0xf0)
        cls = pointer(q(declaring + 0xe8, declaration_slot, declaring, 0xf0), 'class')
        typed(cls, declaring + 0xe8, 0x04eaa310, 0x30)
        ct = pointer(q(cls + 0x28, declaring + 0xe8, cls, 0x30), 'class_traits')
        typed(ct, cls + 0x28, 0x04eaa518, 0x108)
        file = pointer(q(ct + 0x100, cls + 0x28, ct, 0x108), 'abc_file')
        if file != row_file:
            raise CallbackRegistryError('bound_callback_method_file_mismatch')
        typed(file, ct + 0x100, 0x04ea0118, 0x148)
        method.update(state='abc_method_metadata', declaring_traits=hex(declaring),
                      method_id=method_id, abc_file=hex(file), abc_file_owner_slot=hex(ct + 0x100),
                      original_body_read=False, original_semantics_verified=False)
        if include_original_abc:
            original = OriginalABC(block, build_id=build_id, module_base=module_base,
                abc_file=file, file_owner_slot=ct + 0x100, max_reads=1000, max_seconds=max_seconds)
            body = original.method(method_id, max_code_bytes=4096)
            method.update(state='original_abc_body', original_body_read=True,
                          original_body=body)
            if include_symbols:
                method['instruction_symbols'] = read_input_instruction_symbols(original, body)
            method['original_abc'] = original.evidence()
    else:
        raise CallbackRegistryError('bound_callback_method_value_unverified')
    if block(node, 64, slot, node, 64) != current:
        raise CallbackRegistryError('bound_callback_value_changed_at_end')
    if q(receiver + 0x28, payload_slot, payload, 0x40) != traits:
        raise CallbackRegistryError('bound_callback_traits_changed_at_end')
    return {'schema': 1, 'kind': 'registered_bound_callback_metadata', 'build_id': build_id,
        'receiver': hex(receiver), 'tagged_payload': hex(payload), 'payload_owner_slot': hex(payload_slot),
        **({'receiver_traits_hex': traits_raw.hex()} if _receiver_type_fields_only
           else {'receiver_prefix_after_vptr_hex': prefix.hex()}),
        'object_vtable_rva': hex(native_vtable),
        'native_base_proof': native_base,
        'object_snapshot': [{'offset': offset, 'size': size, 'bytes_hex': snap[(offset, size)].hex()}
                            for offset, size in fields],
        'traits': hex(traits), 'class': name, 'catalog': catalog, 'method': method,
        'field_values_read': read_field_values, 'original_abc_requested': include_original_abc,
        'instruction_symbols_requested': include_symbols,
        'read_count': count, 'elapsed_seconds': elapsed(), 'registered_receiver_metadata_verified': True,
        'actual_event_delivery_verified': False, 'current_input_exclusivity_verified': False,
        'modal_order_verified': False, 'current_focus': None, 'product_eligible': False,
        'object_lifetime': 'unproven', 'atomic_snapshot': False, 'aba_excluded': False,
        'caller_uncached_recheck_required': True, 'caller_packet_end_required': True}
