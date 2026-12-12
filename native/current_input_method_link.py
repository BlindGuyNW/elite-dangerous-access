"""Read-only same-packet join of an exact supported menu button input method and slots.

Only actual focus-scope and named-original results from this caller's open,
uncached registered UI packet may be supplied. No address, slot offset, method
ID or QName index is accepted separately. This is not a generic property
lookup or a decoder for inline AS3 Value representations.
"""
from __future__ import annotations

import struct

from native.abc_input_instructions import decode_input_instructions
from native.abc_original_body import OriginalABC
from native.as3_catalog import BUILD_ID, decode_slot_rows, qualified_class_name
from native.current_named_original_method import _dispatch
from native.current_object_methods import _containers, _number
from native.dropdown_expansion import _qname
from native.focus_input_scope import _body, _bubble_profile, _bubble_symbols, _symbol
from native.focus_manager_domain import DomainReader, _ptr


LEAF_CLASS = 'components.itemRenderers::HomeButton'
LARGE_LEAF_CLASS = 'components::GlowingHomeButtonLarge'
CARD_LEAF_CLASS = 'components::HMenuGlowButton'
LEAF_CLASSES = frozenset((LEAF_CLASS, LARGE_LEAF_CLASS, CARD_LEAF_CLASS))
DECLARING_CLASS = 'core.components::UIComponent'
INTERFACE_URI = 'core.focus:IFocusElement'
LEAF_BODY_SHA256 = 'cf9321b7488b2ecf247d0383a0c5da03a0becc2660a8b2853197e8ca37a85afa'
IDENTITY = ('as3', 'owner_slot', 'traits', 'display')


def _fail(reason):
    raise ValueError('current_input_method_link_' + reason)


class _LinkReads(DomainReader):
    # Compose the existing readers without sending their identical request
    # keys repeatedly during collection. Distinct owner anchors or spans
    # remain distinct dependencies, even for the same bytes.
    def __init__(self, read, base, maximum, seconds, *, current, batch_recheck=None):
        super().__init__(read, base, maximum, seconds, batch_recheck=batch_recheck)
        self._current = current
        self._rechecking = False

    def read(self, address, size, slot, owner, span):
        key = address, size, slot, owner, span
        if not self._rechecking and key in self.dependencies:
            self._current()
            self.deadline()
            return self.dependencies[key]
        return super().read(*key)

    def finish(self):
        self._rechecking = True
        super().finish()


def _same_item(item):
    return tuple(_ptr(_number(item[key]), key) for key in IDENTITY)


def _resolve(view, origin, specs):
    file, slot = (_number(origin[key]) for key in ('abc_file', 'abc_file_owner_slot'))
    view.typed(file, slot, 0x148, 'file')
    abc = view.q(file + 0xa0, slot, file, 0x148)
    view.typed(abc, file + 0xa0, 0x188, 'abc')
    return {name: _qname(view, file, slot, abc, symbol, name, kind, uri)
            for symbol, name, kind, uri in specs}


def _leaf_operands(method):
    body, code, rows = _body(method)
    if (body['code_sha256'] != LEAF_BODY_SHA256 or
            body['original_runtime_cursor_verified'] is not True or
            (body['header']['max_stack'], body['header']['local_count'],
             body['header']['init_scope_depth'], body['header']['max_scope_depth']) != (4, 4, 10, 11)):
        _fail('leaf_original_profile_unsupported')
    decoded = decode_input_instructions(code)
    if len(decoded) != len(rows):
        _fail('leaf_instruction_mismatch')
    for actual, row in zip(decoded, rows):
        if any(actual.get(k) != row.get(k) for k in ('offset', 'end', 'name', 'opcode', 'operands', 'target')):
            _fail('leaf_instruction_mismatch')
        symbol = row.get('multiname')
        if symbol is not None and (not actual['operands'] or symbol.get('index') != actual['operands'][0]):
            _fail('leaf_symbol_index_mismatch')
    indexed = {row['offset']: row for row in rows}
    callback = _symbol(indexed[5], '_handleInputFunc', kind=3)
    skin = _symbol(indexed[31], '_skin', kind=1, uri='core.components:UIComponent')
    if (callback != _symbol(indexed[17], '_handleInputFunc', kind=3) or
            skin != _symbol(indexed[39], '_skin', kind=1, uri='core.components:UIComponent')):
        _fail('leaf_repeated_operand_mismatch')
    return callback, skin


def _caller_operand(view, method):
    _bubble_symbols(method)
    body, code, rows = _body(method)
    profile = _bubble_profile(body, code)
    by_offset = {row['offset']: row for row in rows}
    first, second = (by_offset[offset] for offset, _, _ in profile['interfaces'][:2])
    symbol = first['multiname']
    if symbol != second['multiname'] or first['operands'][1:] != [2] or second['operands'][1:] != [2]:
        _fail('caller_interface_operand_mismatch')
    # Full original and current dispatch were read by the same-packet
    # focus-scope producer. Independently recheck its code anchor here.
    start, record, slot = (_number(body[key]) for key in ('code', 'original_body', 'body_owner_slot'))
    if (start != record + body['code_offset'] or
            view.read(start, len(code), slot, record, body['code_offset'] + len(code)) != code):
        _fail('caller_original_changed')
    return symbol


def _current_rows(view, chain, qnames):
    target = {(_number(q['interned_name']['node']), _number(q['namespace']['address'])): name
              for name, q in qnames.items()}
    if len(target) != len(qnames):
        _fail('operand_identity_collision')
    found = {}
    for container in chain:
        address, table, count = (container[key] for key in ('address', 'rows', 'count'))
        size = count * 64
        for start in range(0, size, 4096):
            raw = view.read(table + start, min(4096, size - start), address + 16, table, size)
            for row in decode_slot_rows(raw, container['base_index'] + start // 64):
                key = (row['name_node'], row['namespace_pointer'])
                if key not in target:
                    continue
                name = target[key]
                if name in found:
                    _fail('exact_slot_ambiguous:' + name)
                relative = row['relative_index'] + start // 64
                row.update(name=name, relative_index=relative, row_address=hex(table + 64 * relative),
                           name_node=hex(key[0]), namespace_pointer=hex(key[1]))
                found[name] = row
    for name, kind in (('handleInput', 11), ('_handleInputFunc', 2), ('_skin', 3)):
        if name not in found or found[name]['storage_kind'] != kind:
            _fail('exact_slot_missing_or_storage_changed:' + name)
    return found


def _current_leaf(view, scope, leaf, expected_class):
    s, slot, traits, display = leaf
    focus = scope['current_fields']['_currentFocus']
    manager = scope['current_instance']
    manager_s, manager_slot = (_number(manager[key]) for key in ('as3', 'owner_slot'))
    if (focus['current_qname_pointer_identity_verified'] is not True or
            (_number(focus['address']), _number(focus['value'])) != (slot, s) or
            (_number(focus['owner']), _number(focus['owner_slot'])) != (manager_s, manager_slot) or
            slot != manager_s + focus['binding']['offset_or_index'] or
            view.q(slot, manager_slot, manager_s, focus['span']) != s):
        _fail('current_focus_owner_disagrees')
    if (view.q(s, slot, s, 0x90) - view.base not in (0x04e15b00, 0x04e15998) or
            view.q(s + 0x28, slot, s, 0x90) != traits or view.q(s + 0x88, slot, s, 0x90) != display):
        _fail('current_leaf_changed')
    if qualified_class_name(view.read, build_id=BUILD_ID, module_base=view.base,
            traits=traits, traits_owner_slot=s + 0x28)['qualified_name'] != expected_class:
        _fail('current_leaf_class_changed')


def _read_slot(view, item, row, size):
    s, slot, _, _ = item
    offset = row['offset_or_index']
    if not 0x90 <= offset <= 4096 - size or offset % 8:
        _fail('field_offset_invalid:' + row['name'])
    raw = view.read(s + offset, size, slot, s, offset + size)
    return {'binding': row, 'address': hex(s + offset), 'size': size,
            'owner_slot': hex(slot), 'expected_owner': hex(s), 'span': offset + size,
            'raw_hex': raw.hex(), 'raw_all_zero': not any(raw)}


def read_current_input_method_link(io, *, focus_scope, named_original, max_reads=256, max_seconds=3):
    """Rebind one supported menu handler's operands, pending outer checks."""
    session, phase = io.session, io.phase
    packet_id, base = session.packet_id, session.module_base
    if session.build_id != BUILD_ID or type(max_reads) is not int or not 1 <= max_reads <= 256:
        _fail('build_or_bounds_unsupported')

    def current():
        if (type(packet_id) is not int or packet_id <= 0 or io.session is not session or
                session.packet_id != packet_id or not phase or phase == 'discovery' or io.phase != phase):
            _fail('open_uncached_packet_required')

    def read(*args):
        current()
        raw = io.read(*args)
        current()
        return raw

    current()
    view = _LinkReads(read, base, max_reads, max_seconds, current=current)
    try:
        if (focus_scope.get('kind') != 'current_movie_focus_input_scope_evidence' or
                named_original.get('kind') != 'current_display_object_original_abc_research' or
                any(x.get('build_id') != BUILD_ID or x.get('state') != 'pending_caller_packet_validation'
                    or x.get('product_eligible') is not False for x in (focus_scope, named_original)) or
                focus_scope['bubble_original_control_flow_verified'] is not True or
                focus_scope['all_helper_callback_dependencies_rechecked'] is not True or
                named_original['all_callback_dependencies_rechecked'] is not True or
                named_original['selected_current_metadata_rechecked'] is not True or
                named_original['native_packet_id'] != packet_id):
            _fail('current_producer_results_required')
        item = _same_item(named_original['item'])
        leaf_class = focus_scope['current_focus']['class']['qualified_name']
        if (_same_item(focus_scope['current_focus']) != item or
                leaf_class not in LEAF_CLASSES or named_original['class']['qualified_name'] != leaf_class or
                focus_scope['root']['class']['qualified_name'] != 'MainMenuApp'):
            _fail('current_leaf_or_root_disagrees')

        method, = named_original['methods']
        declaration = method['declaration']
        if declaration['class']['qualified_name'] != DECLARING_CLASS:
            _fail('leaf_declaration_unsupported')
        callback, skin = _leaf_operands(method)
        caller = focus_scope['current_methods']['bubbleInputThroughFocusChain']
        interface = _caller_operand(view, caller)
        _current_leaf(view, focus_scope, item, leaf_class)
        qnames = _resolve(view, caller, [(interface, 'handleInput', 0, INTERFACE_URI)])
        qnames.update(_resolve(view, declaration, [(callback, '_handleInputFunc', 3, ''),
                                                  (skin, '_skin', 1, 'core.components:UIComponent')]))
        s, _, traits, _ = item
        chain = _containers(view, traits, s)
        rows = _current_rows(view, chain, qnames)
        row = rows['handleInput']
        if any(row[k] != method['binding'][k] for k in ('row_address', 'raw_hex', 'index', 'name_node',
                                                        'namespace_pointer', 'storage_kind', 'offset_or_index')):
            _fail('caller_interface_row_disagrees')
        _, dispatch = _dispatch(view, traits, s, chain, row)
        if (dispatch['method_id'] != method['method_id'] or
                dispatch['metadata_index_value_address'] != method['current_value_address'] or
                dispatch['metadata_index_value_hex'] != method['current_value_hex'] or
                dispatch['declaration'] != declaration):
            _fail('leaf_current_dispatch_disagrees')
        original = OriginalABC(view.read, build_id=BUILD_ID, module_base=base,
            abc_file=_number(declaration['abc_file']), file_owner_slot=_number(declaration['abc_file_owner_slot']),
            max_reads=max_reads, max_seconds=max_seconds)
        if original.method(dispatch['method_id'], max_code_bytes=51) != method['original_body']:
            _fail('leaf_declaring_original_changed')
        for name in ('_handleInputFunc', '_skin'):
            if struct.unpack_from('<Q', bytes.fromhex(rows[name]['raw_hex']), 40)[0] != original.file:
                _fail('field_declaring_file_disagrees:' + name)
        callback_row, skin_row = rows['_handleInputFunc'], rows['_skin']
        callback_offset, skin_offset = callback_row['offset_or_index'], skin_row['offset_or_index']
        if callback_offset < skin_offset + 8 and skin_offset < callback_offset + 32:
            _fail('field_slots_overlap')
        callback_value = _read_slot(view, item, callback_row, 32)
        skin_value = _read_slot(view, item, skin_row, 8)
        view.finish()
        current()
    except (KeyError, TypeError, AttributeError, struct.error) as error:
        raise ValueError('current_input_method_link_evidence_shape_invalid') from error

    return {'schema': 1, 'kind': 'current_home_input_method_link_research', 'build_id': BUILD_ID,
            'native_packet_id': packet_id, 'state': 'pending_caller_packet_validation',
            'item': dict(named_original['item']), 'root': dict(focus_scope['root']),
            'caller_interface_qname': qnames['handleInput'], 'interface_binding': row,
            'current_method_dispatch': dispatch, 'declaring_original_body': method['original_body'],
            'fields': {'_handleInputFunc': {**callback_value, 'runtime_qname': qnames['_handleInputFunc'],
                                           'as3_null_verified': False, 'callable_verified': False},
                       '_skin': {**skin_value, 'runtime_qname': qnames['_skin'], 'target_followed': False}},
            'all_helper_callback_dependencies_rechecked': True, 'additional_read_count': view.count,
            'caller_interface_qname_identity_verified': True, 'activation_available': None,
            'actual_invocation_verified': False, 'property_lookup_verified': False,
            'global_focus_verified': False, 'product_eligible': False, 'atomic_snapshot': False,
            'aba_excluded': False, 'object_lifetime': 'unproven',
            'caller_current_callback_resource_root_binding_required': True,
            'caller_uncached_recheck_required': True, 'caller_current_owner_recheck_required': True,
            'caller_native_end_required': True, 'caller_coordinator_recheck_required': True}
