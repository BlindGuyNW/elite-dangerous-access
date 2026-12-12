"""Opt-in own dynamic storage diagnostic for the current settings group."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import struct
import time
from types import SimpleNamespace

from native.as3_catalog import BUILD_ID, decode_slot_rows
from native.as3_dynamic_property import (
    BUILTIN_OBJECT_TRAITS_RVA, OBJECT_VTABLE_RVA, read_dynamic_property,
)
from native.control_options_semantics import OPTION_ROW
from native.current_home_select_predicate import _exact_rows
from native.current_input_method_link import _resolve, _read_slot, _same_item
from native.current_named_original_method import read_current_named_original_method
from native.current_object_methods import _containers, _number
from native.dialog_predicate_name import VT
from native.focus_input_scope import _body, _symbol
from native.focus_manager_domain import DomainReader, _ptr

PHASE = 'current_group_expansion'
SELECTOR = {'name': 'setExpanded', 'namespace_kind_low4': 0, 'namespace_uri': '', 'storage_kind': 11}
BODY_SHA256 = 'b83a08723274c98a39dcaf0e32020296400cc33b5b2c018180dd2f117399a111'
MAX_READS, MAX_SECONDS = 2400, 3
# Ordinary receiver fixed-lookup miss, dynamic fallback before prototypes,
# and this build's own-member lookup. Derived from preserved EXE disassembly.
_MODEL_WINDOWS = {
    (0x388358, 399): '6430e9285715f13ed41a96c6b25d1aa3d0895d1a06b4847a2c2ae815a048de6d',
    (0x374af0, 283): 'eed01badc68e08d3ca97157873108651ca3cebbcc675a3aac4c9bed517cbe85f',
    (0x374090, 421): 'd38b2761028f3b3481996371ef0006f0fecd50ffc0e8d1e4e94963ee758d8d5d',
}
_MODEL_METHODS = ('isPrototypeOf', 'hasOwnProperty', 'propertyIsEnumerable')


class NamespaceSetNotMaterialized(ValueError):
    """The current namespace-set cache slot is exactly null."""


def _fail(reason):
    raise ValueError('current_group_expansion_' + reason)


def _source_items(candidate):
    details, chain, root = (candidate[k] for k in ('details', 'chain', 'root'))
    menu, named = (details[k] for k in ('menu', 'named_focus'))
    focus, leaf = menu['focused_summary'], named['current_focus']
    row = focus['row']
    if (candidate['root_class'] != 'OptionScreen2App' or candidate['target_mask_and_gate_pass'] is not True or
            root['class']['qualified_name'] != 'OptionScreen2App' or
            _same_item(root) != _same_item(leaf['root']) or _number(root['display']) != _number(chain['root']) or
            menu['chain'] != chain or details['menu_state'] != 'local_settings_focus' or
            details['named_and_content_focus_agree'] is not True or
            focus['role_candidate'] != 'group' or focus['native_class'] != OPTION_ROW or
            focus['focused'] is not True or focus['current_row_membership_verified'] is not True or
            focus['logical_order_verified'] is not True or focus['visible_within_root'] is not True or
            named['all_dependencies_rechecked'] is not True or leaf['strong_reference_verified'] is not True or
            leaf['display_bridge_roundtrip_verified'] is not True or
            leaf['same_current_root_membership_verified'] is not True or
            focus['expanded'] is not None):
        _fail('registered_current_group_required')
    s, slot, traits, display = _same_item(row)
    named_s, _, named_traits, named_display = _same_item(leaf)
    if (any(item['class']['qualified_name'] != OPTION_ROW for item in (row, leaf)) or
            _same_item(focus['leaf']) != (s, slot, traits, display) or
            _same_item(menu['focused_leaf_candidate']) != (s, slot, traits, display) or
            (named_s, named_traits, named_display) != (s, traits, display)):
        _fail('named_and_vector_leaf_disagree')
    vector, index = focus['logical_renderer_vector'], focus['index_zero_based']
    count, elements = vector['count'], vector['elements']
    if (type(index) is not int or type(count) is not int or not 0 <= index < count <= 32 or
            len(elements) != count or vector['order_source'] != 'current_visible_item_renderers_vector' or
            vector['current_display_membership_verified'] is not True or
            focus['option_list']['class']['qualified_name'] != 'frontend.components::OptionList'):
        _fail('current_vector_unverified')
    element = elements[index]
    if (type(element['index_zero_based']) is not int or element['index_zero_based'] != index or
            (_number(element['as3']), _number(element['display'])) != (s, display) or
            _number(element['value_address']) != _number(vector['data']) + index * 32 or
            slot != _number(element['value_address']) + 16):
        _fail('current_vector_row_changed')
    return leaf, row


def _operands(original, leaf, packet_id):
    if (original['native_packet_id'] != packet_id or _same_item(original['item']) != _same_item(leaf) or
            original['class']['qualified_name'] != OPTION_ROW or original['selectors'] != [SELECTOR] or
            original['all_callback_dependencies_rechecked'] is not True or
            original['selected_current_metadata_rechecked'] is not True or
            original['product_eligible'] is not False):
        _fail('current_original_binding_required')
    method, = original['methods']
    body, code, instructions = _body(method)
    declaration = method['declaration']
    if (declaration['class']['qualified_name'] != OPTION_ROW or
            _number(declaration['traits']) != _number(leaf['traits']) or
            body['code_sha256'] != BODY_SHA256 or len(code) != 52 or
            tuple(body['header'][k] for k in ('max_stack','local_count','init_scope_depth','max_scope_depth')) !=
            (9, 2, 12, 13) or body['original_runtime_cursor_verified'] is not True):
        _fail('original_set_expanded_profile_unsupported')
    at = {i['offset']: i for i in instructions}
    private = _symbol(at[3], '_data')
    if any(_symbol(at[i], '_data') != private for i in (26,36)):
        _fail('original_data_operand_disagrees')
    expanded = at[7]['multiname']
    if (at[7]['name'] != 'setproperty' or at[39]['name'] != 'getproperty' or
            at[39]['multiname'] != expanded or expanded['kind'] != 2 or
            expanded['auxiliary'] != 0xffffffff or expanded['string']['text'] != 'expanded'):
        _fail('original_expanded_operand_disagrees')
    return declaration, private, expanded, body


def _expanded_name(view, declaration, symbol):
    """The same build's NsSet layout as the Dialog diagnostic, for this operand."""
    file, slot = (_number(declaration[k]) for k in ('abc_file', 'abc_file_owner_slot'))
    view.typed(file, slot, 0x148, 'file')
    abc = view.q(file + 0xa0, slot, file, 0x148)
    view.typed(abc, file + 0xa0, 0x188, 'abc')

    def array(address, anchor, owner, span, index):
        pointer, count, capacity = struct.unpack('<3Q', view.read(address,24,anchor,owner,span))
        if type(index) is not int or not 0 < index < count <= capacity <= 8192:
            _fail('expanded_name_cache_or_pool_bounds')
        return _ptr(pointer, 'group_operand_array'), count

    index, nsid, stringid = (symbol[k] for k in ('index', 'namespace_id', 'string_id'))
    pool, count = array(abc + 0x148, file + 0xa0, abc, 0x188, index)
    raw = view.read(pool + 16*index, 16, abc + 0x148, pool, 16*count)
    if raw.hex() != symbol['raw_hex'] or struct.unpack('<4I', raw) != (nsid, 0xffffffff, stringid, 2):
        _fail('expanded_operand_changed')
    cache, count = array(file + 0x58, slot, file, 0x148, stringid)
    name_slot = cache + 8*stringid
    node = _ptr(view.q(name_slot, file + 0x58, cache, 8*count), 'group_interned_name')
    name = view.string(node, name_slot, 'expanded')
    cache, count = array(file + 0x40, slot, file, 0x148, nsid)
    set_slot = cache + 8*nsid
    ns_set = view.q(set_slot, file + 0x40, cache, 8*count)
    if ns_set == 0:
        raise NamespaceSetNotMaterialized('current_group_expansion_namespace_set_not_materialized')
    ns_set = _ptr(ns_set, 'group_namespace_set')
    header = view.read(ns_set, 0x40, set_slot, ns_set, 0x40)
    members, used, cap = struct.unpack_from('<3Q', header, 0x28)
    if struct.unpack_from('<Q', header)[0] != view.base + VT['namespace_set'] or not 1 <= used <= cap <= 64:
        _fail('expanded_namespace_set_layout_unverified')
    _ptr(members, 'group_namespace_members')
    entries = struct.unpack('<' + 'Q'*used, view.read(members, 8*used, ns_set + 0x28, members, 8*used))
    for member in entries:
        _ptr(member, 'group_namespace_member')
    vm = _ptr(view.q(file + 0x28, slot, file, 0x148), 'group_namespace_vm')
    default = _ptr(view.q(vm + 0x1d8, file + 0x28, vm, 0x1e0), 'group_default_namespace')
    if entries.count(default) != 1:
        _fail('expanded_default_namespace_not_unique_member')
    default_slot = members + 8*entries.index(default)
    namespace = view.namespace(default, vm + 0x1d8, '')
    if namespace['kind_low4'] != 0 or view.read(default, 0x40, default_slot, default, 0x40) != view.read(
            default, 0x40, vm + 0x1d8, default, 0x40):
        _fail('expanded_default_namespace_disagrees')
    return {'original': symbol, 'interned_name': name, 'default_namespace': namespace,
            'namespace_set': hex(ns_set), 'namespace_set_owner_slot': hex(set_slot),
            'member_owner_slot': hex(default_slot), 'members': [hex(entry) for entry in entries],
            'default_namespace_direct_member': True}


@dataclass(frozen=True, eq=False)
class _CurrentGroupExpanded:
    session: object
    reads: object
    packet_id: int
    candidate: dict
    focus: tuple
    row: tuple
    value_key: tuple
    raw: bytes
    heap: tuple
    modules: tuple


def _read_group_model_contract(view, module, field, own, payload):
    # Rebind the real model's traits through its +0x28, not through a
    # renderer ancestor or the address seen in a previous capture.
    model_slot = _number(field['address']) + 16
    header = view.read(payload, 0x38, model_slot, payload, 0x38)
    model_vt, = struct.unpack_from('<Q', header)
    traits, table = struct.unpack_from('<2Q', header, 0x28)
    if (model_vt != view.base + OBJECT_VTABLE_RVA or traits != own['traits'] or table != own['table'] or
            view.q(traits, payload+0x28, traits, 0x98) != view.base + BUILTIN_OBJECT_TRAITS_RVA):
        _fail('product_model_type_disagrees')
    gate = view.read(traits+0x88, 16, payload+0x28, traits, 0x98)
    if gate[0] & 2 == 0 or struct.unpack_from('<I', gate, 8)[0] != 0:
        _fail('product_model_dynamic_category_unsupported')
    base, parent, rows, count = struct.unpack('<4Q', view.read(
        traits+0x28, 32, payload+0x28, traits, 0x98))
    if (base, parent, count) != (0, 0, len(_MODEL_METHODS)):
        _fail('product_model_slot_profile_unsupported')
    _ptr(rows, 'group_model_slot_array')
    body = view.read(rows, 64*count, traits+0x38, rows, 64*count)
    for i, (binding, expected) in enumerate(zip(decode_slot_rows(body, base), _MODEL_METHODS, strict=True)):
        if (binding['name_node'] == own['name_node'] or binding['storage_kind'] != 11 or
                binding['offset_or_index'] != i):
            _fail('product_model_slot_profile_unsupported')
        view.string(binding['name_node'], rows+64*i, expected)
    if module(OBJECT_VTABLE_RVA+0xb0, 8) != struct.pack('<Q', view.base+0x374090):
        _fail('product_model_own_dispatch_disagrees')
    for key, expected in _MODEL_WINDOWS.items():
        if sha256(module(*key)).hexdigest() != expected:
            _fail('product_model_lookup_abi_disagrees')
    address = own['value_address']
    key = (address, 32, table+0x28, address-own['entry_index']*32, own['entry_capacity']*32)
    raw = view.read(*key)
    if raw.hex() != own['value_raw_hex'] or not _group_boolean(raw):
        _fail('product_model_boolean_disagrees')
    return key, raw


def _group_boolean(raw):
    return (type(raw) is bytes and len(raw) == 32 and
            struct.unpack_from('<I', raw)[0] & 0x21f == 1 and raw[16] in (0, 1))


def read_current_group_expansion(io, *, candidate, _model_proof_sink=None):
    """Read a current owned Boolean candidate; caller must complete all packet gates."""
    if _model_proof_sink is not None and not callable(_model_proof_sink):
        _fail('product_proof_sink_invalid')
    session, phase = io.session, io.phase
    packet_id, base = session.packet_id, session.module_base
    started = time.monotonic()
    count = 0
    heap, modules = {}, {}

    def check():
        if (io.session is not session or session.packet_id != packet_id or io.phase != phase or phase != PHASE or
                type(packet_id) is not int or packet_id <= 0 or session.build_id != BUILD_ID):
            _fail('current_uncached_packet_required')
        if not 0 <= time.monotonic() - started < MAX_SECONDS:
            _fail('deadline')

    def call(reader, records, key):
        nonlocal count
        check()
        if count >= MAX_READS:
            _fail('read_limit')
        count += 1
        raw = reader(*key)
        check()
        if _model_proof_sink is not None and records.setdefault(key, raw) != raw:
            _fail('product_model_dependency_changed')
        return raw

    def read(*key):
        return call(io.read, heap, key)

    def module(*key):
        return call(io.module_read, modules, key)

    check()
    try:
        leaf, row = _source_items(candidate)
        original = read_current_named_original_method(
            SimpleNamespace(session=session, phase=phase, read=read), build_id=BUILD_ID,
            module_base=base, item=leaf, expected_class=OPTION_ROW, selector=SELECTOR)
        declaration, private_symbol, expanded_symbol, body = _operands(original, leaf, packet_id)
        view = DomainReader(read, base, MAX_READS - 1800, MAX_SECONDS)
        qname = _resolve(view, declaration, [(private_symbol, '_data', 3, '')])['_data']
        row_identity = _same_item(row)
        s, _, traits, _ = row_identity
        chain = _containers(view, traits, s)
        binding, = _exact_rows(view, chain, qname, '_data', (2,))
        if _number(binding['slot_container']) != chain[0]['address']:
            _fail('data_not_declared_in_current_renderer')
        field = _read_slot(view, row_identity, binding, 32)
        raw = bytes.fromhex(field['raw_hex'])
        flags, = struct.unpack_from('<I', raw)
        payload, = struct.unpack_from('<Q', raw, 16)
        if flags & 0x1f != 0xc or flags & 0x200:
            _fail('data_not_strong_object')
        _ptr(payload, 'group_data_object')
        try:
            expanded = _expanded_name(view, declaration, expanded_symbol)
        except NamespaceSetNotMaterialized:
            # Preserve the helper's reverse checks before declining this optional proof.
            view.finish()
            raise
        name = expanded['interned_name']
        own = read_dynamic_property(view.read, build_id=BUILD_ID, module_base=base,
            object_address=payload, object_owner_slot=_number(field['address']) + 16,
            name_node=_number(name['node']), name_owner_slot=_number(name['owner_slot']),
            expected_name='expanded')
        if own['state'] != 'found' or type(own['boolean_value']) is not bool:
            _fail('own_dynamic_boolean_unverified')
        if _model_proof_sink is not None:
            value_key, raw_value = _read_group_model_contract(view, module, field, own, payload)
        view.finish()
        for key, expected in reversed(tuple(modules.items())):
            if module(*key) != expected:
                _fail('product_model_module_changed')
    except (KeyError, IndexError, TypeError, AttributeError, struct.error) as error:
        raise ValueError('current_group_expansion_evidence_invalid') from error
    check()
    if _model_proof_sink is not None:
        _model_proof_sink(_CurrentGroupExpanded(session, io, packet_id, candidate,
            (*_same_item(leaf), OPTION_ROW), (*row_identity, OPTION_ROW), value_key, raw_value,
            tuple(heap.items()), tuple(modules.items())))
    return {'kind': 'current_group_expansion_research', 'build_id': BUILD_ID, 'native_packet_id': packet_id,
            'state': 'pending_caller_packet_validation', 'row': row,
            'original_method_id': body['method_id'], 'original_body_sha256': BODY_SHA256,
            'data_qname': qname, 'data_field': field, 'expanded_operand': expanded, 'own_dynamic_property': own,
            'own_dynamic_expanded_value': own['boolean_value'], 'read_count': count,
            'all_helper_callback_dependencies_rechecked': True,
            'expanded': None, 'runtime_property_lookup_verified': False, 'expanded_semantics_verified': False,
            'actual_invocation_verified': False, 'product_eligible': False}
