"""Current registered InputManager conditional propagation route, read only.

No process, VM, input or speech APIs. Starting at the caller's SAME-PACKET
Resource/real owner, reread the complete native callback registry: exactly one
OnInputButton callback is supported, never select one of several receivers.
The current tagged callback, native EventDispatcher parent, full current catalog,
MethodTable and original ABC are revalidated. Current QName/cache pointer
identity joins _enabled, public dispatchEvent, and this Movie's FocusManager.

Two exact 398-byte onInputButton profiles are supported. The code checks
_enabled, constructs ButtonInputEvent, dispatches it, then calls the current
FocusManager bubble method ONLY IF isDefaultPrevented() is false. This reader
does not construct that ephemeral event or know its return value. A verified
null listener/delegate and the native non-display branch qualify only the
current receiver's empty self-listener route, never actual event delivery.

Native evidence for this build: descriptor 04e07f20 -> thunk 0046a090 ->
runtime slot 05f19ab0 -> 00457d90. Its receiver Traits+90/88 gate at 00458253
selects the display route or 00456bd0. The latter returns immediately when
receiver+48 is null (00456bfb..00456c11). Code bytes and runtime slot are read
from the SAME validated main image, not a fabricated heap anchor.

Everything is pending caller Resource/root/owner/late-text recheck, native
packet end and coordinator validation. A read epoch is not object lifetime,
atomicity, a global input hierarchy or proof excluding ABA.
"""
from __future__ import annotations

import hashlib
import struct
import time

from native.abc_input_instructions import decode_input_instructions
from native.as3_catalog import BUILD_ID, IMAGE_SIZE
from native.as3_event_listener import read_event_listener_storage
from native.dropdown_expansion import _qname
from native.focus_input_scope import FIELDS, _bubble_symbols, _field
from native.focus_manager_current import _method
from native.focus_manager_domain import DomainReader, _ptr
from native.focus_manager_static import number, read_focus_manager_static
from native.ui_input_bound_receiver import read_bound_callback_target
from native.ui_input_callback_registry import read_input_callback_registry

ON_INPUT_PROFILES = {
    '66ce9adb07e319dc18c68a1b90750c3a1207a1d889a1d4a5dca30ea73a41c4b5': 'current_build_input_398_settings',
    'a17daea0b3efcafba88a0a38b37d1664037625f0b783690e50252be3426254d4': 'current_build_input_398_main_menu',
}
DISPATCH_DESCRIPTOR = 0x04e07f20
DISPATCH_TYPE = 0x05e6fad0
DISPATCH_NAME = 0x04e099e8
DISPATCH_THUNK = 0x0046a090
DISPATCH_SLOT = 0x05f19ab0
DISPATCH_TARGET = 0x00457d90
CODE_GATES = (
    (DISPATCH_THUNK, 0xab, 'd5577137ed62c859a3fccb897637aac7c05f841fbc4e7081a042b9c77bf590bd'),
    (DISPATCH_TARGET, 0x54d, '9eb57eb24d0544d3a94fd2dd2bd27d3912cdc17bef6f523427beaec6256dc8b8'),
    (0x00456bd0, 0x47, '97262b8ba2cd664addb2244d0c8bd18432ae8fdf1f6dc1cc0d635178dcaa0d30'),
)


def fail(reason):
    raise ValueError('input_route_gate_' + reason)


class GateReads(DomainReader):
    def __init__(self, io, base, maximum, seconds):
        if type(maximum) is not int or not 1 <= maximum <= 3000:
            fail('read_limit_invalid')
        super().__init__(io.read, base, min(maximum, 2000), seconds,
                         batch_recheck=getattr(io, 'batch_heap_recheck', None))
        if not callable(getattr(io, 'object_fields', None)) or not callable(getattr(io, 'module_read', None)):
            fail('same_packet_object_and_module_readers_required')
        self.maximum, self.io = maximum, io
        self.modules, self.objects = {}, {}

    def budget(self):
        self.deadline()
        if self.count >= self.maximum:
            fail('read_limit_exceeded')
        self.count += 1

    def module(self, rva, size):
        if (type(rva) is not int or type(size) is not int or
                not 0 <= rva < rva + size <= IMAGE_SIZE or not 1 <= size <= 4096):
            fail('module_bounds')
        self.budget()
        raw = self.io.module_read(rva, size)
        self.deadline()
        if type(raw) is not bytes or len(raw) != size:
            fail('module_short_read')
        for i, byte in enumerate(raw):
            if self.bytes.setdefault(self.base + rva + i, byte) != byte:
                fail('module_bytes_changed')
        self.modules.setdefault((rva, size), raw)
        return raw

    def object(self, address, vt, fields):
        self.budget()
        raw = self.io.object_fields(address, vt, fields)
        self.deadline()
        if (type(raw) is not dict or set(raw) != set(fields) or
                any(type(value) is not bytes or len(value) != size for (_, size), value in raw.items())):
            fail('object_shape')
        for (offset, _), value in raw.items():
            for i, byte in enumerate(value):
                if self.bytes.setdefault(address + offset + i, byte) != byte:
                    fail('object_bytes_changed')
        key = (address, vt, tuple(fields))
        if key in self.objects and self.objects[key] != raw:
            fail('object_changed')
        self.objects.setdefault(key, raw)
        return raw

    def finish(self):
        super().finish()
        for key in list(self.modules): self.module(*key)
        for key in list(self.objects): self.object(*key)
        self.deadline()


def _symbol(row, name, kind=0, uri=''):
    q = row.get('multiname', {})
    ns = q.get('original_namespace', {})
    if (q.get('kind') != 0 or q.get('auxiliary') != 0xffffffff or
            q.get('string', {}).get('text') != name or ns.get('native_kind') != kind or ns.get('uri_text') != uri):
        fail('original_qname_mismatch:' + name)
    return q


def _input_cfg(method):
    if (method.get('name') != 'onInputButton' or method.get('state') != 'original_abc_body' or
            method.get('original_body_read') is not True):
        fail('current_original_on_input_required')
    body = method['original_body']; raw = bytes.fromhex(body['code_hex']); h = body['header']
    digest = hashlib.sha256(raw).hexdigest()
    if (digest not in ON_INPUT_PROFILES or body['code_sha256'] != digest or len(raw) != 398 or
            tuple(h[k] for k in ('max_stack', 'local_count', 'init_scope_depth', 'max_scope_depth', 'code_length')) !=
            (5, 10, 5, 6, 398) or body['exceptions'] or body['trait_count'] != 0):
        fail('original_cfg_unsupported')
    rows = method['instruction_symbols']['instructions']; decoded = decode_input_instructions(raw)
    if len(rows) != len(decoded): fail('instruction_description_mismatch')
    for actual, row in zip(decoded, rows):
        if any(actual.get(k) != row.get(k) for k in ('offset', 'end', 'opcode', 'name', 'operands', 'target')):
            fail('instruction_description_mismatch')
        q = row.get('multiname')
        if q is not None and (not actual['operands'] or q.get('index') != actual['operands'][0]):
            fail('instruction_qname_index_mismatch')
    at = {row['offset']: row for row in rows}
    for offset, op, target in ((248, 'iftrue', 253), (340, 'iffalse', 345)):
        if at[offset]['name'] != op or at[offset].get('target') != target: fail('conditional_branch_mismatch')
    for offset in (252, 344):
        if at[offset]['name'] != 'returnvoid': fail('early_return_mismatch')
    selected = {}
    for offset, op, name, kind, uri in (
            (245, 'getproperty', '_enabled', 3, ''),
            (308, 'findpropstrict', 'ButtonInputEvent', 0, 'core.events'),
            (316, 'constructprop', 'ButtonInputEvent', 0, 'core.events'),
            (330, 'callpropvoid', 'dispatchEvent', 0, ''),
            (336, 'callproperty', 'isDefaultPrevented', 0, ''),
            (345, 'getlex', 'FocusManager', 0, 'core.focus'),
            (348, 'getproperty', 'instance', 0, ''),
            (353, 'callpropvoid', 'bubbleInputThroughFocusChain', 0, '')):
        if at[offset]['name'] != op: fail('conditional_operation_mismatch')
        q = _symbol(at[offset], name, kind, uri)
        if name in selected and selected[name] != q: fail('same_qname_disagrees')
        selected[name] = q
    return {'id': ON_INPUT_PROFILES[digest], 'code_sha256': digest,
            'code_length': len(raw), 'instruction_count': len(rows), 'symbols': selected}


def _exact_row(view, catalog, qname, name, kind):
    matches = []
    for container in catalog['containers']:
        for row in container['slots']:
            if row['name'] != name: continue
            ns = view.namespace(number(row['namespace_pointer']), number(row['row_address']) + 24)
            if ns['kind_low4'] == qname['namespace']['kind_low4'] and ns['uri']['text'] == qname['namespace']['uri']['text']:
                matches.append(row)
    if len(matches) != 1: fail('current_binding_missing_or_ambiguous:' + name)
    row = matches[0]
    if (row['storage_kind'] != kind or number(row['name_node']) != number(qname['interned_name']['node']) or
            number(row['namespace_pointer']) != number(qname['namespace']['address'])):
        fail('current_binding_qname_pointer_or_storage:' + name)
    return row


def _native_dispatch(view, target, row):
    s, traits = number(target['receiver']), number(target['traits'])
    index = row['offset_or_index']
    if struct.unpack_from('<Q', bytes.fromhex(row['raw_hex']), 40)[0] != 0:
        fail('dispatch_row_not_native_origin')
    table = _ptr(view.q(traits + 0xb8, s + 0x28, traits, 0xf0), 'dispatch_table')
    backlink, values, count = struct.unpack('<3Q', view.read(table, 24, traits + 0xb8, table, 24))
    if backlink != traits or type(index) is not int or not 0 <= index < count <= 2048:
        fail('dispatch_table_bounds_or_owner')
    _ptr(values, 'dispatch_values')
    raw = view.read(values + 32 * index, 32, table + 8, values, count * 32)
    if struct.unpack_from('<I', raw)[0] != 5 or struct.unpack_from('<Q', raw, 16)[0] != view.base + DISPATCH_DESCRIPTOR:
        fail('dispatch_current_value_unsupported')
    descriptor = view.module(DISPATCH_DESCRIPTOR, 48)
    if struct.unpack('<6Q', descriptor) != (view.base + DISPATCH_THUNK, view.base + DISPATCH_TYPE,
            view.base + DISPATCH_NAME, 0, 0x240, 0):
        fail('dispatch_descriptor_changed')
    if view.module(DISPATCH_NAME, 14) != b'dispatchEvent\0': fail('dispatch_descriptor_name_changed')
    slot = view.module(DISPATCH_SLOT, 16)
    if struct.unpack('<QiI', slot) != (view.base + DISPATCH_TARGET, 0, 0): fail('dispatch_runtime_target_changed')
    codes = []
    for rva, size, digest in CODE_GATES:
        code = view.module(rva, size)
        if hashlib.sha256(code).hexdigest() != digest: fail('dispatch_native_code_changed')
        codes.append({'rva': hex(rva), 'size': size, 'sha256': digest})
    # Current 00458253..96: unsigned (type - 0x18) <= 0xc and bit5==0
    # selects native display propagation. Any other value takes self dispatch.
    trait_gate = view.read(traits + 0x88, 12, s + 0x28, traits, 0x94)
    native_type = struct.unpack_from('<I', trait_gate, 8)[0]
    display_route = ((native_type - 0x18) & 0xffffffff) <= 0xc and not trait_gate[0] & 0x20
    return {'binding': row, 'value_address': hex(values + 32 * index), 'value_hex': raw.hex(),
            'descriptor_rva': hex(DISPATCH_DESCRIPTOR), 'descriptor_hex': descriptor.hex(),
            'slot_rva': hex(DISPATCH_SLOT), 'slot_hex': slot.hex(), 'target_rva': hex(DISPATCH_TARGET),
            'native_codes': codes, 'traits_gate_address': hex(traits + 0x88),
            'traits_gate_hex': trait_gate.hex(), 'native_type_raw': native_type,
            'native_display_route_selected': display_route,
            'native_non_display_self_route_selected': not display_route,
            'actual_execution_verified': False}


def read_input_route_gate(io, *, build_id, module_base, input_route, focus_scope,
                         max_reads=3000, max_seconds=3, _receiver_type_fields_only=False,
                         _focus_type_fields_only=False):
    """Fresh conditional route proof, pending all enclosing capture gates.

    io.read/object_fields/module_read MUST use one current native packet.
    Supplied results are selectors and comparison evidence, never cached truth.
    Unknown listeners/delegation/display route returns an unqualified current
    diagnostic; corrupt ownership/binding/code or time limits raise instead.
    """
    if build_id != BUILD_ID: fail('build_unsupported')
    if getattr(io, 'phase', None) == 'discovery': fail('uncached_phase_required')
    if (focus_scope.get('state') != 'pending_caller_packet_validation' or
            focus_scope.get('build_id') != BUILD_ID or
            focus_scope.get('get_focus_field_representation_verified') is not True or
            focus_scope.get('bubble_original_control_flow_verified') is not True or
            focus_scope.get('all_helper_callback_dependencies_rechecked') is not True or
            set(focus_scope.get('current_fields', {})) != set(FIELDS)):
        fail('same_packet_focus_scope_required')
    view = GateReads(io, module_base, max_reads, max_seconds)
    chain = input_route['chain']
    resource, owner = number(chain['resource']), number(chain['resource_owner_slot'])
    registry = read_input_callback_registry(view.read, build_id=build_id, module_base=module_base,
        resource=resource, owner_slot=owner, max_seconds=max_seconds)
    previous = input_route['callback_registry']
    if any(number(registry[k]) != number(previous[k]) for k in ('resource', 'resource_owner_slot', 'registry')):
        fail('registry_changed_since_source')
    callbacks = registry['methods']['OnInputButton']['callbacks']
    old_callbacks = previous['methods']['OnInputButton']['callbacks']
    if len(callbacks) != 1 or len(old_callbacks) != 1: fail('exactly_one_current_callback_required')
    callback, old_callback = callbacks[0], old_callbacks[0]
    if (callback['node_raw_hex'] != old_callback['node_raw_hex'] or
            any(number(callback[k]) != number(old_callback[k]) for k in ('node', 'owner_slot', 'value_address'))):
        fail('callback_changed_since_source')
    target = read_bound_callback_target(view.read, view.object, build_id=build_id,
        module_base=module_base, callback=callback, max_seconds=max_seconds,
        include_original_abc=True, include_symbols=True, read_field_values=False,
        _receiver_type_fields_only=_receiver_type_fields_only)
    if (target['class']['qualified_name'] != 'core.input::InputManager' or
            target['object_vtable_rva'] != '0x4e0a3d0' or
            target['native_base_proof'].get('native_base_class') != 'flash.events::EventDispatcher'):
        fail('current_native_input_manager_required')
    old_target = old_callback['target']
    if any(number(target[k]) != number(old_target[k]) for k in ('receiver', 'traits', 'payload_owner_slot', 'tagged_payload')):
        fail('receiver_changed_since_source')
    method = target['method']; cfg = _input_cfg(method)
    file, file_slot = number(method['abc_file']), number(method['abc_file_owner_slot'])
    abc = view.q(file + 0xa0, file_slot, file, 0x148)
    view.typed(abc, file + 0xa0, 0x188, 'abc')
    qnames = {}
    # The original isDefaultPrevented QName identifies the tested branch. Its
    # runtime name can be unmaterialized and we do not resolve that dispatch.
    for name, kind, uri in (('_enabled', 3, ''), ('dispatchEvent', 0, ''),
            ('bubbleInputThroughFocusChain', 0, '')):
        qnames[name] = _qname(view, file, file_slot, abc, cfg['symbols'][name], name, kind, uri)
    enabled_row = _exact_row(view, target['catalog'], qnames['_enabled'], '_enabled', 5)
    if struct.unpack_from('<Q', bytes.fromhex(enabled_row['raw_hex']), 40)[0] != file:
        fail('enabled_declaring_file_mismatch')
    offset = enabled_row['offset_or_index']
    if type(offset) is not int or not 0x80 <= offset < 4096: fail('enabled_offset_invalid')
    s, tag, slot = number(target['receiver']), number(target['tagged_payload']), number(target['payload_owner_slot'])
    enabled_raw = view.read(s + offset, 1, slot, tag, 4094)
    if enabled_raw not in (b'\0', b'\1'): fail('enabled_noncanonical_boolean')
    enabled = bool(enabled_raw[0])
    dispatch_row = _exact_row(view, target['catalog'], qnames['dispatchEvent'], 'dispatchEvent', 11)
    dispatch = _native_dispatch(view, target, dispatch_row)
    listeners = read_event_listener_storage(view.read, view.object, build_id=build_id,
        module_base=module_base, target=target, max_seconds=max_seconds,
        _receiver_type_fields_only=_receiver_type_fields_only)
    static = read_focus_manager_static(view.read, build_id=build_id, module_base=module_base,
        abc_file=file, file_owner_slot=file_slot, method=method, max_seconds=max_seconds,
        _focus_type_fields_only=_focus_type_fields_only, _batch_recheck=view.child_batch_recheck)
    if static['state'] != 'current_named_static_instance_reference' or not static.get('current_instance'):
        fail('focus_manager_instance_unavailable')
    current, expected = static['current_instance'], focus_scope['fresh_static_source']['current_instance']
    if any(number(current[k]) != number(expected[k]) for k in ('address', 'owner_slot', 'instance_traits')):
        fail('same_current_focus_manager_required')
    if current['class_name']['qualified_name'] != 'core.focus::FocusManager': fail('focus_manager_class_mismatch')
    bubble_row = _exact_row(view, current['catalog'], qnames['bubbleInputThroughFocusChain'], 'bubbleInputThroughFocusChain', 11)
    bubble = _method(view, current, bubble_row, file, static['instance_binding']['qname']['namespace'])
    expected_bubble = focus_scope['current_methods']['bubbleInputThroughFocusChain']
    if (bubble['value_hex'] != expected_bubble['value_hex'] or
            bubble['original_body']['code_sha256'] != expected_bubble['original_body']['code_sha256'] or
            number(bubble['value_address']) != number(expected_bubble['value_address'])):
        fail('scope_bubble_dispatch_changed')
    # Derive all three scope reads again from the current bubble's supported CFG,
    # runtime QName caches and current owned catalog. Prior addresses/flags are
    # comparison evidence, never instructions for an arbitrary memory read.
    scope_symbols = _bubble_symbols(bubble)
    scope_fields = {}
    for name in FIELDS:
        fresh = _field(view, current, file, file_slot, abc, scope_symbols[name], name)
        prior = focus_scope['current_fields'][name]
        if fresh['binding']['raw_hex'] != prior['binding']['raw_hex']:
            fail('scope_field_binding_changed')
        if (any(number(fresh[k]) != number(prior[k])
                for k in ('address', 'owner_slot', 'owner', 'span')) or
                fresh['raw_hex'] != prior['raw_hex'] or fresh['value'] != prior['value']):
            fail('scope_field_changed')
        scope_fields[name] = fresh
    if (not number(scope_fields['_currentFocus']['value']) or
            number(scope_fields['_currentFocus']['value']) != number(focus_scope['current_focus']['as3'])):
        fail('scope_current_focus_identity_changed')
    ceiling = focus_scope['propagation_ceiling']
    if number(scope_fields['_focusLockedAbove']['value']) != (number(ceiling['as3']) if ceiling else 0):
        fail('scope_current_ceiling_identity_changed')
    reasons = []
    if not enabled: reasons.append('current_enabled_condition_false')
    if number(listeners['storage']): reasons.append('current_listener_storage_nonnull')
    if number(listeners['delegated_target']): reasons.append('current_dispatch_delegate_nonnull')
    if dispatch['native_display_route_selected']: reasons.append('native_display_propagation_route_not_qualified')
    view.finish()
    return {'schema': 1, 'kind': 'current_input_manager_conditional_route', 'build_id': build_id,
        'state': 'pending_caller_packet_validation', 'pending': True,
        'current_conditional_route_qualified': not reasons, 'unqualified_reasons': reasons,
        'condition_scope': 'if_current_onInputButton_executes_and_event_is_not_default_prevented',
        'resource': hex(resource), 'resource_owner_slot': hex(owner),
        'registry': registry, 'callback': callback, 'current_receiver': target,
        'original_cfg': cfg, 'current_qnames': qnames,
        'enabled': {'value': enabled, 'raw_hex': enabled_raw.hex(), 'binding': enabled_row,
                    'address': hex(s + offset), 'owner_slot': hex(slot), 'expected_owner': hex(tag)},
        'native_dispatch': dispatch, 'event_listener_storage': listeners,
        'current_self_listener_and_delegate_absent': not number(listeners['storage']) and not number(listeners['delegated_target']),
        'focus_manager': static, 'current_bubble_method': bubble, 'current_scope_fields': scope_fields,
        'focus_manager_snapshot_rule': ('current_element_only' if scope_fields['_focusLockedGlobally']['value']
            else 'bubble_until_handled_or_matching_ceiling_or_null_parent'),
        'same_current_focus_manager_and_bubble_verified': True,
        'default_prevention_branch_verified': True, 'default_prevented_value': None,
        'is_default_prevented_dispatch_implementation_verified': False,
        'no_default_prevention_verified': False, 'actual_event_delivery_verified': False,
        'current_input_exclusivity_verified': False, 'global_focus_verified': False,
        'modal_order_verified': False, 'product_eligible': False, 'function_executed': False,
        'atomic_snapshot': False, 'aba_excluded': False, 'object_lifetime': 'unproven', 'generation': None,
        'all_helper_callback_dependencies_rechecked': True, 'read_count': view.count,
        'elapsed_seconds': time.monotonic() - view.started,
        'caller_current_resource_root_binding_required': True, 'caller_uncached_recheck_required': True,
        'caller_current_owner_recheck_required': True, 'caller_late_text_validation_required': True,
        'caller_native_end_required': True, 'caller_coordinator_recheck_required': True}
