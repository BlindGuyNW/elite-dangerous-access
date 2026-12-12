"""Observe a current owned VMenu even when detached, without inferring closed.

The caller supplies current typed skin/menu items and a registered Resource
chain, all from one packet. No process, file, input, NVDA or VM is accessed.
The skin remains attached to the current root. The menu need not be attached
or visible: neither its name nor visibility is interpreted as expanded state.

Current native predicate 003a83b0 first tests bit7 of D+6a. If set, bridge+8
and bridge+b0 can take an early true return. Otherwise it follows D+38; an
initial null parent returns AL=0 at003a8483. A nonempty supported parent chain
ends in its terminal bridge+b0 dispatch. Getter00471940 takes AL=0 at00471976
to its result-pointer cleanup/null branch004719ec. This diagnostic records
the fields and current code but does not resolve the original ABC QNames or
claim the real getter's return or the dropdown's expanded value.

Limits: 1..32 parent nodes (default16), <=256 children in each inspected
container, <=1500 additional reads/3 seconds, plus the frozen method and stage
readers' own limits. Every added dependency is reread. The caller must still
perform its full uncached recheck, native packet end and coordinator check.
"""
from __future__ import annotations

import hashlib
import struct
from types import SimpleNamespace

from native.as3_catalog import BUILD_ID
from native.current_object_methods import read_current_object_methods, _number, IMAGE_SIZE
from native.current_stage_property import read_current_stage_property, NATIVE_GATES
from native.focus_manager_domain import DomainReader, _ptr
from native.help_menu_probe import HelpPacket
from native.registered_ui import RegisteredResourceChain

PRIVATE_URI = 'core.skins:AbstractComboBoxSkin'
CONTAINER, STAGE = 0x04def008, 0x04df3478
BRIDGES = {CONTAINER: (0x04df30e0, 0x001f75f0), STAGE: (0x04df3878, 0x00201130)}
LEAVES = {(0x003da730, 14): bytes.fromhex('33d2488d41384885c9480f44c2c3'),
          (0x001f75f0, 3): bytes.fromhex('32c0c3'),
          (0x00201130, 3): bytes.fromhex('b001c3')}


def read_dropdown_detached_diagnostic(io, *, build_id, module_base, chain, skin, menu,
                                      max_parent_depth=16):
    """Return raw current parent/bridge diagnostics; expanded is always None."""
    if (build_id != BUILD_ID or not all(isinstance(x, dict) for x in (chain, skin, menu))
            or not callable(getattr(io, 'read', None)) or not callable(getattr(io, 'module_read', None))):
        raise ValueError('dropdown_detached_current_items_and_readers_required')
    if type(max_parent_depth) is not int or not 1 <= max_parent_depth <= 32:
        raise ValueError('dropdown_detached_parent_limit_invalid')
    view = DomainReader(io.read, module_base, 1500, 3)
    metadata = read_current_object_methods(io.read, build_id=build_id, module_base=module_base,
        item=skin, expected_class='frontend.skins::OptionComboBoxSkin', method_container_count=3)
    candidates = []
    for group in metadata['catalog']['containers']:
        for row in group['slots']:
            if row['name'] != '_vMenu':
                continue
            namespace = view.namespace(_number(row['namespace_pointer']), _number(row['row_address']) + 24)
            if namespace['kind_low4'] == 1 and namespace['uri']['text'] == PRIVATE_URI:
                candidates.append((row, namespace))
    if len(candidates) != 1:
        raise ValueError('dropdown_detached_private_vmenu_binding_ambiguous_or_missing')
    binding, namespace = candidates[0]
    offset = binding['offset_or_index']
    if binding['storage_kind'] != 3 or type(offset) is not int or not 0x90 <= offset <= 4088:
        raise ValueError('dropdown_detached_vmenu_not_supported_reference_field')
    try:
        skin_s, skin_owner, skin_d = (_number(skin[key]) for key in ('as3', 'owner_slot', 'display'))
        menu_s, menu_d = (_number(menu[key]) for key in ('as3', 'display'))
    except (KeyError, TypeError, ValueError):
        raise ValueError('dropdown_detached_current_item_shape') from None
    menu_slot = skin_s + offset
    reference = view.q(menu_slot, skin_owner, skin_s, 4096)
    _ptr(reference, 'current_vmenu_reference')
    if reference != menu_s:
        raise ValueError('dropdown_detached_vmenu_reference_changed')
    current_menu = {**menu, 'owner_slot': hex(menu_slot)}
    stage_metadata = read_current_stage_property(io, build_id=build_id, module_base=module_base,
                                                 item=current_menu, chain=None)
    if (stage_metadata['target_slot']['target_rva'] != '0x471940' or
            stage_metadata['target_slot']['this_adjustment'] != 0):
        raise ValueError('dropdown_detached_stage_target_unsupported')
    adapter = SimpleNamespace(read=view.read, limits=SimpleNamespace(max_depth=32, max_nodes=64, max_children=256))
    try:
        current = RegisteredResourceChain(adapter, module_base, []).chain(
            _number(chain['resource']), _number(chain['resource_owner_slot']), _number(chain['manager']))
    except (KeyError, TypeError):
        raise ValueError('dropdown_detached_registered_chain_required') from None
    if any(chain.get(key) != value for key, value in current.items()):
        raise ValueError('dropdown_detached_registered_chain_changed')
    root, stage, script = (_number(current[key]) for key in ('root', 'stage', 'script_root'))
    graph = HelpPacket(None, adapter, module_base)
    graph.display(skin_d, skin_s + 0x88, expected_type=CONTAINER)
    graph.display(root, _number(current['root_owner_slot']), expected_type=CONTAINER)
    skin_path = graph.ascend(skin_d, root)
    if view.q(skin_d + 0x20, skin_s + 0x88, skin_d, 0xe8) != script:
        raise ValueError('dropdown_detached_skin_script_root_changed')
    modules = {}

    def module(rva, size):
        view.deadline()
        if view.count >= view.maximum:
            raise ValueError('dropdown_detached_read_limit')
        view.count += 1
        value = io.module_read(rva, size)
        view.deadline()
        if not isinstance(value, bytes) or len(value) != size:
            raise ValueError('dropdown_detached_short_module_read')
        if modules.setdefault((rva, size), value) != value:
            raise ValueError('dropdown_detached_module_changed')
        return value

    gates = []
    for rva, size, digest in NATIVE_GATES[:2]:
        value = module(rva, size)
        if hashlib.sha256(value).hexdigest() != digest:
            raise ValueError('dropdown_detached_native_gate_code_changed')
        gates.append({'rva': hex(rva), 'size': size, 'raw_hex': value.hex(), 'sha256': digest})
    for key, expected in LEAVES.items():
        if module(*key) != expected:
            raise ValueError('dropdown_detached_native_leaf_code_changed')
    path, seen, memberships = [], set(), []
    address, owner_slot = menu_d, menu_s + 0x88
    while True:
        _ptr(address, 'display_parent')
        if address in seen or len(path) >= max_parent_depth:
            raise ValueError('dropdown_detached_parent_cycle_or_depth')
        seen.add(address)
        vtable = view.q(address, owner_slot, address, 0x118) - module_base
        if vtable not in BRIDGES:
            raise ValueError('dropdown_detached_parent_type_unsupported')
        script_link = view.q(address + 0x20, owner_slot, address, 0x118)
        parent = view.q(address + 0x38, owner_slot, address, 0x118)
        flags = view.read(address + 0x6a, 4, owner_slot, address, 0x118)
        index = flags[3]
        if not index or index * 4 + 32 > 0x500:
            raise ValueError('dropdown_detached_bridge_index_invalid')
        bridge_address = address + index * 4
        bridge = view.read(bridge_address, 32, owner_slot, address, 0x500)
        vt, weak, strong, backlink = struct.unpack('<4Q', bridge)
        bridge_vt, boolean_target = BRIDGES[vtable]
        if vt != module_base + bridge_vt or backlink != address:
            raise ValueError('dropdown_detached_bridge_type_or_backlink_changed')
        if not module_base <= vt <= module_base + IMAGE_SIZE - 0xb8:
            raise ValueError('dropdown_detached_bridge_outside_image')
        slots = {}
        for slot_offset, expected in ((8, 0x003da730), (0xb0, boolean_target)):
            raw = module(bridge_vt + slot_offset, 8)
            if struct.unpack('<Q', raw)[0] != module_base + expected:
                raise ValueError('dropdown_detached_bridge_dispatch_changed')
            slots[hex(slot_offset)] = {'raw_hex': raw.hex(), 'target_rva': hex(expected)}
        node = {'display': hex(address), 'owner_slot': hex(owner_slot), 'vtable_rva': hex(vtable),
            'script_root_raw': hex(script_link), 'script_root_matches_current': script_link == script,
            'parent': hex(parent), 'flags_6a_to_6d_hex': flags.hex(),
            'bit7_6a_raw': bool(flags[0] & 0x80), 'own_visible_raw': bool(int.from_bytes(flags[:2], 'little') & 0x4000),
            'bridge_index': index, 'bridge': hex(bridge_address), 'bridge_raw_hex': bridge.hex(),
            'bridge_vtable_rva': hex(bridge_vt), 'as3_weak_raw': hex(weak), 'as3_strong_raw': hex(strong),
            'bridge_backlink_matches_display': True, 'dispatch_slots': slots,
            'is_current_root': address == root, 'is_current_stage': address == stage}
        if path:
            child = _number(path[-1]['display'])
            if vtable == CONTAINER:
                parent_node = graph.display(address, owner_slot, expected_type=CONTAINER)
                children = graph.children(parent_node)
                found = [(d, slot) for d, slot in children if d == child]
                if len(found) != 1:
                    raise ValueError('dropdown_detached_parent_child_membership_missing')
                child_slot = found[0][1]
                child_type = _number(path[-1]['vtable_rva'])
                if view.q(child, child_slot, child, 0x118) != module_base + child_type:
                    raise ValueError('dropdown_detached_child_owner_type_changed')
                memberships.append({'parent': hex(address), 'child': hex(child),
                    'child_owner_slot': hex(child_slot), 'kind': 'current_container_child_array',
                    'current_children': [{'display': hex(d), 'owner_slot': hex(slot)} for d, slot in children]})
            else:
                child_slot = address + 0x110
                if view.q(child_slot, owner_slot, address, 0x118) != child:
                    raise ValueError('dropdown_detached_stage_root_membership_changed')
                if view.q(child, child_slot, child, 0x118) != module_base + CONTAINER:
                    raise ValueError('dropdown_detached_stage_root_type_changed')
                memberships.append({'parent': hex(address), 'child': hex(child),
                    'child_owner_slot': hex(child_slot), 'kind': 'stage_root_slot'})
        path.append(node)
        if parent == 0:
            break
        _ptr(parent, 'native_parent')
        if vtable == STAGE:
            raise ValueError('dropdown_detached_stage_parent_nonnull')
        owner_slot, address = address + 0x38, parent
    view.finish()
    for key in list(modules): module(*key)
    view.deadline()
    return {'schema': 1, 'kind': 'current_owned_vmenu_parent_diagnostic', 'build_id': build_id,
        'state': 'pending_caller_packet_validation', 'source': 'native_research',
        'chain': current, 'skin_metadata': metadata, 'vmenu_binding': binding, 'binding_namespace': namespace,
        'vmenu_reference_owner_slot': hex(menu_slot), 'vmenu': current_menu,
        'skin_to_current_root': [hex(node['address']) for node in skin_path], 'stage_metadata': stage_metadata,
        'native_parent_path': path, 'parent_memberships': memberships, 'native_gate_code': gates,
        'structural_observations': {'menu_parent_null': path[0]['parent'] == '0x0',
            'menu_bit7_raw': path[0]['bit7_6a_raw'], 'terminal_parent_null': path[-1]['parent'] == '0x0',
            'terminal_is_current_stage': path[-1]['is_current_stage'],
            'menu_reaches_current_root': any(node['is_current_root'] for node in path),
            'native_predicate_result': None, 'native_stage_return': None},
        'module_dependencies': [{'rva': hex(rva), 'size': size, 'raw_hex': value.hex()}
                                for (rva, size), value in modules.items()],
        'additional_read_count': view.count, 'additional_dependencies_rechecked': True,
        'expanded': None, 'expanded_semantics_verified': False, 'original_qname_lookup_verified': False,
        'caller_uncached_recheck_required': True, 'caller_current_owner_recheck_required': True,
        'caller_native_end_required': True, 'caller_coordinator_recheck_required': True,
        'function_executed': False, 'actual_execution_verified': False, 'product_eligible': False,
        'global_focus_verified': False, 'modal_order_verified': False,
        'atomic_snapshot': False, 'aba_excluded': False, 'object_lifetime': 'unproven'}
