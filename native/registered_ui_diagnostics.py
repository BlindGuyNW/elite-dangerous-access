"""Research diagnostic attachments and source-closure helpers for registered_ui_probe.

All attached records remain research diagnostics (product_eligible=False) and
rely on the caller's enclosing packet validation and source-closure checks.
"""
from __future__ import annotations

import hashlib

from native.current_menu_probe import BUILD_ID, number


def _source_closure(project, entrypoints):
    from native.registered_ui_acquisition import required_source_paths
    paths = required_source_paths(project, entrypoints=entrypoints)
    return {path: hashlib.sha256((project / path).read_bytes()).hexdigest() for path in paths}


def attach_focus_input_scope(io, base, details, *, _focus_type_fields_only=False):
    """Add explicit local propagation evidence; outer packet gates still apply."""
    from native.focus_input_scope import read_focus_input_scope
    previous_phase = io.phase
    try:
        io.phase = 'focus_input_scope'
        expected = (details['menu']['menu']
                    if details.get('menu_state') == 'local_settings_dialog' else None)
        scope = read_focus_input_scope(io, build_id=BUILD_ID, module_base=base,
            current_result=details['named_focus'], expected_scope_item=expected,
            **({'_focus_type_fields_only': True} if _focus_type_fields_only else {}))
        if (scope.get('state') != 'pending_caller_packet_validation' or
                scope.get('all_helper_callback_dependencies_rechecked') is not True or
                scope.get('get_focus_field_representation_verified') is not True or
                scope.get('bubble_original_control_flow_verified') is not True or
                scope.get('product_eligible') is not False):
            raise ValueError('registered_ui_focus_input_scope_unverified')
        if expected is not None:
            from native.button_focus_scope import read_button_scope_relation
            relation = read_button_scope_relation(io, base, details['input_route']['chain'], scope, expected)
            scope['button_parent_relation'] = relation
            scope['logical_parent_getter_verified'] = relation.get('interface_qname_identity_verified') is True
            scope['logical_propagation_chain_verified'] = relation.get('logical_propagation_boundary_verified') is True
            scope['logical_chain_scope'] = 'current_button_to_owned_propagation_ceiling_only'
        details['focus_input_scope'] = scope
    finally:
        io.phase = previous_phase


def attach_input_route_gate(io, base, details, *, _receiver_type_fields_only=False,
                            _focus_type_fields_only=False):
    """Record the conditional local route while the enclosing packet is open."""
    from native.input_route_gate import read_input_route_gate
    packet_id = io.session.packet_id
    if type(packet_id) is not int or packet_id <= 0:
        raise ValueError('registered_ui_input_route_requires_open_packet')
    previous_phase = io.phase
    try:
        io.phase = 'input_route_gate'
        observed = read_input_route_gate(io, build_id=BUILD_ID,
            module_base=base, input_route=details['input_route'], focus_scope=details['focus_input_scope'],
            **({'_receiver_type_fields_only': True} if _receiver_type_fields_only else {}),
            **({'_focus_type_fields_only': True} if _focus_type_fields_only else {}))
        if io.session.packet_id != packet_id:
            raise ValueError('registered_ui_input_route_packet_changed')
        details['input_route_gate'] = {**observed, 'native_packet_id': packet_id}
    finally:
        io.phase = previous_phase


def _local_input_evidence(candidate):
    """Require this candidate's original, unmodified named focus and scope."""
    details, chain = candidate['details'], candidate['chain']
    scope = details['focus_input_scope']
    original = details['focus_original_methods']
    named = details['named_focus']['current_focus']
    keys = ('as3', 'owner_slot', 'traits', 'display')
    identity = lambda item: tuple(number(item[key]) for key in keys)
    if (details['input_route']['chain'] != chain or
            number(scope['root']['display']) != number(chain['root']) or
            identity(candidate['root']) != identity(scope['root']) or
            identity(scope['root']) != identity(named['root']) or
            identity(scope['current_focus']) != identity(named) or
            identity(original['item']) != identity(named)):
        raise ValueError('registered_ui_input_method_candidate_disagrees')
    return details, scope, original


def attach_input_method_link(io, candidate):
    """Join only the local results produced in this same candidate's packet."""
    from native.current_input_method_link import read_current_input_method_link
    details, scope, original = _local_input_evidence(candidate)
    previous_phase = io.phase
    try:
        io.phase = 'current_input_method_link'
        details['input_method_link'] = read_current_input_method_link(io,
            focus_scope=scope, named_original=original)
    finally:
        io.phase = previous_phase


def attach_home_select_predicate(io, candidate, *, include_select_endpoint=False):
    """Research-only continuation of the same current input-method evidence."""
    from native.current_home_select_predicate import read_current_home_select_predicate
    details, scope, original = _local_input_evidence(candidate)
    link = details['input_method_link']
    if type(include_select_endpoint) is not bool:
        raise ValueError('registered_ui_select_endpoint_option_invalid')
    session, packet_id = io.session, io.session.packet_id
    if type(packet_id) is not int or packet_id <= 0:
        raise ValueError('registered_ui_home_select_packet_not_open')
    previous_phase = io.phase
    try:
        io.phase = 'current_home_select_predicate'
        options = {'include_select_endpoint': True} if include_select_endpoint else {}
        observed = read_current_home_select_predicate(io, candidate=candidate,
            focus_scope=scope, named_original=original, input_method_link=link,
            max_reads=3000, max_seconds=3, **options)
        if io.session is not session or session.packet_id != packet_id:
            raise ValueError('registered_ui_home_select_packet_changed')
        if (type(observed) is not dict
                or observed.get('kind') != 'current_home_select_predicate_link_research'
                or observed.get('build_id') != BUILD_ID or observed.get('native_packet_id') != packet_id
                or observed.get('state') != 'pending_caller_packet_validation'
                or observed.get('product_eligible') is not False
                or observed.get('actual_invocation_verified') is not False
                or observed.get('property_lookup_verified') is not False
                or any(observed.get(key) is not None for key in
                       ('enabled', 'activation_available', 'method_predicate_result'))):
            raise ValueError('registered_ui_home_select_result_unverified')
        if include_select_endpoint:
            endpoint = observed.get('select_endpoint')
            if (type(endpoint) is not dict or not {'operand_qname', 'binding', 'method_table',
                    'current_dispatch', 'original_body', 'instruction_symbols', 'function_executed',
                    'condition', 'product_eligible',
                    'property_lookup_verified', 'actual_invocation_verified', 'enabled',
                    'activation_available'} <= endpoint.keys()
                    or endpoint.get('function_executed') is not False
                    or endpoint.get('condition') != 'select_at_43'
                    or endpoint.get('product_eligible') is not False
                    or endpoint.get('property_lookup_verified') is not False
                    or endpoint.get('actual_invocation_verified') is not False
                    or endpoint.get('enabled') is not None
                    or endpoint.get('activation_available') is not None):
                raise ValueError('registered_ui_select_endpoint_result_unverified')
        elif 'select_endpoint' in observed:
            raise ValueError('registered_ui_select_endpoint_unexpected')
        details['home_select_predicate'] = observed
    finally:
        io.phase = previous_phase


def attach_ui_enabled_research_join(io, candidate):
    """Join only results just produced for this exact current packet and leaf."""
    from native.current_input_method_link import _same_item
    details = candidate['details']
    enabled, predicate = details['enabled_contract'], details['home_select_predicate']
    current = details['focus_input_scope']['current_focus']
    original = details['focus_original_methods']
    session, packet_id = io.session, io.session.packet_id
    if (type(packet_id) is not int or packet_id <= 0 or
            type(enabled.get('native_packet_id')) is not int or
            type(predicate.get('native_packet_id')) is not int or
            enabled.get('native_packet_id') != packet_id or predicate.get('native_packet_id') != packet_id or
            enabled.get('build_id') != session.build_id or predicate.get('build_id') != session.build_id or
            _same_item(current) != _same_item(enabled['focus_item']) or
            _same_item(current) != _same_item(predicate['focus_item']) or
            _same_item(current) != _same_item(original['item']) or
            type(original.get('native_packet_id')) is not int or original['native_packet_id'] != packet_id or
            original.get('build_id') != session.build_id or
            current['class']['qualified_name'] != enabled['focus_item']['class']['qualified_name'] or
            current['class']['qualified_name'] != original['class']['qualified_name'] or
            current['class']['qualified_name'] != predicate['reverse_button_item']['class']['qualified_name'] or
            any(current[key] != predicate['reverse_button_item'][key] for key in ('as3', 'traits', 'display'))):
        raise ValueError('registered_ui_enabled_join_current_focus_disagrees')
    local = enabled['local_enabled_evidence']['local_enabled']
    selectable = predicate['source_bound_selectable_value']
    if type(local) is not bool or type(selectable) is not bool:
        raise ValueError('registered_ui_enabled_join_boolean_invalid')
    details['ui_enabled_research'] = {
        'kind': 'same_packet_ui_enabled_research', 'native_packet_id': packet_id,
        'state': 'pending_caller_packet_validation', 'local_enabled': local,
        'source_bound_selectable': selectable,
        'state_signal_state': enabled['state_signal']['state'],
        'enabled': None, 'activation_available': None, 'product_eligible': False,
        'actual_input_delivery_verified': False, 'skin_disabled_appearance_verified': False,
        'state_signal_skin_consumer_verified': False,
        'caller_uncached_recheck_required': True, 'caller_native_end_required': True,
        'caller_coordinator_recheck_required': True, 'caller_source_closure_recheck_required': True}


def _home_select_source_closure(project):
    """Observed research source equality, never release pins or enrollment."""
    return _source_closure(project, ('native.current_home_select_predicate',))


def _enabled_contract_source_closure(project):
    return _source_closure(project, ('native.current_enabled_contract',))


def attach_enabled_contract(io, candidate, *, state_signal=False, local_value=False,
                            full_menu=False, _local_proof_sink=None):
    from native.current_enabled_contract import read_current_enabled_contract
    session, packet_id, phase = io.session, io.session.packet_id, io.phase
    try:
        io.phase = 'current_enabled_contract'
        options = {'state_signal': True} if state_signal else {}
        if local_value:
            options['local_value'] = True
        if full_menu:
            options['full_menu'] = True
        if _local_proof_sink is not None:
            options['_local_proof_sink'] = _local_proof_sink
        observed = read_current_enabled_contract(io, candidate=candidate, **options)
        if (type(observed) is not dict or io.session is not session or session.packet_id != packet_id or
                observed.get('native_packet_id') != packet_id or observed.get('build_id') != BUILD_ID or
                observed.get('kind') != 'current_enabled_contract_research' or
                observed.get('state') != 'pending_caller_packet_validation' or
                observed.get('all_helper_callback_dependencies_rechecked') is not True or
                any(observed.get(key) is not False for key in
                    ('actual_invocation_verified', 'property_lookup_verified', 'product_eligible')) or
                any(key not in observed or observed[key] is not None for key in ('enabled', 'activation_available'))):
            raise ValueError('registered_ui_enabled_contract_result_unverified')
        if state_signal:
            signal = observed.get('state_signal')
            if (type(signal) is not dict or signal.get('kind') != 'current_enabled_state_signal_research' or
                    signal.get('state') not in (
                        'setter_profile_unsupported', 'field_storage_unsupported', 'reference_null',
                        'reference_representation_unsupported', 'receiver_layout_unsupported',
                        'receiver_traits_layout_unsupported', 'dispatch_original_observed') or
                    any(signal.get(key) is not False for key in (
                        'function_executed', 'property_lookup_verified', 'notification_delivery_verified',
                        'product_eligible')) or
                    any(key not in signal or signal[key] is not None for key in ('enabled', 'activation_available'))):
                raise ValueError('registered_ui_enabled_state_signal_result_unverified')
        if local_value:
            local = observed.get('local_enabled_evidence')
            if (type(local) is not dict or local.get('kind') != 'current_declared_local_enabled_research' or
                    local.get('state') != 'pending_caller_packet_validation' or
                    local.get('lookup_scope') != 'ordinary_single_qname_declared_slots' or
                    local.get('declared_slot_lookup_verified') is not True or
                    type(local.get('local_enabled')) is not bool or
                    local.get('actual_invocation_verified') is not False or local.get('product_eligible') is not False or
                    'activation_available' not in local or local['activation_available'] is not None):
                raise ValueError('registered_ui_local_enabled_result_unverified')
        candidate['details']['enabled_contract'] = observed
    finally:
        io.phase = phase


def _group_expansion_source_closure(project):
    return _source_closure(project, ('native.current_group_expansion',))


def _training_list_impl_source_closure(project):
    return _source_closure(project, ('native.current_training_list_impl',))


def _owner_diagnostic_source_closure(project, *, world):
    """Observed source equality for one research run, without release enrollment."""
    entrypoint = 'native.current_world_activity' if world else 'native.current_button_dispatch'
    return _source_closure(project, (entrypoint,))


def _root_metadata_source_closure(project, *, children_text=False):
    entrypoints = ('native.current_registered_root_metadata',)
    if children_text:
        entrypoints += ('native.current_credits_display_text',)
    return _source_closure(project, entrypoints)


def _dialog_text_source_closure(project):
    return _source_closure(project, ('native.dialog_menu_probe',))


def _read_registered_dialog_text(io, candidates):
    from native.dialog_menu_probe import DialogPacket

    session, packet_id, previous_phase = io.session, io.session.packet_id, io.phase
    if type(packet_id) is not int or packet_id <= 0:
        raise ValueError('registered_ui_dialog_text_open_packet_required')
    dialogs = [candidate for candidate in candidates if candidate['root_class'] == 'DialogBoxApp']
    result = {'kind': 'current_registered_dialog_text_research', 'build_id': BUILD_ID,
              'native_packet_id': packet_id, 'registered_dialog_count': len(dialogs),
              'registered_target_count': len(candidates), 'product_eligible': False,
              'current_focus': None, 'topmost_dialog_verified': False, 'runtime_semantics': None,
              'object_lifetime': 'unproven', 'read_count': 0, 'observation': None}
    if len(dialogs) != 1:
        result['state'] = 'registered_dialog_absent' if not dialogs else 'registered_dialog_not_unique'
        return 'dialog_text_research', result

    candidate, = dialogs
    started_count = io.count
    io.phase = 'current_registered_dialog_text'
    try:
        current = DialogPacket(io, session.module_base).read_registered_text(candidate['chain'], candidate['root'])
        if io.session is not session or type(session.packet_id) is not int or session.packet_id != packet_id:
            raise ValueError('registered_ui_dialog_text_packet_changed')
        result.update(state='text_fields_observed', read_count=io.count - started_count,
                      observation={'chain': candidate['chain'], **current})
        return 'dialog_text_research', result
    finally:
        io.phase = previous_phase


def _read_owner_diagnostic(io, *, world, candidates):
    session, packet_id, phase = io.session, io.session.packet_id, io.phase
    if type(packet_id) is not int or packet_id <= 0:
        raise ValueError('registered_ui_owner_diagnostic_open_packet_required')
    started_count = io.count
    if world:
        from native.current_world_activity import PHASE, MAX_READS, read_current_world_activity
        key = 'world_activity_research'
        kind = 'current_owned_world_activity_research'
        unknown = {'current_world': None, 'actual_writer_execution_verified': False}
        read_button_dispatch = None
    else:
        from native.current_button_dispatch import PHASE, MAX_READS, read_current_button_dispatch
        key = 'button_dispatch_research'
        kind = 'current_registered_button_dispatch_research'
        unknown = {'actual_event_delivery': None, 'modal_order': None}
        read_current_world_activity = None
        read_button_dispatch = read_current_button_dispatch
    boundary = None
    try:
        io.phase = PHASE
        if world and len(candidates) != 1:
            observed = None
            boundary = 'registered_target_not_unique'
        elif world:
            assert read_current_world_activity is not None
            try:
                observed = read_current_world_activity(io, chain=candidates[0]['chain'])
            except ValueError as error:
                if str(error) != 'current_world_activity_published_activity_type_not_supported':
                    raise
                # This is an explicit unsupported typed boundary. The outer
                # IO still rechecks every provisional dependency before end.
                observed = None
                boundary = 'published_activity_type_not_supported'
        else:
            assert read_button_dispatch is not None
            observed = read_button_dispatch(io)
        count = io.count - started_count
        if (io.session is not session or type(session.packet_id) is not int or
                session.packet_id != packet_id or io.phase != PHASE or not 0 <= count <= MAX_READS):
            raise ValueError('registered_ui_owner_diagnostic_packet_or_budget_changed')
        if boundary is not None:
            return key, {'kind': kind, 'state': boundary, 'build_id': BUILD_ID,
                         'native_packet_id': packet_id, 'read_count': count,
                         'registered_target_count': len(candidates), 'product_eligible': False,
                         'caller_native_end_required': True, 'caller_coordinator_recheck_required': True,
                         'object_lifetime': 'unproven', **unknown}
        if (type(observed) is not dict or observed.get('kind') != kind or
                observed.get('build_id') != BUILD_ID or type(observed.get('native_packet_id')) is not int or
                observed['native_packet_id'] != packet_id or type(observed.get('read_count')) is not int or
                observed['read_count'] != count or count <= 0 or
                observed.get('all_dependencies_rechecked') is not True or
                observed.get('product_eligible') is not False or
                observed.get('caller_native_end_required') is not True or
                observed.get('caller_coordinator_recheck_required') is not True or
                any(k not in observed or observed[k] is not v for k, v in unknown.items())):
            raise ValueError('registered_ui_owner_diagnostic_result_unverified')
        if not world:
            routes, route = observed.get('gated_route_count'), observed.get('route')
            if (type(routes) is not int or routes != len(candidates) or
                    (routes == 1 and (type(route) is not dict or route.get('chain') != candidates[0]['chain'])) or
                    (routes != 1 and route is not None)):
                raise ValueError('registered_ui_button_dispatch_route_disagrees')
        return key, observed
    finally:
        io.phase = phase


def attach_group_expansion(io, candidate, *, _model_proof_sink=None):
    from native.current_group_expansion import PHASE, read_current_group_expansion
    session, packet_id, phase = io.session, io.session.packet_id, io.phase
    try:
        io.phase = PHASE
        options = {'_model_proof_sink': _model_proof_sink} if _model_proof_sink is not None else {}
        observed = read_current_group_expansion(io, candidate=candidate, **options)
        if (type(observed) is not dict or io.session is not session or session.packet_id != packet_id or
                type(packet_id) is not int or type(observed.get('native_packet_id')) is not int or
                observed.get('native_packet_id') != packet_id or observed.get('build_id') != BUILD_ID or
                observed.get('kind') != 'current_group_expansion_research' or
                observed.get('state') != 'pending_caller_packet_validation' or
                observed.get('all_helper_callback_dependencies_rechecked') is not True or
                type(observed.get('own_dynamic_expanded_value')) is not bool or
                'expanded' not in observed or observed['expanded'] is not None or
                any(observed.get(key) is not False for key in ('runtime_property_lookup_verified',
                    'expanded_semantics_verified', 'actual_invocation_verified', 'product_eligible'))):
            raise ValueError('registered_ui_group_expansion_result_unverified')
        candidate['details']['group_expansion_research'] = observed
    finally:
        io.phase = phase
