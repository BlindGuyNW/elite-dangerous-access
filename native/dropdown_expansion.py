"""Read-only proof of the supported current rooted dropdown open predicate.

No process, file, input, NVDA or VM call is performed. The caller supplies
current same-packet skin/menu items and a registered Resource chain. The
existing metadata/original-ABC/stage readers retain their individual bounds;
new QName, skin membership and materialized Stage checks add at most 1500
reads/three seconds. The outer caller must also bound the whole packet at
12000 commands and complete uncached rechecks, native end and coordinator gates.

The shared original-condition reader is also used by the separate, narrowly
supported closed-state reader. This public API still accepts rooted/open only.
The supported original method is exactly: this._vMenu.stage != null. IDs are
obtained from current metadata/bytecode. F+58 interned names and F+38 namespace
cache (nsid,-1) must match current slot nodes/pointers, including the private
namespace identity. Missing, detached or unsupported states raise ValueError;
none is silently converted to expanded=false.

Current-build Stage evidence: factory 003b8ac0 sets bridge vt04df3878 at D+130;
its +b0 leaf00201130 returns true; ordinary MovieClip +b0 leaf001f75f0 returns
false. Getter00471940/parents003a83b0/Stage003a8390 are checked by the stage
reader. Bridge+70 is003a79b0, which does not construct when +8/+10 is nonzero.
Stage ClassInfo04e0ebc0 -> factory0047d300 sets InstanceTraits vt04e14588,
type22; its +58 factory0047d200 sets Stage instance vt04e144b0. These are build
specific native storage checks, not global/modal/lifetime certification.
"""
from __future__ import annotations

import hashlib
import struct
from types import SimpleNamespace

from native.as3_catalog import BUILD_ID
from native.abc_original_body import OriginalABC
from native.abc_input_instructions import read_input_instruction_symbols
from native.current_object_methods import read_current_object_methods, _number
from native.current_stage_property import read_current_stage_property
from native.focus_manager_domain import DomainReader, _ptr
from native.help_menu_probe import HelpPacket

PRIVATE_URI = 'core.skins:AbstractComboBoxSkin'
NATIVE_BYTES = {
    (0x001f75f0, 3): bytes.fromhex('32c0c3'),
    (0x00201130, 3): bytes.fromhex('b001c3'),
    (0x003da730, 14): bytes.fromhex('33d2488d41384885c9480f44c2c3'),
    (0x003da670, 14): bytes.fromhex('33d2488d41484885c9480f44c2c3'),
}
MATERIALIZE_RVA, MATERIALIZE_SIZE = 0x003a79b0, 74
MATERIALIZE_SHA256 = '995de306748bdec671286af6448bf9c7205d1d5d49ff1e573032435fb2b4ef3a'


def _hash_namespace(index):
    value = 0x1505
    for byte in reversed(struct.pack('<Qq', index, -1)):
        value = (value * 0x1003f + byte) & ((1 << 64) - 1)
    return value


def _qname(view, file, file_slot, abc, symbol, expected_name, kind, uri):
    original = symbol.get('original_namespace', {})
    if (symbol.get('kind') != 0 or symbol.get('auxiliary') != 0xffffffff or
            symbol.get('string', {}).get('text') != expected_name or
            original.get('native_kind') != kind or original.get('uri_text') != uri):
        raise ValueError('dropdown_expansion_original_qname_unsupported')
    index, nsid, stringid = (symbol[key] for key in ('index', 'namespace_id', 'string_id'))
    pool, count, capacity = struct.unpack('<3Q', view.read(abc + 0x148, 24, file + 0xa0, abc, 0x188))
    if (any(type(x) is not int for x in (index, nsid, stringid)) or
            not 0 < index < count <= capacity <= 8192 or not 0 < nsid < 8192):
        raise ValueError('dropdown_expansion_qname_pool_bounds')
    _ptr(pool, 'qname_pool')
    raw = view.read(pool + 16 * index, 16, abc + 0x148, pool, count * 16)
    if raw.hex() != symbol['raw_hex'] or struct.unpack('<4I', raw) != (nsid, 0xffffffff, stringid, 0):
        raise ValueError('dropdown_expansion_qname_changed')
    cache, count, capacity = struct.unpack('<3Q', view.read(file + 0x58, 24, file_slot, file, 0x148))
    if not 0 < stringid < count <= capacity <= 8192:
        raise ValueError('dropdown_expansion_name_cache_absent_or_bounds')
    _ptr(cache, 'name_cache')
    name_slot = cache + 8 * stringid
    node = _ptr(view.q(name_slot, file + 0x58, cache, count * 8), 'name_cache_node')
    name = view.string(node, name_slot, expected_name)
    table = view.q(file + 0x38, file_slot, file, 0x148)
    found, lookup = view.lookup_abc_namespace(file, file_slot, table, _hash_namespace(nsid),
        lambda a, b, entry: a == nsid and b == (1 << 64) - 1)
    if not found or not found['value']:
        raise ValueError('dropdown_expansion_namespace_cache_unmaterialized')
    namespace = view.namespace(found['value'], found['value_slot'], uri)
    if namespace['kind_low4'] != kind:
        raise ValueError('dropdown_expansion_namespace_kind_mismatch')
    view.confirm_abc_namespace(lookup)
    return {'original': symbol, 'interned_name': name, 'namespace': namespace,
            'namespace_lookup': lookup, 'runtime_identity_read': True}


def _read_current_condition(io, view, *, build_id, module_base, skin, menu):
    """Shared current method/QName/field proof; no open/closed decision.

    The returned OriginalABC view must be rechecked with
    _recheck_current_original before finishing the caller's DomainReader.
    This internal helper does not accept cached metadata or absolute seeds.
    """
    metadata = read_current_object_methods(io.read, build_id=build_id, module_base=module_base,
        item=skin, expected_class='frontend.skins::OptionComboBoxSkin', method_container_count=3)
    methods = [m for m in metadata['methods'] if m['qname']['name'] == 'isDropDownShowing'
        and m['qname']['namespace_kind_low4'] == 1 and m['qname']['namespace_uri'] == PRIVATE_URI]
    if len(methods) != 1:
        raise ValueError('dropdown_expansion_method_missing_or_alias_ambiguous')
    method = methods[0]
    declaration = method.get('declaration', {})
    if (method['binding']['storage_kind'] != 11 or method['state'] != 'current_abc_method_id_metadata'
            or method['declaring_relationship_verified'] is not True or
            declaration.get('class', {}).get('qualified_name') != 'core.skins::AbstractComboBoxSkin'):
        raise ValueError('dropdown_expansion_current_abc_method_unsupported')
    file, file_slot = (_number(declaration[key]) for key in ('abc_file', 'abc_file_owner_slot'))
    original = OriginalABC(io.read, build_id=build_id, module_base=module_base,
                           abc_file=file, file_owner_slot=file_slot, max_reads=512, max_seconds=3)
    body = original.method(method['method_id'], max_code_bytes=64)
    symbols = read_input_instruction_symbols(original, body)
    instructions = symbols['instructions']
    if ([r['name'] for r in instructions] != ['getlocal0', 'pushscope', 'getlocal0', 'getproperty',
            'getproperty', 'pushnull', 'equals', 'not', 'returnvalue'] or body['exceptions'] or
            body['trait_count'] or body['header']['max_stack'] != 2 or body['header']['local_count'] != 1):
        raise ValueError('dropdown_expansion_original_predicate_structure_unsupported')
    view.typed(file, file_slot, 0x148, 'file')
    abc = view.q(file + 0xa0, file_slot, file, 0x148)
    view.typed(abc, file + 0xa0, 0x188, 'abc')
    private = _qname(view, file, file_slot, abc, instructions[3]['multiname'], '_vMenu', 1, PRIVATE_URI)
    public = _qname(view, file, file_slot, abc, instructions[4]['multiname'], 'stage', 0, '')
    if private['namespace']['address'] != method['qname']['namespace_address']:
        raise ValueError('dropdown_expansion_method_private_namespace_identity_mismatch')
    rows = [row for group in metadata['catalog']['containers'] for row in group['slots']
            if row['name'] == '_vMenu' and row['namespace_pointer'] == private['namespace']['address']]
    if len(rows) != 1:
        raise ValueError('dropdown_expansion_vmenu_slot_missing_or_alias_ambiguous')
    row = rows[0]
    if (row['name_node'] != private['interned_name']['node'] or row['storage_kind'] != 3 or
            type(row['offset_or_index']) is not int or not 0x90 <= row['offset_or_index'] <= 4088):
        raise ValueError('dropdown_expansion_vmenu_current_binding_mismatch')
    s, owner = _number(skin['as3']), _number(skin['owner_slot'])
    menu_slot = s + row['offset_or_index']
    current_menu_s = view.q(menu_slot, owner, s, 4096)
    _ptr(current_menu_s, 'current_vmenu')
    if current_menu_s != _number(menu['as3']):
        raise ValueError('dropdown_expansion_skin_vmenu_reference_changed')
    current_menu = {**menu, 'owner_slot': hex(menu_slot)}
    return {'skin_metadata': metadata, 'method': method, 'original_method': body,
        'instruction_symbols': symbols, 'qnames': {'_vMenu': private, 'stage': public},
        'vmenu_binding': row, 'vmenu_reference_owner_slot': hex(menu_slot), 'vmenu': current_menu}, original


def _check_current_stage_qname(condition, stage):
    public = condition['qnames']['stage']
    for alias in stage['stage_aliases']:
        binding = alias['binding']
        if (binding['name_node'] != public['interned_name']['node'] or
                binding['namespace_pointer'] != public['namespace']['address']):
            raise ValueError('dropdown_expansion_stage_qname_identity_mismatch')


def _recheck_current_original(view, original):
    evidence = original.evidence()
    for dep in evidence['dependencies']:
        request = (_number(dep['address']), dep['size'], _number(dep['owner_slot']),
                   _number(dep['expected_owner']), dep['span'])
        if view.read(*request).hex() != dep['bytes_hex']:
            raise ValueError('dropdown_expansion_original_dependency_changed')
    return evidence


def read_dropdown_expansion(io, *, build_id, module_base, chain, skin, menu):
    """Return expanded=True only as a pending rooted/open research candidate."""
    if (build_id != BUILD_ID or not all(isinstance(x, dict) for x in (chain, skin, menu))
            or not callable(getattr(io, 'read', None)) or not callable(getattr(io, 'module_read', None))):
        raise ValueError('dropdown_expansion_current_items_required')
    view = DomainReader(io.read, module_base, 1500, 3)
    condition, original = _read_current_condition(io, view, build_id=build_id, module_base=module_base,
                                                 skin=skin, menu=menu)
    stage = read_current_stage_property(io, build_id=build_id, module_base=module_base,
                                        item=condition['vmenu'], chain=chain)
    _check_current_stage_qname(condition, stage)
    adapter = SimpleNamespace(read=view.read, limits=SimpleNamespace(max_depth=32, max_nodes=64, max_children=256))
    graph = HelpPacket(None, adapter, module_base)
    s = _number(skin['as3'])
    skin_d, root = _number(skin['display']), _number(chain['root'])
    graph.display(skin_d, s + 0x88, expected_type=0x04def008)
    graph.display(root, _number(chain['root_owner_slot']), expected_type=0x04def008)
    skin_path = graph.ascend(skin_d, root)
    if view.q(skin_d + 0x20, s + 0x88, skin_d, 0xe8) != _number(chain['script_root']):
        raise ValueError('dropdown_expansion_skin_script_root_mismatch')
    parents = stage['native_parent_diagnostics']['native_parent_path']
    if (not parents or parents[-1]['display'] != chain['stage'] or parents[-1]['parent'] != '0x0' or
            parents[-1]['bridge_vtable_rva'] != '0x4df3878' or parents[-1]['bridge_index'] != 76 or
            parents[-1]['bridge_backlink_matches_display'] is not True or
            parents[-1]['dispatch_slots']['0x8']['target_rva'] != '0x3da730' or
            parents[-1]['dispatch_slots']['0x28']['target_rva'] != '0x3da670' or
            parents[-1]['dispatch_slots']['0xb0']['target_rva'] != '0x201130' or
            any(n['bridge_vtable_rva'] != '0x4df30e0' or n['dispatch_slots']['0xb0']['target_rva'] != '0x1f75f0'
                for n in parents[:-1])):
        raise ValueError('dropdown_expansion_native_stage_path_unsupported')
    modules = {}
    def module(rva, size):
        view.deadline()
        if view.count >= view.maximum:
            raise ValueError('dropdown_expansion_additional_read_limit')
        view.count += 1
        raw = io.module_read(rva, size)
        view.deadline()
        if not isinstance(raw, bytes) or len(raw) != size:
            raise ValueError('dropdown_expansion_short_module_read')
        if modules.setdefault((rva, size), raw) != raw:
            raise ValueError('dropdown_expansion_module_dependency_changed')
        return raw
    if struct.unpack('<Q', module(0x04df3878 + 0x70, 8))[0] != module_base + MATERIALIZE_RVA:
        raise ValueError('dropdown_expansion_stage_materialize_dispatch_changed')
    if hashlib.sha256(module(MATERIALIZE_RVA, MATERIALIZE_SIZE)).hexdigest() != MATERIALIZE_SHA256:
        raise ValueError('dropdown_expansion_stage_materialize_code_changed')
    for key, expected in NATIVE_BYTES.items():
        if module(*key) != expected:
            raise ValueError('dropdown_expansion_native_boolean_or_interface_code_changed')
    terminal = parents[-1]
    bridge = bytes.fromhex(terminal['bridge_raw_hex'])
    _, weak, strong, backlink = struct.unpack('<4Q', bridge)
    stage_s = strong or weak
    _ptr(stage_s, 'materialized_stage_instance')
    stage_owner = _number(terminal['bridge']) + (16 if strong else 8)
    prefix = view.read(stage_s, 8, stage_owner, stage_s, 0x90)
    stage_traits = view.q(stage_s + 0x28, stage_owner, stage_s, 0x90)
    if (struct.unpack('<Q', prefix)[0] != module_base + 0x04e144b0 or
            view.q(stage_s + 0x88, stage_owner, stage_s, 0x90) != _number(chain['stage'])):
        raise ValueError('dropdown_expansion_materialized_stage_type_or_backlink_mismatch')
    _ptr(stage_traits, 'stage_traits')
    if (view.q(stage_traits, stage_s + 0x28, stage_traits, 0x98) != module_base + 0x04e14588 or
            struct.unpack('<I', view.read(stage_traits + 0x90, 4, stage_s + 0x28, stage_traits, 0x98))[0] != 0x22):
        raise ValueError('dropdown_expansion_stage_traits_mismatch')
    original_evidence = _recheck_current_original(view, original)
    view.finish()
    for key in list(modules): module(*key)
    view.deadline()
    return {'schema': 1, 'kind': 'current_rooted_dropdown_open_predicate', 'build_id': build_id,
        'state': 'pending_caller_packet_validation', 'source': 'native_research',
        'expanded': True, 'expanded_semantics_verified': True,
        'scope': 'isDropDownShowing_current_private_vmenu_public_stage_nonnull_read_condition',
        **condition, 'original_file': original_evidence,
        'skin_to_current_root': [hex(n['address']) for n in skin_path], 'stage_evidence': stage,
        'materialized_stage': {'as3': hex(stage_s), 'owner_slot': hex(stage_owner),
            'traits': hex(stage_traits), 'vtable_rva': '0x4e144b0', 'traits_vtable_rva': '0x4e14588',
            'display': chain['stage'], 'backlink_verified': True,
            'existing_reference_branch_avoids_lazy_creation': True},
        'module_dependencies': [{'rva': hex(r), 'size': n, 'raw_hex': b.hex()} for (r, n), b in modules.items()],
        'additional_read_count': view.count, 'helper_additional_dependencies_rechecked': True,
        'qname_name_and_namespace_pointer_identity_verified': True,
        'supported_getproperty_representation_verified': True,
        'caller_uncached_recheck_required': True, 'caller_current_owner_recheck_required': True,
        'caller_native_end_required': True, 'caller_coordinator_recheck_required': True,
        'closed_state_supported': False, 'function_executed': False, 'actual_execution_verified': False,
        'lazy_as3_creation_called': False, 'product_eligible': False,
        'global_focus_verified': False, 'modal_order_verified': False,
        'atomic_snapshot': False, 'aba_excluded': False, 'object_lifetime': 'unproven'}
