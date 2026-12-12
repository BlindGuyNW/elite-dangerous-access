"""Same-open-packet source-bound supported menu button selection predicate research.

No process, input, VM call, product registration or semantic enabled result.
The fixed caller supplies current registered producer results, never addresses
or selector indices separately. All newly read owner keys are reread in reverse
order. Whole-packet registration/owner rechecks, native end and source/coordinator
checks remain mandatory. Original getproperty lookup priority is NOT proved.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import math
import struct
from types import SimpleNamespace

from native.abc_input_instructions import decode_input_instructions, read_input_instruction_symbols
from native.abc_original_body import OriginalABC, OriginalABCError
from native.as3_catalog import BUILD_ID, decode_slot_rows
from native.current_input_method_link import (
    CARD_LEAF_CLASS, _LinkReads, _leaf_operands, _resolve, _same_item, read_current_input_method_link)
from native.current_named_original_method import _dispatch
from native.current_object_methods import _containers, _number
from native.current_object_original_abc import GETTER_STORAGE_EVIDENCE
from native.focus_input_scope import _body, _symbol
from native.focus_manager_domain import _ptr
from native.help_menu_probe import HelpPacket
from native.registered_ui import RegisteredResourceChain


SKIN_CLASS = 'skins::GlowingHomeButtonSkin'
CARD_SKIN_CLASS = 'skins::HMenuGlowButtonSkin'
SKIN_DECLARATION = 'core.skins::AbstractButtonSkin'
SKIN_URI = 'core.skins:AbstractButtonSkin'
BUTTON_DECLARATION = 'core.components::Button'
BUTTON_URI = 'core.components:Button'
PROFILES = {
    'handleInput': ('2cc048dff5a5185a096dffaa66cd74425d10b8303fcff95a2118498c13886afb', 57, (2, 4, 11, 12)),
    'performSelect': ('a30336146f358d28a35659d98a394acdf3a2fff8c8bdc33d7dbbf5ef982fa6ae', 90, (3, 2, 11, 12)),
    'selectable': ('b6bba5a3c51328a77fa1c949233c560beb59a61d46f9d2b619939501ea221a06', 7, (1, 1, 11, 12)),
}


def _fail(reason):
    raise ValueError('current_home_select_predicate_' + reason)


class _PredicateReads(_LinkReads):
    """A local <=3000 read ceiling, without relaxing the generic reader API."""
    def __init__(self, read, base, maximum, seconds, *, current):
        super().__init__(read, base, min(maximum, 2000), seconds, current=current)
        self.maximum = maximum


def callback_null_condition(raw, *, build_id):
    """Only the supported build's low5==0x0c and zero object payload rule.

    Other union/padding bytes are preserved, not required to be all zero.
    This is a pure byte condition, not callable detection or an invocation.
    """
    if build_id != BUILD_ID or type(raw) is not bytes or len(raw) != 32:
        _fail('unsupported_callback_value')
    flags, = struct.unpack_from('<I', raw)
    payload, = struct.unpack_from('<Q', raw, 16)
    if flags & 0x1f != 0x0c or payload:
        _fail('unsupported_callback_value')
    return {'build_id': BUILD_ID, 'value_flags': hex(flags), 'object_payload': hex(payload), 'raw_hex': raw.hex(),
            'callback_value_is_null_for_supported_build': True,
            'callback_null_branch_conditionally_selected': True,
            'actual_invocation_verified': False, 'callable_verified': False}


def _exact_rows(view, chain, qname, name, kinds, *, alias=False):
    """Read all ancestry rows; match the caller's CURRENT pointer pair only."""
    identity = (_number(qname['interned_name']['node']), _number(qname['namespace']['address']))
    matches = []
    for group in chain:
        table, count, container = (group[key] for key in ('rows', 'count', 'address'))
        size = count * 64
        for start in range(0, size, 4096):
            raw = view.read(table + start, min(4096, size - start), container + 16, table, size)
            for row in decode_slot_rows(raw, group['base_index'] + start // 64):
                if (row['name_node'], row['namespace_pointer']) != identity:
                    continue
                relative = row['relative_index'] + start // 64
                row.update(name=name, relative_index=relative, row_address=hex(table + 64 * relative),
                    name_node=hex(identity[0]), namespace_pointer=hex(identity[1]), slot_container=hex(container))
                matches.append(row)
    if any(row['storage_kind'] not in kinds for row in matches):
        _fail('predicate_storage_unsupported:' + name)
    if len(matches) == 1:
        return matches
    if not alias or len(matches) != 2 or sorted(row['storage_kind'] for row in matches) != [12, 14]:
        _fail('exact_dispatch_ambiguous:' + name)
    # This exception belongs ONLY to public selectable and its exact getter.
    if (name != 'selectable' or qname['namespace']['kind_low4'] != 0
            or qname['namespace']['uri']['text'] != ''
            or matches[0]['slot_container'] != matches[1]['slot_container']
            or matches[0]['offset_or_index'] != matches[1]['offset_or_index']
            or bytes.fromhex(matches[0]['raw_hex'])[32:48] != bytes.fromhex(matches[1]['raw_hex'])[32:48]):
        _fail('getter_alias_disagrees')
    return matches


def _profile(method, name):
    body, code, rows = _body(method)
    sha, length, header = PROFILES[name]
    if (len(code) != length or hashlib.sha256(code).hexdigest() != sha
            or body.get('original_runtime_cursor_verified') is not True
            or tuple(body['header'][key] for key in
                     ('max_stack', 'local_count', 'init_scope_depth', 'max_scope_depth')) != header):
        _fail('original_profile_unsupported:' + name)
    decoded = decode_input_instructions(code)
    if len(rows) != len(decoded) or any(
            any(row.get(key) != actual.get(key) for key in ('offset', 'end', 'opcode', 'name', 'operands', 'target'))
            for row, actual in zip(rows, decoded)):
        _fail('original_instruction_disagrees:' + name)
    return {row['offset']: row for row in rows}


def _resolve_operands(view, origin, specs):
    result = {}
    for symbol, name, kind, uri in specs:
        try:
            result[name] = _resolve(view, origin, [(symbol, name, kind, uri)])[name]
        except ValueError as error:
            # Preserve the precise underlying cache/bounds/change reason and
            # identify which current call-site operand failed. Never materialize
            # a missing cache entry by asking the VM to execute a property.
            raise ValueError('current_home_select_predicate_qname:' + name + ':' + str(error)) from error
    return result


def _method(view, item, qname, name, declaration, *, getter=False):
    s, _owner, traits, _display = _same_item(item)
    chain = _containers(view, traits, s)
    rows = _exact_rows(view, chain, qname, name, (12, 14) if getter else (11,), alias=getter)
    table, dispatch = _dispatch(view, traits, s, chain, rows[0])
    if dispatch['declaration']['class']['qualified_name'] != declaration:
        _fail('declaring_class_unsupported:' + name)
    for row in rows[1:]:
        other_table, other_dispatch = _dispatch(view, traits, s, chain, row)
        if other_table != table or other_dispatch != dispatch:
            _fail('getter_alias_disagrees')
    dec = dispatch['declaration']
    original = OriginalABC(view.read, build_id=BUILD_ID, module_base=view.base,
        abc_file=_number(dec['abc_file']), file_owner_slot=_number(dec['abc_file_owner_slot']),
        max_reads=3000, max_seconds=view.seconds)
    body = original.method(dispatch['method_id'], max_code_bytes=PROFILES[name][1])
    method = {**dispatch, 'binding': rows[0], 'binding_aliases': rows,
        'original_body': body, 'instruction_symbols': read_input_instruction_symbols(original, body),
        'state': 'original_instructions_and_current_names'}
    method['original_file'] = original.evidence()
    _profile(method, name)
    if getter:
        method.update(getter_index_evidence=dict(GETTER_STORAGE_EVIDENCE),
            alias_scope='exact_public_selectable_same_current_getter_only',
            adjacent_setter_value_read=False, actual_invocation_verified=False,
            property_lookup_verified=False)
    return method, chain


def _field(view, item, row, size, declaring_file):
    s, slot, _traits, _display = _same_item(item)
    offset = row['offset_or_index']
    if type(offset) is not int or not 0x90 <= offset <= 4096 - size or size == 8 and offset % 8:
        _fail('predicate_storage_unsupported:' + row['name'])
    if struct.unpack_from('<Q', bytes.fromhex(row['raw_hex']), 40)[0] != declaring_file:
        _fail('predicate_declaring_file_disagrees:' + row['name'])
    raw = view.read(s + offset, size, slot, s, offset + size)
    return {'binding': row, 'address': hex(s + offset), 'owner_slot': hex(slot),
            'expected_owner': hex(s), 'span': offset + size, 'size': size, 'raw_hex': raw.hex()}


def _description(graph, item):
    result = graph.report_instance(item)
    result['class'] = graph.classes[item['traits']]
    return result


def _toggleable_getter(view, item, qname):
    """Explicit kind14 getter-side source, never a native lookup judgement.

    A same-QName kind13 setter row is recorded and rechecked, not dispatched.
    This policy does not change selectable's dedicated 12/14 exception.
    """
    s, _owner, traits, _display = _same_item(item)
    chain = _containers(view, traits, s)
    identity = (_number(qname['interned_name']['node']), _number(qname['namespace']['address']))
    matches = []
    for group in chain:
        table, count, container = (group[key] for key in ('rows', 'count', 'address'))
        size = count * 64
        for start in range(0, size, 4096):
            raw = view.read(table + start, min(4096, size - start), container + 16, table, size)
            for row in decode_slot_rows(raw, group['base_index'] + start // 64):
                if (row['name_node'], row['namespace_pointer']) == identity:
                    relative = row['relative_index'] + start // 64
                    row.update(name='toggleable', relative_index=relative,
                        row_address=hex(table + 64 * relative), name_node=hex(identity[0]),
                        namespace_pointer=hex(identity[1]), slot_container=hex(container))
                    matches.append(row)
    getters = [row for row in matches if row['storage_kind'] == 14]
    setters = [row for row in matches if row['storage_kind'] == 13]
    if (qname['namespace']['kind_low4'] != 0 or qname['namespace']['uri']['text'] != ''
            or len(getters) != 1 or len(setters) > 1 or len(matches) != len(getters) + len(setters)):
        _fail('toggleable_getter_side_ambiguous')
    row, = getters
    if setters and any(setter[key] != row[key] for setter in setters
                       for key in ('slot_container', 'offset_or_index')):
        _fail('toggleable_setter_row_disagrees')
    if setters and bytes.fromhex(setters[0]['raw_hex'])[32:48] != bytes.fromhex(row['raw_hex'])[32:48]:
        _fail('toggleable_setter_row_disagrees')
    _table, dispatch = _dispatch(view, traits, s, chain, row)
    if dispatch['declaration']['class']['qualified_name'] != BUTTON_DECLARATION:
        _fail('declaring_class_unsupported:toggleable')
    dec = dispatch['declaration']
    original = OriginalABC(view.read, build_id=BUILD_ID, module_base=view.base,
        abc_file=_number(dec['abc_file']), file_owner_slot=_number(dec['abc_file_owner_slot']),
        max_reads=3000, max_seconds=view.seconds)
    try:
        body = original.method(dispatch['method_id'], max_code_bytes=10)
        symbols = read_input_instruction_symbols(original, body)
    except OriginalABCError as error:
        _fail('toggleable_original_profile_unsupported:' + str(error))
    method = {**dispatch, 'binding': row, 'same_qname_setter_rows': setters,
        'original_body': body, 'instruction_symbols': symbols,
        'state': 'original_instructions_and_current_names', 'original_file': original.evidence(),
        'getter_index_evidence': dict(GETTER_STORAGE_EVIDENCE),
        'getter_selection_scope': 'explicit_kind14_getter_side_only_not_property_lookup',
        'adjacent_setter_value_read': False, 'actual_invocation_verified': False,
        'property_lookup_verified': False}
    checked_body, code, rows = _body(method)
    decoded = decode_input_instructions(code)
    if (checked_body.get('original_runtime_cursor_verified') is not True
            or tuple(checked_body['header'][key] for key in
                ('max_stack', 'local_count', 'init_scope_depth', 'max_scope_depth')) != (1, 1, 11, 12)
            or [instruction['name'] for instruction in decoded] !=
                ['getlocal0', 'pushscope', 'getlocal0', 'getproperty', 'returnvalue']
            or len(rows) != len(decoded) or any(any(row.get(key) != actual.get(key)
                for key in ('offset', 'end', 'opcode', 'name', 'operands', 'target'))
                for row, actual in zip(rows, decoded))):
        _fail('toggleable_original_profile_unsupported')
    # This is a structural supported profile, not a fabricated live body SHA.
    symbol = _symbol(rows[3], '_toggleable', kind=1, uri=BUTTON_URI)
    boolean_qname = _resolve_operands(view, dec, [(symbol, '_toggleable', 1, BUTTON_URI)])['_toggleable']
    boolean_row, = _exact_rows(view, chain, boolean_qname, '_toggleable', (5,))
    boolean = _field(view, item, boolean_row, 1, _number(dec['abc_file']))
    value = bytes.fromhex(boolean['raw_hex'])[0]
    if value not in (0, 1):
        _fail('noncanonical_toggleable_boolean')
    method['supported_profile'] = 'direct_this_protected_toggleable_boolean_return_v1'
    return {'getter': method, 'field_qname': boolean_qname, 'field': boolean,
            'source_bound_value': bool(value), 'property_lookup_verified': False,
            'actual_invocation_verified': False}


def read_current_home_select_predicate(io, *, candidate, focus_scope, named_original,
                                     input_method_link, max_reads=3000, max_seconds=3,
                                     include_select_endpoint=False):
    """Pending source-bound route; the caller owns final whole-packet acceptance."""
    session, phase = io.session, io.phase
    packet_id, base = session.packet_id, session.module_base
    if (type(include_select_endpoint) is not bool or session.build_id != BUILD_ID or type(max_reads) is not int or not 1 <= max_reads <= 3000
            or type(max_seconds) not in (int, float) or not math.isfinite(max_seconds)
            or not 0 < max_seconds <= 3):
        _fail('build_or_bounds_unsupported')
    original_inputs = deepcopy((candidate, focus_scope, named_original, input_method_link))

    def current():
        if (type(packet_id) is not int or packet_id <= 0 or io.session is not session
                or session.packet_id != packet_id or session.module_base != base or session.build_id != BUILD_ID
                or not phase or phase == 'discovery' or io.phase != phase
                or (candidate, focus_scope, named_original, input_method_link) != original_inputs):
            _fail('open_same_uncached_observation_required')

    def read(*key):
        current()
        value = io.read(*key)
        current()
        return value

    current()
    view = _PredicateReads(read, base, max_reads, max_seconds, current=current)
    adapter = SimpleNamespace(read=view.read, session=session, phase=phase,
        limits=SimpleNamespace(max_depth=32, max_nodes=64, max_children=256))
    try:
        chain = candidate['chain']
        if (candidate['root_class'] != 'MainMenuApp' or candidate['product_eligible'] is not False
                or candidate['target_mask_and_gate_pass'] is not True
                or _same_item(candidate['root']) != _same_item(focus_scope['root'])
                or _number(chain['root']) != _number(focus_scope['root']['display'])
                or candidate['details']['input_route']['chain'] != chain
                or input_method_link.get('kind') != 'current_home_input_method_link_research'
                or input_method_link.get('build_id') != BUILD_ID
                or input_method_link.get('native_packet_id') != packet_id
                or input_method_link.get('state') != 'pending_caller_packet_validation'
                or input_method_link.get('all_helper_callback_dependencies_rechecked') is not True
                or input_method_link.get('caller_interface_qname_identity_verified') is not True
                or input_method_link.get('product_eligible') is not False):
            _fail('current_registered_candidate_disagrees')
        actual_chain = RegisteredResourceChain(adapter, base, []).chain(
            _number(chain['resource']), _number(chain['resource_owner_slot']), _number(chain['manager']))
        if actual_chain != chain:
            _fail('current_resource_movie_root_disagrees')
        fresh_link = read_current_input_method_link(adapter, focus_scope=focus_scope,
            named_original=named_original, max_reads=256, max_seconds=max_seconds)
        leaf_class = focus_scope['current_focus']['class']['qualified_name']
        for key in ('item', 'root', 'caller_interface_qname', 'interface_binding',
                    'current_method_dispatch', 'declaring_original_body', 'fields'):
            if fresh_link[key] != input_method_link[key]:
                _fail('current_input_link_disagrees:' + key)
        callback = callback_null_condition(bytes.fromhex(fresh_link['fields']['_handleInputFunc']['raw_hex']),
                                           build_id=session.build_id)
        leaf_method, = named_original['methods']
        _leaf_operands(leaf_method)
        by_offset = {row['offset']: row for row in leaf_method['instruction_symbols']['instructions']}
        public = _symbol(by_offset[44], 'handleInput', kind=0, uri='')
        public_qname = _resolve_operands(view, leaf_method['declaration'], [(public, 'handleInput', 0, '')])['handleInput']
        graph = HelpPacket(None, adapter, base)
        leaf = graph.instance(*_same_item(named_original['item'])[:2], expected=named_original['item'], wanted_class=leaf_class)
        root = graph.instance(*_same_item(candidate['root'])[:2], expected=candidate['root'], wanted_class='MainMenuApp')
        graph.ascend(leaf['display'], root['display'])
        skin_slot = fresh_link['fields']['_skin']
        skin_s, = struct.unpack('<Q', bytes.fromhex(skin_slot['raw_hex']))
        _ptr(skin_s, 'skin_reference')
        # R72 separately observed the card's exact inherited original bodies.
        # This opt-in still rebinds all current slots, originals and reverse
        # ownership in this packet; past body equality supplies no current value.
        expected_skin = CARD_SKIN_CLASS if leaf_class == CARD_LEAF_CLASS else SKIN_CLASS
        skin = graph.instance(skin_s, _number(skin_slot['address']), wanted_class=expected_skin)
        graph.ascend(skin['display'], leaf['display'])
        for item in (leaf, root, skin):
            if view.q(item['display'] + 0x20, item['as3'] + 0x88, item['display'], 0xe8) != _number(chain['script_root']):
                _fail('current_script_root_disagrees')
        skin_description = _description(graph, skin)
        handler, skin_chain = _method(view, skin_description, public_qname, 'handleInput', SKIN_DECLARATION)
        handler_rows = _profile(handler, 'handleInput')
        perform_symbol = _symbol(handler_rows[49], 'performSelect', kind=1, uri=SKIN_URI)
        perform_qname = _resolve_operands(view, handler['declaration'],
            [(perform_symbol, 'performSelect', 1, SKIN_URI)])['performSelect']
        perform, skin_chain = _method(view, skin_description, perform_qname, 'performSelect', SKIN_DECLARATION)
        perform_rows = _profile(perform, 'performSelect')
        specs = [(perform_rows[6], '_button', 1, SKIN_URI), (perform_rows[9], 'selectable', 0, ''),
                 (perform_rows[20], 'toggleable', 0, ''), (perform_rows[31], 'toggle', 0, ''),
                 (perform_rows[43], 'select', 0, ''), (perform_rows[85], 'selectWhenDisabled', 0, '')]
        operands = [( _symbol(row, name, kind=kind, uri=uri), name, kind, uri)
                    for row, name, kind, uri in specs]
        for offset in (17, 28, 40, 82):
            if _symbol(perform_rows[offset], '_button', kind=1, uri=SKIN_URI) != operands[0][0]:
                _fail('repeated_reverse_button_operand_disagrees')
        qnames = _resolve_operands(view, perform['declaration'], operands)
        reverse_row, = _exact_rows(view, skin_chain, qnames['_button'], '_button', (3,))
        reverse_field = _field(view, skin_description, reverse_row, 8,
                               _number(perform['declaration']['abc_file']))
        reverse_s, = struct.unpack('<Q', bytes.fromhex(reverse_field['raw_hex']))
        reverse = graph.instance(reverse_s, _number(reverse_field['address']), wanted_class=leaf_class)
        if any(reverse[key] != leaf[key] for key in ('as3', 'traits', 'display')):
            _fail('reverse_button_mismatch')
        reverse_description = _description(graph, reverse)
        getter, button_chain = _method(view, reverse_description, qnames['selectable'], 'selectable',
            BUTTON_DECLARATION, getter=True)
        getter_rows = _profile(getter, 'selectable')
        boolean_symbol = _symbol(getter_rows[3], '_selectable', kind=1, uri=BUTTON_URI)
        boolean_qname = _resolve_operands(view, getter['declaration'],
            [(boolean_symbol, '_selectable', 1, BUTTON_URI)])['_selectable']
        boolean_row, = _exact_rows(view, button_chain, boolean_qname, '_selectable', (5,))
        boolean = _field(view, reverse_description, boolean_row, 1,
                         _number(getter['declaration']['abc_file']))
        raw_boolean = bytes.fromhex(boolean['raw_hex'])[0]
        if raw_boolean not in (0, 1):
            _fail('noncanonical_predicate_boolean')
        toggleable = (_toggleable_getter(view, reverse_description, qnames['toggleable'])
                      if raw_boolean else None)
        endpoint = None
        if include_select_endpoint:
            if not raw_boolean or toggleable['source_bound_value'] is not False:
                _fail('select_endpoint_branch_not_selected')
            call = perform_rows[43]
            if call.get('name') != 'callpropvoid' or call.get('operands', [None])[-1] != 0:
                _fail('select_endpoint_call_shape_invalid')
            # The QName is the current exact operand already re-derived from
            # this packet's verified performSelect original body.
            select_row, = _exact_rows(view, button_chain, qnames['select'], 'select', (11,))
            select_table, select_dispatch = _dispatch(view, reverse['traits'], reverse['as3'],
                                                       button_chain, select_row)
            select_dec = select_dispatch['declaration']
            select_original = OriginalABC(view.read, build_id=BUILD_ID, module_base=base,
                abc_file=_number(select_dec['abc_file']),
                file_owner_slot=_number(select_dec['abc_file_owner_slot']),
                max_reads=3000, max_seconds=max_seconds)
            select_body = select_original.method(select_dispatch['method_id'], max_code_bytes=1024)
            select_symbols = read_input_instruction_symbols(select_original, select_body)
            endpoint = {'instruction_symbols': select_symbols, 'function_executed': False,
                'operand_qname': deepcopy(qnames['select']), 'binding': select_row,
                'method_table': select_table, 'current_dispatch': select_dispatch,
                'original_body': select_body, 'condition': 'select_at_43',
                'property_lookup_verified': False, 'actual_invocation_verified': False,
                'enabled': None, 'activation_available': None, 'product_eligible': False}
        # Every dependency, including ABC bodies/constant names and both alias
        # rows, belongs to this one ledger and receives an uncached final read.
        view.finish()
        current()
    except (KeyError, TypeError, AttributeError, struct.error) as error:
        raise ValueError('current_home_select_predicate_evidence_shape_invalid') from error
    result = {'schema': 1, 'kind': 'current_home_select_predicate_link_research', 'source': 'native_research',
        'build_id': BUILD_ID, 'native_packet_id': packet_id, 'state': 'pending_caller_packet_validation',
        'chain': deepcopy(chain), 'root': deepcopy(candidate['root']), 'focus_item': deepcopy(named_original['item']),
        'skin_item': skin_description, 'reverse_button_item': reverse_description,
        'input_method_link': fresh_link, 'callback_condition': callback,
        'skin_public_handle_input_qname': public_qname, 'skin_handle_input': handler,
        'perform_select_qname': perform_qname, 'perform_select': perform,
        'perform_select_operand_qnames': qnames, 'reverse_button_field': reverse_field,
        'selectable_getter': getter, 'selectable_field_qname': boolean_qname, 'selectable_field': boolean,
        'source_bound_selectable_value': bool(raw_boolean), 'method_predicate_result': None,
        'conditional_original_branch': 'selectable_true_path' if raw_boolean else 'select_when_disabled_path',
        'toggleable_predicate': toggleable,
        'source_bound_toggleable_value': toggleable['source_bound_value'] if toggleable else None,
        'conditional_original_endpoint': ('toggle_at_31' if toggleable['source_bound_value'] else 'select_at_43')
            if toggleable else None,
        'branch_endpoint_dispatch_verified': False, 'property_lookup_verified': False,
        'activation_available': None, 'enabled': None, 'product_eligible': False,
        'actual_invocation_verified': False, 'global_focus_verified': False, 'modal_order_verified': False,
        'atomic_snapshot': False, 'aba_excluded': False, 'object_lifetime': 'unproven',
        'additional_read_count': view.count, 'unique_read_count': len(view.dependencies),
        'all_helper_callback_dependencies_rechecked': True,
        'caller_current_registration_recheck_required': True, 'caller_uncached_recheck_required': True,
        'caller_current_owner_recheck_required': True, 'caller_native_end_required': True,
        'caller_coordinator_recheck_required': True, 'caller_source_closure_recheck_required': True}
    if include_select_endpoint:
        result['select_endpoint'] = endpoint
    return result
