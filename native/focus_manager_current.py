"""Current Movie/domain FocusManager reference and original ABC diagnostics.

No VM execution or process APIs. The existing static reader is composed, never
fed a prior result. Method Value producer 0x379ac0 stores kind6, method ID at
+16, declaring Traits at +24; current IT+e8/global+28/GT+100 supplies its file.
Reference kind3 is the direct tagged field consumed by 0x36e7ed/0x3d54a0.
Only tag0 and the existing verified display bridge layouts are followed.

The caller must validate the entire current owner/callback chain, uncached
dependencies, native packet end and coordinator. This does not identify the
game's actual input Resource, global singleton, modal priority or lifetime.
"""
from __future__ import annotations

import math
import struct
import time

from native.abc_original_body import OriginalABC, OriginalABCError
from native.abc_input_instructions import read_input_instruction_symbols
from native.as3_catalog import BUILD_ID
from native.current_menu_probe import Limits
from native.focus_manager_domain import DomainReader, _ptr
from native.focus_manager_static import read_focus_manager_static, number
from native.menu_discovery import DiscoveryPacket

METHODS = ('getFocus', 'setFocus', 'bubbleInputThroughFocusChain')


class CurrentReader(DomainReader):
    """A single outer budget/byte history covers all composed readers."""

    def __init__(self, read, base, maximum, seconds):
        if type(maximum) is not int or not 1 <= maximum <= 6000:
            raise ValueError('focus_current_read_limit_invalid')
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0 < seconds <= 6:
            raise ValueError('focus_current_time_limit_invalid')
        super().__init__(read, base, min(maximum, 2000), min(seconds, 3))
        self.maximum, self.seconds = maximum, seconds
        self.limits = Limits(max_requests=6000, max_seconds=6, max_depth=32, max_children=256)


def _own_row(instance, name):
    catalog = instance['catalog']
    matches = [(container, row) for container in catalog['containers']
               for row in container['slots'] if row.get('name') == name]
    if len(matches) != 1:
        raise ValueError('focus_current_binding_missing_or_ambiguous:' + name)
    container, row = matches[0]
    if number(container['address']) != number(instance['instance_traits']) + 0x28:
        raise ValueError('focus_current_binding_not_owned_by_current_class:' + name)
    return row


def _method(io, instance, row, file, public_ns):
    """Use the current metadata index; never a fixed method ID or body offset."""
    name, kind, index = row['name'], row['storage_kind'], row['offset_or_index']
    if kind not in (11, 12, 14):
        raise ValueError('focus_current_method_storage_unverified:' + name)
    ns = io.namespace(number(row['namespace_pointer']), number(row['row_address']) + 24)
    if (ns['kind_low4'] != 0 or ns['uri']['node'] != public_ns['uri']['node'] or
            ns['uri']['text'] != ''):
        raise ValueError('focus_current_method_not_current_public_qname:' + name)
    row_file = struct.unpack_from('<Q', bytes.fromhex(row['raw_hex']), 40)[0]
    if row_file != file:
        raise ValueError('focus_current_method_row_file_mismatch:' + name)
    traits, s = number(instance['instance_traits']), number(instance['address'])
    table = _ptr(io.q(traits + 0xb8, s + 0x28, traits, 0xf0), 'current_method_table')
    backlink, values, count = struct.unpack('<3Q', io.read(table, 24, traits + 0xb8, table, 24))
    if backlink != traits or type(index) is not int or not 0 <= index < count <= 2048:
        raise ValueError('focus_current_method_table_bounds_or_backlink')
    _ptr(values, 'current_method_values')
    address = values + index * 32
    raw = io.read(address, 32, table + 8, values, count * 32)
    flags = struct.unpack_from('<I', raw)[0]
    method_id, upper, declaring = struct.unpack_from('<IIQ', raw, 16)
    if flags != 6 or declaring != traits:
        raise ValueError('focus_current_method_value_or_declaration_unverified:' + name)
    io.typed(declaring, address + 24, 0xf0, 'instance_traits')
    global_object = _ptr(io.q(declaring + 0xe8, address + 24, declaring, 0xf0), 'current_method_global')
    io.typed(global_object, declaring + 0xe8, 0x30, 'class')
    gt = _ptr(io.q(global_object + 0x28, declaring + 0xe8, global_object, 0x30), 'current_global_traits')
    io.typed(gt, global_object + 0x28, 0x108, 'class_object_traits')
    current_file = io.q(gt + 0x100, global_object + 0x28, gt, 0x108)
    if current_file != file:
        raise ValueError('focus_current_method_declaring_file_mismatch:' + name)
    original = OriginalABC(io.read, build_id=BUILD_ID, module_base=io.base,
        abc_file=file, file_owner_slot=gt + 0x100, max_reads=1500, max_seconds=min(io.seconds, 3))
    body = original.method(method_id, max_code_bytes=4096)
    try:
        symbols = read_input_instruction_symbols(original, body)
        symbol_state = 'original_instructions_and_current_names'
    except OriginalABCError as error:
        # An unsupported byte instruction is not permission to guess its effect.
        # Preserve only the already verified original body. Read/owner failures,
        # malformed operands or inconsistent metadata still abort the packet.
        if not str(error).startswith(('input_opcode_unsupported:',
                'input_instruction_limit_exceeded', 'input_symbol_limit_exceeded')):
            raise
        symbols = {'state': 'unsupported', 'reason': str(error), 'execution_verified': False,
                   'property_lookup_verified': False, 'product_eligible': False}
        symbol_state = 'original_body_only_symbols_unsupported'
    return {'binding': row, 'namespace': ns, 'state': symbol_state,
        'method_index': index, 'method_id': method_id, 'value_address': hex(address),
        'value_hex': raw.hex(), 'unused_upper_dword': upper, 'declaring_traits': hex(declaring),
        'global_object': hex(global_object), 'global_traits': hex(gt),
        'abc_file': hex(file), 'abc_file_owner_slot': hex(gt + 0x100),
        'original_body': body, 'instruction_symbols': symbols, 'original_abc': original.evidence(),
        'executed': False, 'return_value_verified': False, 'input_delivery_verified': False}


def read_focus_manager_current(read, *, build_id, module_base, abc_file, file_owner_slot,
                               method, root, root_owner_slot, root_class,
                               max_reads=6000, max_seconds=6.0, _focus_type_fields_only=False):
    """Fresh static instance -> current named ref -> typed display/root relation.

    The root must come from the same caller packet's current Activity chain.
    Even a completed result is research-only pending all caller final checks.
    """
    if build_id != BUILD_ID:
        raise ValueError('focus_current_unsupported_build')
    _ptr(root, 'current_root')
    _ptr(root_owner_slot, 'current_root_owner_slot')
    if not isinstance(root_class, str) or not 1 <= len(root_class) <= 256 or '\0' in root_class:
        raise ValueError('focus_current_root_class_invalid')
    io = CurrentReader(read, module_base, max_reads, max_seconds)
    static = read_focus_manager_static(io.read, build_id=build_id, module_base=module_base,
        abc_file=abc_file, file_owner_slot=file_owner_slot, method=method,
        max_seconds=min(max_seconds, 3), _focus_type_fields_only=_focus_type_fields_only)
    result = {'schema': 1, 'kind': 'focus_manager_current_reference_research',
        'build_id': build_id, 'focus_manager_static': static, 'state': 'unknown',
        'current_focus': None, 'methods': {}, 'global_uniqueness_verified': False,
        'current_input_target_verified': False, 'input_delivery_verified': False,
        'global_focus_verified': False, 'active_view_verified': False, 'modal_order_verified': False,
        'product_eligible': False, 'atomic_snapshot': False, 'aba_excluded': False,
        'object_lifetime': 'unproven', 'caller_current_method_binding_required': True,
        'caller_uncached_recheck_required': True, 'caller_packet_end_required': True}

    def finish(reason):
        io.finish()
        result.update(reason=reason, all_dependencies_rechecked=True,
            read_count=io.count, elapsed_seconds=time.monotonic() - io.started)
        return result

    instance = static.get('current_instance')
    if static['state'] != 'current_named_static_instance_reference' or not instance:
        return finish('current_static_instance_not_materialized')
    public_ns = static['instance_binding']['qname']['namespace']
    for name in METHODS:
        row = _own_row(instance, name)
        if row['storage_kind'] != 11:
            raise ValueError('focus_current_expected_method_not_method:' + name)
        result['methods'][name] = _method(io, instance, row, abc_file, public_ns)
    optional = [row for container in instance['catalog']['containers']
                for row in container['slots'] if row.get('name') == 'currentFocus']
    if optional:
        row = _own_row(instance, 'currentFocus')
        if row['storage_kind'] not in (12, 14):
            raise ValueError('focus_current_currentFocus_not_getter')
        result['methods']['currentFocus'] = _method(io, instance, row, abc_file, public_ns)
    else:
        result['methods']['currentFocus'] = {'state': 'absent_in_complete_current_catalog',
            'executed': False, 'return_value_verified': False}

    row = _own_row(instance, '_currentFocus')
    if (row['storage_kind'] != 3 or
            struct.unpack_from('<Q', bytes.fromhex(row['raw_hex']), 40)[0] != abc_file):
        raise ValueError('focus_current_reference_storage_or_file_unverified')
    fields = [item for item in instance['data_fields'] if item.get('name') == '_currentFocus']
    if len(fields) != 1 or fields[0]['binding'] != row:
        raise ValueError('focus_current_reference_binding_changed')
    field = fields[0]
    s, owner = number(instance['address']), number(instance['owner_slot'])
    slot = number(field['address'])
    raw = io.read(slot, 8, owner, s, 4096)
    if raw.hex() != field['raw_hex']:
        raise ValueError('focus_current_reference_changed')
    target = struct.unpack('<Q', raw)[0]
    result['reference'] = {'binding': row, 'address': hex(slot), 'owner': hex(s),
        'owner_slot': hex(owner), 'raw_hex': raw.hex(), 'tag_low2': target & 3,
        'declared_type_raw': hex(struct.unpack_from('<Q', bytes.fromhex(row['raw_hex']), 32)[0]),
        'storage_consumer_rvas': ['0x36e7ed', '0x3d54a0'], 'declared_target_type_interpreted': False}
    if not target:
        result['state'] = 'current_focus_null'
        return finish('named_current_focus_is_null_no_last_focus_fallback')
    _ptr(target, 'current_focus_strong_reference')
    packet = DiscoveryPacket(io, module_base)
    root_item = packet.from_display(root, root_owner_slot, wanted_class=root_class)
    focus = packet.instance(target, slot)
    packet.class_name(focus)
    ancestry = packet.ascend(focus['display'], root)
    # Each edge above verifies current parent child-array membership as well as
    # the backlink; the independently read root must have the same identity.
    if any(packet.nodes[root][key] != ancestry[-1][key]
           for key in ('address', 'parent', 'vtable_rva', 'own_visible', 'bridge_index')):
        raise ValueError('focus_current_root_ancestry_disagrees')
    result['current_focus'] = {**packet.describe(focus),
        'instance_vtable_rva': hex(focus['instance_vtable_rva']),
        'source': 'current_named_FocusManager_reference', 'strong_reference_verified': True,
        'display_bridge_roundtrip_verified': True, 'same_current_root_membership_verified': True,
        'root': packet.describe(root_item),
        'parent_path': [{key: (hex(value) if key in ('address', 'owner_slot', 'parent', 'vtable_rva')
                               else value) for key, value in node.items()} for node in ancestry],
        'visible_within_snapshot': True, 'visible_in_game': None,
        'focus_method_return_verified': False, 'global_focus_verified': False,
        'current_input_target_verified': False, 'product_eligible': False}
    result['state'] = 'current_named_reference_with_display_root_membership'
    return finish('named_reference_and_original_methods_not_runtime_delivery_or_global_focus')
