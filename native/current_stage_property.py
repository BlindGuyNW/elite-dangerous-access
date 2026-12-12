"""Current VMenu stage-getter metadata, using caller-owned packet reads only.

This identifies a native getter; it does not read its returned Stage, execute
it, implement AS3 property lookup, or infer expanded/global/modal/lifetime state.
The current image's descriptor 04e0d680 names stage and points to thunk 0048fc10.
That thunk uses the pointer and signed adjustment at module 05f1abb0/+8.  The
175-byte thunk is verified against this build, including its chained ranges.
The mutable target slot is evidence to disassemble next, not an allowlisted
semantic implementation. Unsupported representations raise ValueError.

The caller must supply its current same-packet VMenu Display item and finish
uncached owner/dependency rechecks, native packet end, and coordinator checks.
Neither this module nor its tests open a process or invoke a game function.
"""
from __future__ import annotations

import hashlib
import struct
from types import SimpleNamespace

from native.as3_catalog import BUILD_ID, catalog_slots, qualified_class_name
from native.current_object_methods import _containers, _number, IMAGE_SIZE
from native.focus_manager_domain import DomainReader, _ptr

STAGE_DESCRIPTOR_RVA = 0x04e0d680
STAGE_THUNK_RVA = 0x0048fc10
STAGE_TARGET_SLOT_RVA = 0x05f1abb0
STAGE_NAME_RVA = 0x04e1399c
STAGE_TYPE_RVA = 0x05e70178
THUNK_SIZE = 175
THUNK_SHA256 = '5fce74733c4dc2bd8d721a80420a0cd04aa5cd8b70877ae6da4f713b517530d4'
NATIVE_GATES = (
    (0x00471940, 250, 'be971f1511161a56ec1bac886ea7c842e159321d75dc90e14005b671b6a412a7'),
    (0x003a83b0, 237, '62cf0c356a60871628e310d5a324b32795afdcea1882c7ed848bd2015373e1c1'),
    (0x003a8390, 16, hashlib.sha256(bytes.fromhex('488b4118488b4020488b8098010000c3')).hexdigest()),
)


def _current_parent_diagnostics(view, module, base, item, chain, target, adjustment):
    """Reuse current Resource chain and container-membership checks, no tree scan.

    Only the already-rooted/open diagnostic case is supported. A detached
    VMenu is rejected here, never relabelled as expanded=false. The Stage
    bridge's native type/dispatch return semantics remain raw until examined.
    """
    from native.registered_ui import RegisteredResourceChain
    from native.help_menu_probe import HelpPacket
    if not isinstance(chain, dict) or target != base + 0x00471940 or adjustment != 0:
        raise ValueError('stage_property_chain_or_native_target_unsupported')
    adapter = SimpleNamespace(read=view.read, limits=SimpleNamespace(max_depth=32, max_nodes=64, max_children=256))
    try:
        current = RegisteredResourceChain(adapter, base, []).chain(
            _number(chain['resource']), _number(chain['resource_owner_slot']), _number(chain['manager']))
    except (KeyError, TypeError):
        raise ValueError('stage_property_current_registered_chain_required') from None
    if any(chain.get(key) != value for key, value in current.items()):
        raise ValueError('stage_property_registered_chain_changed')
    root, stage, script = (_number(current[key]) for key in ('root', 'stage', 'script_root'))
    graph = HelpPacket(None, adapter, base)
    d, s = _number(item['display']), _number(item['as3'])
    graph.display(d, s + 0x88, expected_type=0x04def008)
    graph.display(root, _number(current['root_owner_slot']), expected_type=0x04def008)
    path = graph.ascend(d, root)
    if path[-1]['parent'] != stage:
        raise ValueError('stage_property_root_stage_parent_changed')
    nodes = []
    for node in path + [{'address': stage, 'owner_slot': script + 0x198, 'vtable_rva': 0x04df3478}]:
        address, owner_slot = node['address'], node['owner_slot']
        expected_vt = 0x04df3478 if address == stage else 0x04def008
        if view.q(address, owner_slot, address, 0x118) != base + expected_vt:
            raise ValueError('stage_property_parent_native_type_changed')
        script_link = view.q(address + 0x20, owner_slot, address, 0x118)
        parent = view.q(address + 0x38, owner_slot, address, 0x118)
        flags = view.read(address + 0x6a, 4, owner_slot, address, 0x118)
        if script_link != script or (address == stage and parent != 0):
            raise ValueError('stage_property_parent_script_or_terminal_link_changed')
        bridge_index = flags[3]
        interface = address + bridge_index * 4
        # For Stage this is still the current byte-selected interface. Unknown
        # type/backlink is reported as raw diagnostics, not accepted semantics.
        bridge = view.read(interface, 32, owner_slot, address, 0x500)
        vtable, weak, strong, backlink = struct.unpack('<4Q', bridge)
        if not base <= vtable <= base + IMAGE_SIZE - 0xb8 or vtable & 7:
            raise ValueError('stage_property_parent_bridge_outside_image')
        known = vtable == base + 0x04df30e0
        if address != stage and (not bridge_index or not known or backlink != address):
            raise ValueError('stage_property_parent_bridge_type_or_backlink_changed')
        slots = {}
        for offset in (8, 0x28, 0xb0):
            raw = module(vtable - base + offset, 8)
            function, = struct.unpack('<Q', raw)
            if not base <= function < base + IMAGE_SIZE:
                raise ValueError('stage_property_bridge_dispatch_outside_image')
            if known and function - base != {8: 0x003da730, 0x28: 0x003da670, 0xb0: 0x001f75f0}[offset]:
                raise ValueError('stage_property_known_bridge_dispatch_changed')
            slots[hex(offset)] = {'raw_hex': raw.hex(), 'target_rva': hex(function - base)}
        nodes.append({'display': hex(address), 'owner_slot': hex(owner_slot),
            'vtable_rva': hex(expected_vt), 'script_root_link': hex(script_link), 'parent': hex(parent),
            'flags_6a_to_6d_hex': flags.hex(), 'flags_word_6a': int.from_bytes(flags[:2], 'little'),
            'bit7_6a_raw': bool(flags[0] & 0x80), 'bridge_index': bridge_index,
            'bridge': hex(interface), 'bridge_raw_hex': bridge.hex(), 'bridge_vtable_rva': hex(vtable - base),
            'bridge_known_movieclip_type': known, 'bridge_backlink_matches_display': backlink == address,
            'as3_weak_raw': hex(weak), 'as3_strong_raw': hex(strong),
            'dispatch_slots': slots, 'dispatch_return_semantics_verified': False})
    gates = []
    for rva, size, digest in NATIVE_GATES:
        raw = module(rva, size)
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError('stage_property_native_gate_code_changed')
        gates.append({'rva': hex(rva), 'size': size, 'raw_hex': raw.hex(), 'sha256': digest})
    return {'registered_chain_revalidated': current, 'current_container_parent_membership_verified': True,
        'root_stage_backlink_verified': True, 'native_parent_path': nodes,
        'native_gate_code': gates, 'scope': 'current_rooted_visible_vmenu_diagnostics_only',
        'stage_bridge_type_semantics_verified': False, 'lazy_as3_creation_called': False,
        'native_stage_return_value': None, 'expanded': None, 'product_eligible': False}


def read_current_stage_property(io, *, build_id, module_base, item, chain=None):
    """Return pending native-getter diagnostics for an exact current VMenu.

    ``io`` exposes read(address,size,owner_slot,owner,span) and
    module_read(rva,size) for the same validated main-image packet. Limits are
    2000 total helper reads, three seconds, 16 containers/1024 slots, 2048 table
    Values. With a same-packet ``chain`` it also revalidates the registered
    Resource/Movie chain, parent membership to the current root, and raw Stage
    bridge/dispatch gates. All helper dependencies are reread; caller end remains necessary.
    """
    if build_id != BUILD_ID or not isinstance(item, dict):
        raise ValueError('stage_property_build_or_item_unsupported')
    if not callable(getattr(io, 'read', None)) or not callable(getattr(io, 'module_read', None)):
        raise ValueError('stage_property_same_packet_readers_required')
    view = DomainReader(io.read, module_base, 2000, 3)
    try:
        s, slot, traits, d = (_number(item[key]) for key in ('as3', 'owner_slot', 'traits', 'display'))
    except (KeyError, TypeError, ValueError):
        raise ValueError('stage_property_current_item_invalid') from None
    for address, label in ((s, 'instance'), (slot, 'owner_slot'), (traits, 'traits'), (d, 'display')):
        _ptr(address, label)
    if view.q(s, slot, s, 0x90) - module_base not in (0x04e15b00, 0x04e15998):
        raise ValueError('stage_property_display_instance_type')
    if view.q(s + 0x28, slot, s, 0x90) != traits or view.q(s + 0x88, slot, s, 0x90) != d:
        raise ValueError('stage_property_current_item_changed')
    view.typed(traits, s + 0x28, 0xf0, 'instance_traits')
    if view.q(d, s + 0x88, d, 0xe8) != module_base + 0x04def008:
        raise ValueError('stage_property_native_display_type')
    bridge_index = view.read(d + 0x6d, 1, s + 0x88, d, 0xe8)[0]
    if not bridge_index:
        raise ValueError('stage_property_display_bridge_absent')
    vt, weak, strong, backlink = struct.unpack('<4Q', view.read(
        d + 4 * bridge_index, 32, s + 0x88, d, 0x500))
    if vt != module_base + 0x04df30e0 or (strong or weak) != s or backlink != d:
        raise ValueError('stage_property_display_bridge_mismatch')
    name = qualified_class_name(view.read, build_id=build_id, module_base=module_base,
                                traits=traits, traits_owner_slot=s + 0x28)
    if name['qualified_name'] != 'core.components::VMenu':
        raise ValueError('stage_property_exact_vmenu_required')
    slot_chain = _containers(view, traits, s)
    catalog = catalog_slots(view.read, build_id=build_id, instance=s, instance_owner_slot=slot,
        traits=traits, max_depth=16, max_slots=1024, include_methods=True, instance_span=4096)
    if [_number(row['address']) for row in catalog['containers']] != [row['address'] for row in slot_chain]:
        raise ValueError('stage_property_catalog_chain_changed')
    candidates = []
    for container in catalog['containers']:
        for row in container['slots']:
            if row['name'] != 'stage':
                continue
            namespace = view.namespace(_number(row['namespace_pointer']), _number(row['row_address']) + 24)
            if namespace['kind_low4'] == 0 and namespace['uri']['text'] == '':
                candidates.append({'binding': row, 'container': container['address'], 'namespace': namespace})
    if not candidates:
        raise ValueError('stage_property_public_getter_absent')
    bindings = set()
    for candidate in candidates:
        row = candidate['binding']
        row_file = struct.unpack_from('<Q', bytes.fromhex(row['raw_hex']), 40)[0]
        if row['storage_kind'] != 12 or row_file != 0:
            raise ValueError('stage_property_native_getter_representation_unsupported')
        bindings.add((row['offset_or_index'], candidate['namespace']['address'], row_file))
    if len(bindings) != 1:
        raise ValueError('stage_property_public_alias_ambiguous')
    index, _, _ = next(iter(bindings))
    table = _ptr(view.q(traits + 0xb8, s + 0x28, traits, 0xf0), 'method_table')
    backlink, values, count = struct.unpack('<3Q', view.read(table, 24, traits + 0xb8, table, 24))
    if backlink != traits or not 1 <= count <= 2048 or type(index) is not int or not 0 <= index < count:
        raise ValueError('stage_property_method_table_bounds_or_backlink')
    _ptr(values, 'method_values')
    raw_value = view.read(values + 32 * index, 32, table + 8, values, count * 32)
    if (struct.unpack_from('<I', raw_value)[0] != 5 or
            struct.unpack_from('<Q', raw_value, 16)[0] != module_base + STAGE_DESCRIPTOR_RVA):
        raise ValueError('stage_property_current_native_dispatch_mismatch')
    modules = {}

    def module(rva, size):
        view.deadline()
        if view.count >= view.maximum:
            raise ValueError('focus_domain_read_limit')
        view.count += 1
        raw = io.module_read(rva, size)
        view.deadline()
        if not isinstance(raw, bytes) or len(raw) != size:
            raise ValueError('stage_property_module_short_read')
        if modules.setdefault((rva, size), raw) != raw:
            raise ValueError('stage_property_module_dependency_changed')
        return raw

    descriptor = module(STAGE_DESCRIPTOR_RVA, 48)
    if struct.unpack('<6Q', descriptor) != (module_base + STAGE_THUNK_RVA,
            module_base + STAGE_TYPE_RVA, module_base + STAGE_NAME_RVA, 0, 0x10, 0):
        raise ValueError('stage_property_native_descriptor_changed')
    if module(STAGE_NAME_RVA, 6) != b'stage\0':
        raise ValueError('stage_property_native_descriptor_name_changed')
    thunk = module(STAGE_THUNK_RVA, THUNK_SIZE)
    if hashlib.sha256(thunk).hexdigest() != THUNK_SHA256:
        raise ValueError('stage_property_native_thunk_changed')
    target_raw = module(STAGE_TARGET_SLOT_RVA, 16)
    target, adjustment, trailing = struct.unpack('<QiI', target_raw)
    if not module_base <= target < module_base + IMAGE_SIZE:
        raise ValueError('stage_property_target_outside_main_image')
    parents = (_current_parent_diagnostics(view, module, module_base, item, chain, target, adjustment)
               if chain is not None else None)
    view.finish()
    for key in list(modules):
        module(*key)
    view.deadline()
    return {'schema': 1, 'kind': 'current_vmenu_stage_getter_metadata', 'build_id': build_id,
        'state': 'pending_caller_packet_validation', 'source': 'native_research',
        'item': {'as3': hex(s), 'owner_slot': hex(slot), 'traits': hex(traits), 'display': hex(d)},
        'class': name, 'display_bridge_roundtrip_verified': True,
        'full_slot_ancestry_verified': True, 'containers': [
            {key: row[key] for key in ('address', 'base_index', 'parent_container', 'slot_array',
                                      'own_count', 'raw_rows_sha256')} for row in catalog['containers']],
        'stage_aliases': candidates, 'metadata_index': index,
        'method_table': {'address': hex(table), 'values': hex(values), 'count': count,
                         'value_address': hex(values + 32 * index), 'value_hex': raw_value.hex()},
        'native_descriptor': {'rva': hex(STAGE_DESCRIPTOR_RVA), 'raw_hex': descriptor.hex()},
        'native_thunk': {'rva': hex(STAGE_THUNK_RVA), 'size': THUNK_SIZE,
                         'raw_hex': thunk.hex(), 'sha256': THUNK_SHA256},
        'target_slot': {'rva': hex(STAGE_TARGET_SLOT_RVA), 'raw_hex': target_raw.hex(),
                        'target_rva': hex(target - module_base), 'this_adjustment': adjustment,
                        'trailing_dword_raw': trailing, 'target_semantics_verified': False},
        'native_parent_diagnostics': parents,
        'module_dependencies': [{'rva': hex(rva), 'size': size, 'raw_hex': raw.hex()}
                                for (rva, size), raw in modules.items()],
        'helper_dependencies_rechecked': True, 'caller_uncached_recheck_required': True,
        'caller_current_owner_recheck_required': True, 'caller_native_end_required': True,
        'caller_coordinator_recheck_required': True, 'read_count': view.count,
        'current_stage': None, 'expanded': None, 'expanded_semantics_verified': False,
        'property_lookup_verified': False, 'function_executed': False,
        'product_eligible': False, 'global_focus_verified': False, 'modal_order_verified': False,
        'atomic_snapshot': False, 'aba_excluded': False, 'object_lifetime': 'unproven'}
