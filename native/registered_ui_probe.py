"""Addressless current UI discovery from the verified main-image scheduler.

Every invocation starts at the current process module. No historical Activity,
Resource or focus address is accepted. Registration is not actual input delivery;
all results remain research diagnostics until that separate contract is proven.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
from native.current_menu_probe import BUILD_ID, Limits, identity_key, number, require_current_state, state_key, utc
from native.module_watch import ModuleWatchReads, ModuleWatchSession
from native.ui_scheduler_discovery import read_ui_scheduler_components
from native.registered_ui import (COCKPIT_ONLY_REGISTRATION, RegisteredInputPacket,
                                  RegisteredResourceChain, cockpit_registration_only, read_registered_buttons)
from native.menu_discovery import DiscoveryPacket
from native.home_discovery import HomeDiscoveryPacket
from native.control_options_probe import ControlOptionsPacket
from native.control_options_semantics import read_focused_control, _join_checked_paths, COMBO, SLIDER
from native.control_options_dropdown import read_focused_dropdown, BUTTON_CLASS, MENU_CLASS
from native.focus_manager_current import read_focus_manager_current
from native.session_panel_semantics import SESSION_PANEL, SESSION_ROW, read_session_list
from native.session_panel_actions import INFO_BUTTON, read_session_action
from native.registered_ui_diagnostics import (
    _dialog_text_source_closure,
    _enabled_contract_source_closure,
    _group_expansion_source_closure,
    _home_select_source_closure,
    _local_input_evidence,
    _owner_diagnostic_source_closure,
    _read_owner_diagnostic,
    _read_registered_dialog_text,
    _root_metadata_source_closure,
    _training_list_impl_source_closure,
    attach_enabled_contract,
    attach_focus_input_scope,
    attach_group_expansion,
    attach_home_select_predicate,
    attach_input_method_link,
    attach_input_route_gate,
    attach_ui_enabled_research_join,
)
from native.ui_input_receiver_probe import ROOT_CLASSES

DEFAULT_LIMITS = Limits(max_requests=12000, max_seconds=20)
BACK_PANEL_CLASSES = ('components.panels::HMenuPanelThin', 'components.panels::HMenuPanel')
BACK_BUTTON_CLASS = 'components.itemRenderers::HomeButton'
BACK_SKIN_CLASS = 'frontend.skins::GlowingButtonSkin'
HOME_SELECT_INTERFACE_SELECTOR = {'name': 'handleInput', 'namespace_kind_low4': 0,
                                  'namespace_uri': 'core.focus:IFocusElement', 'storage_kind': 11}


def invalidate(result):
    for key in ('registry', 'button_groups', 'candidates', 'candidate_count',
                'world_activity_research', 'button_dispatch_research', 'dialog_text_research', 'root_metadata_research'):
        result.pop(key, None)
    result['complete'] = False
    result['state'] = 'invalidated'


def _compile_text_refresh(io, exact_read_keys, observations, packet_id):
    if not observations:
        return None
    from native.current_text_fence import compile_current_text_fence, current_text_exact_ranges
    return compile_current_text_fence(io.saved, exact_read_keys=exact_read_keys,
        late_observations=observations, baseline_packet_id=packet_id, other_exact_ranges=current_text_exact_ranges(io))


def require_main_menu_focus_agreement(named_focus, menu, artifacts):
    """Join independent current content focus to this Movie's named focus.

    Unsupported views remain unknown. Display array order is never promoted to
    logical order, and this check alone establishes no global input delivery.
    """
    state = menu.get('status')
    if state in ('supported_home', 'supported_horizontal_back', 'supported_session_list', 'supported_session_action'):
        selected = menu.get('focused_candidate')
    elif state in ('supported_help', 'supported_options'):
        matches = [value for value in artifacts.values() if isinstance(value, dict)
                   and isinstance(value.get('controls'), list)
                   and 'logical_renderer_vector' in value]
        if len(matches) != 1:
            raise ValueError('registered_ui_main_menu_current_vector_ambiguous')
        rows = matches[0]['controls']
        index = menu.get('focused_index_zero_based')
        if type(index) is not int or not 0 <= index < len(rows):
            raise ValueError('registered_ui_main_menu_current_index_invalid')
        selected = rows[index]
        if selected.get('as3') != matches[0].get('focused_leaf_candidate'):
            raise ValueError('registered_ui_main_menu_current_leaf_disagrees')
    else:
        return False
    named = named_focus.get('current_focus')
    if (not isinstance(named, dict) or not isinstance(selected, dict)
            or any(number(named[key]) != number(selected[key]) for key in ('as3', 'traits', 'display'))
            or named['class']['qualified_name'] != selected['class']['qualified_name']):
        raise ValueError('registered_ui_main_menu_named_content_focus_disagrees')
    return True


def _enabled_label_target(io, candidate):
    from native.current_enabled_contract import FULL_MENU_SCOPES
    details = candidate['details']
    scope, menu, artifacts = (details[key] for key in ('menu_state', 'menu', 'artifacts'))
    if (scope not in FULL_MENU_SCOPES or scope != menu.get('status') or
            details.get('named_and_content_focus_agree') is not True or
            not require_main_menu_focus_agreement(details['named_focus'], menu, artifacts)):
        raise ValueError('registered_ui_local_enabled_requires_supported_current_menu_focus')
    target = (menu['focused_candidate'] if scope == 'supported_home' else
              artifacts['renderer-summary.json']['controls'][menu['focused_index_zero_based']])
    if sum(row is target and field == 'label' for _, _, row, field in io.pending_late_texts) != 1:
        raise ValueError('registered_ui_local_enabled_requires_current_selected_label_read')
    return target


def read_horizontal_back(packet, chain, named):
    """Read the focused footer from the unique current panel found by Home discovery."""
    view = packet.artifacts['home-summary.json']
    root = packet.instances[number(view['root_app']['as3'])]
    panel = packet.instances[number(view['panel']['as3'])]
    panel_class = packet.class_name(panel)
    if panel_class not in BACK_PANEL_CLASSES:
        raise ValueError('registered_ui_back_panel_unsupported')
    cards = packet.reference(panel, 'menu', wanted_class='core.components::HMenu')
    card_path = packet.ascend(cards['display'], root['display'], required=panel['display'])
    card_fields = {}
    for name in ('_isFocused', '_isChildFocused'):
        value = packet.value(cards, name, 'boolean')
        if value is not False:
            raise ValueError('registered_ui_back_card_branch_has_focus')
        card_fields[name] = packet.field_result(cards, name, 'boolean', value)
    button = packet.reference(panel, 'back', expected=named, wanted_class=BACK_BUTTON_CLASS)
    if packet.value(button, '_isFocused', 'boolean') is not True:
        raise ValueError('registered_ui_back_button_focus_unverified')
    container = packet.reference(button, '_parentFocusElement', wanted_class='core.components::Container')
    logical_panel = packet.reference(container, '_parentFocusElement', expected=panel, wanted_class=panel_class)
    button_path = packet.ascend(button['display'], root['display'], required=panel['display'])
    displays = [node['address'] for node in button_path]
    if (container['display'] not in displays[1:displays.index(panel['display'])]
            or cards['display'] in displays):
        raise ValueError('registered_ui_back_button_ancestry_disagrees')

    skin = packet.reference(button, '_skin', wanted_class=BACK_SKIN_CLASS)
    packet.ascend(skin['display'], button['display'])
    label = packet.reference(skin, 'labelField', text=True)
    label_path = packet.ascend(label['display'], button['display'], required=skin['display'])
    text_path = _join_checked_paths(packet, label_path, button_path)
    result = {'status': 'supported_horizontal_back', 'kind': 'current_horizontal_panel_back_candidate',
        'build_id': BUILD_ID, 'chain': chain, 'product_eligible': False,
        'current_root_view_links_verified': True, 'root': packet.describe(root),
        'panel': packet.describe(panel), 'logical_container': packet.describe(container),
        'logical_panel': packet.describe(logical_panel),
        'panel_membership': packet.memberships[panel['display'], number(view['inner']['display'])],
        'back_binding': packet.field_result(panel, 'back', 'reference_wrapper', hex(button['as3'])),
        'menu_binding': packet.field_result(panel, 'menu', 'reference_wrapper', hex(cards['as3'])),
        'button_parent_binding': packet.field_result(button, '_parentFocusElement', 'reference_wrapper',
                                                    hex(container['as3'])),
        'container_parent_binding': packet.field_result(container, '_parentFocusElement', 'reference_wrapper',
                                                       hex(logical_panel['as3'])),
        'focused_candidate': {**packet.describe(button), 'fields': {
            '_isFocused': packet.field_result(button, '_isFocused', 'boolean', True)}},
        'card_menu': {**packet.describe(cards), 'fields': card_fields},
        'button_display_path': [hex(address) for address in displays],
        'card_display_path': [hex(node['address']) for node in card_path],
        'label_source': {'source': 'current_named_text_field_pending_late_body_read',
            'text_field': packet.describe(label),
            'named_path': [{'via': '_skin', 'instance': packet.describe(skin),
                            'native_text_instance_verified': False},
                           {'via': 'labelField', 'instance': packet.describe(label),
                            'native_text_instance_verified': True}],
            'display_path_to_root': [hex(node['address']) for node in text_path]},
        'label': None, 'label_state': 'pending_late_text'}
    packet.io.pending_late_texts.append((packet, label, result, 'label'))
    return result


def current_details(io, base, chain, root_class, *, focus_only=False, focus_path=(), focus_text=False,
                    focus_method_containers=0, focus_dropdown_abc=False, focus_stage_property=False,
                    focus_dropdown_detached=False, focus_original_selectors=(), focus_fields=(),
                    focus_named_original=False,
                    root_path=(), focus_reference_headers=(), input_listeners=False,
                    training_list_impl=False, training_provider_selection=False, _home_focused_text=False,
                    _receiver_type_fields_only=False, _session_focused_text=False,
                    _focus_type_fields_only=False, _home_no_named_focus=False, _enroll_home_rows=False):
    """Local root semantics and named focus; never chooses a global input owner."""
    packet = RegisteredInputPacket(io, base, chain, root_class, callback_symbols=True,
                                   event_listeners=input_listeners,
                                   **({'_receiver_type_fields_only': True} if _receiver_type_fields_only else {}))
    current = packet.collect(None)
    if current['chain'] != chain:
        raise ValueError('registered_ui_details_owner_changed')
    callbacks = current['callback_registry']['methods']['OnInputButton']['callbacks']
    if len(callbacks) != 1:
        raise ValueError('registered_ui_current_callback_not_unique')
    method = callbacks[0]['target']['method']
    focus = read_focus_manager_current(io.read, build_id=BUILD_ID, module_base=base,
        abc_file=number(method['abc_file']), file_owner_slot=number(method['abc_file_owner_slot']),
        method=method, root=number(chain['root']), root_owner_slot=number(chain['root_owner_slot']),
        root_class=root_class, _focus_type_fields_only=_focus_type_fields_only)
    result = {'input_route': current, 'named_focus': focus,
              'menu_state': 'unsupported_root', 'global_current_focus_verified': False}
    if focus_only:
        # A metadata diagnostic is a separate explicit mode. It never converts
        # an unsupported menu, failed focus scope, or missing value into speech.
        reference = focus.get('current_focus')
        result['menu_state'] = 'not_requested_focus_diagnostic_only'
        result['focus_metadata'] = []
        if reference or root_path:
            diagnostic = ControlOptionsPacket(io, base)
            if root_path:
                item = diagnostic.from_display(number(chain['root']), number(chain['root_owner_slot']),
                                                wanted_class=root_class)
                origin = 'current_registered_root'
            else:
                item = diagnostic.instance(number(reference['as3']), number(reference['owner_slot']),
                    expected=reference, wanted_class=reference['class']['qualified_name'])
                origin = 'current_named_focus'
            path = diagnostic.ascend(item['display'], number(chain['root']))
            result['diagnostic_origin'] = origin
            result['focus_metadata'].append({'via': origin, **diagnostic.inspect(item)})
            selected_path = root_path or focus_path
            for index, name in enumerate(selected_path):
                parent = item
                text_leaf = focus_text and index == len(selected_path) - 1
                item = diagnostic.reference(item, name, text=text_leaf)
                if name == '_skin' or text_leaf:
                    # Skin belongs to its owner; join already checked edges.
                    # Logical focus parents can live in a separate popup branch
                    # and must instead prove their own path to the same root.
                    path = _join_checked_paths(diagnostic,
                        diagnostic.ascend(item['display'], parent['display']), path)
                else:
                    path = diagnostic.ascend(item['display'], number(chain['root']))
                if text_leaf:
                    target = {'via': name, **diagnostic.describe(item), 'text': None,
                              'text_state': 'pending_late_text'}
                    result['focus_metadata'].append(target)
                    io.pending_late_texts.append((diagnostic, item, target, 'text'))
                else:
                    result['focus_metadata'].append({'via': name, **diagnostic.inspect(item)})
            if focus_fields:
                from native.current_object_fields import read_current_object_fields
                result['focus_fields'] = read_current_object_fields(diagnostic, item, focus_fields)
            if focus_reference_headers:
                from native.current_object_reference_headers import read_current_object_reference_headers
                previous_phase = io.phase
                try:
                    io.phase = 'current_reference_header_diagnostic'
                    result['focus_reference_headers'] = read_current_object_reference_headers(
                        diagnostic, item, focus_reference_headers)
                finally:
                    io.phase = previous_phase
            if focus_named_original:
                from native.current_named_original_method import read_current_named_original_method
                previous_phase = io.phase
                try:
                    io.phase = 'current_named_original_method'
                    result['focus_original_methods'] = read_current_named_original_method(io,
                        build_id=BUILD_ID, module_base=base, item=item,
                        expected_class=diagnostic.class_name(item), selector=focus_original_selectors[0])
                finally:
                    io.phase = previous_phase
            if focus_method_containers:
                from native.current_object_methods import read_current_object_methods
                result['focus_object_methods'] = read_current_object_methods(io.read,
                    build_id=BUILD_ID, module_base=base, item=item,
                    expected_class=diagnostic.class_name(item),
                    method_container_count=focus_method_containers)
                if focus_dropdown_abc:
                    from native.dropdown_original_abc import read_dropdown_original_abc
                    result['focus_dropdown_abc'] = read_dropdown_original_abc(io.read,
                        build_id=BUILD_ID, module_base=base, metadata=result['focus_object_methods'])
                if focus_original_selectors:
                    from native.current_object_original_abc import read_current_object_original_abc
                    result['focus_original_methods'] = read_current_object_original_abc(io.read,
                        build_id=BUILD_ID, module_base=base, metadata=result['focus_object_methods'],
                        selectors=focus_original_selectors)
            if focus_stage_property:
                from native.current_stage_property import read_current_stage_property
                result['focus_stage_property'] = read_current_stage_property(io,
                    build_id=BUILD_ID, module_base=base, item=item, chain=chain)
            if focus_dropdown_detached:
                from native.dropdown_detached_diagnostic import read_dropdown_detached_diagnostic
                current_menu=diagnostic.reference(item,'_vMenu',wanted_class=MENU_CLASS)
                result['focus_dropdown_detached']=read_dropdown_detached_diagnostic(io,
                    build_id=BUILD_ID,module_base=base,chain=chain,skin=item,menu=current_menu)
        elif (focus_path or focus_method_containers or focus_named_original or focus_stage_property or focus_dropdown_detached
              or focus_fields or focus_reference_headers):
            raise ValueError('registered_ui_focus_path_without_current_reference')
        return result
    if root_class == 'OptionScreen2App':
        options_packet = ControlOptionsPacket(io, base)
        named = focus.get('current_focus')
        if named and named['class']['qualified_name'] == 'core.components::Button':
            from native.settings_dialog_semantics import read_settings_dialog, validate_settings_dialog_text
            dialog, pending = read_settings_dialog(options_packet, chain, named)
            io.pending_late_texts.extend(pending)
            io.pending_text_validators.append(lambda: validate_settings_dialog_text(dialog))
            result.update(menu_state='local_settings_dialog', menu=dialog)
            return result
        if named and named['class']['qualified_name'] == BUTTON_CLASS:
            current_leaf = options_packet.instance(number(named['as3']), number(named['owner_slot']),
                expected=named, wanted_class=BUTTON_CLASS)
            logical_parent = options_packet.reference(current_leaf, '_parentFocusElement')
            if options_packet.class_name(logical_parent) == MENU_CLASS:
                menu = read_focused_dropdown(options_packet, chain, named, defer_displayed_value=True)
                from native.dropdown_expansion import read_dropdown_expansion
                predicate = read_dropdown_expansion(io, build_id=BUILD_ID, module_base=base, chain=chain,
                    skin=options_packet.instances[number(menu['combo_skin']['as3'])],
                    menu=options_packet.instances[number(menu['menu']['as3'])])
                if (predicate.get('expanded') is not True or
                        predicate.get('expanded_semantics_verified') is not True):
                    raise ValueError('registered_ui_dropdown_open_condition_unverified')
                menu.update(expanded=True, expanded_state='observed_open_condition_pending_packet_end',
                            expanded_evidence=predicate)
                text_item = options_packet.instances[number(menu['displayed_value_source']['text_field']['as3'])]
                io.pending_late_texts.append((options_packet, text_item, menu, 'displayed_value'))
                result.update(menu_state='local_settings_choice_list', menu=menu)
                return result
        options = options_packet.collect_current_chain(chain, ['content'], follow_focus=True)
        options['focused_summary'] = read_focused_control(options_packet, options)
        named, leaf = focus.get('current_focus'), options.get('focused_leaf_candidate')
        if not named or not leaf or any(number(named[key]) != number(leaf[key]) for key in ('as3', 'traits', 'display')):
            raise ValueError('registered_ui_options_named_content_focus_disagrees')
        if named['class']['qualified_name'] != leaf['class']['qualified_name']:
            raise ValueError('registered_ui_options_focus_class_disagrees')
        if leaf['class']['qualified_name'] == COMBO:
            # A focused closed choice is a distinct supported route. Never use
            # an open-reader exception or missing popup as evidence of closure.
            from native.dropdown_closed_state import read_closed_dropdown
            choice = options_packet.instances[number(leaf['as3'])]
            skin = options_packet.reference(choice, '_skin',
                wanted_class='frontend.skins::OptionComboBoxSkin')
            owned_menu = options_packet.reference(skin, '_vMenu', wanted_class=MENU_CLASS)
            predicate = read_closed_dropdown(io, build_id=BUILD_ID, module_base=base,
                chain=chain, skin=skin, menu=owned_menu)
            if (predicate.get('expanded') is not False or
                    predicate.get('expanded_semantics_verified') is not True):
                raise ValueError('registered_ui_dropdown_closed_condition_unverified')
            options['focused_summary'].update(expanded=False,
                expanded_state='observed_closed_condition_pending_packet_end',
                expanded_evidence=predicate)
        elif leaf['class']['qualified_name'] == SLIDER:
            from native.slider_value_semantics import read_slider_value_semantics
            slider = options_packet.instances[number(leaf['as3'])]
            previous_phase = io.phase
            try:
                io.phase = 'slider_value_semantics'
                value = read_slider_value_semantics(options_packet, chain, slider)
            finally:
                io.phase = previous_phase
            if (value.get('supported_getter_field_representation_verified') is not True or
                    value.get('all_helper_callback_dependencies_rechecked') is not True or
                    value.get('state') != 'pending_caller_packet_validation'):
                raise ValueError('registered_ui_slider_value_unverified')
            options['focused_summary'].update(value=value['values']['current_value'],
                value_state='observed_numeric_getter_pending_packet_end',
                numeric_range=value['values'], value_unit=None, value_evidence=value)
        result.update(menu_state='local_settings_focus', menu=options,
                      named_and_content_focus_agree=True)
    elif root_class == 'MainMenuApp':
        menu_packet = HomeDiscoveryPacket(io, base)
        home_slot_options = {}
        if (_home_no_named_focus and focus['state'] == 'current_focus_null'
                and focus['current_focus'] is None and focus['all_dependencies_rechecked'] is True
                and focus['reference']['raw_hex'] == '0000000000000000'):
            home_slot_options['_allow_inactive_navigation'] = True
        if _home_focused_text:
            # Preserve the original read footprint over each root method-name counter,
            # including a StringNode shared with a data-slot name.
            root_methods = current['root_methods']['catalog']['containers']
            full_nodes = frozenset(number(row['name_node']) for group in root_methods for row in group['slots']
                                   if row['storage_kind'] == 11) - {0}
            home_slot_options['_slot_name_full_header_nodes'] = full_nodes
        if _enroll_home_rows:
            home_slot_options['_enroll_label_fields'] = True
        menu = menu_packet.collect_current_chain(chain, defer_text=True, focused_text_only=_home_focused_text,
                                                 **home_slot_options)
        if menu['status'] == 'unsupported_view':
            named = focus.get('current_focus')
            panel_class = menu.get('view_class')
            focus_class = named['class']['qualified_name'] if named else None
            if panel_class in BACK_PANEL_CLASSES and focus_class == BACK_BUTTON_CLASS:
                menu = read_horizontal_back(menu_packet, chain, named)
            elif panel_class == SESSION_PANEL and focus_class == SESSION_ROW:
                menu = read_session_list(menu_packet, chain, named,
                                         **({'training_list_impl': True} if training_list_impl else {}),
                                         **({'training_provider_selection': True} if training_provider_selection else {}),
                                         **({'_focused_text_only': True} if _session_focused_text else {}))
            elif panel_class == SESSION_PANEL and focus_class in (INFO_BUTTON, BACK_BUTTON_CLASS):
                menu = read_session_action(menu_packet, chain, named)
            else:
                menu_packet = DiscoveryPacket(io, base)
                menu = menu_packet.collect_current_chain(chain, defer_text=True)
        result.update(menu_state=menu['status'], menu=menu, artifacts=menu_packet.artifacts)
        result['named_and_content_focus_agree'] = require_main_menu_focus_agreement(
            focus, menu, menu_packet.artifacts)
    return result


def probe_registered_ui(session, *, game, session_id, details=False,
                        focus_only=False, focus_path=(), focus_text=False,
                        focus_method_containers=0,
                        focus_dropdown_abc=False,
                        focus_stage_property=False,
                        focus_dropdown_detached=False,
                        focus_original_selectors=(),
                        focus_named_original=False,
                        focus_fields=(),
                        root_path=(), focus_reference_headers=(),
                        focus_input_scope=False,
                        input_method_link=False,
                        home_select_predicate=False,
                        select_endpoint=False,
                        enabled_contract=False, enabled_state_signal=False, enabled_local_value=False,
                        ui_enabled_research=False,
                        activity_owners=False, group_expansion=False,
                        world_activity=False, button_dispatch=False, dialog_text=False,
                        training_list_impl=False, training_provider_selection=False,
                        root_metadata=False, root_metadata_path=(), root_metadata_text=False,
                        root_metadata_string_field=None, root_metadata_children_text=False,
                        read_fence_sink=None,
                        _current_projection_cold_sink=None,
                        _current_local_enabled=False, _current_group_expansion=False, _receiver_home_generation=False,
                        _current_home_focused_text=False, _current_session_focused_text=False,
                        _current_receiver_type_fields_only=False, _current_focus_type_fields_only=False,
                        _current_home_no_named_focus=False, _current_home_row_enrollment=False,
                        _start_current_menu_final_recheck=None, _current_checkpoint=None,
                        _current_ui_snapshot=False,
                        emit=lambda item: None, limits=DEFAULT_LIMITS):
    limits.validate()
    if type(_current_ui_snapshot) is not bool or (_current_ui_snapshot and not callable(read_fence_sink)):
        raise ValueError('registered_ui_private_snapshot_options_invalid')
    if (type(_current_home_row_enrollment) is not bool or _current_home_row_enrollment
            and (not _current_home_focused_text or not _current_local_enabled
                 or not callable(_current_projection_cold_sink))):
        raise ValueError('registered_ui_private_home_row_enrollment_options_invalid')
    if _start_current_menu_final_recheck is not None and (
            not callable(_start_current_menu_final_recheck) or not _current_home_focused_text
            or not _current_local_enabled or not callable(_current_projection_cold_sink)):
        raise ValueError('registered_ui_private_menu_final_recheck_options_invalid')
    if _current_checkpoint is not None and (
            not callable(_current_checkpoint) or not callable(_current_projection_cold_sink)):
        raise ValueError('registered_ui_private_checkpoint_invalid')
    check_current = _current_checkpoint or (lambda: None)
    if (type(_current_home_no_named_focus) is not bool or _current_home_no_named_focus and
            (_current_home_focused_text is not True or not callable(_current_projection_cold_sink))):
        raise ValueError('registered_ui_private_home_no_named_focus_options_invalid')
    if (type(_current_home_focused_text) is not bool or _current_home_focused_text and
            (details is not True or focus_only or focus_input_scope is not True or not callable(read_fence_sink))):
        raise ValueError('registered_ui_private_home_focused_text_options_invalid')
    if (type(_current_session_focused_text) is not bool or _current_session_focused_text and
            (details is not True or focus_only or focus_input_scope is not True or not callable(read_fence_sink)
             or not callable(_current_projection_cold_sink) or training_list_impl or training_provider_selection)):
        raise ValueError('registered_ui_private_session_focused_text_options_invalid')
    if (type(_current_focus_type_fields_only) is not bool or _current_focus_type_fields_only and
            (details is not True or focus_only or focus_input_scope is not True or not callable(read_fence_sink)
             or not callable(_current_projection_cold_sink) or _receiver_home_generation
             or training_list_impl or training_provider_selection)):
        raise ValueError('registered_ui_private_focus_type_options_invalid')
    if (type(_current_receiver_type_fields_only) is not bool or _current_receiver_type_fields_only and
            (details is not True or focus_only or focus_input_scope is not True or not callable(read_fence_sink)
             or _receiver_home_generation or training_list_impl or training_provider_selection)):
        raise ValueError('registered_ui_private_receiver_type_options_invalid')
    if (type(_receiver_home_generation) is not bool or _receiver_home_generation and
            (details is not True or focus_only or not focus_input_scope or not callable(read_fence_sink)
             or enabled_contract or activity_owners or group_expansion or ui_enabled_research
             or training_list_impl or training_provider_selection or world_activity or button_dispatch
             or dialog_text or root_metadata)):
        raise ValueError('registered_ui_private_receiver_home_generation_options_invalid')
    if (type(ui_enabled_research) is not bool or ui_enabled_research and
            (details is not True or focus_only is not True or focus_input_scope is not True or
             focus_named_original is not True or input_method_link is not True or
             home_select_predicate is not True or enabled_contract is not True or
             enabled_state_signal is not True or enabled_local_value is not True or
             select_endpoint is not False or read_fence_sink is not None or
             _current_projection_cold_sink is not None or _current_local_enabled or _current_group_expansion)):
        raise ValueError('registered_ui_enabled_join_options_invalid')
    if (type(training_provider_selection) is not bool or
            training_provider_selection and training_list_impl is not True):
        raise ValueError('registered_ui_training_provider_selection_options_invalid')
    if (type(training_list_impl) is not bool or training_list_impl and
            (details is not True or focus_input_scope is not True or any((
                focus_only, focus_path, focus_text, focus_method_containers, focus_dropdown_abc,
                focus_stage_property, focus_dropdown_detached, focus_original_selectors, focus_named_original,
                focus_fields, root_path, focus_reference_headers, input_method_link, home_select_predicate,
                select_endpoint, enabled_contract, enabled_state_signal, enabled_local_value, activity_owners,
                group_expansion, world_activity, button_dispatch, dialog_text, read_fence_sink is not None,
                _current_projection_cold_sink is not None, _current_local_enabled, _current_group_expansion)))):
        raise ValueError('registered_ui_training_list_impl_options_invalid')
    if (type(root_metadata) is not bool or type(root_metadata_text) is not bool or
            type(root_metadata_children_text) is not bool or
            (root_metadata_children_text and (not root_metadata or root_metadata_text or
             root_metadata_string_field is not None or type(root_metadata_path) not in (tuple, list) or
             tuple(root_metadata_path) != ('tfContainer',))) or
            (root_metadata_string_field is not None and
             (type(root_metadata_string_field) is not str or
              not 1 <= len(root_metadata_string_field) <= 256 or '\0' in root_metadata_string_field or
              not root_metadata or root_metadata_text)) or
            type(root_metadata_path) not in (tuple, list) or len(root_metadata_path) > 8 or
            any(type(name) is not str or not 1 <= len(name) <= 256 or '\0' in name for name in root_metadata_path) or
            (root_metadata_text and not root_metadata_path) or
            ((root_metadata_path or root_metadata_text) and not root_metadata) or
            (root_metadata and training_list_impl)):
        raise ValueError('registered_ui_root_metadata_options_invalid')
    research_modes = world_activity, button_dispatch, dialog_text, root_metadata
    if (any(type(mode) is not bool for mode in research_modes) or
            any(research_modes) and any((
                sum(research_modes) > 1, details, focus_only, focus_path, focus_text,
                focus_method_containers, focus_dropdown_abc, focus_stage_property,
                focus_dropdown_detached, focus_original_selectors, focus_named_original,
                focus_fields, root_path, focus_reference_headers, focus_input_scope, input_method_link,
                home_select_predicate, select_endpoint, enabled_contract, enabled_state_signal,
                enabled_local_value, activity_owners, group_expansion, read_fence_sink is not None,
                _current_projection_cold_sink is not None, _current_local_enabled, _current_group_expansion))):
        raise ValueError('registered_ui_owner_diagnostic_options_invalid')
    if (type(group_expansion) is not bool or group_expansion and
            (details is not True or any((focus_only, focus_input_scope, activity_owners, enabled_contract,
                home_select_predicate, read_fence_sink is not None, _current_projection_cold_sink is not None)))):
        raise ValueError('registered_ui_group_expansion_options_invalid')
    if (type(_current_group_expansion) is not bool or _current_group_expansion and
            (details is not True or focus_only or not callable(read_fence_sink) or
             group_expansion or enabled_contract or activity_owners)):
        raise ValueError('registered_ui_private_group_expansion_options_invalid')
    if type(enabled_state_signal) is not bool or enabled_state_signal and enabled_contract is not True:
        raise ValueError('registered_ui_enabled_state_signal_options_invalid')
    if type(enabled_local_value) is not bool or enabled_local_value and enabled_contract is not True:
        raise ValueError('registered_ui_local_enabled_options_invalid')
    if (type(enabled_contract) is not bool or enabled_contract and
            (not details or not focus_input_scope or
             not focus_only and (not enabled_local_value or enabled_state_signal) or
             any((focus_path, root_path, focus_text, focus_method_containers, focus_dropdown_abc,
                  focus_stage_property, focus_dropdown_detached,
                  bool(focus_original_selectors) and not ui_enabled_research,
                  focus_named_original and not ui_enabled_research,
                  focus_fields, focus_reference_headers, input_method_link and not ui_enabled_research,
                  home_select_predicate and not ui_enabled_research, select_endpoint,
                  activity_owners, read_fence_sink is not None, _current_projection_cold_sink is not None)))):
        raise ValueError('registered_ui_enabled_contract_options_invalid')
    if (type(_current_local_enabled) is not bool or _current_local_enabled and
            (not details or focus_only or not focus_input_scope or not callable(read_fence_sink)
             or enabled_contract)):
        raise ValueError('registered_ui_private_local_enabled_options_invalid')
    if (_current_projection_cold_sink is not None and
            (not callable(_current_projection_cold_sink) or not callable(read_fence_sink)
             or not details or not focus_input_scope or focus_only)):
        raise ValueError('registered_ui_private_projection_sink_invalid')
    if (limits.max_requests > 12000 or limits.max_seconds > 20 or type(details) is not bool or
            type(focus_input_scope) is not bool or focus_input_scope and not details or
            type(activity_owners) is not bool or activity_owners and read_fence_sink is not None or
            type(input_method_link) is not bool or input_method_link and
            (not focus_input_scope or not focus_named_original or focus_path or root_path or
             read_fence_sink is not None) or
            type(select_endpoint) is not bool or select_endpoint and not home_select_predicate or
            type(home_select_predicate) is not bool or home_select_predicate and
            (not details or not focus_only or not focus_input_scope or not focus_named_original
             or not input_method_link or focus_path or root_path or read_fence_sink is not None) or
            not isinstance(focus_original_selectors, (tuple, list)) or
            type(focus_named_original) is not bool or
            focus_named_original and (not focus_only or focus_text or focus_method_containers or
                                      len(focus_original_selectors) != 1 or read_fence_sink is not None) or
            read_fence_sink is not None and not callable(read_fence_sink) or
            type(focus_only) is not bool or focus_only and not details or
            type(focus_text) is not bool or focus_text and (not focus_only or not (focus_path or root_path)) or
            type(focus_method_containers) is not int or not 0 <= focus_method_containers <= 4 or
            focus_method_containers and (not focus_only or focus_text) or
            type(focus_dropdown_abc) is not bool or focus_dropdown_abc and not focus_method_containers or
            type(focus_stage_property) is not bool or focus_stage_property and (not focus_only or focus_text) or
            type(focus_dropdown_detached) is not bool or focus_dropdown_detached and (not focus_only or focus_text) or
            focus_original_selectors and (not focus_only or focus_text or
                                           not (focus_method_containers or focus_named_original)) or
            not isinstance(focus_fields, (tuple, list)) or len(focus_fields) > 12 or
            focus_fields and (not focus_only or focus_text) or
            any(not isinstance(name, str) or not 1 <= len(name) <= 256 or '\0' in name for name in focus_fields) or
            len(set(focus_fields)) != len(focus_fields) or
            not isinstance(focus_reference_headers, (tuple, list)) or len(focus_reference_headers) > 4 or
            focus_reference_headers and (not focus_only or focus_text) or
            any(not isinstance(name, str) or not 1 <= len(name) <= 256 or '\0' in name for name in focus_reference_headers) or
            len(set(focus_reference_headers)) != len(focus_reference_headers) or
            not isinstance(root_path, (tuple, list)) or len(root_path) > 8 or
            any(not isinstance(name, str) or not 1 <= len(name) <= 128 or '\0' in name for name in root_path) or
            root_path and (not focus_only or focus_path) or
            not isinstance(focus_path, (tuple, list)) or len(focus_path) > 8 or
            any(not isinstance(name, str) or not name or len(name) > 128 for name in focus_path) or
            focus_path and not focus_only or
            limits.max_nodes > 192 or limits.max_children > 256 or limits.max_depth > 32):
        raise ValueError('registered_ui_probe_limits_invalid')
    if focus_original_selectors:
        from native.current_object_original_abc import _selectors
        focus_original_selectors = _selectors(focus_original_selectors)
    if home_select_predicate and focus_original_selectors != [HOME_SELECT_INTERFACE_SELECTOR]:
        raise ValueError('registered_ui_home_select_exact_interface_selector_required')
    result = {'schema': 1, 'kind': 'addressless_registered_ui_research', 'build_id': BUILD_ID,
        'game': game, 'session_id': session_id, 'complete': False, 'details_requested': details,
        'manual_address_input': False, 'product_eligible': False,
        'active_input_owner_verified': False, 'input_delivery_verified': False,
        'modal_order_verified': False, 'global_uniqueness_verified': False,
        'atomic_snapshot': False, 'aba_excluded': False, 'object_lifetime': 'unproven',
        'generation': None, 'started_at': utc()}
    exact_read_keys, late_observations = set(), []
    local_proofs = []
    local_label_target = None

    def record_read(row):
        # First uses during discovery are logged. Cache hits can only reuse
        # those same keys, and every final owner-chain read is uncached.
        if (row['event'] == 'completed' and row['kind'] == 'read'
                and row['phase'] not in {'late_text_collection', 'late_text_recheck', 'snapshot_end_recheck'}):
            exact_read_keys.add(tuple(row['request']))
        emit(row)

    io = ModuleWatchReads(session, limits, record_read if read_fence_sink is not None else emit)
    io.pending_late_texts = []
    io.pending_text_validators = []
    try:
        if identity_key(session.game) != identity_key(game) or session.build_id != BUILD_ID:
            raise ValueError('registered_ui_probe_identity_mismatch')
        result['module_base'] = hex(session.module_base)
        result['packet_start'] = session.begin(limits.max_requests, math.ceil(limits.max_seconds * 1000))
        io.phase = 'registry_collection'  # Registry helper rechecks must be uncached.
        registry = read_ui_scheduler_components(io.read, io.module_read, build_id=BUILD_ID,
            module_base=session.module_base)
        check_current()
        io.phase = 'discovery'
        groups, candidates, resources_seen = [], [], set()
        chain_packet = RegisteredResourceChain(io, session.module_base, [])
        graph = DiscoveryPacket(io, session.module_base)
        for component in registry['components']:
            group = read_registered_buttons(io, session.module_base, component)
            groups.append(group)
            if not group['settled']:
                raise ValueError('registered_ui_button_group_not_settled')
            for row in group['resources']:
                resource = number(row['resource'])
                if resource in resources_seen:
                    raise ValueError('registered_ui_resource_duplicated_across_groups')
                resources_seen.add(resource)
                if not row['target_mask_set'] or not row['passes_resource_dispatch_gate']:
                    continue
                if len(candidates) >= 8:
                    raise ValueError('registered_ui_target_resource_limit')
                # The node's real Resource pointer owns the initial traversal.
                chain = chain_packet.chain(resource, number(row['node']) + 16, number(group['manager']))
                root = graph.from_display(number(chain['root']), number(chain['root_owner_slot']))
                root_class = graph.class_name(root)
                candidate = {'chain': chain, 'root': graph.describe(root), 'root_class': root_class,
                    'target_mask_and_gate_pass': True, 'product_eligible': False,
                    'state': 'registered_resource_root'}
                if activity_owners:
                    # Only this packet's actual settled, dispatch-gated group row
                    # supplies the anchor. The helper cannot certify an external
                    # or saved chain's registration provenance by itself.
                    from native.current_activity_owners import read_current_activity_owners
                    previous_phase = io.phase
                    try:
                        io.phase = 'current_activity_owners'
                        candidate['activity_owners'] = read_current_activity_owners(io,
                            build_id=BUILD_ID, module_base=session.module_base, chain=chain)
                    finally:
                        io.phase = previous_phase
                if details and root_class in ROOT_CLASSES.values():
                    check_current()
                    receiver_options = ({'_receiver_type_fields_only': True}
                                        if _current_receiver_type_fields_only and root_class == 'MainMenuApp' else {})
                    descriptor_options = ({'_focus_type_fields_only': True}
                                          if _current_focus_type_fields_only and root_class == 'MainMenuApp' else {})
                    candidate['details'] = current_details(io, session.module_base, chain, root_class,
                        focus_only=focus_only, focus_path=focus_path, focus_text=focus_text,
                        focus_method_containers=focus_method_containers, focus_dropdown_abc=focus_dropdown_abc,
                        focus_stage_property=focus_stage_property, focus_dropdown_detached=focus_dropdown_detached,
                        focus_original_selectors=focus_original_selectors, focus_fields=focus_fields,
                        focus_named_original=focus_named_original,
                        root_path=root_path, focus_reference_headers=focus_reference_headers,
                        input_listeners=focus_input_scope,
                        **({'training_list_impl': True} if training_list_impl else {}),
                        **({'training_provider_selection': True} if training_provider_selection else {}),
                        **({'_home_focused_text': True} if _current_home_focused_text else {}),
                        **({'_enroll_home_rows': True} if _current_home_row_enrollment else {}),
                        **({'_session_focused_text': True} if _current_session_focused_text else {}),
                        **({'_home_no_named_focus': True} if _current_home_no_named_focus and root_class == 'MainMenuApp'
                           else {}),
                        **receiver_options, **descriptor_options)
                    if focus_input_scope and not (_current_home_no_named_focus and
                                                  candidate['details'].get('menu_state') == 'home_no_named_focus'):
                        check_current()
                        attach_focus_input_scope(io, session.module_base, candidate['details'], **descriptor_options)
                        check_current()
                        attach_input_route_gate(io, session.module_base, candidate['details'],
                            **receiver_options, **descriptor_options)
                    if input_method_link:
                        attach_input_method_link(io, candidate)
                    if home_select_predicate:
                        if select_endpoint:
                            attach_home_select_predicate(io, candidate, include_select_endpoint=True)
                        else:
                            attach_home_select_predicate(io, candidate)
                elif details:
                    candidate['state'] = 'unsupported_root_class'
                candidates.append(candidate)
        training_observation = None
        if training_list_impl:
            if len(candidates) != 1:
                raise ValueError('registered_ui_training_list_impl_candidate_not_unique')
            details = candidates[0].get('details', {})
            training_observation = details.get('menu', {}).get('training_list_impl_research')
            if (details.get('menu_state') != 'supported_session_list' or
                    type(training_observation) is not dict or
                    training_observation.get('kind') != 'current_training_list_impl_research' or
                    training_observation.get('product_eligible') is not False or
                    training_observation.get('native_end_verified') is not False or
                    training_observation.get('all_dependencies_rechecked') is not True):
                raise ValueError('registered_ui_training_list_impl_current_scope_unsupported')
        if _current_local_enabled:
            from native.current_enabled_contract import PLAIN_MENU_SCOPES
            if len(candidates) == 1 and candidates[0].get('details', {}).get('menu_state') in PLAIN_MENU_SCOPES:
                local_label_target = _enabled_label_target(io, candidates[0])
                attach_enabled_contract(io, candidates[0], local_value=True, full_menu=True,
                                        _local_proof_sink=local_proofs.append)
                if len(local_proofs) != 1:
                    raise ValueError('registered_ui_local_enabled_private_proof_missing')
                if (_current_home_row_enrollment
                        and candidates[0]['details']['menu_state'] == 'supported_home'):
                    from native.current_home_fast_enabled import collect_home_enabled
                    io.home_row_enrollment_attempted = True
                    collect_home_enabled(io, candidates[0])
        elif enabled_contract:
            if len(candidates) != 1 or 'details' not in candidates[0]:
                raise ValueError('registered_ui_enabled_contract_requires_one_registered_focus')
            enabled_options = {}
            if enabled_state_signal:
                enabled_options['state_signal'] = True
            if enabled_local_value:
                enabled_options['local_value'] = True
            if not focus_only:
                local_label_target = _enabled_label_target(io, candidates[0])
                enabled_options['full_menu'] = True
            attach_enabled_contract(io, candidates[0], **enabled_options)
            if ui_enabled_research:
                attach_ui_enabled_research_join(io, candidates[0])
        group_proofs = []
        if group_expansion:
            if len(candidates) != 1 or 'details' not in candidates[0]:
                raise ValueError('registered_ui_group_expansion_requires_one_registered_focus')
            attach_group_expansion(io, candidates[0])
        elif _current_group_expansion and len(candidates) == 1:
            current = candidates[0].get('details', {})
            if (current.get('menu_state') == 'local_settings_focus' and
                    current['menu']['focused_summary']['role_candidate'] == 'group'):
                from native.current_group_expansion import NamespaceSetNotMaterialized
                try:
                    attach_group_expansion(io, candidates[0], _model_proof_sink=group_proofs.append)
                except NamespaceSetNotMaterialized:
                    # Only this unavailable optional proof stays unknown; the outer
                    # read recheck and native packet end remain mandatory.
                    if group_proofs:
                        raise ValueError('registered_ui_private_group_expansion_proof_unexpected')
                else:
                    if len(group_proofs) != 1:
                        raise ValueError('registered_ui_private_group_expansion_proof_missing')
        diagnostic = (_read_owner_diagnostic(io, world=world_activity, candidates=candidates)
                      if world_activity or button_dispatch else None)
        if dialog_text:
            diagnostic = _read_registered_dialog_text(io, candidates)
        if root_metadata:
            from native.current_registered_root_metadata import read_current_root_metadata
            root_options = {'path': root_metadata_path, 'text': root_metadata_text}
            if root_metadata_string_field is not None:
                root_options['string_field'] = root_metadata_string_field
            if root_metadata_children_text:
                root_options['children_text'] = True
            diagnostic = ('root_metadata_research', read_current_root_metadata(io, candidates, **root_options))
        receiver_generation_enrolled = False
        if _receiver_home_generation and len(candidates) == 1:
            from native.current_receiver_generation_fence import enroll_receiver_generation
            receiver_generation_enrolled = enroll_receiver_generation(io, candidates[0])
        check_current()
        if _start_current_menu_final_recheck is not None and len(candidates) == 1:
            _start_current_menu_final_recheck(candidates[0].get('details', {}).get('menu_state'))
        snapshot_scope = len(candidates) == 1 and candidates[0].get('details', {}).get('menu_state') in (
            'supported_home', 'supported_help', 'local_settings_focus', 'local_settings_choice_list')
        if _current_ui_snapshot and snapshot_scope:
            io.recheck(_registered_ui_scheduler=True, _owned_snapshot=True)
        else:
            io.recheck(_registered_ui_scheduler=read_fence_sink is not None)
        check_current()
        from native.late_text_probe import read_late_text_batch
        text_options = {'allow_prefix': True} if root_metadata_children_text else {}
        observed_texts = read_late_text_batch(
            [(packet, item) for packet, item, _target, _field in io.pending_late_texts], io=io, **text_options)
        if len(observed_texts) != len(io.pending_late_texts):
            raise ValueError('registered_ui_late_text_batch_incomplete')
        for (_packet, _item, target, field), observed in zip(io.pending_late_texts, observed_texts):
            if observed.get('dependency_rechecks_complete') is not True:
                raise ValueError('registered_ui_late_text_recheck_incomplete')
            target[field] = observed['text']
            target[field + '_state'] = 'observed_text_pending_native_end'
            target[field + '_late_observation'] = observed
            late_observations.append(observed)
        for validate in io.pending_text_validators:
            validate()
        check_current()
        if local_label_target is not None:
            label = local_label_target.get('label')
            if (type(label) is not str or not label or '\0' in label or
                    local_label_target.get('label_state') != 'observed_text_pending_native_end'):
                raise ValueError('registered_ui_local_enabled_current_label_unverified')
        io.phase = 'final_owner_chain'
        for candidate in candidates:
            chain = candidate['chain']
            if chain_packet.chain(number(chain['resource']), number(chain['resource_owner_slot']),
                                  number(chain['manager'])) != chain:
                raise ValueError('registered_ui_chain_changed_at_end')
        result['packet_end'] = session.end()
        if (result['packet_end'].get('validated') is not True or
                result['packet_end'].get('pending') is not False or
                time.monotonic() - io.started >= limits.max_seconds):
            raise ValueError('registered_ui_native_end_unvalidated_or_late')
        home_without_focus = [candidate['details']['menu'] for candidate in candidates
                              if _current_home_no_named_focus and
                              candidate.get('details', {}).get('menu_state') == 'home_no_named_focus']
        if home_without_focus:
            start_id = result['packet_start'].get('packet_id')
            end = result['packet_end']
            if (type(start_id) is not int or start_id <= 0 or type(end.get('packet_id')) is not int or
                    end['packet_id'] != start_id or session.packet_id is not None or
                    type(end.get('commands')) is not int or end['commands'] != io.count or
                    end.get('identity_and_file_verified_at_end') is not True or
                    end.get('mapping_validation') != 'packet_observed_pages_initial_ranges_and_end_v3'):
                raise ValueError('registered_ui_home_no_named_focus_native_end_changed')
            for menu in home_without_focus:
                menu['native_end_verified'] = True
        if local_label_target is not None:
            start_id, end_id = (result[phase].get('packet_id') for phase in ('packet_start', 'packet_end'))
            if (type(start_id) is not int or start_id <= 0 or
                    type(end_id) is not int or end_id != start_id or session.packet_id is not None):
                raise ValueError('registered_ui_local_enabled_native_packet_changed')
        if diagnostic is not None:
            start_id = result['packet_start'].get('packet_id')
            end = result['packet_end']
            if (type(start_id) is not int or start_id <= 0 or type(end.get('packet_id')) is not int or
                    start_id != end['packet_id'] or diagnostic[1]['native_packet_id'] != start_id or
                    session.packet_id is not None or type(end.get('commands')) is not int or
                    end['commands'] != io.count or end.get('identity_and_file_verified_at_end') is not True or
                    end.get('mapping_validation') != 'packet_observed_pages_initial_ranges_and_end_v3'):
                raise ValueError('registered_ui_owner_diagnostic_native_end_changed')
            key, observation = diagnostic
            if dialog_text or root_metadata:
                observation['native_end_verified'] = True
            result[key] = observation
        if ui_enabled_research:
            start_id = result['packet_start'].get('packet_id')
            end = result['packet_end']
            joint = candidates[0]['details']['ui_enabled_research']
            if (type(start_id) is not int or start_id <= 0 or type(end.get('packet_id')) is not int or
                    end['packet_id'] != start_id or joint['native_packet_id'] != start_id or
                    session.packet_id is not None or type(end.get('commands')) is not int or
                    end['commands'] != io.count or end.get('identity_and_file_verified_at_end') is not True or
                    end.get('mapping_validation') != 'packet_observed_pages_initial_ranges_and_end_v3'):
                raise ValueError('registered_ui_enabled_join_native_end_changed')
            joint['native_end_verified'] = True
        if training_observation is not None:
            start_id = result['packet_start'].get('packet_id')
            end = result['packet_end']
            if (type(start_id) is not int or start_id <= 0 or type(end.get('packet_id')) is not int or
                    type(training_observation.get('native_packet_id')) is not int or
                    end['packet_id'] != start_id or training_observation['native_packet_id'] != start_id or
                    session.packet_id is not None or type(end.get('commands')) is not int or
                    end['commands'] != io.count or end.get('identity_and_file_verified_at_end') is not True or
                    end.get('mapping_validation') != 'packet_observed_pages_initial_ranges_and_end_v3'):
                raise ValueError('registered_ui_training_list_impl_native_end_changed')
            training_observation['native_end_verified'] = True
        result_state = 'registered_target_roots_observed'
        if not candidates:
            result_state = 'no_registered_target_root'
        elif len(candidates) == 1 and home_without_focus:
            result_state = 'registered_home_no_named_focus'
        result.update(complete=True, registry=registry, button_groups=groups, candidates=candidates,
            candidate_count=len(candidates), state=result_state)
        # These roots lack a supported menu surface. Discovery above already
        # rechecked each current Resource owner and finished the native packet.
        if read_fence_sink is not None and cockpit_registration_only(result):
            result['state'] = COCKPIT_ONLY_REGISTRATION
        if io.registry_reader_count_changes:
            result['registry_fast_reader_count_changes_at_end'] = io.registry_reader_count_changes
        if io.snapshot_read_counts is not None:
            result['ui_snapshot_end_heap_reads'] = io.snapshot_read_counts
    except Exception as error:
        invalidate(result)
        result['error'] = {'type': type(error).__name__, 'message': str(error)}
        if getattr(io, 'home_row_enrollment_attempted', False):
            result['home_row_enrollment_attempted'] = True
    result.update(request_count=io.count, elapsed_seconds=time.monotonic() - io.started, finished_at=utc())
    if (result['complete'] and read_fence_sink is not None and candidates
            and not home_without_focus and result['state'] != COCKPIT_ONLY_REGISTRATION):
        fence = None
        try:
            from native.current_read_fence import CurrentReadFence
            text_refresh = _compile_text_refresh(io, exact_read_keys, late_observations,
                                                 result['packet_end'].get('packet_id'))
            options = {'_local_proof': local_proofs[0]} if local_proofs else {}
            if (local_proofs and _current_home_focused_text is True
                    and _current_projection_cold_sink is not None and len(candidates) == 1
                    and candidates[0]['details']['menu_state'] == 'supported_home'):
                options['_home_label_membership'] = True
            if group_proofs:
                options['_group_proof'] = group_proofs[0]
            if receiver_generation_enrolled:
                options['_receiver_generation'] = True
            fence = CurrentReadFence(io, result, text_refresh=text_refresh, **options)
            if _current_projection_cold_sink is not None:
                _current_projection_cold_sink(io, result, fence)
            read_fence_sink(fence)
        except BaseException as error:
            if fence is not None:
                fence.retire()
            if not isinstance(error, Exception):
                raise
            invalidate(result)
            result['error'] = {'type': type(error).__name__, 'message': str(error)}
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--collector', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--details', action='store_true')
    parser.add_argument('--training-list-impl', action='store_true',
                        help='현재 훈련 목록의 VList 구현·선택 인덱스 원문과 raw 슬롯을 연구용으로 읽습니다.')
    parser.add_argument('--activity-owners', action='store_true',
                        help='현재 등록 Resource의 Activity 수신자 소유 관계를 연구용으로 관측합니다. 제품 상태를 발행하지 않습니다.')
    owner_diagnostics = parser.add_mutually_exclusive_group()
    owner_diagnostics.add_argument('--world-activity', action='store_true',
                        help='현재 등록 Resource가 소유한 월드 상태 후보를 연구용으로 읽습니다.')
    owner_diagnostics.add_argument('--button-dispatch', action='store_true',
                        help='현재 등록 Button 대상과 이벤트 행을 연구용으로 읽습니다.')
    owner_diagnostics.add_argument('--root-metadata', action='store_true')
    parser.add_argument('--root-metadata-path', action='append', default=[])
    parser.add_argument('--root-metadata-text', action='store_true')
    parser.add_argument('--root-metadata-children-text', action='store_true')
    parser.add_argument('--root-metadata-string-field',
                        help='현재 root 또는 명시한 참조가 보유한 이름 있는 문자열을 연구용으로 읽습니다. 표시 본문으로 판정하지 않습니다.')
    owner_diagnostics.add_argument('--dialog-text', action='store_true',
                        help='현재 등록 DialogBoxApp의 제목과 본문을 초점과 별도로 읽습니다.')
    parser.add_argument('--focus-input-scope', action='store_true',
                        help='현재 FocusManager의 getter와 지역 입력 전파 조건을 같은 패킷에서 확인합니다.')
    parser.add_argument('--input-method-link', action='store_true',
                        help='현재 HomeButton의 호출 QName·메서드·콜백 원시 값을 같은 패킷에서 대조합니다.')
    parser.add_argument('--home-select-predicate', action='store_true',
                        help='같은 HomeButton의 skin·selectable 반환식을 연구용으로 연결합니다. 사용 가능 여부는 미확인입니다.')
    parser.add_argument('--select-endpoint', action='store_true',
                        help='연구용으로 현재 조건부 select 메서드 원문을 읽습니다. 실행하거나 사용 가능 여부를 판정하지 않습니다.')
    parser.add_argument('--enabled-contract', action='store_true',
                        help='연구용으로 현재 초점 버튼의 enabled 접근자 원문과 직접 참조 필드를 읽습니다.')
    parser.add_argument('--enabled-state-signal', action='store_true',
                        help='enabled setter의 현재 알림 수신 참조와 dispatch 원문을 같은 패킷에서 읽습니다.')
    parser.add_argument('--ui-enabled-research', action='store_true',
                        help='동일 packet에서 로컬 enabled 및 skin selectable 증거를 연구용으로 결합합니다.')
    parser.add_argument('--enabled-local-value', action='store_true',
                        help='같은 패킷에서 public enabled와 보호 필드의 선언 슬롯 조회를 확인합니다.')
    parser.add_argument('--group-expansion', action='store_true',
                        help='현재 설정 그룹의 원본 setter와 소유 dynamic 값을 연구용으로 읽습니다.')
    parser.add_argument('--focus-only', action='store_true', help='현재 초점 타입·metadata만 관측하며 메뉴 지원으로 판정하지 않습니다.')
    parser.add_argument('--focus-path', action='append', default=[], help='현재 초점에서 실제 이름이 있는 Display 참조를 추가로 따라갑니다.')
    parser.add_argument('--root-path', action='append', default=[],
                        help='현재 등록 root에서 이름이 있는 Display 참조를 진단합니다. focus-path와 함께 사용할 수 없습니다.')
    parser.add_argument('--focus-text', action='store_true', help='마지막 이름 참조를 TextField로 검증하고 본문을 packet 끝에 별도로 읽습니다.')
    parser.add_argument('--focus-method-containers', type=int, default=0,
                        help='진단 대상의 실제 메서드 컨테이너 1~4개에서 이름과 소유 관계를 읽습니다.')
    parser.add_argument('--focus-dropdown-abc', action='store_true',
                        help='현재 Combo skin의 확인된 메서드 네 개를 원본 코드와 연결합니다. 실행하지 않습니다.')
    parser.add_argument('--focus-stage-property', action='store_true',
                        help='현재 VMenu의 stage getter와 native 대상 포인터를 진단합니다. 실행하지 않습니다.')
    parser.add_argument('--focus-dropdown-detached', action='store_true',
                        help='현재 Combo skin의 소유 VMenu가 분리된 경우도 부모·native getter 관계를 진단합니다.')
    parser.add_argument('--focus-original-selectors', type=Path,
                        help='현재 메서드의 이름·namespace·storage만 지정한 JSON 목록을 원본 코드와 연결합니다.')
    parser.add_argument('--focus-named-original', action='store_true',
                        help='원본 선택기 한 개만 현재 전체 상속 슬롯에서 찾습니다. 넓은 메서드 열거와 제품 등록은 하지 않습니다.')
    parser.add_argument('--focus-field', action='append', default=[],
                        help='현재 진단 대상의 이름으로 스칼라·참조 원시 필드를 읽습니다. 참조를 따라가거나 의미를 추정하지 않습니다.')
    parser.add_argument('--focus-reference-header', action='append', default=[],
                        help='현재 참조형 필드 최대4개의 소유 대상 헤더만 진단합니다. 대상 타입을 추정하지 않습니다.')
    parser.add_argument('--training-provider-selection', action='store_true',
                        help='현재 훈련 제공자의 원본 배열과 표시 행 연결을 연구합니다. 전체 ABC 읽기와 구분합니다.')
    args = parser.parse_args(argv)
    if args.training_provider_selection and not args.training_list_impl:
        parser.error('--training-provider-selection requires --training-list-impl')
    owner_diagnostic = args.world_activity or args.button_dispatch
    standalone_diagnostic = owner_diagnostic or args.dialog_text or args.root_metadata
    if ((args.root_metadata_children_text and (not args.root_metadata or args.root_metadata_text or
             args.root_metadata_string_field is not None or args.root_metadata_path != ['tfContainer'])) or
            len(args.root_metadata_path) > 8 or
            (args.root_metadata_string_field is not None and
             (not 1 <= len(args.root_metadata_string_field) <= 256 or '\0' in args.root_metadata_string_field or
              not args.root_metadata or args.root_metadata_text)) or
            any(not 1 <= len(name) <= 256 or '\0' in name for name in args.root_metadata_path) or
            (args.root_metadata_text and not args.root_metadata_path) or
            ((args.root_metadata_path or args.root_metadata_text) and not args.root_metadata)):
        parser.error('root metadata options invalid; text needs a path and excludes stored string fields')
    if args.training_list_impl and any((
            standalone_diagnostic, args.activity_owners, args.group_expansion, args.input_method_link,
            args.home_select_predicate, args.select_endpoint, args.enabled_contract,
            args.enabled_state_signal, args.enabled_local_value, args.focus_only, args.focus_path,
            args.root_path, args.focus_text, args.focus_method_containers, args.focus_dropdown_abc,
            args.focus_stage_property, args.focus_dropdown_detached, args.focus_original_selectors,
            args.focus_named_original, args.focus_field, args.focus_reference_header)):
        parser.error('--training-list-impl requires the current full training list without other diagnostics')
    if standalone_diagnostic and any((
            args.details, args.activity_owners, args.group_expansion, args.focus_input_scope,
            args.input_method_link, args.home_select_predicate, args.select_endpoint, args.enabled_contract,
            args.enabled_state_signal, args.enabled_local_value, args.focus_only, args.focus_path,
            args.root_path, args.focus_text, args.focus_method_containers, args.focus_dropdown_abc,
            args.focus_stage_property, args.focus_dropdown_detached, args.focus_original_selectors,
            args.focus_named_original, args.focus_field, args.focus_reference_header)):
        parser.error('--world-activity, --button-dispatch and --dialog-text each require a standalone diagnostic')
    if args.focus_input_scope and not (args.details or args.focus_only or args.training_list_impl):
        parser.error('--focus-input-scope requires --details or --focus-only')
    if args.focus_path and not args.focus_only:
        parser.error('--focus-path requires --focus-only')
    if args.root_path and (not args.focus_only or args.focus_path):
        parser.error('--root-path requires focus-only and excludes focus-path')
    if args.focus_text and (not args.focus_only or not (args.focus_path or args.root_path)):
        parser.error('--focus-text requires --focus-only and a named --focus-path')
    if (not 0 <= args.focus_method_containers <= 4 or
            args.focus_method_containers and (not args.focus_only or args.focus_text)):
        parser.error('--focus-method-containers requires --focus-only, 1..4, and no --focus-text')
    if args.focus_dropdown_abc and not args.focus_method_containers:
        parser.error('--focus-dropdown-abc requires --focus-method-containers')
    if args.focus_stage_property and (not args.focus_only or args.focus_text):
        parser.error('--focus-stage-property requires --focus-only and no --focus-text')
    if args.focus_dropdown_detached and (not args.focus_only or args.focus_text):
        parser.error('--focus-dropdown-detached requires --focus-only and no --focus-text')
    if (len(args.focus_field) > 12 or len(set(args.focus_field)) != len(args.focus_field) or
            args.focus_field and (not args.focus_only or args.focus_text) or
            any(not 1 <= len(name) <= 256 or '\0' in name for name in args.focus_field)):
        parser.error('--focus-field requires unique names, focus-only, no text, and at most 12 names')
    if (len(args.focus_reference_header) > 4 or len(set(args.focus_reference_header)) != len(args.focus_reference_header)
            or args.focus_reference_header and (not args.focus_only or args.focus_text)
            or any(not 1 <= len(name) <= 256 or '\0' in name for name in args.focus_reference_header)):
        parser.error('--focus-reference-header requires 1..4 unique field names, focus-only and no text')
    original_selectors = []
    selector_provenance = None
    if args.focus_original_selectors:
        if not args.focus_only or args.focus_text or not (args.focus_method_containers or args.focus_named_original):
            parser.error('--focus-original-selectors requires focus-only method metadata and no text')
        from native.current_object_original_abc import _selectors
        with args.focus_original_selectors.open('rb') as source:
            selector_bytes = source.read(8193)
        if len(selector_bytes) > 8192:
            parser.error('original selector file exceeds 8192 bytes')
        original_selectors = _selectors(json.loads(selector_bytes))
        selector_provenance = {'path': str(args.focus_original_selectors.resolve()),
            'sha256': hashlib.sha256(selector_bytes).hexdigest(), 'selectors': original_selectors}
    if args.focus_named_original and (not args.focus_only or args.focus_text or
                                      args.focus_method_containers or len(original_selectors) != 1):
        parser.error('--focus-named-original requires one original selector, focus-only, no text or broad method containers')
    if args.input_method_link and (not args.focus_input_scope or not args.focus_named_original or
                                   args.focus_path or args.root_path):
        parser.error('--input-method-link requires focus-input-scope and focus-named-original on the unmodified current focus')
    if args.select_endpoint and not args.home_select_predicate:
        parser.error('--select-endpoint requires --home-select-predicate and its same-packet inputs')
    if args.home_select_predicate and (not args.input_method_link or not args.focus_input_scope
            or not args.focus_named_original or not args.focus_only or args.focus_path or args.root_path
            or original_selectors != [HOME_SELECT_INTERFACE_SELECTOR]):
        parser.error('--home-select-predicate requires input-method-link, focus-input-scope, focus-only, and the exact IFocusElement.handleInput named original selector')
    if args.group_expansion and (not args.details or any((args.focus_only, args.focus_input_scope,
            args.activity_owners, args.enabled_contract, args.home_select_predicate))):
        parser.error('--group-expansion requires --details without other diagnostics')
    if args.enabled_state_signal and not args.enabled_contract:
        parser.error('--enabled-state-signal requires --enabled-contract')
    if args.enabled_local_value and not args.enabled_contract:
        parser.error('--enabled-local-value requires --enabled-contract')
    if args.enabled_contract and (not args.focus_input_scope or
            not args.focus_only and (not args.details or not args.enabled_local_value or args.enabled_state_signal) or any((
            args.focus_path, args.root_path, args.focus_text, args.focus_method_containers, args.focus_dropdown_abc,
            args.focus_stage_property, args.focus_dropdown_detached,
            bool(original_selectors) and not args.ui_enabled_research,
            args.focus_named_original and not args.ui_enabled_research,
            args.focus_field, args.focus_reference_header, args.input_method_link and not args.ui_enabled_research,
            args.home_select_predicate and not args.ui_enabled_research,
            args.select_endpoint, args.activity_owners))):
        parser.error('--enabled-contract requires --focus-input-scope and --focus-only or --details '
                     'with --enabled-local-value and without other diagnostics')
    if args.ui_enabled_research and not (args.focus_only and args.focus_input_scope and
            args.focus_named_original and args.input_method_link and args.home_select_predicate and
            args.enabled_contract and args.enabled_local_value and args.enabled_state_signal and
            not args.select_endpoint):
        parser.error('--ui-enabled-research requires the same-packet focus, input-link, select predicate, enabled value and state signal options')
    state, _, before = require_current_state(ROOT, args.state)
    if args.ui_enabled_research and state.get('mode') != 'research':
        parser.error('--ui-enabled-research requires an active research session')
    if standalone_diagnostic and state.get('mode') != 'research':
        parser.error('standalone diagnostics require an active research session')
    if args.training_list_impl and state.get('mode') != 'research':
        parser.error('--training-list-impl requires an active research session')
    args.output.mkdir(parents=True, exist_ok=False)
    provenance = {'coordinator_before': before, 'source_sha256': {}}
    if selector_provenance is not None:
        provenance['original_selectors'] = selector_provenance
    result = {'complete': False, 'product_eligible': False}
    with (args.output / 'requests.jsonl').open('x', encoding='utf-8') as log:
        def emit(item):
            log.write(json.dumps(item) + '\n')
            log.flush()
        try:
            for name in ('registered_ui_probe.py', 'registered_ui.py', 'current_activity_owners.py', 'ui_scheduler_discovery.py',
                         'module_watch.py', 'focus_manager_current.py', 'ui_input_receiver_probe.py',
                         'current_named_original_method.py',
                         'current_input_method_link.py',
                         'current_home_select_predicate.py',
                         'control_options_probe.py', 'control_options_semantics.py',
                         'control_options_dropdown.py', 'late_text_probe.py', 'current_object_methods.py',
                         'dropdown_original_abc.py',
                         'current_stage_property.py', 'dropdown_expansion.py', 'dropdown_detached_diagnostic.py',
                         'dropdown_closed_state.py', 'current_object_original_abc.py', 'current_object_fields.py',
                         'slider_value_semantics.py', 'current_object_reference_headers.py',
                         'settings_dialog_semantics.py', 'focus_input_scope.py', 'as3_event_listener.py',
                         'input_route_gate.py',
                         'button_parent_focus.py', 'button_focus_scope.py',
                         'session_panel_semantics.py', 'session_panel_actions.py',
                         'menu_discovery.py', 'home_discovery.py'):
                if name == 'current_home_select_predicate.py' and not args.home_select_predicate:
                    continue
                provenance['source_sha256'][name] = hashlib.sha256((ROOT / 'native' / name).read_bytes()).hexdigest()
            if args.home_select_predicate:
                provenance['home_select_source_closure_before'] = _home_select_source_closure(ROOT)
                provenance['home_select_source_closure_scope'] = 'observed_research_equality_not_release_enrollment'
            if args.enabled_contract:
                provenance['enabled_contract_source_closure_before'] = _enabled_contract_source_closure(ROOT)
            if args.group_expansion:
                provenance['group_expansion_source_closure_before'] = _group_expansion_source_closure(ROOT)
            if args.training_list_impl:
                provenance['training_list_impl_source_closure_before'] = _training_list_impl_source_closure(ROOT)
            if owner_diagnostic:
                provenance['owner_diagnostic_source_closure_before'] = _owner_diagnostic_source_closure(
                    ROOT, world=args.world_activity)
                provenance['owner_diagnostic_source_closure_scope'] = 'observed_research_equality_not_release_enrollment'
            if args.root_metadata:
                provenance['root_metadata_source_closure_before'] = _root_metadata_source_closure(ROOT, children_text=True) if args.root_metadata_children_text else _root_metadata_source_closure(ROOT)
            if args.dialog_text:
                provenance['dialog_text_source_closure_before'] = _dialog_text_source_closure(ROOT)
                provenance['dialog_text_source_closure_scope'] = 'observed_research_equality_not_release_enrollment'
            current, _, provenance['coordinator_before_open'] = require_current_state(ROOT, args.state)
            if standalone_diagnostic and current.get('mode') != 'research':
                raise ValueError('registered_ui_owner_diagnostic_research_mode_changed')
            if args.training_list_impl and current.get('mode') != 'research':
                raise ValueError('registered_ui_training_list_impl_research_mode_changed')
            if state_key(current) != state_key(state):
                raise ValueError('registered_ui_coordinator_changed_before_open')
            with ModuleWatchSession(args.collector, state['game'], BUILD_ID,
                                    output=args.output / 'reads.jsonl') as session:
                provenance['collector_sha256'] = session.digest
                diagnostic_options = {}
                if owner_diagnostic:
                    diagnostic_options = {'world_activity': args.world_activity, 'button_dispatch': args.button_dispatch}
                elif args.dialog_text:
                    diagnostic_options = {'dialog_text': True}
                elif args.root_metadata:
                    diagnostic_options = {'root_metadata': True, 'root_metadata_path': args.root_metadata_path,
                                          'root_metadata_text': args.root_metadata_text}
                    if args.root_metadata_children_text:
                        diagnostic_options['root_metadata_children_text'] = True
                    if args.root_metadata_string_field is not None:
                        diagnostic_options['root_metadata_string_field'] = args.root_metadata_string_field
                result = probe_registered_ui(session, game=state['game'], session_id=state['session_id'],
                    emit=emit, details=args.details or args.focus_only or args.training_list_impl,
                    focus_only=args.focus_only, focus_path=args.focus_path, focus_text=args.focus_text,
                    focus_method_containers=args.focus_method_containers, focus_dropdown_abc=args.focus_dropdown_abc,
                    focus_stage_property=args.focus_stage_property, focus_dropdown_detached=args.focus_dropdown_detached,
                    focus_original_selectors=original_selectors, focus_fields=args.focus_field,
                    focus_named_original=args.focus_named_original,
                    root_path=args.root_path, focus_reference_headers=args.focus_reference_header,
                    focus_input_scope=args.focus_input_scope or args.training_list_impl, input_method_link=args.input_method_link,
                    home_select_predicate=args.home_select_predicate,
                    select_endpoint=args.select_endpoint,
                    enabled_contract=args.enabled_contract, enabled_state_signal=args.enabled_state_signal,
                    enabled_local_value=args.enabled_local_value,
                    **({'ui_enabled_research': True} if args.ui_enabled_research else {}),
                    activity_owners=args.activity_owners, **diagnostic_options,
                    **({'training_list_impl': True} if args.training_list_impl else {}),
                    **({'training_provider_selection': True} if args.training_provider_selection else {}),
                    **({'group_expansion': True} if args.group_expansion else {}))
                current, _, provenance['coordinator_after'] = require_current_state(ROOT, args.state)
                if state_key(current) != state_key(state):
                    raise ValueError('registered_ui_coordinator_changed_during_read')
                if args.home_select_predicate:
                    provenance['home_select_source_closure_after'] = _home_select_source_closure(ROOT)
                    if (provenance['home_select_source_closure_before'] !=
                            provenance['home_select_source_closure_after']):
                        raise ValueError('registered_ui_home_select_source_closure_changed')
                if args.enabled_contract:
                    provenance['enabled_contract_source_closure_after'] = _enabled_contract_source_closure(ROOT)
                    if provenance['enabled_contract_source_closure_before'] != provenance['enabled_contract_source_closure_after']:
                        raise ValueError('registered_ui_enabled_contract_source_closure_changed')
                    if result['complete'] is True:
                        current, _, provenance['enabled_contract_coordinator_after_sources'] = require_current_state(
                            ROOT, args.state)
                        if (state_key(current) != state_key(state) or current.get('mode') != state.get('mode') or
                                current.get('generation') != state.get('generation') or
                                type(current.get('generation')) is not type(state.get('generation'))):
                            raise ValueError('registered_ui_enabled_contract_coordinator_changed')
                if args.group_expansion:
                    provenance['group_expansion_source_closure_after'] = _group_expansion_source_closure(ROOT)
                    if (provenance['group_expansion_source_closure_before'] !=
                            provenance['group_expansion_source_closure_after']):
                        raise ValueError('registered_ui_group_expansion_source_closure_changed')
                if args.training_list_impl:
                    provenance['training_list_impl_source_closure_after'] = _training_list_impl_source_closure(ROOT)
                    if (provenance['training_list_impl_source_closure_before'] !=
                            provenance['training_list_impl_source_closure_after']):
                        raise ValueError('registered_ui_training_list_impl_source_closure_changed')
                    current, _, provenance['training_list_impl_coordinator_after_sources'] = require_current_state(
                        ROOT, args.state)
                    if current.get('mode') != 'research' or state_key(current) != state_key(state):
                        raise ValueError('registered_ui_training_list_impl_coordinator_changed')
                if owner_diagnostic:
                    provenance['owner_diagnostic_source_closure_after'] = _owner_diagnostic_source_closure(
                        ROOT, world=args.world_activity)
                    if (provenance['owner_diagnostic_source_closure_before'] !=
                            provenance['owner_diagnostic_source_closure_after']):
                        raise ValueError('registered_ui_owner_diagnostic_source_closure_changed')
                    current, _, provenance['owner_diagnostic_coordinator_after_sources'] = require_current_state(
                        ROOT, args.state)
                    if current.get('mode') != 'research' or state_key(current) != state_key(state):
                        raise ValueError('registered_ui_owner_diagnostic_coordinator_changed')
                if args.root_metadata:
                    provenance['root_metadata_source_closure_after'] = _root_metadata_source_closure(ROOT, children_text=True) if args.root_metadata_children_text else _root_metadata_source_closure(ROOT)
                    if provenance['root_metadata_source_closure_before'] != provenance['root_metadata_source_closure_after']:
                        raise ValueError('registered_ui_root_metadata_source_closure_changed')
                    current, _, provenance['root_metadata_coordinator_after_sources'] = require_current_state(ROOT, args.state)
                    if current.get('mode') != 'research' or state_key(current) != state_key(state):
                        raise ValueError('registered_ui_root_metadata_coordinator_changed')
                if args.dialog_text:
                    provenance['dialog_text_source_closure_after'] = _dialog_text_source_closure(ROOT)
                    if (provenance['dialog_text_source_closure_before'] !=
                            provenance['dialog_text_source_closure_after']):
                        raise ValueError('registered_ui_dialog_text_source_closure_changed')
                    current, _, provenance['dialog_text_coordinator_after_sources'] = require_current_state(
                        ROOT, args.state)
                    if current.get('mode') != 'research' or state_key(current) != state_key(state):
                        raise ValueError('registered_ui_dialog_text_coordinator_changed')
        except Exception as error:
            invalidate(result)
            result['error'] = {'type': type(error).__name__, 'message': str(error)}
    result['provenance'] = provenance
    (args.output / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: result.get(key) for key in ('complete', 'request_count', 'elapsed_seconds', 'candidate_count', 'error')}))
    return 0 if result['complete'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
