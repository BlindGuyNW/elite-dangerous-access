"""Current Movie FocusManager getter/propagation-ceiling evidence, read only.

The caller supplies its SAME-PACKET read_focus_manager_current result. Values
in that result are not accepted as fresh: the current file/domain QName,
global/Class.instance ownership, native type, complete current catalog,
MethodTable and original getFocus/bubbleInputThroughFocusChain bodies are
read again. Protected field QName cache pointers must match current slot rows.

Two exact current-build bubble profiles are supported: 223 bytes from the
settings captures and 221 bytes from the post-discard diagnostic. The latter
uses shorter U30 QName operands, with the same 92-operation/branch graph.
Neither arbitrary QName renumbering nor a merely similar body is accepted.
Its conditional ceiling is not visual Z-order or actual input delivery. This
helper itself does not prove the interface parent getter; button_focus_scope
separately composes that narrow current Button-to-owned-HMenu connection.
No global logical-chain or topmost-modal claim is made here.

No process, VM, filesystem, input or speech API is used. The enclosing current
callback/Resource/Movie/root binding remains the caller's obligation. An
uncached phase, final owner/late-text checks, native packet end and coordinator
validation are required. Discard the whole result on any later failure. A read
epoch is not an object birth/death generation, atomicity or an ABA guarantee.
"""
from __future__ import annotations

import hashlib
import struct
import time
from types import SimpleNamespace

from native.as3_catalog import BUILD_ID
from native.abc_input_instructions import decode_input_instructions
from native.current_menu_probe import Limits
from native.dropdown_expansion import _qname
from native.focus_manager_current import _method, _own_row
from native.focus_manager_domain import DomainReader, _ptr
from native.focus_manager_static import number, read_focus_manager_static
from native.menu_discovery import DiscoveryPacket

BUBBLE_SHA256 = 'e7fc2d5d157fed4cc6f55a1ddd83e005e757fc3838f2319239d5a175b73fe528'
BUBBLE_221_SHA256 = 'aea1e7fe8658357975362c9eeeee07845fb221c461c626f266a9f37103823127'
BUBBLE_PROFILES = {
    BUBBLE_SHA256: {
        'id': 'current_build_bubble_223', 'code_length': 223,
        'branches': ((28, 'ifne', 51), (62, 'jump', 199), (90, 'iffalse', 122),
            (118, 'jump', 204), (129, 'iffalse', 152), (184, 'ifeq', 199),
            (193, 'ifne', 199), (200, 'iftrue', 66)),
        'boundaries': ((49, 'pushfalse'), (50, 'returnvalue'), (150, 'pushtrue'),
            (151, 'returnvalue'), (169, 'getlocal2'), (172, 'setlocal3'),
            (173, 'getlocal2'), (178, 'setlocal2'), (192, 'getlocal3'),
            (197, 'pushfalse'), (198, 'returnvalue')),
        'fields': ((24, '_currentFocus'), (52, '_currentFocus'),
            (87, '_focusLockedGlobally'), (180, '_focusLockedAbove'), (189, '_focusLockedAbove')),
        'interfaces': ((114, 'callpropvoid', 'handleInput'),
            (125, 'callproperty', 'handleInput'), (174, 'getproperty', 'parentFocusElement')),
        'coercions': (55, 59, 170, 176),
    },
    BUBBLE_221_SHA256: {
        'id': 'current_build_bubble_221', 'code_length': 221,
        'branches': ((28, 'ifne', 51), (62, 'jump', 197), (90, 'iffalse', 121),
            (117, 'jump', 202), (127, 'iffalse', 150), (182, 'ifeq', 197),
            (191, 'ifne', 197), (198, 'iftrue', 66)),
        'boundaries': ((49, 'pushfalse'), (50, 'returnvalue'), (148, 'pushtrue'),
            (149, 'returnvalue'), (167, 'getlocal2'), (170, 'setlocal3'),
            (171, 'getlocal2'), (176, 'setlocal2'), (190, 'getlocal3'),
            (195, 'pushfalse'), (196, 'returnvalue')),
        'fields': ((24, '_currentFocus'), (52, '_currentFocus'),
            (87, '_focusLockedGlobally'), (178, '_focusLockedAbove'), (187, '_focusLockedAbove')),
        'interfaces': ((114, 'callpropvoid', 'handleInput'),
            (124, 'callproperty', 'handleInput'), (172, 'getproperty', 'parentFocusElement')),
        'coercions': (55, 59, 168, 174),
    },
}
FIELDS = {'_currentFocus': 3, '_focusLockedGlobally': 5, '_focusLockedAbove': 3}


def _fail(reason):
    raise ValueError('focus_input_scope_' + reason)


class ScopeReads(DomainReader):
    def __init__(self, read, base, maximum, seconds, *, batch_recheck=None):
        if type(maximum) is not int or not 1 <= maximum <= 3000:
            _fail('read_limit_invalid')
        super().__init__(read, base, min(maximum, 2000), seconds, batch_recheck=batch_recheck)
        self.maximum = maximum
        self.limits = Limits(max_requests=3000, max_seconds=3, max_depth=32, max_children=256)


def _symbol(row, name, *, kind=3, uri=''):
    symbol = row.get('multiname', {})
    ns = symbol.get('original_namespace', {})
    if (symbol.get('kind') != 0 or symbol.get('auxiliary') != 0xffffffff or
            symbol.get('string', {}).get('text') != name or
            ns.get('native_kind') != kind or ns.get('uri_text') != uri):
        _fail('original_qname_mismatch:' + name)
    return symbol


def _body(method):
    if method.get('state') != 'original_instructions_and_current_names':
        _fail('original_body_unavailable')
    body = method['original_body']
    code = bytes.fromhex(body['code_hex'])
    if (body['header']['code_length'] != len(code) or
            body['code_sha256'] != hashlib.sha256(code).hexdigest() or
            body['exceptions'] or body['trait_count'] != 0):
        _fail('original_body_integrity_or_exception')
    return body, code, method['instruction_symbols']['instructions']


def _get_focus_symbol(method):
    body, _, rows = _body(method)
    header = body['header']
    if ([row['name'] for row in rows] !=
            ['getlocal0', 'pushscope', 'getlocal0', 'getproperty', 'returnvalue'] or
            header['max_stack'] != 1 or header['local_count'] != 1 or
            header['max_scope_depth'] != header['init_scope_depth'] + 1 or
            any(row['operands'] for i, row in enumerate(rows) if i != 3) or
            len(rows[3]['operands']) != 1):
        _fail('get_focus_not_simple_current_field_getter')
    return _symbol(rows[3], '_currentFocus')


def _bubble_profile(body, code):
    h = body['header']
    profile = BUBBLE_PROFILES.get(hashlib.sha256(code).hexdigest())
    if (profile is None or len(code) != profile['code_length'] or
            (h['max_stack'], h['local_count'], h['init_scope_depth'], h['max_scope_depth']) != (3, 4, 5, 6)):
        _fail('bubble_cfg_unsupported')
    return profile


def _bubble_symbols(method):
    """Validate one exact CFG profile and the current file's field/interface QNames."""
    body, code, rows = _body(method)
    profile = _bubble_profile(body, code)
    decoded = decode_input_instructions(code)
    if len(rows) != len(decoded):
        _fail('bubble_instruction_description_mismatch')
    for actual, supplied in zip(decoded, rows):
        if any(actual.get(k) != supplied.get(k) for k in ('offset', 'end', 'opcode', 'name', 'operands', 'target')):
            _fail('bubble_instruction_description_mismatch')
        symbol = supplied.get('multiname')
        if symbol is not None and (not actual['operands'] or symbol.get('index') != actual['operands'][0]):
            _fail('bubble_instruction_symbol_index_mismatch')
    by_offset = {row['offset']: row for row in rows}
    if len(by_offset) != len(rows):
        _fail('duplicate_instruction_offset')
    for offset, opname, target in profile['branches']:
        row = by_offset[offset]
        if row['name'] != opname or row.get('target') != target:
            _fail('bubble_branch_description_mismatch')
    for offset, opname in profile['boundaries']:
        if by_offset[offset]['name'] != opname:
            _fail('bubble_boundary_description_mismatch')
    output = {}
    for offset, name in profile['fields']:
        row = by_offset[offset]
        if row['name'] != 'getproperty':
            _fail('bubble_field_read_mismatch')
        symbol = _symbol(row, name)
        if name in output and output[name] != symbol:
            _fail('bubble_same_field_qname_disagrees')
        output[name] = symbol
    for offset, opname, name in profile['interfaces']:
        row = by_offset[offset]
        if row['name'] != opname:
            _fail('bubble_interface_operation_mismatch')
        _symbol(row, name, kind=0, uri='core.focus:IFocusElement')
    for offset in profile['coercions']:
        row = by_offset[offset]
        if row['name'] != 'coerce':
            _fail('bubble_interface_coercion_mismatch')
        _symbol(row, 'IFocusElement', kind=0, uri='core.focus')
    return output


def _field(view, instance, file, file_slot, abc, symbol, name):
    row = _own_row(instance, name)
    expected_kind = FIELDS[name]
    if (row['storage_kind'] != expected_kind or
            struct.unpack_from('<Q', bytes.fromhex(row['raw_hex']), 40)[0] != file):
        _fail('field_storage_or_file_mismatch:' + name)
    qname = _qname(view, file, file_slot, abc, symbol, name, 3, '')
    if (row['name_node'] != qname['interned_name']['node'] or
            row['namespace_pointer'] != qname['namespace']['address']):
        _fail('field_current_qname_pointer_mismatch:' + name)
    s, slot = number(instance['address']), number(instance['owner_slot'])
    offset = row['offset_or_index']
    size = 1 if expected_kind == 5 else 8
    minimum = instance['native_base_proof'].get('base_size', 0x40)
    if type(offset) is not int or not minimum <= offset <= 4096 - size:
        _fail('field_offset_invalid:' + name)
    raw = view.read(s + offset, size, slot, s, 4096)
    if expected_kind == 5:
        if raw not in (b'\0', b'\1'):
            _fail('noncanonical_boolean:' + name)
        value = bool(raw[0])
    else:
        value = struct.unpack('<Q', raw)[0]
        if value:
            _ptr(value, name + '_strong_reference')
    return {'binding': row, 'runtime_qname': qname, 'address': hex(s + offset),
        'owner_slot': hex(slot), 'owner': hex(s), 'span': 4096, 'raw_hex': raw.hex(),
        'value': value if expected_kind == 5 else hex(value),
        'current_qname_pointer_identity_verified': True}


def _identity(item):
    return tuple(_ptr(number(item[key]), key) for key in ('as3', 'traits', 'display'))


def read_focus_input_scope(io, *, build_id, module_base, current_result,
                          expected_scope_item=None, max_reads=3000, max_seconds=3,
                          _focus_type_fields_only=False):
    """Return a fresh local getter/conditional-ceiling proof, pending outer gates.

    io.read is the owner-anchored five-argument callback. A discovery/cache phase
    is rejected. expected_scope_item, if supplied, is a current owned display
    item; both its real owner slot and the current lock slot are checked.
    Missing/null current focus and unsupported bodies fail without fallback.
    A null ceiling is reported as null, never as absence of every modal.
    """
    if build_id != BUILD_ID:
        _fail('unsupported_build')
    if getattr(io, 'phase', None) == 'discovery':
        _fail('uncached_phase_required')
    view = ScopeReads(io.read, module_base, max_reads, max_seconds,
                      batch_recheck=getattr(io, 'batch_heap_recheck', None))
    try:
        if (current_result.get('build_id') != BUILD_ID or
                current_result.get('state') != 'current_named_reference_with_display_root_membership'):
            _fail('current_focus_result_required')
        old_static = current_result['focus_manager_static']
        domain = old_static['domain']
        file, file_slot = number(domain['abc_file']), number(domain['file_owner_slot'])
        # These are lookup selectors from the caller's current source, not
        # trusted field values. The full typed domain/global/Class route and
        # its current name/namespace caches are read afresh below. The caller
        # still owns the enclosing OnInputButton method/Resource provenance.
        selectors = {'abc_file': hex(file), 'abc_file_owner_slot': hex(file_slot),
            'instruction_symbols': {'instructions': [
            {'name': 'getlex', 'multiname': domain['qname']},
            {'name': 'getproperty', 'multiname': old_static['instance_binding']['qname']['original']}]}}
        static = read_focus_manager_static(view.read, build_id=BUILD_ID, module_base=module_base,
            abc_file=file, file_owner_slot=file_slot, method=selectors,
            max_reads=2000, max_seconds=max_seconds,
            _focus_type_fields_only=_focus_type_fields_only, _batch_recheck=view.child_batch_recheck)
        if static['state'] != 'current_named_static_instance_reference' or not static.get('current_instance'):
            _fail('current_static_instance_not_materialized')
        instance = static['current_instance']
        old_instance = old_static['current_instance']
        if any(number(instance[key]) != number(old_instance[key])
               for key in ('address', 'owner_slot', 'instance_traits')):
            _fail('current_instance_changed_since_source')
        if instance['class_name']['qualified_name'] != 'core.focus::FocusManager':
            _fail('current_class_mismatch')
        public = static['instance_binding']['qname']['namespace']
        methods = {}
        for name in ('getFocus', 'bubbleInputThroughFocusChain'):
            row = _own_row(instance, name)
            if row['storage_kind'] != 11:
                _fail('current_method_storage:' + name)
            methods[name] = _method(view, instance, row, file, public)
        getter_symbol = _get_focus_symbol(methods['getFocus'])
        symbols = _bubble_symbols(methods['bubbleInputThroughFocusChain'])
        bubble_body, bubble_code, _ = _body(methods['bubbleInputThroughFocusChain'])
        bubble_profile = _bubble_profile(bubble_body, bubble_code)
        if getter_symbol != symbols['_currentFocus']:
            _fail('getter_and_bubble_current_focus_qname_disagree')
        abc = view.q(file + 0xa0, file_slot, file, 0x148)
        view.typed(abc, file + 0xa0, 0x188, 'abc')
        fields = {name: _field(view, instance, file, file_slot, abc, symbols[name], name)
                  for name in FIELDS}
        focus = number(fields['_currentFocus']['value'])
        if not focus:
            _fail('current_focus_null_no_previous_focus_fallback')
        previous_focus = current_result['current_focus']
        if focus != number(previous_focus['as3']):
            _fail('current_focus_changed_since_source')
        root_source = previous_focus['root']
        root_d = number(root_source['display'])
        packet = DiscoveryPacket(SimpleNamespace(read=view.read, limits=view.limits), module_base)
        root = packet.instance(number(root_source['as3']), number(root_source['owner_slot']),
            expected=root_source, wanted_class=root_source['class']['qualified_name'])
        leaf = packet.instance(focus, number(fields['_currentFocus']['address']), expected=previous_focus)
        packet.class_name(leaf)
        focus_path = packet.ascend(leaf['display'], root_d)
        if _identity(packet.describe(root)) != _identity(root_source):
            _fail('current_root_changed')
        ceiling_value = number(fields['_focusLockedAbove']['value'])
        ceiling = ceiling_path = None
        if ceiling_value:
            ceiling = packet.instance(ceiling_value, number(fields['_focusLockedAbove']['address']))
            packet.class_name(ceiling)
            ceiling_path = packet.ascend(ceiling['display'], root_d)
        if expected_scope_item is not None:
            if ceiling is None or _identity(packet.describe(ceiling)) != _identity(expected_scope_item):
                _fail('expected_scope_reference_mismatch')
            other = packet.instance(number(expected_scope_item['as3']),
                number(expected_scope_item['owner_slot']), expected=expected_scope_item)
            packet.class_name(other)
            if (packet.describe(other)['class']['qualified_name'] !=
                    expected_scope_item['class']['qualified_name'] or
                    _identity(packet.describe(other)) != _identity(packet.describe(ceiling))):
                _fail('expected_scope_type_or_owner_mismatch')
        view.finish()
    except (KeyError, TypeError, AttributeError, struct.error) as error:
        raise ValueError('focus_input_scope_evidence_shape_invalid') from error
    view.deadline()
    locked = fields['_focusLockedGlobally']['value']
    return {'schema': 1, 'kind': 'current_movie_focus_input_scope_evidence', 'build_id': BUILD_ID,
        'source': 'native_research', 'state': 'pending_caller_packet_validation', 'pending': True,
        'current_instance': {'as3': instance['address'], 'owner_slot': instance['owner_slot'],
            'traits': instance['instance_traits'], 'class': instance['class_name']},
        'current_focus': packet.describe(leaf), 'root': packet.describe(root),
        'focus_display_path': [hex(node['address']) for node in focus_path],
        'propagation_ceiling': packet.describe(ceiling) if ceiling else None,
        'ceiling_display_path': [hex(node['address']) for node in ceiling_path] if ceiling_path else None,
        'current_fields': fields, 'current_methods': methods,
        'fresh_static_source': static, 'get_focus_field_representation_verified': True,
        'bubble_original_control_flow_verified': True,
        'bubble_control_flow_profile': {'id': bubble_profile['id'],
            'code_length': bubble_profile['code_length'], 'code_sha256': bubble_body['code_sha256'],
            'parent_focus_element_getproperty_offset': bubble_profile['interfaces'][-1][0],
            'supported_profile_only': True, 'arbitrary_cfg_or_qname_reindexing_supported': False},
        'propagation_ceiling_reference_verified': ceiling is not None,
        'expected_owned_scope_identity_matched': expected_scope_item is not None,
        'snapshot_rule': 'current_element_only' if locked else 'bubble_until_handled_or_matching_ceiling_or_null_parent',
        'rule_conditions': {'locked_globally': locked,
            'ceiling_stops_above_current_element_only_if_reached': True,
            'handle_input_return_may_stop_earlier': True},
        'logical_parent_getter_verified': False, 'logical_propagation_chain_verified': False,
        'current_input_target_verified': False, 'actual_event_delivery_verified': False,
        'default_prevention_resolved': False, 'global_focus_verified': False,
        'topmost_dialog_verified': False, 'modal_order_verified': False, 'product_eligible': False,
        'function_executed': False, 'atomic_snapshot': False, 'aba_excluded': False,
        'object_lifetime': 'unproven', 'generation': None,
        'all_helper_callback_dependencies_rechecked': True,
        'read_count': view.count, 'elapsed_seconds': time.monotonic() - view.started,
        'caller_current_callback_resource_root_binding_required': True,
        'caller_uncached_recheck_required': True, 'caller_current_owner_recheck_required': True,
        'caller_late_text_validation_required': True, 'caller_native_end_required': True,
        'caller_coordinator_recheck_required': True}
