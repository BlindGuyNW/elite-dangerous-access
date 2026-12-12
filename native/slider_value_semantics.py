"""Current SliderItemRenderer numeric getter/field evidence, without VM calls.

The caller supplies a current ControlOptionsPacket, its current root chain and
an item already registered in that packet. This helper uses fresh local caches
and an uncached callback phase. It reads the four exact public getter rows,
their current declaring SliderBase MethodTable Values and original ABC bodies.
Only ``this.<protected numeric field>`` five-instruction getters are supported.
The original file's current interned-name and namespace cache pointers must
match the actual current field row; matching spelling alone is insufficient.

Offsets, method IDs and object addresses are never supplied as configuration.
All helper callback dependencies are compared again, within its read/time
budget. The outer packet must still finish its uncached recheck, current root/
owner-chain verification, native end and coordinator validation. Discard this
whole result if any of those fails. This proves a narrow read representation,
not VM execution, global focus/modal order, lifetime or a persisted game setting.
The increment getter is not proof of the change caused by one key press. Units,
including degrees for a Field of View label, remain unknown.
"""
from __future__ import annotations

import math
import struct
import time
from types import SimpleNamespace

from native.as3_catalog import BUILD_ID
from native.control_options_probe import ControlOptionsPacket
from native.current_object_fields import read_current_object_fields
from native.current_object_methods import _number, read_current_object_methods
from native.current_object_original_abc import read_current_object_original_abc
from native.dropdown_expansion import _qname
from native.focus_manager_domain import DomainReader, _ptr

SLIDER = 'frontend.components::SliderItemRenderer'
DECLARING = 'core.components::SliderBase'
GETTERS = (
    ('currValue', '_currValue', 'current_value'),
    ('minValue', '_minValue', 'minimum'),
    ('maxValue', '_maxValue', 'maximum'),
    ('incrementValue', '_incrementValue', 'increment'),
)
IDENTITY = ('as3', 'owner_slot', 'traits', 'display')
OPS = ['getlocal0', 'pushscope', 'getlocal0', 'getproperty', 'returnvalue']


def _fail(reason):
    raise ValueError('slider_value_' + reason)


def _identity(item):
    if not isinstance(item, dict):
        _fail('current_item_required')
    try:
        identity = tuple(_number(item[key]) for key in IDENTITY)
        for value in identity:
            _ptr(value, 'slider_identity')
        return identity
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError('slider_value_item_identity_invalid') from error


class _Reads:
    """One budget and byte-consistency set over all nested pure readers."""

    def __init__(self, read, maximum, seconds):
        if (not callable(read) or type(maximum) is not int or not 1 <= maximum <= 6000 or
                type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0 < seconds <= 3):
            _fail('read_or_time_limit_invalid')
        self.reader, self.maximum, self.seconds = read, maximum, seconds
        self.started, self.count = time.monotonic(), 0
        self.dependencies, self.bytes = {}, {}

    def deadline(self):
        delta = time.monotonic() - self.started
        if delta < 0 or delta >= self.seconds:
            _fail('deadline')

    def read(self, address, size, slot, owner, span):
        self.deadline()
        _ptr(address, 'slider_address', 1); _ptr(slot, 'slider_owner_slot')
        _ptr(owner, 'slider_owner', 1)
        if (type(size) is not int or not 1 <= size <= 4096 or type(span) is not int or
                not 1 <= span <= 1048576 or not owner <= address < address + size <= owner + span < 1 << 47):
            _fail('read_bounds')
        if self.count >= self.maximum:
            _fail('read_limit')
        self.count += 1
        raw = self.reader(address, size, slot, owner, span)
        self.deadline()
        if type(raw) is not bytes or len(raw) != size:
            _fail('short_read')
        for index, value in enumerate(raw):
            if self.bytes.setdefault(address + index, value) != value:
                _fail('dependency_changed')
        self.dependencies.setdefault((address, size, slot, owner, span), raw)
        return raw

    def finish(self):
        for request, raw in reversed(list(self.dependencies.items())):
            if self.read(*request) != raw:
                _fail('dependency_changed')
        self.deadline()


def _getter(method, expected_name):
    body, symbols = method['original_body'], method['instruction_symbols']
    instructions, header = symbols['instructions'], body['header']
    if (method['state'] != 'original_instructions_and_current_names' or
            method['declaration']['class']['qualified_name'] != DECLARING or
            method['binding']['storage_kind'] != 12 or
            method['accessor_side'] != 'current_getter_metadata_index' or
            [row['name'] for row in instructions] != OPS or
            header['max_stack'] != 1 or header['local_count'] != 1 or
            header['max_scope_depth'] != header['init_scope_depth'] + 1 or
            body['exceptions'] or body['trait_count'] != 0 or
            any(row['operands'] for row in instructions if row['name'] != 'getproperty') or
            len(instructions[3]['operands']) != 1):
        _fail('getter_body_or_declaration_unsupported:' + expected_name)
    symbol = instructions[3]['multiname']
    if symbol.get('string', {}).get('text') != expected_name:
        _fail('getter_field_name_mismatch:' + expected_name)
    return symbol


def _bind_field(view, metadata, method, symbol, field, name):
    dec = method['declaration']
    file, file_slot = _number(dec['abc_file']), _number(dec['abc_file_owner_slot'])
    abc = view.q(file + 0xa0, file_slot, file, 0x148)
    view.typed(abc, file + 0xa0, 0x188, 'abc')
    # Native namespace kind 3, empty URI is the current protected QName, not
    # public/private by spelling. Its actual current pointer is decisive.
    qname = _qname(view, file, file_slot, abc, symbol, name, 3, '')
    matches = [(group, row) for group in metadata['catalog']['containers']
               for row in group['slots'] if row.get('name') == name]
    if len(matches) != 1:
        _fail('field_name_missing_or_ambiguous:' + name)
    group, row = matches[0]
    if (row['storage_kind'] != 8 or row['storage'] != 'number' or
            _number(group['address']) != _number(dec['traits']) + 0x28 or
            row['name_node'] != qname['interned_name']['node'] or
            row['namespace_pointer'] != qname['namespace']['address'] or
            field['storage'] != 'number' or field['row_address'] != row['row_address'] or
            field['row_raw_hex'] != row['raw_hex'] or
            field['namespace_pointer'] != row['namespace_pointer'] or
            _number(field['offset']) != row['offset_or_index']):
        _fail('current_qname_field_binding_mismatch:' + name)
    raw = bytes.fromhex(field['row_raw_hex'])
    if (len(raw) != 64 or struct.unpack_from('<Q', raw)[0] != _number(qname['interned_name']['node']) or
            struct.unpack_from('<Q', raw, 24)[0] != _number(qname['namespace']['address'])):
        _fail('field_raw_identity_mismatch:' + name)
    return {'getter': method, 'runtime_qname': qname, 'field': field,
            'declaring_container': group['address'], 'current_qname_pointer_identity_verified': True}


def read_slider_value_semantics(packet, chain, item, *, max_reads=6000, max_seconds=3):
    """Return finite current/min/max/increment evidence pending outer gates.

    ``packet.io.phase`` must not be ``discovery`` (WatchReads caches in that
    phase). A caller's different uncached phase is preserved, never changed.
    No caption, physical unit, input step behavior or availability is inferred.
    """
    if not isinstance(chain, dict) or not isinstance(packet, ControlOptionsPacket):
        _fail('current_options_packet_and_chain_required')
    if getattr(packet.io, 'phase', None) == 'discovery':
        _fail('uncached_callback_phase_required')
    identity = _identity(item)
    registered = packet.instances.get(identity[0])
    if registered is None or _identity(registered) != identity:
        _fail('item_not_registered_in_current_packet')
    io = _Reads(packet.io.read, max_reads, max_seconds)
    view = DomainReader(io.read, packet.base, 1500, max_seconds)
    # Do not trust source packet's cached type/catalog/parent/field values.
    fresh = ControlOptionsPacket(SimpleNamespace(read=io.read, limits=packet.io.limits), packet.base)
    try:
        current = fresh.instance(identity[0], identity[1], expected=item, wanted_class=SLIDER)
        root_d, root_slot, stage, script, movie = (_number(chain[key]) for key in
            ('root', 'root_owner_slot', 'stage', 'script_root', 'movie'))
        if root_slot != stage + 0x110:
            _fail('root_owner_slot_mismatch')
        if (view.q(script + 0x198, movie + 0x18, script, 0x1a0) != stage or
                view.q(stage, script + 0x198, stage, 0x118) != packet.base + 0x04df3478 or
                view.q(stage + 0x110, script + 0x198, stage, 0x118) != root_d):
            _fail('current_stage_root_changed')
        root = fresh.from_display(root_d, root_slot, wanted_class='OptionScreen2App')
        if (fresh.nodes[root_d]['parent'] != stage or
                view.q(current['display'] + 0x20, current['as3'] + 0x88, current['display'], 0xe8) != script):
            _fail('root_membership_or_script_changed')
        path = fresh.ascend(current['display'], root_d)
        if fresh.value(root, 'isOpen', 'boolean') is not True or fresh.value(root, 'isClosing', 'boolean') is not False:
            _fail('root_closed_or_closing')
        metadata = read_current_object_methods(io.read, build_id=BUILD_ID, module_base=packet.base,
            item=fresh.describe(current), expected_class=SLIDER, method_container_count=3,
            max_reads=2000)
        original = read_current_object_original_abc(io.read, build_id=BUILD_ID, module_base=packet.base,
            metadata=metadata, selectors=[{'name': getter, 'namespace_kind_low4': 0,
                'namespace_uri': '', 'storage_kind': 12} for getter, _, _ in GETTERS])
        raw = read_current_object_fields(fresh, current, [name for _, name, _ in GETTERS] + ['_isFocused'])
        if raw['fields']['_isFocused']['storage'] != 'boolean' or raw['fields']['_isFocused']['value'] is not True:
            _fail('current_local_focus_not_true')
        proofs, numbers = {}, {}
        for (getter, name, key), method in zip(GETTERS, original['methods']):
            if method['selector']['name'] != getter:
                _fail('getter_order_or_selector_changed')
            symbol = _getter(method, name)
            proofs[getter] = _bind_field(view, metadata, method, symbol, raw['fields'][name], name)
            number = raw['fields'][name]['value']
            if type(number) is not float or not math.isfinite(number):
                _fail('number_not_finite:' + name)
            numbers[key] = number
        if not numbers['minimum'] <= numbers['current_value'] <= numbers['maximum']:
            _fail('current_value_outside_range')
        if numbers['increment'] <= 0:
            _fail('increment_not_positive')
        # Compares metadata, original bytes, all field values, focus/root flags
        # and every checked membership even after the final numeric read.
        io.finish()
    except (KeyError, TypeError, AttributeError, struct.error) as error:
        raise ValueError('slider_value_current_evidence_shape_invalid') from error
    io.deadline()
    return {'schema': 1, 'kind': 'current_slider_numeric_getter_evidence', 'build_id': BUILD_ID,
        'source': 'native_research', 'state': 'pending_caller_packet_validation', 'pending': True,
        'item': fresh.describe(current), 'root': fresh.describe(root), 'chain': dict(chain),
        'display_path_to_root': [hex(node['address']) for node in path],
        'values': numbers, 'getter_field_proofs': proofs, 'original_methods': original,
        'raw_fields': raw, 'local_focus_value': True, 'unit': None,
        'actual_single_input_change': None, 'persisted_game_setting': None,
        'activation_available': None, 'range_consistent': True,
        'supported_getter_field_representation_verified': True,
        'all_helper_callback_dependencies_rechecked': True,
        'read_count': io.count, 'elapsed_seconds': time.monotonic() - io.started,
        'caller_uncached_recheck_required': True, 'caller_current_owner_recheck_required': True,
        'caller_native_end_required': True, 'caller_coordinator_recheck_required': True,
        'function_executed': False, 'actual_execution_verified': False, 'product_eligible': False,
        'global_focus_verified': False, 'modal_order_verified': False, 'atomic_snapshot': False,
        'aba_excluded': False, 'object_lifetime': 'unproven'}
