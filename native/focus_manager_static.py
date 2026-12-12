"""Current FocusManager global/Class/static-getter metadata; no VM calls.

The current-build newclass consumer 0x3870a4..c7 loads T+d8 -> IT+a8.
Producer 0x375b25/0x375be0 stores Class+28=T and IT+a8=Class; custom
producer 0x4151fe installs 0x4dfc188. IT+e8 is a *global* object, not the
singleton. This reader cross-checks that global's exact QName slot against
the materialized Class, then reads the static instance getter's original
ABC. Its return/storage semantics deliberately remain unproved.

All callbacks are bounded reads under a caller-owned packet. A caller must
freshly bind the input method, recheck all enclosing owners without cache,
validate native packet end and coordinator identity, and discard on failure.
"""
from __future__ import annotations

import struct
import time

from native.abc_original_body import OriginalABC
from native.abc_input_instructions import read_input_instruction_symbols
from native.as3_catalog import BUILD_ID, catalog_slots, qualified_class_name
from native.current_menu_probe import number
from native.focus_manager_domain import DomainReader, _ptr, read_focus_manager_domain


VT_CLASS = 0x04eaa648
VT_GLOBAL = 0x04eaa2f0
VT_GLOBAL_TRAITS = 0x04eaa4f8
VT_CLASS_TRAITS = 0x04eaa5e8


def instance_qname(method):
    rows = method['instruction_symbols']['instructions']
    found = []
    for first, second in zip(rows, rows[1:]):
        name = first.get('multiname', {})
        if (first.get('name') != 'getlex' or
                name.get('string', {}).get('text') != 'FocusManager' or
                name.get('original_namespace', {}).get('uri_text') != 'core.focus'):
            continue
        value = second.get('multiname', {})
        if (second.get('name') != 'getproperty' or value.get('kind') != 0 or
                value.get('string', {}).get('text') != 'instance' or
                value.get('original_namespace', {}).get('native_kind') != 0 or
                value.get('original_namespace', {}).get('uri_text') != ''):
            raise ValueError('focus_static_instance_qname_unverified')
        found.append(value)
    if not found or any(row != found[0] for row in found[1:]):
        raise ValueError('focus_static_instance_qname_missing_or_ambiguous')
    return found[0]


def _current_qname(io, file, file_slot, qname, expected_text, expected_uri):
    abc = io.q(file + 0xa0, file_slot, file, 0x148)
    io.typed(abc, file + 0xa0, 0x188, 'abc')
    pool, count, cap = struct.unpack('<3Q', io.read(abc + 0x148, 24, file + 0xa0, abc, 0x188))
    index = qname['index']
    if type(index) is not int or not 0 < index < count <= cap <= 8192:
        raise ValueError('focus_static_multiname_bounds')
    _ptr(pool, 'multiname_pool')
    row = io.read(pool + 16 * index, 16, abc + 0x148, pool, count * 16)
    nsid, auxiliary, stringid, kind = struct.unpack('<4I', row)
    if row.hex() != qname['raw_hex'] or kind != 0 or auxiliary != 0xffffffff:
        raise ValueError('focus_static_multiname_changed')
    cache, used, capacity = struct.unpack('<3Q', io.read(file + 0x58, 24, file_slot, file, 0x148))
    if not 0 < stringid < used <= capacity <= 8192:
        raise ValueError('focus_static_name_cache_not_materialized_or_invalid')
    _ptr(cache, 'name_cache')
    name_slot = cache + stringid * 8
    name = io.q(name_slot, file + 0x58, cache, used * 8)
    value = io.string(name, name_slot, expected_text)
    ns_table = io.q(file + 0x38, file_slot, file, 0x148)
    hash_value = 0x1505
    for byte in reversed(struct.pack('<Qq', nsid, -1)):
        hash_value = (hash_value * 0x1003f + byte) & ((1 << 64) - 1)
    found, lookup = io.lookup(ns_table, file + 0x38, hash_value,
        lambda a, b, entry: a == nsid and b == (1 << 64) - 1)
    if not found or not found['value']:
        raise ValueError('focus_static_namespace_cache_not_materialized')
    ns = io.namespace(found['value'], found['value_slot'], expected_uri)
    if ns['kind_low4'] != 0:
        raise ValueError('focus_static_namespace_kind_unverified')
    return {'name': value, 'namespace': ns, 'namespace_lookup': lookup, 'original': qname}


def _catalog(io, instance, slot, traits):
    result = catalog_slots(io.read, build_id=BUILD_ID, instance=instance,
        instance_owner_slot=slot, traits=traits, instance_span=4096,
        max_depth=16, max_slots=512, include_methods=True)
    prior, rows = None, []
    for container in result['containers']:
        if prior is not None and container['base_index'] + container['own_count'] != prior:
            raise ValueError('focus_static_catalog_discontinuity')
        prior = container['base_index']
        rows.extend(container['slots'])
    if prior != 0:
        raise ValueError('focus_static_catalog_incomplete')
    return result, rows


def _named_row(io, rows, qname, label):
    matches = []
    for row in rows:
        if row['name_node'] != qname['name']['node']:
            continue
        ns = io.namespace(number(row['namespace_pointer']), number(row['row_address']) + 24)
        if (ns['kind_low4'] == qname['namespace']['kind_low4'] and
                ns['uri']['node'] == qname['namespace']['uri']['node']):
            matches.append({**row, 'namespace_evidence': ns})
    if len(matches) != 1:
        raise ValueError('focus_static_' + label + '_binding_missing_or_ambiguous')
    return matches[0]


def _field(io, row, instance, slot, minimum):
    sizes = {2: 32, 3: 8, 4: 8, 5: 1, 6: 4, 7: 4, 8: 8, 9: 8}
    kind, offset = row['storage_kind'], row['offset_or_index']
    size = sizes.get(kind)
    if size is None or type(offset) is not int or not minimum <= offset <= 4096 - size:
        raise ValueError('focus_static_field_layout_unverified')
    raw = io.read(instance + offset, size, slot, instance, 4096)
    return {'name': row['name'], 'binding': row, 'address': hex(instance + offset),
            'owner_slot': hex(slot), 'owner': hex(instance), 'span': 4096,
            'raw_hex': raw.hex(), 'storage_kind': kind, 'semantics': 'uninterpreted_current_storage'}


def _strong_reference(field):
    raw, kind = bytes.fromhex(field['raw_hex']), field['storage_kind']
    if kind in (3, 4):
        address = struct.unpack('<Q', raw)[0]
        slot = number(field['address'])
    elif kind == 2 and struct.unpack_from('<I', raw)[0] == 12:
        address = struct.unpack_from('<Q', raw, 16)[0]
        slot = number(field['address']) + 16
    else:
        raise ValueError('focus_static_class_reference_representation_unverified')
    _ptr(address, 'class_reference')  # reject null, tags, weak wrappers; never mask.
    return address, slot


def _diagnostic_fields(io, rows, instance, slot, minimum):
    data = [row for row in rows if 1 <= row['storage_kind'] <= 10]
    if len(data) > 64:
        raise ValueError('focus_static_instance_data_count_exceeded')
    result = []
    for row in data:
        kind = row['storage_kind']
        if kind not in (2, 3, 4, 5, 6, 7, 8, 9):
            result.append({'name': row['name'], 'binding': row, 'state': 'uninterpreted',
                           'reason': 'unsupported_storage_kind', 'value': None})
            continue
        item = _field(io, row, instance, slot, minimum)
        raw = bytes.fromhex(item['raw_hex'])
        if kind == 5:
            item.update(value=bool(raw[0]) if raw[0] in (0, 1) else None,
                        value_state='scalar' if raw[0] in (0, 1) else 'unknown_noncanonical_boolean')
        elif kind in (6, 7):
            item.update(value=struct.unpack('<i' if kind == 6 else '<I', raw)[0], value_state='scalar')
        elif kind in (3, 4, 9):
            value = struct.unpack('<Q', raw)[0]
            item.update(raw_reference=hex(value), tag_low2=value & 3,
                        value_state='reference_not_followed', target_type=None)
        else:
            item.update(value_state='raw_value_not_interpreted', value=None)
        result.append(item)
    return result


def read_focus_manager_static(read, *, build_id, module_base, abc_file,
                              file_owner_slot, method, max_reads=2000, max_seconds=3.0,
                              _focus_type_fields_only=False, _batch_recheck=None):
    """Collect current class/static metadata, never return an inferred singleton."""
    if build_id != BUILD_ID:
        raise ValueError('focus_static_unsupported_build')
    qname = instance_qname(method)
    io = DomainReader(read, module_base, max_reads, max_seconds, batch_recheck=_batch_recheck)
    domain = read_focus_manager_domain(io.read, build_id=build_id, module_base=module_base,
        abc_file=abc_file, file_owner_slot=file_owner_slot, method=method,
        include_class_anchors=True, max_seconds=max_seconds,
        _focus_type_fields_only=_focus_type_fields_only, _batch_recheck=io.child_batch_recheck)
    result = {'schema': 1, 'kind': 'focus_manager_static_diagnostic', 'build_id': build_id,
        'state': 'unknown', 'domain': domain, 'singleton': None, 'singleton_verified': False,
        'getter_executed': False, 'getter_return_storage_verified': False,
        'getlex_execution_verified': False, 'current_input_target_verified': False,
        'product_eligible': False, 'atomic_snapshot': False, 'aba_excluded': False,
        'object_lifetime': 'unproven', 'caller_current_method_binding_required': True,
        'caller_uncached_recheck_required': True, 'caller_packet_end_required': True}

    def finish(reason):
        io.finish()
        result.update(reason=reason, read_count=io.count, all_dependencies_rechecked=True,
                      elapsed_seconds=time.monotonic() - io.started)
        return result

    anchors = domain.get('class_anchors', {})
    if anchors.get('state') != 'typed_instance_traits_and_raw_link':
        return finish('current_class_anchors_not_materialized')
    descriptor = number(domain['class_descriptor_candidate']['address'])
    descriptor_slot = number(domain['class_descriptor_candidate']['owner_slot'])
    traits = number(anchors['instance_traits'])
    if io.q(descriptor + 0xe8, descriptor_slot, descriptor, 0xf0) != abc_file:
        raise ValueError('focus_static_descriptor_file_mismatch')
    cls = io.q(traits + 0xa8, descriptor + 0xd8, traits, 0xf0)
    if not cls:
        return finish('class_cache_not_materialized_no_vm_initialization')
    _ptr(cls, 'class_object')
    cls_slot = traits + 0xa8
    if (io.q(cls, cls_slot, cls, 4096) != module_base + VT_CLASS or
            io.q(cls + 0x28, cls_slot, cls, 4096) != descriptor):
        raise ValueError('focus_static_class_type_or_backlink_mismatch')
    result['class_object'] = {'address': hex(cls), 'owner_slot': hex(cls_slot),
        'vtable_rva': hex(VT_CLASS), 'class_traits': hex(descriptor),
        'cache_backlink_verified': True, 'producer_rvas': ['0x375b25', '0x375be0', '0x4151fe'],
        'consumer_rvas': ['0x3870a4', '0x3870ac', '0x3870bd']}
    link = anchors.get('linked_object')
    if not link:
        return finish('current_global_not_materialized')
    global_object, global_slot = number(link['address']), number(link['owner_slot'])
    if io.q(global_object, global_slot, global_object, 4096) != module_base + VT_GLOBAL:
        raise ValueError('focus_static_global_type_mismatch')
    gt = io.q(global_object + 0x28, global_slot, global_object, 4096)
    _ptr(gt, 'global_traits')
    if (io.q(gt, global_object + 0x28, gt, 0x108) != module_base + VT_GLOBAL_TRAITS or
            io.q(gt + 0x100, global_object + 0x28, gt, 0x108) != abc_file):
        raise ValueError('focus_static_global_traits_or_file_mismatch')
    global_catalog, global_rows = _catalog(io, global_object, global_slot, gt)
    binding = _named_row(io, global_rows, {'name': domain['name'], 'namespace': domain['namespace']}, 'global')
    value = _field(io, binding, global_object, global_slot, 0x48)
    pointer, pointer_slot = _strong_reference(value)
    if pointer != cls:
        raise ValueError('focus_static_global_class_cache_disagreement')
    # Read through both ownership links; equality alone does not replace an anchor.
    if (io.q(cls, pointer_slot, cls, 4096) != module_base + VT_CLASS or
            io.q(cls + 0x28, pointer_slot, cls, 4096) != descriptor):
        raise ValueError('focus_static_global_class_backlink_mismatch')
    result.update(global_catalog=global_catalog, global_class_field=value,
                  global_qname_class_cache_match=True)
    catalog, rows = _catalog(io, cls, cls_slot, descriptor)
    result['static_catalog'] = catalog
    instance_name = _current_qname(io, abc_file, file_owner_slot, qname, 'instance', '')
    getter = _named_row(io, rows, instance_name, 'instance')
    own_rows = catalog['containers'][0]['slots']
    if getter['row_address'] not in {row['row_address'] for row in own_rows}:
        raise ValueError('focus_static_inherited_instance_getter_unverified')
    row_file = struct.unpack_from('<Q', bytes.fromhex(getter['raw_hex']), 40)[0]
    if row_file != abc_file:
        raise ValueError('focus_static_getter_row_file_mismatch')
    if getter['storage_kind'] == 3:
        # Actual first Home capture disproved the getter assumption: instance
        # is an inline tagged reference field. The supported tag0 getter path
        # (0x36e7ed -> 0x3d54a0) loads the pointer itself, not a heap wrapper.
        declared_type = struct.unpack_from('<Q', bytes.fromhex(getter['raw_hex']), 32)[0]
        if declared_type != descriptor:
            raise ValueError('focus_static_instance_declared_type_mismatch')
        field = _field(io, getter, cls, cls_slot, 0x50)
        reference = struct.unpack('<Q', bytes.fromhex(field['raw_hex']))[0]
        result['instance_binding'] = {'kind': 'direct_static_reference_field',
            'qname': instance_name, 'field': field, 'declared_class_traits': hex(declared_type),
            'storage_read_consumer_rvas': ['0x36e7ed', '0x3d54a0', '0x38d069'],
            'getter_method_exists': False, 'named_static_field_verified': True}
        result['current_instance'] = None
        if not reference:
            result['state'] = 'current_static_instance_null'
            return finish('named_static_instance_field_is_null_no_vm_initialization')
        _ptr(reference, 'static_instance_reference')
        reference_slot = number(field['address'])
        if _focus_type_fields_only:
            # The private product anchor mode uses only the typed current
            # instance fields consumed below, under the original owner span.
            vtable_key = (reference, 8, reference_slot, reference, 0x30)
            traits_key = (reference + 0x28, 8, reference_slot, reference, 0x30)
            vtable_raw, traits_raw = io.read(*vtable_key), io.read(*traits_key)
            vptr, = struct.unpack('<Q', vtable_raw)
            current_traits, = struct.unpack('<Q', traits_raw)
            prefix_evidence = {'read_layout': 'owned_vtable_and_instance_traits_pointer',
                'vtable_read': {'request': list(vtable_key), 'raw_hex': vtable_raw.hex()},
                'instance_traits_pointer_read': {'request': list(traits_key), 'raw_hex': traits_raw.hex()}}
        else:
            prefix = io.read(reference, 0x30, reference_slot, reference, 0x30)
            vptr, current_traits = struct.unpack_from('<Q', prefix)[0], struct.unpack_from('<Q', prefix, 0x28)[0]
            prefix_evidence = {'raw_prefix_hex': prefix.hex()}
        if current_traits != traits:
            raise ValueError('focus_static_instance_type_or_traits_mismatch')
        parent = io.q(traits + 0xb0, descriptor + 0xd8, traits, 0xf0)
        native_vptr, native_minimum = 0x04ea6dd0, 0x40
        native_proof = {'kind': 'generic_instance_no_traits_parent', 'parent': None,
                        'factory_ctor_rva': '0x3e2780'}
        if parent:
            _ptr(parent, 'instance_parent_traits')
            # The observed FocusManager inherits native EventDispatcher. Its
            # exact typed parent chooses the native factory; do not simply
            # accept another object's vptr or guess from the class name.
            if io.q(parent, traits + 0xb0, parent, 0x84) != module_base + 0x04eb8960:
                raise ValueError('focus_static_instance_native_parent_unverified')
            native_minimum = struct.unpack('<I', io.read(parent + 0x80, 4,
                traits + 0xb0, parent, 0x84))[0]
            if not 0x80 <= native_minimum <= 4096:
                raise ValueError('focus_static_instance_native_size_invalid')
            native_vptr = 0x04eb8890
            native_proof = {'kind': 'current_typed_native_parent', 'parent': hex(parent),
                'parent_owner_slot': hex(traits + 0xb0), 'traits_vtable_rva': '0x4eb8960',
                'native_base_class': 'flash.events::EventDispatcher', 'base_size': native_minimum,
                'base_size_getter_rva': '0x377440', 'custom_factory_delegate_rva': '0x37beb0',
                'factory_vtable_slot': '0x58', 'factory_rva': '0x458bf0',
                'native_vptr_store_rvas': ['0x458c20', '0x458c27']}
        if vptr != module_base + native_vptr:
            raise ValueError('focus_static_instance_native_factory_mismatch')
        name = qualified_class_name(io.read, build_id=build_id, module_base=module_base,
            traits=current_traits, traits_owner_slot=reference + 0x28)
        if name['qualified_name'] != 'core.focus::FocusManager':
            raise ValueError('focus_static_instance_qualified_name_mismatch')
        result['current_instance'] = {'address': hex(reference), 'owner_slot': hex(reference_slot),
            **prefix_evidence, 'vtable_rva': hex(native_vptr), 'native_base_proof': native_proof,
            'instance_traits': hex(current_traits), 'class_name': name,
            'same_instance_traits_as_class': True, 'static_field_reference_verified': True,
            'global_uniqueness_verified': False, 'current_input_target_verified': False,
            'product_eligible': False}
        instance_catalog, instance_rows = _catalog(io, reference, reference_slot, current_traits)
        result['current_instance']['catalog'] = instance_catalog
        result['current_instance']['data_fields'] = _diagnostic_fields(
            io, instance_rows, reference, reference_slot, native_minimum)
        result['state'] = 'current_named_static_instance_reference'
        return finish('direct_static_field_read_not_getter_execution_or_input_delivery')
    if getter['storage_kind'] not in (12, 14):
        raise ValueError('focus_static_instance_storage_unverified')
    index = getter['offset_or_index']
    table = io.q(descriptor + 0xb8, descriptor_slot, descriptor, 0xf0)
    _ptr(table, 'static_method_table')
    backlink, values, count = struct.unpack('<3Q', io.read(table, 24, descriptor + 0xb8, table, 24))
    if backlink != descriptor or not 0 <= index < count <= 2048:
        raise ValueError('focus_static_method_table_bounds_or_backlink')
    _ptr(values, 'static_method_values')
    method_address = values + 32 * index
    raw = io.read(method_address, 32, table + 8, values, count * 32)
    flags = struct.unpack_from('<I', raw)[0]
    method_id, unused_upper, declaring = struct.unpack_from('<IIQ', raw, 16)
    # 0x379ac0 builds Value kind 6 with method ID dword and table owner at +24.
    # The unused upper dword is recorded, not assigned a guessed sentinel.
    if flags != 6 or declaring != descriptor:
        raise ValueError('focus_static_getter_method_declaration_mismatch')
    if (io.q(declaring, method_address + 24, declaring, 0xf0) != module_base + VT_CLASS_TRAITS or
            io.q(declaring + 0xe8, method_address + 24, declaring, 0xf0) != abc_file):
        raise ValueError('focus_static_getter_declaring_file_mismatch')
    original = OriginalABC(io.read, build_id=build_id, module_base=module_base,
        abc_file=abc_file, file_owner_slot=declaring + 0xe8, max_reads=1000, max_seconds=max_seconds)
    body = original.method(method_id, max_code_bytes=4096)
    symbols = read_input_instruction_symbols(original, body)
    result['instance_getter'] = {'binding': getter, 'qname': instance_name,
        'value_address': hex(method_address), 'value_hex': raw.hex(), 'method_id': method_id,
        'unused_upper_dword': unused_upper, 'declaring_traits': hex(declaring),
        'abc_file': hex(abc_file), 'abc_file_owner_slot': hex(declaring + 0xe8),
        'original_body': body, 'instruction_symbols': symbols, 'original_abc': original.evidence(),
        'execution_verified': False, 'return_storage_verified': False}
    data_rows = [row for row in own_rows if 1 <= row['storage_kind'] <= 10]
    if len(data_rows) > 32:
        raise ValueError('focus_static_data_field_count_exceeded')
    result['static_data_fields'] = [_field(io, row, cls, cls_slot, 0x50) for row in data_rows]
    result['state'] = 'current_class_and_static_getter_metadata'
    return finish('getter_return_storage_not_yet_proven')
