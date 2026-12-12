"""Read selected current Display-object original methods, never execute them.

Selectors contain only a name, namespace kind/URI and storage kind. Current
method IDs, rows, owners and files come from read_current_object_methods in the
same caller packet. This reader rechecks the actual item, complete container
ancestry, selected row/name/namespace, current MethodTable Value and its real
ancestor declaring file before reading serialized ABC. It accepts methods (11)
and the exact current getter index (12 or getter/setter 14). The current build's
read consumer 0x36e1b0 maps both 12 and 14 to 0x36e402 and uses the unchanged
metadata index. Its write consumer maps 14 to 0x36f25e, which adds one. This
reader never reads that adjacent setter Value or calls either accessor.

Current-build native-origin fileless rows may have an ancestor kind6 script
dispatch, as documented in current_object_methods.FILELESS_DISPATCH_EVIDENCE.
Nonzero file disagreement is rejected. A private QName can name an override
declared by another current ancestor; the dispatch source is not guessed from
the namespace's text. Same-text namespace aliases and duplicate selectors are
ambiguous, not interchangeable identities.

The result establishes bytecode/name evidence, not final getproperty lookup,
actual invocation, effective availability or expansion. All added dependencies
are reread, but the caller must still finish its uncached whole-packet recheck,
native end and current coordinator validation. No I/O, process or VM is used.
"""
from __future__ import annotations

import struct

from native.abc_original_body import BUILD_ID, OriginalABC, OriginalABCError
from native.abc_input_instructions import read_input_instruction_symbols
from native.as3_catalog import qualified_class_name
from native.current_object_methods import _containers, _number, FILELESS_DISPATCH_EVIDENCE
from native.focus_manager_domain import DomainReader, _ptr

SELECTOR_KEYS = {'name', 'namespace_kind_low4', 'namespace_uri', 'storage_kind'}
GETTER_STORAGE_EVIDENCE = {
    'build_id': BUILD_ID,
    'read_consumer_rva': '0x0036e1b0', 'read_jump_table_rva': '0x0036e71c',
    'read_kind_12_target_rva': '0x0036e402', 'read_kind_14_target_rva': '0x0036e402',
    'read_index_scale_rva': '0x0036e40b', 'getter_index_delta': 0,
    'write_jump_table_rva': '0x0036f6ec', 'write_kind_14_target_rva': '0x0036f25e',
    'write_index_increment_rva': '0x0036f267', 'setter_index_delta_static': 1,
    'scope': 'current_build_accessor_table_index_selection_only',
    'property_lookup_verified': False, 'accessor_executed': False,
}


def _selectors(value):
    if not isinstance(value, (list, tuple)) or not 1 <= len(value) <= 4:
        raise ValueError('object_original_selector_count_invalid')
    result, seen = [], set()
    for row in value:
        if not isinstance(row, dict) or set(row) != SELECTOR_KEYS:
            raise ValueError('object_original_named_selector_required')
        name, uri, kind, storage = (row[k] for k in
            ('name', 'namespace_uri', 'namespace_kind_low4', 'storage_kind'))
        if (not isinstance(name, str) or not 1 <= len(name) <= 256 or '\0' in name or
                not isinstance(uri, str) or len(uri) > 256 or '\0' in uri or
                type(kind) is not int or not 0 <= kind <= 15 or
                type(storage) is not int or storage not in (11, 12, 14)):
            raise ValueError('object_original_selector_or_accessor_unsupported')
        key = name, kind, uri, storage
        if key in seen:
            raise ValueError('object_original_duplicate_selector')
        seen.add(key); result.append(dict(row))
    return result


def _current_item(view, metadata):
    item = metadata['item']
    s, slot, traits, d = (_number(item[k]) for k in ('as3', 'owner_slot', 'traits', 'display'))
    for a, label in ((s, 'instance'), (slot, 'owner_slot'), (traits, 'traits'), (d, 'display')):
        _ptr(a, label)
    if view.q(s, slot, s, 0x90) - view.base not in (0x04e15b00, 0x04e15998):
        raise ValueError('object_original_instance_type_unsupported')
    if view.q(s + 0x28, slot, s, 0x90) != traits or view.q(s + 0x88, slot, s, 0x90) != d:
        raise ValueError('object_original_current_item_changed')
    view.typed(traits, s + 0x28, 0xf0, 'instance_traits')
    if view.q(d, s + 0x88, d, 0xe8) != view.base + 0x04def008:
        raise ValueError('object_original_native_display_type_unsupported')
    index = view.read(d + 0x6d, 1, s + 0x88, d, 0xe8)[0]
    if not index or index * 4 + 32 > 0x500:
        raise ValueError('object_original_bridge_index_invalid')
    vt, weak, strong, backlink = struct.unpack('<4Q', view.read(d + index * 4, 32, s + 0x88, d, 0x500))
    if vt != view.base + 0x04df30e0 or backlink != d or (strong or weak) != s:
        raise ValueError('object_original_current_bridge_mismatch')
    current_class = qualified_class_name(view.read, build_id=BUILD_ID, module_base=view.base,
                                         traits=traits, traits_owner_slot=s + 0x28)
    if current_class['qualified_name'] != metadata['class']['qualified_name']:
        raise ValueError('object_original_current_class_changed')
    chain = _containers(view, traits, s)
    expected = metadata['catalog']['containers']
    if len(chain) != len(expected):
        raise ValueError('object_original_container_chain_changed')
    for actual, prior in zip(chain, expected):
        for a, b in (('address', 'address'), ('base_index', 'base_index'), ('parent', 'parent_container'),
                     ('rows', 'slot_array'), ('count', 'own_count')):
            if actual[a] != _number(prior[b]):
                raise ValueError('object_original_container_chain_changed')
    table = _ptr(view.q(traits + 0xb8, s + 0x28, traits, 0xf0), 'method_table')
    back, values, count = struct.unpack('<3Q', view.read(table, 24, traits + 0xb8, table, 24))
    prior = metadata['method_table']
    if (back != traits or not 1 <= count <= 2048 or table != _number(prior['address']) or
            values != _number(prior['values']) or count != prior['count']):
        raise ValueError('object_original_current_method_table_changed')
    _ptr(values, 'method_values')
    return s, traits, chain, table, values, count, current_class


def _selected_method(view, metadata, selector, state):
    s, traits, chain, table, values, count, _ = state
    matches = [m for m in metadata['methods'] if
        m['qname']['name'] == selector['name'] and
        m['qname']['namespace_kind_low4'] == selector['namespace_kind_low4'] and
        m['qname']['namespace_uri'] == selector['namespace_uri'] and
        m['binding']['storage_kind'] == selector['storage_kind']]
    if len(matches) != 1:
        raise ValueError('object_original_exact_current_qname_not_unique:' + selector['name'])
    method = matches[0]
    if (method['state'] != 'current_abc_method_id_metadata' or
            method['declaring_relationship_verified'] is not True):
        raise ValueError('object_original_current_script_method_required')
    containers = {c['address']: c for c in chain}
    container = _number(method['slot_container'])
    if container not in containers or hex(container) not in metadata['selected_method_containers']:
        raise ValueError('object_original_method_not_in_current_selected_container')
    c, binding = containers[container], method['binding']
    row = _number(binding['row_address'])
    relative = (row - c['rows']) // 64
    if (row < c['rows'] or (row - c['rows']) % 64 or not 0 <= relative < c['count'] or
            relative != binding['relative_index'] or c['base_index'] + relative != binding['index']):
        raise ValueError('object_original_selected_row_outside_current_container')
    raw = view.read(row, 64, container + 16, c['rows'], c['count'] * 64)
    if raw.hex() != binding['raw_hex']:
        raise ValueError('object_original_current_row_changed')
    name_node, = struct.unpack_from('<Q', raw)
    flags, index = struct.unpack_from('<2I', raw, 16)
    namespace, = struct.unpack_from('<Q', raw, 24)
    row_file, = struct.unpack_from('<Q', raw, 40)
    if (((flags >> 6) & 31) != selector['storage_kind'] or index != method['metadata_index'] or
            index != binding['offset_or_index'] or not 0 <= index < count or
            name_node != _number(binding['name_node']) or namespace != _number(binding['namespace_pointer']) or
            row_file != _number(method['row_abc_file'])):
        raise ValueError('object_original_row_representation_mismatch')
    name = view.string(name_node, row, expected=selector['name'])
    ns = view.namespace(namespace, row + 24)
    if (ns['address'] != method['qname']['namespace_address'] or
            ns['kind_low4'] != selector['namespace_kind_low4'] or ns['uri']['text'] != selector['namespace_uri']):
        raise ValueError('object_original_current_namespace_identity_mismatch')
    address = values + 32 * index
    value = view.read(address, 32, table + 8, values, count * 32)
    method_id, unused, declaring = struct.unpack_from('<IIQ', value, 16)
    if (value.hex() != method['metadata_index_value_hex'] or
            address != _number(method['metadata_index_value_address']) or
            struct.unpack_from('<I', value)[0] != 6 or method_id != method['method_id'] or
            declaring != _number(method['declaring_traits'])):
        raise ValueError('object_original_current_dispatch_changed')
    if declaring + 0x28 not in containers:
        raise ValueError('object_original_declaring_traits_not_current_ancestor')
    declaring_owner = address + 24
    view.typed(declaring, declaring_owner, 0xf0, 'instance_traits')
    declaring_class = qualified_class_name(view.read, build_id=BUILD_ID, module_base=view.base,
                                           traits=declaring, traits_owner_slot=declaring_owner)
    prior = method['declaration']
    if declaring_class['qualified_name'] != prior['class']['qualified_name']:
        raise ValueError('object_original_declaring_class_changed')
    glob = _ptr(view.q(declaring + 0xe8, declaring_owner, declaring, 0xf0), 'declaring_global')
    view.typed(glob, declaring + 0xe8, 0x30, 'class')
    gt = _ptr(view.q(glob + 0x28, declaring + 0xe8, glob, 0x30), 'declaring_global_traits')
    view.typed(gt, glob + 0x28, 0x108, 'class_object_traits')
    file_slot = gt + 0x100
    file = _ptr(view.q(file_slot, glob + 0x28, gt, 0x108), 'declaring_file')
    view.typed(file, file_slot, 0x148, 'file')
    if (glob != _number(prior['global_object']) or gt != _number(prior['global_traits']) or
            file != _number(prior['abc_file']) or file_slot != _number(prior['abc_file_owner_slot']) or
            row_file and row_file != file):
        raise ValueError('object_original_current_declaring_file_mismatch')
    relation = 'matching_nonzero_abc_file' if row_file else 'fileless_row_current_ancestor_kind6_dispatch'
    if method['row_dispatch_relationship'] != relation:
        raise ValueError('object_original_row_dispatch_relationship_mismatch')
    return {'selector': dict(selector), 'qname': dict(method['qname']), 'binding': dict(binding),
        'name': name, 'namespace': ns, 'metadata_index': index, 'method_id': method_id,
        'current_value_address': hex(address), 'current_value_hex': value.hex(),
        'row_abc_file': hex(row_file), 'row_dispatch_relationship': relation,
        'fileless_dispatch_evidence': dict(FILELESS_DISPATCH_EVIDENCE) if not row_file else None,
        'declaration': {'traits': hex(declaring), 'owner_slot': hex(declaring_owner), 'class': declaring_class,
            'global_object': hex(glob), 'global_traits': hex(gt), 'abc_file': hex(file),
            'abc_file_owner_slot': hex(file_slot)},
        'accessor_side': 'current_getter_metadata_index' if selector['storage_kind'] in (12, 14) else 'method',
        'getter_index_evidence': dict(GETTER_STORAGE_EVIDENCE) if selector['storage_kind'] in (12, 14) else None,
        'adjacent_setter_resolved': False, 'adjacent_setter_value_read': False,
        'current_row_and_dispatch_rechecked': True}


def read_current_object_original_abc(read, *, build_id, module_base, metadata, selectors,
                                     max_reads=2000, max_seconds=3, max_code_bytes=4096):
    """Return up to four exact current method/getter bodies as pending research."""
    selected = _selectors(selectors)
    if (build_id != BUILD_ID or not isinstance(metadata, dict) or
            metadata.get('build_id') != build_id or metadata.get('kind') != 'current_display_object_method_metadata' or
            metadata.get('source') != 'native_research' or metadata.get('product_eligible') is not False or
            metadata.get('full_slot_ancestry_verified') is not True or
            metadata.get('display_bridge_roundtrip_verified') is not True or
            metadata.get('all_callback_dependencies_rechecked') is not True or
            not isinstance(metadata.get('methods'), list) or not metadata['methods'] or
            type(max_code_bytes) is not int or not 1 <= max_code_bytes <= 4096):
        raise ValueError('object_original_current_metadata_or_bounds_required')
    view = DomainReader(read, module_base, max_reads, max_seconds)
    views, result = {}, []
    try:
        state = _current_item(view, metadata)
        for selector in selected:
            method = _selected_method(view, metadata, selector, state)
            dec = method['declaration']
            key = _number(dec['abc_file']), _number(dec['abc_file_owner_slot'])
            if key not in views:
                views[key] = OriginalABC(view.read, build_id=build_id, module_base=module_base,
                    abc_file=key[0], file_owner_slot=key[1], max_reads=max_reads, max_seconds=max_seconds)
            original = views[key]
            body = original.method(method['method_id'], max_code_bytes=max_code_bytes)
            try:
                symbols = read_input_instruction_symbols(original, body)
                state_name = 'original_instructions_and_current_names'
            except OriginalABCError as error:
                if not str(error).startswith(('input_opcode_unsupported:', 'input_instruction_limit_exceeded',
                                             'input_symbol_limit_exceeded')):
                    raise
                symbols = {'state': 'unsupported', 'reason': str(error), 'execution_verified': False,
                           'property_lookup_verified': False}
                state_name = 'original_body_only_symbols_unsupported'
            result.append({**method, 'state': state_name, 'original_body': body, 'instruction_symbols': symbols,
                           'executed': False, 'behavior_semantics_verified': False})
        files = [original.evidence() for original in views.values()]
        view.finish()
    except (KeyError, TypeError, AttributeError, struct.error) as error:
        raise ValueError('object_original_metadata_shape_invalid') from error
    return {'schema': 1, 'kind': 'current_display_object_original_abc_research', 'build_id': build_id,
        'source': 'native_research', 'state': 'pending_caller_packet_validation',
        'item': dict(metadata['item']), 'class': state[-1], 'selectors': selected,
        'methods': result, 'original_files': files, 'read_count': view.count,
        'selected_current_metadata_rechecked': True, 'all_callback_dependencies_rechecked': True,
        'numeric_method_ids_supplied_by_caller': False, 'named_heap_address_input': False,
        'effective_availability': None, 'expanded': None, 'actual_invocation_verified': False,
        'behavior_semantics_verified': False, 'property_lookup_verified': False,
        'caller_uncached_recheck_required': True, 'caller_current_owner_recheck_required': True,
        'caller_native_end_required': True, 'caller_coordinator_recheck_required': True,
        'product_eligible': False, 'global_focus_verified': False, 'modal_order_verified': False,
        'atomic_snapshot': False, 'aba_excluded': False, 'object_lifetime': 'unproven'}
