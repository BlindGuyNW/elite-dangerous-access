"""Bounded projection of a completed, current registered-UI probe.

No files, processes, clocks, input, VM or speech APIs are used here. A dict is
not an authenticated observation. Only the fixed host, after verifying its same
live reader/channel, source closure, retained host and fresh read fence, may use
this projection. These checks detect inconsistent builder output; they do not
authenticate JSON or enroll a semantic producer. Older packets without required
fields remain unsupported and must not be repaired with later/guessed evidence.

Only named local focus/content is projected. Raw _enabled/_toggled, display
visibility and ButtonGroup membership do not prove availability, selection,
topmost modality or actual input delivery. Object lifetime and ABA remain unknown.
The two fingerprints cover selected identities/relationships and exact additional
presentation text, not timestamps, read counts, catalogs or the whole raw report.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import math
import ntpath
import re
import struct

from elite_access.observation_context import CurrentContent
from elite_access.product_provider import ProductContext
from native.as3_catalog import BUILD_ID


SUPPORTED = frozenset({'supported_home', 'supported_help', 'supported_options', 'supported_horizontal_back',
    'supported_session_list', 'supported_session_action',
    'local_settings_focus', 'local_settings_dialog', 'local_settings_choice_list'})
VISIBLE_SCOPE = 'current_visibleItemRenderers_vector'
LATE_CARD_TEXT = 'late_after_structure_recheck_v1'
_CHAIN = ('resource', 'resource_owner_slot', 'manager', 'holder', 'movie',
          'script_root', 'stage', 'root', 'root_owner_slot')
_LIMITATIONS = ('source_authentication_external', 'same_live_reader_and_fresh_fence_required',
    'availability_unknown', 'global_visibility_unknown', 'selection_unknown',
    'global_focus_unknown', 'modal_order_unknown', 'actual_input_delivery_unknown',
    'conditional_input_route_only', 'default_prevention_unknown', 'input_exclusivity_unknown',
    'object_lifetime_unknown', 'aba_not_excluded', 'non_atomic_observation')
_ROLE = {'frontend.components::OptionItemRenderer': 'group',
    'frontend.components::ComboBoxItemRenderer': 'combobox',
    'frontend.components::MenuListButton': 'button',
    'frontend.components::SliderItemRenderer': 'slider'}
_HEX = re.compile(r'0x[0-9a-fA-F]+\Z')


class CurrentMenuUnsupported(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__('current_menu_content_' + code)


def _fail(code):
    raise CurrentMenuUnsupported(code)


def _obj(value, code):
    if type(value) is not dict:
        _fail(code)
    return value


def _list(value, code, *, maximum=64, minimum=1):
    if type(value) is not list or not minimum <= len(value) <= maximum:
        _fail(code)
    return value


def _int(value, code, *, minimum=0, maximum=(1 << 63) - 1):
    if type(value) is not int or not minimum <= value <= maximum:
        _fail(code)
    return value


def _number(value, code):
    if type(value) is int:
        number = value
    elif type(value) is str and _HEX.fullmatch(value):
        number = int(value, 16)
    else:
        _fail(code)
    if not 0 < number < (1 << 64) or number & 7:
        _fail(code)
    return number


def _text(value, code, *, empty=False):
    if type(value) is not str or len(value) > 4096 or '\0' in value or (not empty and not value.strip()):
        _fail(code)
    try:
        value.encode('utf-8', errors='strict')
    except UnicodeError:
        _fail(code)
    return value  # CR is exact source text, not presentation normalization.


def _true(value, *names):
    if any(value.get(name) is not True for name in names):
        _fail('required_validation_missing')


def _same(left, right, code='current_identity_disagrees'):
    if left != right:
        _fail(code)


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        allow_nan=False, separators=(',', ':')).encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class PreparedCurrentMenu:
    content: CurrentContent
    context_fingerprint: str
    binding_fingerprint: str
    scope: str
    context_texts: tuple[tuple[str, str], ...] = ()
    displayed_value: str | None = None
    expanded: bool | None = None
    numeric_range: tuple[tuple[str, float], ...] = ()
    limitations: tuple[str, ...] = _LIMITATIONS

    @property
    def product_eligible(self):
        return False

    def to_record(self):
        return {**asdict(self), 'content': self.content.to_record(),
            'product_eligible': False, 'object_lifetime': 'unknown',
            'modal_order': None, 'actual_input_delivery': None}


class _Project:
    def __init__(self, report, context, module_base):
        self.report = _obj(report, 'report_not_object')
        if type(context) is not ProductContext or context.build_id != BUILD_ID:
            _fail('expected_builder_context_invalid')
        _int(context.pid, 'expected_pid_invalid', minimum=1, maximum=(1 << 32) - 1)
        _int(context.creation, 'expected_creation_invalid', minimum=1)
        _int(context.generation, 'host_generation_invalid', minimum=1)
        _text(context.session_id, 'expected_session_invalid')
        path = _text(context.executable, 'expected_executable_invalid')
        if not ntpath.isabs(path):
            _fail('expected_executable_not_absolute')
        self.context, self.base = context, _number(module_base, 'expected_module_base_invalid')
        self.packet_id = None
        self.binding, self.view_context = {}, {}
        self.context_texts, self.displayed_value, self.expanded, self.numeric_range = (), None, None, ()

    @staticmethod
    def item(value, *, wanted=None, text=False, display=True):
        value = _obj(value, 'instance_missing')
        keys = ('as3', 'traits', 'display') if display else ('as3', 'traits')
        result = {key: _number(value.get(key), 'instance_identity_invalid') for key in keys}
        result['owner_slot'] = _number(value.get('as3_owner_slot', value.get('owner_slot')), 'instance_owner_missing')
        if 'as3_owner_slot' in value:
            result['display_owner_slot'] = _number(value.get('owner_slot'), 'display_owner_missing')
        if not text:
            cls = _obj(value.get('class'), 'class_missing')
            if cls.get('build_id') != BUILD_ID or cls.get('product_eligible') is not False:
                _fail('class_builder_mismatch')
            name = _text(cls.get('qualified_name'), 'class_name_missing')
            _same(_number(cls.get('traits'), 'class_traits_missing'), result['traits'])
            if wanted is not None and name != wanted:
                _fail('class_unsupported')
            result['class'] = name
        return result

    def same_item(self, left, right):
        a, b = self.item(left), self.item(right)
        # Distinct legitimate owner slots can point at the same S/T/D instance.
        _same(tuple(a[k] for k in ('as3', 'traits', 'display', 'class')),
              tuple(b[k] for k in ('as3', 'traits', 'display', 'class')))
        return a

    def chain(self, value):
        value = _obj(value, 'resource_chain_missing')
        if value.get('source_scope') != 'registered_ui_button_group_resource':
            _fail('resource_chain_source_unknown')
        return {key: _number(value.get(key), 'resource_chain_pointer_invalid') for key in _CHAIN}

    def envelope(self):
        r, c = self.report, self.context
        if (type(r.get('schema')) is not int or r['schema'] != 1
                or r.get('kind') != 'addressless_registered_ui_research'
                or r.get('build_id') != c.build_id or r.get('session_id') != c.session_id
                or r.get('complete') is not True or r.get('details_requested') is not True
                or r.get('state') != 'registered_target_roots_observed'
                or r.get('manual_address_input') is not False or r.get('error') is not None):
            _fail('completed_builder_identity_required')
        for flag in ('product_eligible', 'active_input_owner_verified', 'input_delivery_verified',
                     'modal_order_verified', 'global_uniqueness_verified', 'atomic_snapshot', 'aba_excluded'):
            if r.get(flag) is not False:
                _fail('unsupported_global_claim')
        if r.get('generation') is not None or r.get('object_lifetime') != 'unproven':
            _fail('unsupported_lifetime_claim')
        game = _obj(r.get('game'), 'game_identity_missing')
        if (type(game.get('pid')) is not int or game['pid'] != c.pid
                or type(game.get('creation')) is not int or game['creation'] != c.creation
                or type(game.get('path')) is not str
                or ntpath.normcase(ntpath.normpath(game['path'])) != ntpath.normcase(ntpath.normpath(c.executable))):
            _fail('game_identity_mismatch')
        _same(_number(r.get('module_base'), 'module_base_missing'), self.base, 'module_base_mismatch')
        start, end = _obj(r.get('packet_start'), 'native_start_missing'), _obj(r.get('packet_end'), 'native_end_missing')
        self.packet_id = _int(start.get('packet_id'), 'packet_id_invalid', minimum=1)
        count = _int(r.get('request_count'), 'request_count_invalid', minimum=1, maximum=12000)
        for part in (start, end):
            if (part.get('build_id') != c.build_id or type(part.get('pid')) is not int or part['pid'] != c.pid
                    or part.get('creation_filetime') != str(c.creation)
                    or type(part.get('packet_id')) is not int or part['packet_id'] != self.packet_id
                    or part.get('product_eligible') is not False or part.get('atomic_snapshot') is not False):
                _fail('native_identity_mismatch')
        if (start.get('pending') is not True or start.get('validated') is not False
                or start.get('mapping_validation') != 'packet_observed_pages_ranges_end_pending_v3'
                or end.get('pending') is not False or end.get('validated') is not True
                or end.get('identity_and_file_verified_at_end') is not True
                or end.get('mapping_validation') != 'packet_observed_pages_initial_ranges_and_end_v3'
                or end.get('anchor_validation') != 'per_request_and_end'):
            _fail('native_end_unverified')
        first = _int(end.get('first_command_id'), 'native_command_range_invalid', minimum=1)
        last = _int(end.get('last_command_id'), 'native_command_range_invalid', minimum=first)
        _same(_int(end.get('commands'), 'native_commands_invalid'), count)
        _same(last - first + 1, count, 'native_command_count_mismatch')
        _same(_int(start.get('command_id'), 'native_start_command_invalid') + 1, first)
        _same(_int(end.get('command_id'), 'native_end_command_invalid'), last + 1)
        candidates = _list(r.get('candidates'), 'candidate_list_invalid', maximum=1)
        if type(r.get('candidate_count')) is not int or r['candidate_count'] != 1:
            _fail('candidate_count_not_unique')
        candidate = _obj(candidates[0], 'candidate_invalid')
        if (candidate.get('state') != 'registered_resource_root'
                or candidate.get('target_mask_and_gate_pass') is not True
                or candidate.get('product_eligible') is not False):
            _fail('candidate_route_unverified')
        self.owner = self.chain(candidate.get('chain'))
        self.root = self.item(candidate.get('root'), wanted=candidate.get('root_class'))
        _same(self.root['display'], self.owner['root'], 'root_chain_disagrees')
        self.details = _obj(candidate.get('details'), 'details_missing')
        self.scope = self.details.get('menu_state')
        if self.scope not in SUPPORTED:
            _fail('menu_scope_unsupported')
        expected_root = 'MainMenuApp' if self.scope.startswith('supported_') else 'OptionScreen2App'
        _same(self.root['class'], expected_root, 'root_class_scope_mismatch')
        route = _obj(self.details.get('input_route'), 'current_input_route_missing')
        _same(self.chain(route.get('chain')), self.owner, 'input_route_owner_mismatch')
        self.menu = _obj(self.details.get('menu'), 'menu_missing')
        self.named_and_scope()
        self.conditional_route(route)

    def conditional_route(self, route):
        gate = _obj(self.details.get('input_route_gate'), 'conditional_route_missing')
        if (type(gate.get('schema')) is not int or gate['schema'] != 1
                or gate.get('kind') != 'current_input_manager_conditional_route'
                or gate.get('build_id') != BUILD_ID
                or gate.get('state') != 'pending_caller_packet_validation'
                or gate.get('pending') is not True
                or gate.get('condition_scope') != 'if_current_onInputButton_executes_and_event_is_not_default_prevented'
                or gate.get('unqualified_reasons') != []):
            _fail('conditional_route_unqualified')
        _same(_int(gate.get('native_packet_id'), 'conditional_route_packet_invalid', minimum=1),
              self.packet_id, 'conditional_route_packet_mismatch')
        _true(gate, 'current_conditional_route_qualified', 'current_self_listener_and_delegate_absent',
              'same_current_focus_manager_and_bubble_verified', 'default_prevention_branch_verified',
              'all_helper_callback_dependencies_rechecked')
        if (any(gate.get(flag) is not False for flag in ('product_eligible', 'function_executed',
                'is_default_prevented_dispatch_implementation_verified', 'no_default_prevention_verified',
                'actual_event_delivery_verified', 'current_input_exclusivity_verified',
                'global_focus_verified', 'modal_order_verified', 'atomic_snapshot', 'aba_excluded'))
                or gate.get('default_prevented_value') is not None or gate.get('generation') is not None
                or gate.get('object_lifetime') != 'unproven'):
            _fail('conditional_route_unsupported_claim')

        old_registry = _obj(route.get('callback_registry'), 'input_callback_registry_missing')
        registry = _obj(gate.get('registry'), 'conditional_route_registry_missing')
        for source in (gate, registry, old_registry):
            for key in ('resource', 'resource_owner_slot'):
                _same(_number(source.get(key), 'conditional_route_owner_invalid'), self.owner[key],
                      'conditional_route_owner_mismatch')
        _same(registry.get('registry'), old_registry.get('registry'), 'conditional_route_registry_mismatch')
        registry_address = _number(registry.get('registry'), 'conditional_route_registry_invalid')
        fresh, old = (self.route_callback(value) for value in (registry, old_registry))
        _same(gate.get('callback'), fresh, 'conditional_route_callback_mismatch')
        _same(fresh, {k: v for k, v in old.items() if k != 'target'}, 'conditional_route_callback_changed')

        target = _obj(gate.get('current_receiver'), 'conditional_route_receiver_missing')
        source = _obj(old.get('target'), 'input_callback_receiver_missing')
        for receiver in (target, source):
            cls = _obj(receiver.get('class'), 'conditional_route_receiver_class_missing')
            native = _obj(receiver.get('native_base_proof'), 'conditional_route_native_receiver_missing')
            if (receiver.get('registered_receiver_metadata_verified') is not True
                    or receiver.get('object_vtable_rva') != '0x4e0a3d0'
                    or cls.get('qualified_name') != 'core.input::InputManager'
                    or native.get('native_base_class') != 'flash.events::EventDispatcher'):
                _fail('conditional_route_receiver_unsupported')
        identity = ('receiver', 'traits', 'payload_owner_slot', 'tagged_payload')
        actual = tuple(target.get(key) for key in identity)
        _same(actual, tuple(source.get(key) for key in identity), 'conditional_route_receiver_changed')
        address, traits, payload_slot = (_number(value, 'conditional_route_receiver_invalid') for value in actual[:3])
        _same(actual[3], hex(address + 2), 'conditional_route_receiver_tag_mismatch')
        _same(fresh.get('payload_raw'), actual[3], 'conditional_route_callback_payload_mismatch')
        _same(payload_slot, _number(fresh.get('value_address'), 'conditional_route_callback_address_invalid') + 0x20,
              'conditional_route_callback_payload_owner_mismatch')

        listeners = _obj(gate.get('event_listener_storage'), 'conditional_route_listeners_missing')
        previous = _obj(source.get('event_dispatcher_listeners'), 'input_callback_listeners_missing')
        for listener in (listeners, previous):
            if (listener.get('build_id') != BUILD_ID or listener.get('kind') != 'current_event_dispatcher_storage'
                    or listener.get('product_eligible') is not False
                    or listener.get('registered_event_storage_verified') is not True
                    or listener.get('dispatch_delegation_present') is not False
                    or listener.get('storage') != '0x0' or listener.get('delegated_target') != '0x0'
                    or listener.get('tables') != {}):
                _fail('conditional_route_listeners_unqualified')
            _same(tuple(listener.get(key) for key in identity), actual, 'conditional_route_listener_owner_mismatch')
        _same(listeners.get('prefix_hex'), previous.get('prefix_hex'), 'conditional_route_listener_bytes_changed')
        try:
            prefix = bytes.fromhex(listeners['prefix_hex'])
        except (TypeError, ValueError, KeyError):
            _fail('conditional_route_listener_bytes_invalid')
        if (len(prefix) != 0x58 or struct.unpack_from('<Q', prefix)[0] != traits
                or any(prefix[0x20:0x28]) or any(prefix[0x30:0x38])):
            _fail('conditional_route_listener_bytes_disagree')
        enabled = _obj(gate.get('enabled'), 'conditional_route_enabled_missing')
        if enabled.get('value') is not True or enabled.get('raw_hex') != '01':
            _fail('conditional_route_enabled_unknown_or_false')
        _same(enabled.get('owner_slot'), actual[2], 'conditional_route_enabled_owner_mismatch')
        _same(enabled.get('expected_owner'), actual[3], 'conditional_route_enabled_owner_mismatch')
        dispatch = _obj(gate.get('native_dispatch'), 'conditional_route_dispatch_missing')
        if (dispatch.get('native_non_display_self_route_selected') is not True
                or dispatch.get('native_display_route_selected') is not False
                or dispatch.get('actual_execution_verified') is not False):
            _fail('conditional_route_dispatch_unqualified')

        scope = self.input_scope
        static = _obj(gate.get('focus_manager'), 'conditional_route_manager_missing')
        instance = _obj(static.get('current_instance'), 'conditional_route_manager_missing')
        manager = self.binding['focus_manager']
        for key, expected in (('address', 'as3'), ('owner_slot', 'owner_slot'), ('instance_traits', 'traits')):
            _same(_number(instance.get(key), 'conditional_route_manager_invalid'), manager[expected],
                  'conditional_route_manager_mismatch')
        _same(gate.get('current_scope_fields'), scope['current_fields'], 'conditional_route_scope_fields_changed')
        _same(gate.get('focus_manager_snapshot_rule'), scope.get('snapshot_rule'), 'conditional_route_rule_mismatch')
        bubble = _obj(gate.get('current_bubble_method'), 'conditional_route_bubble_missing')
        expected = _obj(_obj(scope.get('current_methods'), 'input_scope_methods_missing')
                        .get('bubbleInputThroughFocusChain'), 'input_scope_bubble_missing')
        for key in ('value_address', 'value_hex'):
            _same(bubble.get(key), expected.get(key), 'conditional_route_bubble_changed')
        _same(_obj(bubble.get('original_body'), 'conditional_route_bubble_body_missing').get('code_sha256'),
              _obj(expected.get('original_body'), 'input_scope_bubble_body_missing').get('code_sha256'),
              'conditional_route_bubble_changed')
        self.binding['conditional_route'] = {'registry': registry_address,
            'callback': _number(fresh.get('node'), 'conditional_route_callback_node_invalid'),
            'receiver': address, 'traits': traits, 'payload_owner_slot': payload_slot}

    @staticmethod
    def route_callback(registry):
        methods = _obj(registry.get('methods'), 'conditional_route_callback_methods_missing')
        method = _obj(methods.get('OnInputButton'), 'conditional_route_oninput_missing')
        rows = _list(method.get('callbacks'), 'conditional_route_callback_not_unique', maximum=1)
        return _obj(rows[0], 'conditional_route_callback_invalid')

    def named_and_scope(self):
        n = _obj(self.details.get('named_focus'), 'named_focus_missing')
        if (n.get('kind') != 'focus_manager_current_reference_research'
                or n.get('build_id') != BUILD_ID
                or n.get('state') != 'current_named_reference_with_display_root_membership'
                or n.get('all_dependencies_rechecked') is not True or n.get('product_eligible') is not False):
            _fail('named_focus_unverified')
        named = _obj(n.get('current_focus'), 'current_named_focus_unknown')
        _true(named, 'strong_reference_verified', 'display_bridge_roundtrip_verified',
              'same_current_root_membership_verified')
        self.focus = self.item(named)
        self.same_item(named.get('root'), self.report['candidates'][0]['root'])
        scope = _obj(self.details.get('focus_input_scope'), 'input_scope_missing')
        if (scope.get('kind') != 'current_movie_focus_input_scope_evidence'
                or scope.get('build_id') != BUILD_ID or scope.get('source') != 'native_research'
                or scope.get('state') != 'pending_caller_packet_validation'
                or scope.get('product_eligible') is not False):
            _fail('input_scope_unverified')
        _true(scope, 'get_focus_field_representation_verified', 'bubble_original_control_flow_verified',
              'all_helper_callback_dependencies_rechecked')
        self.same_item(scope.get('current_focus'), named)
        self.same_item(scope.get('root'), named['root'])
        manager = self.item(scope.get('current_instance'), wanted='core.focus::FocusManager', display=False)
        fields = _obj(scope.get('current_fields'), 'input_scope_fields_missing')
        focus_field = _obj(fields.get('_currentFocus'), 'input_scope_current_field_missing')
        _true(focus_field, 'current_qname_pointer_identity_verified')
        _same(_number(focus_field.get('value'), 'current_focus_value_invalid'), self.focus['as3'])
        _same(_number(focus_field.get('owner'), 'current_focus_owner_invalid'), manager['as3'])
        _same(_number(focus_field.get('owner_slot'), 'current_focus_owner_slot_invalid'), manager['owner_slot'])
        _same(_number(focus_field.get('address'), 'current_focus_slot_invalid'), self.focus['owner_slot'])
        if not manager['as3'] <= self.focus['owner_slot'] <= manager['as3'] + 4088:
            _fail('current_focus_slot_out_of_owner')
        try:
            raw = bytes.fromhex(focus_field['raw_hex'])
        except (TypeError, ValueError, KeyError):
            _fail('current_focus_bytes_invalid')
        if len(raw) != 8 or struct.unpack('<Q', raw)[0] != self.focus['as3']:
            _fail('current_focus_bytes_disagree')
        reference = _obj(n.get('reference'), 'named_reference_missing')
        for key in ('address', 'owner', 'owner_slot'):
            _same(_number(reference.get(key), 'named_reference_invalid'),
                  _number(focus_field.get(key), 'input_reference_invalid'))
        _same(reference.get('raw_hex'), raw.hex(), 'named_reference_bytes_disagree')
        path = self.path(scope.get('focus_display_path'), self.focus['display'], self.root['display'])
        lock_field = _obj(fields.get('_focusLockedGlobally'), 'input_lock_field_missing')
        locked = lock_field.get('value')
        rule = _obj(scope.get('rule_conditions'), 'input_rule_missing')
        if type(locked) is not bool or rule.get('locked_globally') is not locked:
            _fail('input_lock_state_unknown')
        expected_rule = 'current_element_only' if locked else 'bubble_until_handled_or_matching_ceiling_or_null_parent'
        _same(scope.get('snapshot_rule'), expected_rule, 'input_rule_disagrees')
        ceiling = scope.get('propagation_ceiling')
        ceiling_identity = None if ceiling is None else self.item(ceiling)
        ceiling_field = _obj(fields.get('_focusLockedAbove'), 'input_ceiling_field_missing')
        ceiling_as3 = 0 if ceiling_identity is None else ceiling_identity['as3']
        if ceiling_field.get('value') != hex(ceiling_as3):
            _fail('input_ceiling_value_disagrees')
        for field, expected_raw in ((lock_field, '01' if locked else '00'),
                (ceiling_field, struct.pack('<Q', ceiling_as3).hex())):
            _true(field, 'current_qname_pointer_identity_verified')
            _same(field.get('raw_hex'), expected_raw, 'input_scope_field_bytes_disagree')
            _same(_number(field.get('owner'), 'input_scope_field_owner_invalid'), manager['as3'])
            _same(_number(field.get('owner_slot'), 'input_scope_field_owner_slot_invalid'), manager['owner_slot'])
            address = _number(field.get('address'), 'input_scope_field_address_invalid')
            if not manager['as3'] <= address <= manager['as3'] + 4088:
                _fail('input_scope_field_out_of_owner')
        self.binding['named_focus_owner'] = self.focus
        self.binding['focus_manager'] = manager
        self.binding['focus_display_path'] = path
        self.binding['input_scope'] = {'locked_globally': locked, 'propagation_ceiling': ceiling_identity,
            'rule': expected_rule, 'logical_chain_scope': scope.get('logical_chain_scope')}
        self.input_scope = scope

    def path(self, value, first, last, *, required=()):
        path = tuple(_number(v, 'display_path_invalid') for v in _list(value, 'display_path_missing', maximum=192))
        if path[0] != first or path[-1] != last or len(set(path)) != len(path) or any(v not in path for v in required):
            _fail('display_path_disagrees')
        return path

    def text_source(self, value, *, owner=None, named_fields=None, field_name=None):
        value = _obj(value, 'text_source_missing')
        text = self.item(value.get('text_field'), text=True)
        required = () if owner is None else (owner['display'],)
        path = self.path(value.get('display_path_to_root'), text['display'], self.root['display'], required=required)
        if value.get('source') not in ('current_native_text_and_named_owner_bindings',
                'current_named_owner_and_native_TextField', 'current_named_text_field_pending_late_body_read'):
            _fail('text_source_unsupported')
        named_path = value.get('named_path')
        bindings = []
        if named_path is not None:
            for node in _list(named_path, 'text_binding_path_invalid', maximum=8):
                node = _obj(node, 'text_binding_node_invalid')
                bindings.append((_text(node.get('via'), 'text_binding_name_missing'),
                    self.item(node.get('instance'), text=node.get('native_text_instance_verified') is True)))
            _same(bindings[-1][1], text, 'text_binding_target_disagrees')
            if named_fields is not None and tuple(name for name, _item in bindings) != named_fields:
                _fail('text_named_fields_unsupported')
            displays = [instance['display'] for _name, instance in bindings]
            if any(display not in path for display in displays):
                _fail('text_named_owner_outside_current_path')
            positions = [path.index(display) for display in displays]
            if any(left <= right for left, right in zip(positions, positions[1:])):
                _fail('text_named_owner_order_disagrees')
        elif value.get('owner') is not None:
            named_owner = self.item(value['owner'])
            bindings.append((_text(value.get('field_name'), 'text_binding_name_missing'), named_owner))
            if named_owner['display'] not in path[1:]:
                _fail('text_named_owner_outside_current_path')
            _true(value, 'native_textfield_type_and_bridge_verified')
            if field_name is not None and value.get('field_name') != field_name:
                _fail('text_field_name_unsupported')
        if named_fields is not None and named_path is None:
            _fail('text_named_path_missing')
        if field_name is not None and (named_path is not None or value.get('owner') is None):
            _fail('text_named_owner_missing')
        return {'text': text, 'path': path, 'bindings': bindings}

    def late_text(self, target, field, text_source):
        late = _obj(target.get(field + '_late_observation'), 'late_text_missing')
        if (target.get(field + '_state') != 'observed_text_pending_native_end'
                or late.get('state') != 'pending_native_packet_end' or late.get('build_id') != BUILD_ID
                or type(late.get('native_packet_id')) is not int or late['native_packet_id'] != self.packet_id
                or late.get('dependency_rechecks_complete') is not True or late.get('product_eligible') is not False):
            _fail('late_text_unverified')
        _same(_number(late.get('module_base'), 'late_text_module_missing'), self.base)
        _same(late.get('text'), target.get(field), 'late_text_disagrees')
        _same(self.item(late.get('instance'), text=True), text_source['text'], 'late_text_owner_disagrees')

    def vector(self, owner, rows, selected, *, instance_key=None, index_key='index_zero_based'):
        vector = _obj(owner.get('logical_renderer_vector'), 'renderer_vector_missing')
        elements = _list(vector.get('elements'), 'renderer_elements_invalid')
        count = _int(vector.get('count'), 'renderer_count_invalid', minimum=1, maximum=64)
        if (count != len(elements) or count != len(rows)
                or vector.get('current_display_membership_verified') is not True
                or vector.get('order_source') != 'current_visible_item_renderers_vector'):
            _fail('renderer_vector_unverified')
        seen = set()
        for index, (row, element) in enumerate(zip(rows, elements)):
            item = self.item(row[instance_key] if instance_key else row)
            if item['as3'] in seen:
                _fail('renderer_duplicate')
            seen.add(item['as3'])
            if row.get(index_key) != index or type(row.get(index_key)) is not int:
                _fail('renderer_index_invalid')
            if element.get('index_zero_based') != index or type(element.get('index_zero_based')) is not int:
                _fail('vector_index_invalid')
            _same(_number(element.get('as3'), 'vector_instance_invalid'), item['as3'])
            _same(_number(element.get('display'), 'vector_display_invalid'), item['display'])
        index = _int(selected, 'selected_visible_index_invalid', maximum=count - 1)
        self.binding['visible_vector'] = {key: _number(vector.get(key), 'vector_owner_invalid')
                                         for key in ('address', 'owner_slot', 'data')}
        return index + 1, count

    def field_focus(self, row):
        field = _obj(_obj(row.get('fields'), 'focus_fields_missing').get('_isFocused'), 'focus_field_missing')
        value = field.get('value')
        if type(value) is not bool or field.get('storage', field.get('type')) != 'boolean':
            _fail('local_focus_unknown')
        if 'raw_hex' in field and field['raw_hex'] != ('01' if value else '00'):
            _fail('local_focus_bytes_disagree')
        return value

    def positions(self, menu, rows, selected, *, instance_key=None, row_identity=None):
        index = _int(menu.get('focused_index_zero_based', menu.get('index_zero_based')),
                     'visible_index_invalid', maximum=len(rows) - 1)
        position, count = self.vector(menu, rows, index, instance_key=instance_key)
        if (menu.get('position_scope') != VISIBLE_SCOPE
                or _int(menu.get('position'), 'position_invalid') != position
                or _int(menu.get('count'), 'count_invalid') != count):
            _fail('position_scope_or_count_disagrees')
        if menu.get('total_count') is not None or menu.get('full_list_extent_verified') is not False:
            _fail('full_list_extent_unknown')
        self.same_item(rows[index][instance_key] if instance_key else rows[index], row_identity or selected)
        return position, count

    def require_late_card_text(self, artifact):
        if (self.menu.get('text_collection_contract') != LATE_CARD_TEXT
                or artifact.get('text_collection_contract') != LATE_CARD_TEXT):
            _fail('late_card_text_contract_missing')

    def late_card_text(self, row, item, field, *, skin_class):
        field_name = 'labelField' if field == 'label' else 'descriptionField'
        evidence = _obj(row.get(field + '_source'), 'late_card_text_source_missing')
        if evidence.get('source') != 'current_named_text_field_pending_late_body_read':
            _fail('late_card_text_source_unsupported')
        source = self.text_source(evidence, owner=item, named_fields=('_skin', field_name))
        skin = source['bindings'][0][1]
        text = source['text']
        path = source['path']
        control_index = path.index(item['display'])
        nodes = evidence['named_path']
        if (nodes[0].get('native_text_instance_verified') is not False
                or nodes[1].get('native_text_instance_verified') is not True
                or skin.get('class') != skin_class
                or skin['display'] not in path[1:control_index]
                or path[control_index:] != self.binding['focus_display_path']):
            _fail('late_card_text_ancestry_disagrees')
        _same(self.item(row.get(field + '_instance'), text=True), text, 'late_card_text_instance_disagrees')
        _same(self.path(row.get(field + '_to_root'), text['display'], self.root['display']), path,
              'late_card_text_root_path_disagrees')
        rows = (self.owned_named_reference(nodes[0].get('binding'), item, skin),
                self.owned_named_reference(nodes[1].get('binding'), skin, text))
        self.late_text(row, field, source)
        return _text(row.get(field), 'late_card_text_unknown', empty=field == 'description'), source, rows

    def home(self):
        d, m = self.details, self.menu
        if d.get('named_and_content_focus_agree') is not True or m.get('status') != 'supported_home':
            _fail('home_named_focus_agreement_missing')
        _true(m, 'current_root_view_links_verified')
        _same(self.chain(m.get('chain')), self.owner)
        home = _obj(_obj(d.get('artifacts'), 'home_artifacts_missing').get('home-summary.json'), 'home_artifact_missing')
        self.require_late_card_text(home)
        self.same_item(home.get('root_app'), self.report['candidates'][0]['root'])
        panel = self.item(home.get('panel'), wanted='components.panels::Home')
        if m.get('view_class') != panel['class']:
            _fail('home_view_mismatch')
        rows = _list(home.get('controls'), 'home_rows_missing', maximum=32)
        if (_int(home.get('current_renderer_count'), 'home_count_invalid') != len(rows)
                or _int(m.get('current_renderer_count'), 'home_count_invalid') != len(rows)):
            _fail('home_count_disagrees')
        selected = _obj(m.get('focused_candidate'), 'home_focus_missing')
        _true(selected, 'visible_within_root')
        self.same_item(selected, d['named_focus']['current_focus'])
        identities, focused = set(), []
        for row in rows:
            item = self.item(row)
            if item['class'] not in ('components::GlowingHomeButtonLarge', 'components.itemRenderers::HomeButton'):
                _fail('home_control_class_unsupported')
            if item['as3'] in identities:
                _fail('home_duplicate_control')
            identities.add(item['as3'])
            if self.field_focus(row):
                focused.append(row)
        if len(focused) != 1:
            _fail('home_focus_not_unique')
        _same(focused[0], selected, 'home_selected_row_disagrees')
        _same(home.get('focused_candidate'), selected, 'home_artifact_focus_disagrees')
        _same(_number(m.get('focused_leaf_candidate'), 'home_leaf_missing'), self.focus['as3'])
        item = self.item(selected)
        label, source, bindings = self.late_card_text(selected, item, 'label', skin_class='skins::GlowingHomeButtonSkin')
        _same(self.item(selected.get('skin'), wanted='skins::GlowingHomeButtonSkin'), source['bindings'][0][1],
              'home_label_skin_disagrees')
        self.binding.update(control=item, label_source=source, label_binding_rows=bindings)
        self.view_context = {'panel': panel, 'view_class': m['view_class']}
        return item, 'button', label, None, None, None

    def horizontal(self):
        d, m = self.details, self.menu
        if d.get('named_and_content_focus_agree') is not True or m.get('status') != self.scope:
            _fail('main_menu_named_focus_agreement_missing')
        _same(self.chain(m.get('chain')), self.owner)
        a = _obj(d.get('artifacts'), 'horizontal_artifacts_missing')
        renderer, skins, panel = (_obj(a.get(name), 'horizontal_artifact_missing')
            for name in ('renderer-summary.json', 'skin-summary.json', 'panel-summary.json'))
        self.require_late_card_text(renderer)
        rows = _list(renderer.get('controls'), 'horizontal_rows_missing', maximum=32)
        index = _int(m.get('focused_index_zero_based'), 'horizontal_focus_index_invalid', maximum=len(rows) - 1)
        if (_int(renderer.get('focused_index_zero_based'), 'horizontal_focus_index_invalid') != index
                or _int(m.get('current_renderer_count'), 'horizontal_count_invalid') != len(rows)):
            _fail('horizontal_index_disagrees')
        position, count = self.vector(renderer, rows, index)
        if [i for i, row in enumerate(rows) if self.field_focus(row)] != [index]:
            _fail('horizontal_focus_not_unique')
        selected = rows[index]
        _true(selected, 'visible_within_root')
        item = self.same_item(selected, d['named_focus']['current_focus'])
        if item['class'] != 'components::HMenuGlowButton':
            _fail('horizontal_control_class_unsupported')
        _same(_number(renderer.get('focused_leaf_candidate'), 'horizontal_leaf_missing'), item['as3'])
        panels = _list(panel.get('panels'), 'horizontal_panel_missing', maximum=1)
        wanted = 'components.panels::HMenuPanel' if self.scope == 'supported_help' else 'components.panels::HMenuPanelThin'
        view = self.item(panels[0], wanted=wanted)
        _same(m.get('view_class'), wanted)
        self.same_item(panel.get('root_app'), self.report['candidates'][0]['root'])
        matches = [row for row in _list(skins.get('controls'), 'horizontal_skins_missing', maximum=32)
                   if _number(row.get('as3'), 'skin_control_invalid') == item['as3']]
        if len(matches) != 1:
            _fail('horizontal_skin_ambiguous')
        texts = _list(matches[0].get('texts'), 'horizontal_text_missing', maximum=1)
        text = texts[0]
        label, source, bindings = self.late_card_text(selected, item, 'label', skin_class='skins::HMenuGlowButtonSkin')
        if text.get('field') != 'labelField' or text.get('text') != label:
            _fail('horizontal_label_disagrees')
        display = _number(text.get('display'), 'horizontal_text_display_invalid')
        _same(_number(selected.get('label_display'), 'horizontal_label_display_invalid'), display)
        _same(source['text']['display'], display, 'horizontal_label_display_disagrees')
        _same(source['text']['as3'], _number(text.get('as3'), 'horizontal_text_invalid'), 'horizontal_label_as3_disagrees')
        skin = _number(matches[0].get('skin'), 'horizontal_skin_invalid')
        skin_class = _obj(matches[0].get('skin_class'), 'horizontal_skin_class_missing')
        skin_item = source['bindings'][0][1]
        if (skin_class.get('qualified_name') != 'skins::HMenuGlowButtonSkin'
                or skin_class.get('build_id') != BUILD_ID
                or _number(skin_class.get('traits'), 'horizontal_skin_class_traits_invalid') !=
                   _number(matches[0].get('skin_traits'), 'horizontal_skin_traits_invalid')
                or skin_item['traits'] != _number(skin_class.get('traits'), 'horizontal_skin_class_traits_invalid')
                or skin_item['as3'] != skin):
            _fail('horizontal_skin_class_unsupported')
        path = self.path(selected.get('label_to_renderer'), display, item['display'])
        _same(path, source['path'][:source['path'].index(item['display']) + 1], 'horizontal_label_path_disagrees')
        if selected.get('description_state') == 'absent':
            _fail('horizontal_description_absence_unverified')
        description_text, description, description_rows = self.late_card_text(
            selected, item, 'description', skin_class='skins::HMenuGlowButtonSkin')
        _same(description['bindings'][0][1], skin_item, 'horizontal_description_skin_disagrees')
        description_display = _number(selected.get('description_display'), 'horizontal_description_display_invalid')
        _same(description['text']['display'], description_display, 'horizontal_description_display_disagrees')
        path = self.path(selected.get('description_to_renderer'), description_display, item['display'])
        _same(path, description['path'][:description['path'].index(item['display']) + 1],
              'horizontal_description_path_disagrees')
        self.binding.update(control=item, label_source=source, label_binding_rows=bindings,
                            description_source=description, description_binding_rows=description_rows)
        self.context_texts = (('description', description_text),)
        self.view_context = {'panel': view, 'view_class': wanted}
        return item, 'button', label, None, position, count

    def owned_named_reference(self, value, owner, target):
        binding = _obj(value, 'named_reference_binding_missing')
        offset = _number(binding.get('offset'), 'named_reference_offset_invalid')
        if (binding.get('type') != 'reference_wrapper' or not 0x90 <= offset <= 65528
                or target['owner_slot'] != owner['as3'] + offset
                or _number(binding.get('value'), 'named_reference_value_invalid') != target['as3']):
            _fail('named_reference_binding_disagrees')
        return _number(binding.get('row_address'), 'named_reference_binding_row_invalid')

    def horizontal_back(self):
        d, m = self.details, self.menu
        if (d.get('named_and_content_focus_agree') is not True or m.get('status') != self.scope
                or m.get('kind') != 'current_horizontal_panel_back_candidate'
                or m.get('build_id') != BUILD_ID or m.get('product_eligible') is not False):
            _fail('horizontal_back_builder_invalid')
        _true(m, 'current_root_view_links_verified')
        _same(self.chain(m.get('chain')), self.owner)
        self.same_item(m.get('root'), self.report['candidates'][0]['root'])
        artifacts = _obj(d.get('artifacts'), 'horizontal_back_artifacts_missing')
        home = _obj(artifacts.get('home-summary.json'), 'horizontal_back_view_missing')
        _same(self.chain(home.get('chain')), self.owner)
        self.same_item(home.get('root_app'), m['root'])
        panel = self.same_item(m.get('panel'), home.get('panel'))
        if panel['class'] not in ('components.panels::HMenuPanelThin', 'components.panels::HMenuPanel'):
            _fail('horizontal_back_panel_unsupported')
        content = self.item(home.get('content'), wanted='components::Content')
        view = self.item(home.get('view_container'), wanted='core.components::VBox')
        inner = self.item(home.get('inner'), text=True)
        membership = _obj(m.get('panel_membership'), 'horizontal_back_panel_membership_missing')
        if (_number(membership.get('child'), 'horizontal_back_panel_child_invalid') != panel['display']
                or _number(membership.get('parent'), 'horizontal_back_panel_parent_invalid') != inner['display']
                or _int(membership.get('parent_child_count'), 'horizontal_back_panel_count_invalid',
                        minimum=1, maximum=1) != 1):
            _fail('horizontal_back_panel_membership_disagrees')
        _same(_number(membership.get('child_slot'), 'horizontal_back_panel_slot_invalid'),
              _number(membership.get('parent_child_array'), 'horizontal_back_panel_array_invalid'),
              'horizontal_back_panel_membership_disagrees')
        container = self.item(m.get('logical_container'), wanted='core.components::Container')
        logical_panel = self.same_item(m.get('logical_panel'), m['panel'])
        button = _obj(m.get('focused_candidate'), 'horizontal_back_button_missing')
        item = self.same_item(button, d['named_focus']['current_focus'])
        if item['class'] != 'components.itemRenderers::HomeButton' or not self.field_focus(button):
            _fail('horizontal_back_button_unverified')
        card_menu = _obj(m.get('card_menu'), 'horizontal_back_card_menu_missing')
        cards = self.item(card_menu, wanted='core.components::HMenu')
        reference_rows = {name: self.owned_named_reference(m.get(name), owner, target)
            for name, owner, target in (('back_binding', panel, item), ('menu_binding', panel, cards),
                ('button_parent_binding', item, container), ('container_parent_binding', container, logical_panel))}
        child_focus = _obj(_obj(card_menu.get('fields'), 'horizontal_back_card_fields_missing')
            .get('_isChildFocused'), 'horizontal_back_card_child_focus_missing')
        if self.field_focus(card_menu) or child_focus.get('type') != 'boolean' or child_focus.get('value') is not False:
            _fail('horizontal_back_card_branch_has_focus')
        view_path = tuple(node['display'] for node in (container, panel, inner, view, content))
        button_path = self.path(m.get('button_display_path'), item['display'], self.root['display'], required=view_path)
        card_path = self.path(m.get('card_display_path'), cards['display'], self.root['display'],
                              required=(panel['display'],))
        _same(button_path, self.binding['focus_display_path'], 'horizontal_back_focus_path_disagrees')
        positions = tuple(button_path.index(display) for display in view_path)
        if (not 0 < positions[0] < positions[1] < positions[2] < positions[3] < positions[4]
                or positions[2] != positions[1] + 1
                or cards['display'] in button_path or item['display'] in card_path):
            _fail('horizontal_back_branch_ancestry_disagrees')
        label_source = self.text_source(m.get('label_source'), owner=item, named_fields=('_skin', 'labelField'))
        skin = label_source['bindings'][0][1]
        text_path = label_source['path']
        if (skin.get('class') != 'frontend.skins::GlowingButtonSkin'
                or skin['display'] not in text_path[1:text_path.index(item['display'])]
                or text_path[text_path.index(item['display']):] != button_path):
            _fail('horizontal_back_text_ancestry_disagrees')
        self.late_text(m, 'label', label_source)
        label = _text(m.get('label'), 'label_unknown')
        self.binding.update(control=item, logical_container=container, card_menu=cards,
            card_display_path=card_path, label_source=label_source, back_reference_rows=reference_rows)
        self.view_context = {'panel': panel, 'view_class': panel['class']}
        return item, 'button', label, None, None, None

    def session_panel_view(self, kind):
        d, m = self.details, self.menu
        if (d.get('named_and_content_focus_agree') is not True or m.get('status') != self.scope
                or m.get('kind') != kind or m.get('build_id') != BUILD_ID
                or m.get('product_eligible') is not False or m.get('text_collection_contract') != LATE_CARD_TEXT):
            _fail('session_panel_builder_invalid')
        _same(self.chain(m.get('chain')), self.owner)
        self.same_item(m.get('root'), self.report['candidates'][0]['root'])
        home = _obj(_obj(d.get('artifacts'), 'session_panel_artifacts_missing').get('home-summary.json'),
                    'session_panel_home_missing')
        _same(self.chain(home.get('chain')), self.owner)
        self.same_item(home.get('root_app'), m['root'])
        panel = self.same_item(m.get('panel'), home.get('panel'))
        if panel['class'] != 'components.panels::SessionPanel':
            _fail('session_panel_class_unsupported')
        inner = self.item(home.get('inner'), text=True)
        view = self.item(home.get('view_container'), wanted='core.components::VBox')
        content = self.item(home.get('content'), wanted='components::Content')
        membership = _obj(m.get('panel_membership'), 'session_panel_membership_missing')
        self.session_membership(membership, panel['display'], inner['display'])
        _int(membership.get('parent_child_count'), 'session_panel_not_unique', minimum=1, maximum=1)
        vlist = self.item(m.get('list'), wanted='core.components::VList')
        list_binding = self.owned_named_reference(m.get('list_binding'), panel, vlist)
        upper = tuple(item['display'] for item in (panel, inner, view, content))
        path = self.path(m.get('list_display_path'), vlist['display'], self.root['display'], required=upper)
        positions = tuple(path.index(display) for display in upper)
        if (not 0 < positions[0] < positions[1] < positions[2] < positions[3]
                or positions[1] != positions[0] + 1):
            _fail('session_panel_view_path_disagrees')
        self.view_context = {'panel': panel, 'view_class': panel['class']}
        self.binding.update(session_list=vlist, session_list_binding=list_binding, session_list_path=path)
        return m, panel, vlist, path

    def session_membership(self, value, child, parent):
        value = _obj(value, 'session_display_membership_missing')
        count = _int(value.get('parent_child_count'), 'session_display_count_invalid', minimum=1, maximum=256)
        slot = _number(value.get('child_slot'), 'session_display_child_slot_invalid')
        array = _number(value.get('parent_child_array'), 'session_display_array_invalid')
        if (_number(value.get('child'), 'session_display_child_invalid') != child
                or _number(value.get('parent'), 'session_display_parent_invalid') != parent
                or not 0 <= slot - array < count * 16 or (slot - array) % 16):
            _fail('session_display_membership_disagrees')

    def session_membership_path(self, value, path):
        members = _list(value, 'session_display_memberships_missing', maximum=192)
        _same(len(members), len(path) - 1, 'session_display_membership_count_disagrees')
        for member, child, parent in zip(members, path, path[1:]):
            self.session_membership(member, child, parent)

    def session_branch_focus(self, record, *, child_focused):
        fields = _obj(record.get('fields'), 'session_branch_fields_missing')
        child = _obj(fields.get('_isChildFocused'), 'session_branch_child_focus_missing')
        if self.field_focus(record) or child.get('type') != 'boolean' or child.get('value') is not child_focused:
            _fail('session_branch_focus_disagrees')
        return fields

    def session_vector_membership(self, vector, rows, renderer, row_memberships):
        data = _number(vector.get('data'), 'session_list_vector_data_invalid')
        memberships = _list(row_memberships, 'session_list_row_memberships_missing', maximum=32)
        _same(len(memberships), len(rows), 'session_list_row_membership_count_disagrees')
        display_members = []
        for index, (row, element) in enumerate(zip(rows, vector['elements'])):
            value_address = data + index * 32
            _same(_number(element.get('value_address'), 'session_list_value_address_invalid'), value_address,
                  'session_list_value_address_disagrees')
            _same(self.item(row)['owner_slot'], value_address + 16, 'session_list_value_owner_disagrees')
            raw_flags = element.get('flags')
            if type(raw_flags) is not str or not _HEX.fullmatch(raw_flags) or len(raw_flags) > 10:
                _fail('session_list_value_flags_invalid')
            flags = int(raw_flags, 16)
            if flags & 0x1f != 0x0c or flags & 0x200:
                _fail('session_list_value_not_strong_instance')
            display_index = _int(element.get('display_child_index'), 'session_list_display_index_invalid', maximum=31)
            slot = _number(element.get('display_owner_slot'), 'session_list_display_owner_invalid')
            _same(_int(row.get('display_child_index'), 'session_list_display_index_invalid', maximum=31), display_index,
                  'session_list_display_index_disagrees')
            _same(_number(row.get('display_owner_slot'), 'session_list_display_owner_invalid'), slot,
                  'session_list_display_owner_disagrees')
            display_members.append((display_index, slot, _number(row.get('display'), 'session_list_display_invalid')))

        for excluded in _list(vector.get('excluded_hidden_display_children'), 'session_list_excluded_children_invalid',
                              minimum=0, maximum=32 - len(rows)):
            child = _obj(excluded, 'session_list_excluded_child_invalid')
            if (child.get('own_visible') is not False
                    or child.get('reason') != 'absent_from_visible_vector_and_explicitly_hidden'):
                _fail('session_list_excluded_child_unverified')
            display_members.append((_int(child.get('display_child_index'), 'session_list_display_index_invalid', maximum=31),
                _number(child.get('owner_slot'), 'session_list_display_owner_invalid'),
                _number(child.get('display'), 'session_list_display_invalid')))
        if (sorted(i for i, _slot, _display in display_members) != list(range(len(display_members)))
                or len({display for _i, _slot, display in display_members}) != len(display_members)):
            _fail('session_list_display_members_disagree')
        arrays = {slot - 16 * index for index, slot, _display in display_members}
        if len(arrays) != 1 or min(arrays) <= 0:
            _fail('session_list_display_array_disagrees')
        for membership, (_index, slot, display) in zip(memberships, display_members):
            self.session_membership(membership, display, renderer['display'])
            _same(_number(membership['child_slot'], 'session_display_child_slot_invalid'), slot,
                  'session_list_renderer_child_slot_disagrees')
            _same(_number(membership['parent_child_array'], 'session_display_array_invalid'), min(arrays),
                  'session_list_renderer_child_array_disagrees')
            _same(membership['parent_child_count'], len(display_members), 'session_list_renderer_child_count_disagrees')

    def session_preview(self, menu, panel, list_path):
        preview = _obj(menu.get('preview_title'), 'session_preview_missing')
        if (preview.get('kind') != 'current_session_preview_candidate'
                or preview.get('product_eligible') is not False
                or 'selected' not in preview or preview['selected'] is not None):
            _fail('session_preview_contract_invalid')
        label = self.item(preview.get('label'), wanted='core.components::Label')
        panel_row = self.owned_named_reference(preview.get('panel_binding'), panel, label)
        evidence = _obj(preview.get('title_source'), 'session_preview_source_missing')
        if evidence.get('source') != 'current_named_text_field_pending_late_body_read':
            _fail('session_preview_source_unsupported')
        source = self.text_source(evidence, owner=label, named_fields=('_skin', 'textField'))
        skin, text = source['bindings'][0][1], source['text']
        nodes, path = evidence['named_path'], source['path']
        if (nodes[0].get('native_text_instance_verified') is not False
                or nodes[1].get('native_text_instance_verified') is not True
                or skin.get('class') != 'elite.skins::TextAreaSkin'
                or panel['display'] not in path):
            _fail('session_preview_ancestry_disagrees')
        label_index, skin_index, panel_index = (path.index(item['display']) for item in (label, skin, panel))
        if not 0 < skin_index < label_index < panel_index:
            _fail('session_preview_ancestry_disagrees')
        _same(path[panel_index:], list_path[list_path.index(panel['display']):],
              'session_preview_panel_path_disagrees')
        for key, expected in (('label_to_root', path[label_index:]),
                              ('skin_to_label', path[skin_index:label_index + 1]), ('text_to_root', path)):
            _same(tuple(_number(v, 'session_preview_path_invalid') for v in
                        _list(preview.get(key), 'session_preview_path_missing', maximum=192)),
                  tuple(expected), 'session_preview_path_disagrees')
        _same(self.item(preview.get('title_instance'), text=True), text, 'session_preview_text_disagrees')
        rows = (panel_row, self.owned_named_reference(nodes[0].get('binding'), label, skin),
                self.owned_named_reference(nodes[1].get('binding'), skin, text))
        qnames = _list(preview.get('binding_qnames'), 'session_preview_qnames_missing', maximum=3)
        _same(len(qnames), 3, 'session_preview_qnames_missing')
        for proof, row, name, kind, uri in zip(qnames, rows,
                ('rightHandSubHeading', '_skin', 'textField'), (0, 1, 0), ('', 'core.components:UIComponent', '')):
            proof = _obj(proof, 'session_preview_qname_invalid')
            namespace = _obj(proof.get('namespace'), 'session_preview_namespace_missing')
            address = _number(namespace.get('address'), 'session_preview_namespace_invalid')
            uri_proof = _obj(namespace.get('uri'), 'session_preview_uri_missing')
            if (proof.get('name') != name or _number(proof.get('row_address'), 'session_preview_row_invalid') != row
                    or _number(namespace.get('owner_slot'), 'session_preview_namespace_owner_invalid') != row + 24
                    or type(namespace.get('kind_low4')) is not int or namespace['kind_low4'] != kind
                    or uri_proof.get('text') != uri
                    or _number(uri_proof.get('owner_slot'), 'session_preview_uri_owner_invalid') != address + 0x38):
                _fail('session_preview_qname_disagrees')
        members = _list(preview.get('display_memberships'), 'session_preview_memberships_missing', maximum=192)
        by_edge = {}
        for member in members:
            member = _obj(member, 'session_preview_membership_invalid')
            edge = tuple(_number(member.get(k), 'session_preview_membership_invalid') for k in ('child', 'parent'))
            if edge in by_edge:
                _fail('session_preview_membership_duplicate')
            by_edge[edge] = member
        _same(set(by_edge), set(zip(path, path[1:])), 'session_preview_membership_edges_disagree')
        self.session_membership_path([by_edge[edge] for edge in zip(path, path[1:])], path)
        self.late_text(preview, 'title', source)
        title = _text(preview.get('title'), 'session_preview_title_unknown')
        self.binding['session_preview'] = {'label': label, 'source': source, 'binding_rows': rows,
                                          'binding_qnames': qnames, 'display_memberships': members}
        self.context_texts = (('preview_title', title),)

    def session_list(self):
        m, panel, vlist, list_path = self.session_panel_view('current_session_panel_list_candidate')
        self.session_preview(m, panel, list_path)
        fields = self.session_branch_focus(m['list'], child_focused=True)
        index = _int(m.get('focused_index_zero_based'), 'session_list_index_invalid')
        indexed = _obj(fields.get('_focusedIndex'), 'session_list_focus_field_missing')
        if (indexed.get('type') != 'int32'
                or _int(indexed.get('value'), 'session_list_focus_value_invalid') != index):
            _fail('session_list_focus_index_disagrees')
        renderer = _obj(m.get('renderer'), 'session_list_renderer_missing')
        if ('class' not in renderer or renderer['class'] is not None
                or renderer.get('instance_vtable_rva') != '0x4e15998'
                or renderer.get('display_vtable_rva') != '0x4def008'
                or renderer.get('display_bridge_roundtrip_verified') is not True):
            _fail('session_list_structural_renderer_unverified')
        renderer_item = self.item(renderer, text=True)
        renderer_binding = self.owned_named_reference(m.get('renderer_binding'), vlist, renderer_item)
        renderer_path = self.path(m.get('renderer_display_path'), renderer_item['display'], vlist['display'])
        vector = _obj(m.get('logical_renderer_vector'), 'session_list_vector_missing')
        if vector.get('vtable_rva') != '0x4e02a60' or vector.get('storage_vtable_rva') != '0x4e02158':
            _fail('session_list_vector_type_unsupported')
        vector_binding = self.owned_named_reference(m.get('vector_binding'), vlist, {
            'as3': _number(vector.get('address'), 'session_list_vector_address_invalid'),
            'owner_slot': _number(vector.get('owner_slot'), 'session_list_vector_owner_invalid')})
        rows = _list(m.get('controls'), 'session_list_rows_missing', maximum=32)
        position, count = self.vector(m, rows, index)
        self.session_vector_membership(vector, rows, renderer_item, m.get('renderer_row_memberships'))
        if [i for i, row in enumerate(rows) if self.field_focus(row)] != [index]:
            _fail('session_list_focus_not_unique')
        for row in rows:
            self.item(row, wanted='components.itemRenderers::SessionPanelListButton')
            _true(row, 'visible_within_root')
        selected = _obj(m.get('focused_candidate'), 'session_list_focused_candidate_missing')
        _same(selected, rows[index], 'session_list_selected_row_disagrees')
        item = self.same_item(selected, self.details['named_focus']['current_focus'])
        parent = self.same_item(m.get('focused_row_parent'), m['list'])
        parent_binding = self.owned_named_reference(m.get('focused_row_parent_binding'), item, parent)
        focus_path = self.binding['focus_display_path']
        combined = renderer_path[:-1] + list_path
        if len(focus_path) <= len(combined) or focus_path[-len(combined):] != combined:
            _fail('session_list_renderer_focus_path_disagrees')
        label, source, label_bindings = self.late_card_text(selected, item, 'label',
            skin_class='skins::SessionPanelListButtonSkin')
        path = self.path(selected.get('label_to_renderer'), source['text']['display'], item['display'])
        _same(path, source['path'][:source['path'].index(item['display']) + 1], 'session_list_label_path_disagrees')
        self.binding.update(control=item, renderer=renderer_item, renderer_binding=renderer_binding,
            vector_binding=vector_binding, parent_binding=parent_binding, label_source=source,
            label_binding_rows=label_bindings)
        return item, 'listitem', label, None, position, count

    def session_action(self):
        m, panel, vlist, list_path = self.session_panel_view('current_session_panel_action_candidate')
        scope = m.get('action_scope')
        if scope not in ('info_pane', 'panel_back'):
            _fail('session_action_scope_unsupported')
        pane_record = _obj(m.get('info_pane'), 'session_action_pane_missing')
        pane = self.item(pane_record, wanted='core.components::VDataPane')
        self.session_branch_focus(m['list'], child_focused=False)
        self.session_branch_focus(pane_record, child_focused=scope == 'info_pane')
        pane_binding = self.owned_named_reference(m.get('info_pane_binding'), panel, pane)
        selected = _obj(m.get('focused_candidate'), 'session_action_focus_missing')
        item = self.same_item(selected, self.details['named_focus']['current_focus'])
        _true(selected, 'visible_within_root')
        if not self.field_focus(selected):
            _fail('session_action_button_focus_unverified')
        self.session_membership_path(m.get('list_display_memberships'), list_path)
        pane_path = self.path(m.get('info_pane_display_path'), pane['display'], self.root['display'],
                              required=(panel['display'],))
        self.session_membership_path(m.get('info_pane_display_memberships'), pane_path)
        if scope == 'info_pane':
            button_class, skin_class = 'components.itemRenderers::InfoPaneButton', 'elite.skins::ButtonSkin'
            parent_record = _obj(m.get('box'), 'session_action_box_missing')
            parent = self.item(parent_record, wanted='core.components::Box')
            upper = self.same_item(m.get('logical_info_pane'), pane_record)
            upper_binding = self.owned_named_reference(m.get('box_parent_binding'), parent, upper)
            required = (parent['display'], pane['display'], panel['display'])
        else:
            button_class = 'components.itemRenderers::HomeButton'
            skin_class = 'frontend.skins::GlowingButtonSkin'
            parent_record = _obj(m.get('container'), 'session_action_container_missing')
            parent = self.item(parent_record, wanted='core.components::Container')
            upper = self.same_item(m.get('logical_panel'), m['panel'])
            upper_binding = self.owned_named_reference(m.get('container_parent_binding'), parent, upper)
            self.binding['session_back_binding'] = self.owned_named_reference(m.get('back_binding'), panel, item)
            required = (parent['display'], panel['display'])
        if item['class'] != button_class:
            _fail('session_action_button_class_unsupported')
        self.session_branch_focus(parent_record, child_focused=True)
        parent_binding = self.owned_named_reference(m.get('button_parent_binding'), item, parent)
        action_path = self.path(m.get('action_display_path'), item['display'], self.root['display'], required=required)
        self.session_membership_path(m.get('action_display_memberships'), action_path)
        _same(action_path, self.binding['focus_display_path'], 'session_action_focus_path_disagrees')
        if (tuple(address for address in action_path if address in required) != required
                or vlist['display'] in action_path or item['display'] in list_path
                or (scope == 'info_pane' and action_path[action_path.index(pane['display']):] != pane_path)
                or (scope == 'panel_back' and (pane['display'] in action_path or item['display'] in pane_path))):
            _fail('session_action_display_branch_disagrees')
        label, source, label_bindings = self.late_card_text(selected, item, 'label', skin_class=skin_class)
        path = self.path(selected.get('label_to_renderer'), source['text']['display'], item['display'])
        _same(path, source['path'][:source['path'].index(item['display']) + 1], 'session_action_label_path_disagrees')
        self.binding.update(control=item, session_action_scope=scope, info_pane=pane, pane_binding=pane_binding,
            logical_parent=parent, parent_binding=parent_binding, upper_binding=upper_binding,
            label_source=source, label_binding_rows=label_bindings)
        return item, 'button', label, None, None, None

    def settings_focus(self):
        m, d = self.menu, self.details
        if d.get('named_and_content_focus_agree') is not True:
            _fail('settings_named_focus_agreement_missing')
        _same(self.chain(m.get('chain')), self.owner)
        summary = _obj(m.get('focused_summary'), 'settings_summary_missing')
        if (summary.get('kind') != 'control_options_focused_control_candidate'
                or summary.get('build_id') != BUILD_ID or summary.get('product_eligible') is not False):
            _fail('settings_summary_builder_invalid')
        leaf = _obj(summary.get('leaf'), 'settings_leaf_missing')
        item = self.same_item(leaf, d['named_focus']['current_focus'])
        self.same_item(m.get('focused_leaf_candidate'), leaf)
        self.same_item(m.get('current'), leaf)
        role = _ROLE.get(item['class'])
        if role is None or summary.get('native_class') != item['class']:
            _fail('settings_leaf_class_unsupported')
        if summary.get('focused') is not True or not self.field_focus(summary):
            _fail('settings_leaf_not_focused')
        _true(summary, 'logical_order_verified', 'current_row_membership_verified', 'visible_within_root')
        row = self.item(summary.get('row'), wanted='frontend.components::OptionItemRenderer')
        option_list = self.item(summary.get('option_list'), wanted='frontend.components::OptionList')
        focus_chain = [self.item(node) for node in _list(summary.get('focus_chain'), 'settings_focus_chain_missing', maximum=18)]
        identities = [(v['as3'], v['traits'], v['display']) for v in focus_chain]
        expected_root = tuple(self.root[k] for k in ('as3', 'traits', 'display'))
        expected_leaf = tuple(item[k] for k in ('as3', 'traits', 'display'))
        expected_row = tuple(row[k] for k in ('as3', 'traits', 'display'))
        expected_list = tuple(option_list[k] for k in ('as3', 'traits', 'display'))
        if (identities[0] != expected_root or identities[-1] != expected_leaf
                or len(set(identities)) != len(identities) or expected_row not in identities
                or expected_list not in identities or identities.index(expected_list) >= identities.index(expected_row)
                or (role == 'group') != (expected_leaf == expected_row)):
            _fail('settings_row_leaf_chain_disagrees')
        vector = _obj(summary.get('logical_renderer_vector'), 'settings_vector_missing')
        # This builder retains all vector identities, not every row's class.
        count = _int(vector.get('count'), 'settings_row_count_invalid', minimum=1, maximum=64)
        index = _int(summary.get('index_zero_based'), 'settings_row_index_invalid', maximum=count - 1)
        elements = _list(vector.get('elements'), 'settings_elements_missing')
        if (len(elements) != count or vector.get('current_display_membership_verified') is not True
                or vector.get('order_source') != 'current_visible_item_renderers_vector'):
            _fail('settings_vector_unverified')
        ids = [(_number(e.get('as3'), 'settings_vector_instance_invalid'), _number(e.get('display'), 'settings_vector_display_invalid')) for e in elements]
        if len({s for s, _d in ids}) != count or any(type(e.get('index_zero_based')) is not int or e['index_zero_based'] != i for i,e in enumerate(elements)):
            _fail('settings_vector_duplicate_or_order_invalid')
        _same(ids[index], (row['as3'], row['display']), 'settings_row_vector_disagrees')
        if (_int(summary.get('position'), 'settings_position_invalid') != index + 1
                or _int(summary.get('count'), 'settings_count_invalid') != count
                or summary.get('position_scope') != VISIBLE_SCOPE or summary.get('total_count') is not None
                or summary.get('full_list_extent_verified') is not False):
            _fail('settings_position_scope_disagrees')
        self.binding.update(control=item, row=row,
            label_source=self.text_source(summary.get('label_source'), owner=row,
                named_fields=('_skin', 'label', '_skin', 'textField')), focus_chain=focus_chain)
        self.view_context = {'option_list': option_list}
        label, value = _text(summary.get('label'), 'label_unknown'), None
        if item['class'].endswith('SliderItemRenderer'):
            value = self.slider(summary, leaf)
        elif item['class'].endswith(('ComboBoxItemRenderer', 'MenuListButton')):
            if summary.get('value_state') not in ('observed_text', 'observed_empty_text'):
                _fail('settings_displayed_value_unverified')
            value = _text(summary.get('value'), 'settings_value_invalid', empty=True)
            field = 'labelField' if item['class'].endswith('ComboBoxItemRenderer') else 'bindingIconField'
            self.binding['value_source'] = self.text_source(summary.get('value_source'), owner=item,
                                                          named_fields=('_skin', field))
            if item['class'].endswith('ComboBoxItemRenderer'):
                self.expansion(summary, False)
            else:
                peers = _obj(summary.get('binding_focus_scope'), 'binding_peer_scope_missing')
                _true(peers, 'unique_local_focus_verified')
                buttons = _list(peers.get('buttons'), 'binding_peers_missing', maximum=16)
                focused = [r for r in buttons if self.field_focus(r)]
                if len(focused) != 1:
                    _fail('binding_peer_focus_not_unique')
                self.same_item(focused[0], leaf)
                _same(_number(peers.get('focused_as3'), 'binding_focused_reference_missing'), item['as3'])
        return item, role, label, value, index + 1, count

    def slider(self, summary, leaf):
        evidence = _obj(summary.get('value_evidence'), 'slider_value_evidence_missing')
        if (summary.get('value_state') != 'observed_numeric_getter_pending_packet_end'
                or evidence.get('kind') != 'current_slider_numeric_getter_evidence'
                or evidence.get('build_id') != BUILD_ID or evidence.get('state') != 'pending_caller_packet_validation'
                or evidence.get('unit') is not None or summary.get('value_unit') is not None):
            _fail('slider_value_scope_unverified')
        _true(evidence, 'supported_getter_field_representation_verified', 'all_helper_callback_dependencies_rechecked', 'range_consistent')
        self.same_item(evidence.get('item'), leaf)
        _same(self.chain(evidence.get('chain')), self.owner)
        values = _obj(evidence.get('values'), 'slider_numbers_missing')
        _same(values, summary.get('numeric_range'), 'slider_range_disagrees')
        names = ('current_value', 'minimum', 'maximum', 'increment')
        if set(values) != set(names) or any(type(values[k]) not in (int, float) or not math.isfinite(values[k]) for k in names):
            _fail('slider_numbers_invalid')
        if not values['minimum'] <= values['current_value'] <= values['maximum'] or values['increment'] <= 0:
            _fail('slider_range_invalid')
        if type(summary.get('value')) not in (int, float):
            _fail('slider_value_invalid')
        _same(summary.get('value'), values['current_value'], 'slider_value_disagrees')
        proofs = _obj(evidence.get('getter_field_proofs'), 'slider_getter_proofs_missing')
        raw_fields = _obj(evidence.get('raw_fields'), 'slider_raw_fields_missing')
        self.same_item(raw_fields.get('item'), leaf)
        raw_values = _obj(raw_fields.get('fields'), 'slider_raw_fields_missing')
        projected = []
        for getter, private, name in (('currValue', '_currValue', 'current_value'),
                ('minValue', '_minValue', 'minimum'), ('maxValue', '_maxValue', 'maximum'),
                ('incrementValue', '_incrementValue', 'increment')):
            proof = _obj(proofs.get(getter), 'slider_getter_proof_missing')
            _true(proof, 'current_qname_pointer_identity_verified')
            _true(_obj(proof.get('getter'), 'slider_current_getter_missing'), 'current_row_and_dispatch_rechecked')
            field = _obj(proof.get('field'), 'slider_field_missing')
            _same(field, raw_values.get(private), 'slider_proof_and_field_disagree')
            if field.get('name') != private or field.get('storage') != 'number' or field.get('size') != 8:
                _fail('slider_field_binding_invalid')
            _same(_number(field.get('expected_owner'), 'slider_field_owner_invalid'), self.focus['as3'])
            try:
                raw = bytes.fromhex(field['raw_hex'])
                number = struct.unpack('<d', raw)[0]
            except (ValueError, TypeError, KeyError, struct.error):
                _fail('slider_field_bytes_invalid')
            if (not math.isfinite(number) or number != values[name]
                    or type(field.get('value')) not in (int, float) or field['value'] != number):
                _fail('slider_field_value_disagrees')
            offset = _number(field.get('offset'), 'slider_offset_invalid')
            address = _number(field.get('field_address'), 'slider_field_address_invalid')
            if offset > 4088 or address != self.focus['as3'] + offset:
                _fail('slider_field_address_disagrees')
            projected.append((getter, private, offset, _number(field.get('row_address'), 'slider_row_address_invalid'),
                              _number(field.get('namespace_pointer'), 'slider_namespace_invalid'), address))
        self.binding['numeric_getter_fields'] = projected
        self.numeric_range = tuple((k, float(values[k])) for k in names)
        return values['current_value']

    def expansion(self, owner, expected):
        evidence = _obj(owner.get('expanded_evidence'), 'expansion_evidence_missing')
        if (owner.get('expanded') is not expected or evidence.get('expanded') is not expected
                or evidence.get('expanded_semantics_verified') is not True or evidence.get('build_id') != BUILD_ID):
            _fail('expansion_unverified')
        self.expanded = expected

    def choice(self):
        m = self.menu
        if m.get('kind') != 'control_options_dropdown_candidate' or m.get('build_id') != BUILD_ID:
            _fail('choice_builder_invalid')
        _true(m, 'unique_local_focus_verified', 'named_focus_reference_match',
              'logical_owner_and_skin_menu_roundtrip_verified', 'visible_within_root')
        self.same_item(m.get('root'), self.report['candidates'][0]['root'])
        rows = _list(m.get('options'), 'choice_rows_missing', maximum=32)
        selected = _obj(m.get('focused_option'), 'choice_focus_missing')
        item = self.same_item(selected.get('instance'), self.details['named_focus']['current_focus'])
        if item['class'] != 'frontend.components::MenuListButton':
            _fail('choice_leaf_class_unsupported')
        position, count = self.positions(m, rows, selected['instance'], instance_key='instance')
        if [i for i,r in enumerate(rows) if self.field_focus(r)] != [position - 1]:
            _fail('choice_focus_not_unique')
        _same(rows[position - 1], selected, 'choice_selected_row_disagrees')
        label = _text(selected.get('label'), 'label_unknown')
        self.binding.update(control=item, label_source=self.text_source(selected.get('label_source'), owner=item,
                                                                       named_fields=('_skin', 'labelField')))
        caption = _text(m.get('label'), 'choice_caption_unknown')
        self.binding['caption_source'] = self.text_source(m.get('label_source'),
            named_fields=('_skin', 'label', '_skin', 'textField'))
        self.context_texts = (('caption', caption),)
        displayed = self.text_source(m.get('displayed_value_source'))
        self.late_text(m, 'displayed_value', displayed)
        self.displayed_value = _text(m.get('displayed_value'), 'displayed_value_invalid', empty=True)
        self.binding['displayed_value_source'] = displayed
        self.expansion(m, True)
        self.view_context = {key: self.item(m.get(key), text=key == 'renderer')
                             for key in ('combo', 'combo_skin', 'menu', 'renderer')}
        return item, 'listitem', label, None, position, count

    def dialog(self):
        m, scope = self.menu, self.input_scope
        if (m.get('kind') != 'current_settings_dialog_candidate' or m.get('build_id') != BUILD_ID
                or type(m.get('native_packet_id')) is not int or m['native_packet_id'] != self.packet_id):
            _fail('dialog_builder_invalid')
        _true(m, 'current_root_dialog_ownership_verified', 'current_skin_owner_backlinks_verified',
              'current_menu_and_renderer_membership_verified', 'unique_local_button_focus_verified',
              'named_focus_and_owned_button_agree', 'text_validation_complete', 'all_helper_dependencies_rechecked')
        self.same_item(m.get('root'), self.report['candidates'][0]['root'])
        rows = _list(m.get('buttons'), 'dialog_buttons_missing', maximum=32)
        selected = _obj(m.get('focused_button'), 'dialog_focus_missing')
        item = self.same_item(selected.get('instance'), self.details['named_focus']['current_focus'])
        if item['class'] != 'core.components::Button':
            _fail('dialog_button_class_unsupported')
        position, count = self.positions(m, rows, selected['instance'], instance_key='instance')
        if [i for i,r in enumerate(rows) if self.field_focus(r)] != [position - 1]:
            _fail('dialog_focus_not_unique')
        _same(rows[position - 1], selected, 'dialog_selected_button_disagrees')
        _true(scope, 'logical_parent_getter_verified', 'logical_propagation_chain_verified', 'expected_owned_scope_identity_matched')
        _same(scope.get('logical_chain_scope'), 'current_button_to_owned_propagation_ceiling_only',
              'dialog_logical_scope_unknown')
        self.same_item(scope.get('propagation_ceiling'), m.get('menu'))
        relation = _obj(scope.get('button_parent_relation'), 'dialog_parent_relation_missing')
        _true(relation, 'interface_qname_identity_verified', 'logical_propagation_boundary_verified',
              'all_helper_callback_dependencies_rechecked')
        self.same_item(relation.get('item'), selected['instance'])
        self.same_item(relation.get('parent'), m.get('menu'))
        _same(self.chain(relation.get('chain')), self.owner)
        label_source = self.text_source(selected.get('label_source'), owner=item, field_name='labelField')
        self.late_text(selected, 'label', label_source)
        label = _text(selected.get('label'), 'label_unknown')
        self.binding.update(control=item, label_source=label_source)
        texts = []
        for key in ('title', 'body'):
            source = self.text_source(m.get(key + '_source'), field_name='textField')
            self.late_text(m, key, source)
            texts.append((key, _text(m.get(key), 'dialog_' + key + '_unknown')))
            self.binding[key + '_source'] = source
        self.context_texts = tuple(texts)
        self.view_context = {key: self.item(m.get(key), text=key == 'renderer')
                             for key in ('content', 'dialog', 'skin', 'menu', 'renderer')}
        return item, 'button', label, None, position, count

    def project(self, local_fence=None):
        self.envelope()
        if self.scope == 'supported_home':
            fields = self.home()
        elif self.scope in ('supported_help', 'supported_options'):
            fields = self.horizontal()
        elif self.scope == 'supported_horizontal_back':
            fields = self.horizontal_back()
        elif self.scope == 'supported_session_list':
            fields = self.session_list()
        elif self.scope == 'supported_session_action':
            fields = self.session_action()
        elif self.scope == 'local_settings_focus':
            fields = self.settings_focus()
        elif self.scope == 'local_settings_choice_list':
            fields = self.choice()
        else:
            fields = self.dialog()
        item, role, label, value, position, count = fields
        local_enabled = None
        if local_fence is not None:
            from native.current_read_fence import CurrentReadFence
            if type(local_fence) is not CurrentReadFence:
                _fail('local_enabled_fence_invalid')
            identity = ('as3', 'owner_slot', 'traits', 'display', 'class')
            focus = tuple(self.focus[key] for key in identity)
            local_enabled = local_fence._take_local_enabled_for(self.report, self.scope, focus)
            row = tuple(self.binding['row'][key] for key in identity) if role == 'group' else None
            group_expanded = local_fence._take_group_expansion_for(self.report, self.scope, focus, row)
            if group_expanded is not None:
                self.expanded = group_expanded
        screen_key = {'host': asdict(self.context), 'module_base': self.base,
                      'owner': self.owner, 'root': self.root, 'scope': self.scope, 'view': self.view_context}
        context_fingerprint = _digest(screen_key)
        control_key = {'root': self.root, 'control': item, 'owner': self.owner}
        content = CurrentContent('menu:' + context_fingerprint, 'control:' + _digest(control_key),
            role=role, label=label, value=value, focused=True, selected=None, enabled=None, visible=None,
            position=position, count=count, position_scope=VISIBLE_SCOPE if position is not None else None,
            local_enabled=local_enabled)
        binding = {'scope': self.scope, 'current': self.binding, 'context_texts': self.context_texts,
                   'displayed_value': self.displayed_value, 'expanded': self.expanded,
                   'numeric_range': self.numeric_range, 'position_scope': content.position_scope}
        limits = _LIMITATIONS + (() if position is None else ('position_and_count_current_visible_only',))
        if self.numeric_range:
            limits += ('numeric_value_unit_unknown', 'increment_not_actual_key_delta')
        if self.displayed_value is not None:
            limits += ('displayed_value_not_confirmed_selection_or_persisted_setting',)
        return PreparedCurrentMenu(content, context_fingerprint, _digest(binding), self.scope,
            self.context_texts, self.displayed_value, self.expanded, self.numeric_range, limits)


def prepare_current_menu(report: dict, *, context: ProductContext,
                         expected_module_base: int, _local_fence=None) -> PreparedCurrentMenu:
    """Pure consistency projection; caller authentication/fresh fence is mandatory."""
    try:
        return _Project(report, context, expected_module_base).project(_local_fence)
    except CurrentMenuUnsupported:
        raise
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError, IndexError, RecursionError) as error:
        raise CurrentMenuUnsupported('evidence_shape_invalid') from error
