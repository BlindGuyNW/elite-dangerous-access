"""Bounded current Display-object method metadata; no ABC execution or I/O.

This reader takes a current same-packet item, not a prior capture address.  It
rechecks S/Traits/D/bridge and exact class, walks the actual slot-container chain,
then passes only its first N container addresses to catalog_slots' existing
method_containers API.  Other containers still establish inheritance and bounds;
their method names are deliberately outside the requested discovery scope.

MethodTable Value kind 6 stores the method ID at +16 and declaring Traits at
+24 (current-build producer RVA 0x00379ac0).  Its declaring Traits must be one
of the current instance's actual ancestors.  IT+e8/global+28/GT+100 supplies
the current dispatch file.  A nonzero metadata-row file must match it.  A zero
row file can survive inheritance from a native slot while its MethodTable
entry is replaced with script kind 6: 0x0036d770 copies SlotInfo+18 (row+28),
0x00379ac0/0x0039a2f0 replaces the table Value, and the getter consumer
0x0036e402 reads that current table.  This specific fileless-row relationship
is reported separately; it does not prove the final namespace/property lookup
or assign an adjacent setter.  No method body or VM function is read or called.
Native kind 5 is only a bounded image descriptor, never execution.

For getters/setters we preserve storage and the Value at the metadata's exact
index.  We do not assign an adjacent index to a setter, resolve property lookup,
or infer menu-open semantics.  Namespace pointer identity is preserved even if
two namespaces have the same URI text.  Everything remains pending caller
uncached dependency/owner recheck, native packet end, and coordinator validation.
"""
from __future__ import annotations

import struct

from native.as3_catalog import BUILD_ID, IMAGE_SIZE, catalog_slots, qualified_class_name
from native.focus_manager_domain import DomainReader, _ptr

FILELESS_DISPATCH_EVIDENCE = {
    'slot_info_copy_rva': '0x0036d770',
    'method_table_update_rvas': ['0x00379ac0', '0x0039a2f0'],
    'current_getter_table_consumer_rva': '0x0036e402',
    'scope': 'fileless_slot_declaration_and_current_ancestor_kind6_dispatch_only',
    'property_lookup_verified': False,
    'adjacent_setter_resolved': False,
}


def _number(value):
    if type(value) is int:
        return value
    if isinstance(value, str):
        return int(value, 0)
    raise ValueError('object_methods_identity_number_invalid')


def _containers(io, traits, instance):
    address, slot, owner, span = traits + 0x28, instance + 0x28, traits, 0x48
    result, seen, total, previous_base = [], set(), 0, None
    while address:
        _ptr(address, 'method_container')
        if address in seen or len(result) >= 16:
            raise ValueError('object_methods_container_cycle_or_depth')
        seen.add(address)
        header = io.read(address, 32, slot, owner, span)
        base, parent, rows, count = struct.unpack('<4Q', header)
        if count > 1024 - total or base > 1024 or previous_base is not None and base + count != previous_base:
            raise ValueError('object_methods_container_index_or_count')
        if count:
            _ptr(rows, 'method_rows')
        if parent:
            _ptr(parent, 'parent_container')
        result.append({'address': address, 'base_index': base, 'parent': parent,
                       'rows': rows, 'count': count, 'owner_slot': slot})
        previous_base, total = base, total + count
        slot, owner, span, address = address + 8, parent, 32, parent
    if not result or previous_base != 0:
        raise ValueError('object_methods_container_chain_incomplete')
    return result


def read_current_object_methods(read, *, build_id, module_base, item, expected_class,
                                method_container_count=2, max_reads=1800, max_seconds=3):
    """Return current names/namespaces/storage/declaring relationships only.

    ``item`` must contain as3, owner_slot, traits, display from this caller's
    current Display-object traversal.  Bounds: 1..4 requested containers,
    <=16 total ancestry containers, <=1024 total slots and <=2048 MethodTable
    Values.  Requested containers include empty leaf containers.  A shorter
    ancestry is reported explicitly rather than fabricated.
    """
    if build_id != BUILD_ID:
        raise ValueError('object_methods_build_unsupported')
    if (not isinstance(item, dict) or not isinstance(expected_class, str) or
            not 1 <= len(expected_class) <= 256 or '\0' in expected_class):
        raise ValueError('object_methods_current_item_required')
    if type(method_container_count) is not int or not 1 <= method_container_count <= 4:
        raise ValueError('object_methods_container_limit_invalid')
    io = DomainReader(read, module_base, max_reads, max_seconds)
    try:
        s, slot, traits, d = (_number(item[key]) for key in ('as3', 'owner_slot', 'traits', 'display'))
    except (KeyError, TypeError, ValueError):
        raise ValueError('object_methods_identity_invalid') from None
    for address, label in ((s, 'instance'), (slot, 'owner_slot'), (traits, 'traits'), (d, 'display')):
        _ptr(address, label)
    instance_vtable = io.q(s, slot, s, 0x90) - module_base
    if instance_vtable not in (0x04e15b00, 0x04e15998):
        raise ValueError('object_methods_display_instance_type')
    if io.q(s + 0x28, slot, s, 0x90) != traits or io.q(s + 0x88, slot, s, 0x90) != d:
        raise ValueError('object_methods_current_item_changed')
    io.typed(traits, s + 0x28, 0xf0, 'instance_traits')
    if io.q(d, s + 0x88, d, 0xe8) != module_base + 0x04def008:
        raise ValueError('object_methods_native_display_type')
    bridge_index = io.read(d + 0x6d, 1, s + 0x88, d, 0xe8)[0]
    if not bridge_index:
        raise ValueError('object_methods_display_bridge_absent')
    bridge = io.read(d + bridge_index * 4, 32, s + 0x88, d, 0x500)
    vt, weak, strong, backlink = struct.unpack('<4Q', bridge)
    if vt != module_base + 0x04df30e0 or backlink != d or (strong or weak) != s:
        raise ValueError('object_methods_display_bridge_mismatch')
    class_name = qualified_class_name(io.read, build_id=build_id, module_base=module_base,
                                     traits=traits, traits_owner_slot=s + 0x28)
    if class_name['qualified_name'] != expected_class:
        raise ValueError('object_methods_exact_class_mismatch')
    chain = _containers(io, traits, s)
    selected = {row['address'] for row in chain[:method_container_count]}
    catalog = catalog_slots(io.read, build_id=build_id, instance=s, instance_owner_slot=slot,
        traits=traits, max_depth=16, max_slots=1024, include_methods=True,
        method_containers=selected, instance_span=4096)
    if [int(row['address'], 0) for row in catalog['containers']] != [row['address'] for row in chain]:
        raise ValueError('object_methods_catalog_chain_changed')
    table = _ptr(io.q(traits + 0xb8, s + 0x28, traits, 0xf0), 'method_table')
    backlink, values, value_count = struct.unpack('<3Q', io.read(table, 24, traits + 0xb8, table, 24))
    if backlink != traits or not 1 <= value_count <= 2048:
        raise ValueError('object_methods_table_bounds_or_backlink')
    _ptr(values, 'method_values')
    all_containers = {row['address'] for row in chain}
    methods, declarations, aliases = [], {}, {}
    for group in catalog['containers']:
        container = _number(group['address'])
        for row in group['slots']:
            if row['storage_kind'] < 11:
                continue
            if container not in selected or row['storage_kind'] not in (11, 12, 13, 14):
                raise ValueError('object_methods_unrequested_or_unknown_method_storage')
            name = row.get('name')
            if not isinstance(name, str) or not name or '\0' in name:
                raise ValueError('object_methods_name_invalid')
            row_address = _number(row['row_address'])
            namespace = io.namespace(_number(row['namespace_pointer']), row_address + 24)
            index = row['offset_or_index']
            if type(index) is not int or not 0 <= index < value_count:
                raise ValueError('object_methods_metadata_index_outside_table')
            row_file = struct.unpack_from('<Q', bytes.fromhex(row['raw_hex']), 40)[0]
            key = (name, namespace['address'], row['storage_kind'])
            if key in aliases and aliases[key] != (index, row_file):
                raise ValueError('object_methods_same_qname_conflicting_binding')
            aliases[key] = index, row_file
            address = values + 32 * index
            raw = io.read(address, 32, table + 8, values, value_count * 32)
            flags = struct.unpack_from('<I', raw)[0]
            method_id, upper, declaring = struct.unpack_from('<IIQ', raw, 16)
            current = {'binding': row, 'slot_container': hex(container), 'namespace': namespace,
                'qname': {'name': name, 'namespace_address': namespace['address'],
                          'namespace_kind_low4': namespace['kind_low4'], 'namespace_uri': namespace['uri']['text']},
                'metadata_index': index, 'metadata_index_value_address': hex(address),
                'metadata_index_value_hex': raw.hex(), 'value_kind_raw': flags,
                'row_abc_file': hex(row_file), 'declaring_traits': None,
                'row_declaration_source': {'abc_file': hex(row_file),
                    'representation': 'fileless_metadata_row' if row_file == 0 else 'abc_metadata_row'},
                'current_dispatch_source': None, 'row_dispatch_relationship': None,
                'declaring_relationship_verified': False, 'method_executed': False,
                'original_abc_body_read': False, 'behavior_semantics_verified': False,
                'accessor_side': 'metadata_index_only_adjacent_setter_not_read' if row['storage_kind'] != 11 else 'method'}
            if flags == 6:
                _ptr(declaring, 'declaring_traits')
                if declaring + 0x28 not in all_containers:
                    raise ValueError('object_methods_declaring_traits_not_current_ancestor')
                # Every Value preserves its own real anchor, including aliases.
                io.typed(declaring, address + 24, 0xf0, 'instance_traits')
                if declaring not in declarations:
                    declaration_name = qualified_class_name(io.read, build_id=build_id, module_base=module_base,
                        traits=declaring, traits_owner_slot=address + 24)
                    global_object = _ptr(io.q(declaring + 0xe8, address + 24, declaring, 0xf0), 'declaring_global')
                    io.typed(global_object, declaring + 0xe8, 0x30, 'class')
                    global_traits = _ptr(io.q(global_object + 0x28, declaring + 0xe8, global_object, 0x30), 'declaring_global_traits')
                    io.typed(global_traits, global_object + 0x28, 0x108, 'class_object_traits')
                    file = _ptr(io.q(global_traits + 0x100, global_object + 0x28, global_traits, 0x108), 'declaring_file')
                    io.typed(file, global_traits + 0x100, 0x148, 'file')
                    declarations[declaring] = {'traits': hex(declaring), 'owner_slot': hex(address + 24),
                        'class': declaration_name, 'global_object': hex(global_object),
                        'global_traits': hex(global_traits), 'abc_file': hex(file),
                        'abc_file_owner_slot': hex(global_traits + 0x100)}
                declaration = declarations[declaring]
                if row_file and row_file != _number(declaration['abc_file']):
                    raise ValueError('object_methods_row_and_declaring_file_mismatch')
                relationship = ('matching_nonzero_abc_file' if row_file else
                                'fileless_row_current_ancestor_kind6_dispatch')
                current.update(state='current_abc_method_id_metadata', method_id=method_id,
                    unused_upper_dword=upper, declaring_traits=hex(declaring),
                    declaring_relationship_verified=True, declaration=declaration,
                    current_dispatch_source=declaration,
                    row_dispatch_relationship=relationship)
                if not row_file:
                    current['fileless_dispatch_evidence'] = dict(FILELESS_DISPATCH_EVIDENCE)
            elif flags == 5 and row_file == 0:
                descriptor = struct.unpack_from('<Q', raw, 16)[0]
                if not module_base <= descriptor < module_base + IMAGE_SIZE:
                    raise ValueError('object_methods_native_descriptor_outside_image')
                current.update(state='native_image_descriptor_only', descriptor_rva=hex(descriptor - module_base))
            else:
                current.update(state='uninterpreted_metadata_index_value',
                               reason='no_declaring_traits_in_supported_value_representation')
            methods.append(current)
    io.finish()
    return {'schema': 1, 'kind': 'current_display_object_method_metadata', 'build_id': build_id,
        'status': 'pending_caller_packet_validation', 'source': 'native_research',
        'item': {'as3': hex(s), 'owner_slot': hex(slot), 'traits': hex(traits), 'display': hex(d)},
        'class': class_name, 'display_bridge_roundtrip_verified': True,
        'requested_method_container_count': method_container_count, 'selected_method_container_count': len(selected),
        'selected_method_containers': [hex(row['address']) for row in chain[:method_container_count]],
        'full_slot_ancestry_verified': True, 'all_inherited_method_names_requested': len(selected) == len(chain),
        'catalog': catalog, 'method_table': {'address': hex(table), 'values': hex(values), 'count': value_count},
        'methods': methods, 'method_count': len(methods), 'names_guessed': False,
        'all_callback_dependencies_rechecked': True, 'callback_may_cache': True,
        'caller_uncached_recheck_required': True, 'caller_current_owner_recheck_required': True,
        'caller_native_end_required': True, 'caller_coordinator_recheck_required': True,
        'method_execution_verified': False, 'behavior_semantics_verified': False,
        'global_focus_verified': False, 'modal_order_verified': False, 'product_eligible': False,
        'atomic_snapshot': False, 'aba_excluded': False, 'object_lifetime': 'unproven',
        'read_count': io.count}
