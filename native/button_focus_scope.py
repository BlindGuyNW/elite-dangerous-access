"""Compose current Button getter with its Movie's exact interface QName.

The only supported chain here is current Button -> owned dialog HMenu ==
FocusManager propagation ceiling. It is not global modal order or evidence
that a queued input was delivered. All returned fields await outer validation.
"""
from __future__ import annotations

from native.as3_catalog import BUILD_ID
from native.button_parent_focus import read_button_parent_focus, BUTTON, GETTER, INTERFACE
from native.control_options_probe import ControlOptionsPacket
from native.dropdown_expansion import _qname
from native.focus_input_scope import BUBBLE_SHA256
from native.focus_manager_domain import DomainReader
from native.focus_manager_static import number


def read_button_scope_relation(io, base, chain, focus_scope, owned_menu):
    if getattr(io, 'phase', None) == 'discovery':
        raise ValueError('button_scope_uncached_phase_required')
    if (focus_scope.get('build_id') != BUILD_ID or
            focus_scope.get('state') != 'pending_caller_packet_validation' or
            focus_scope.get('expected_owned_scope_identity_matched') is not True or
            focus_scope.get('bubble_original_control_flow_verified') is not True or
            focus_scope.get('all_helper_callback_dependencies_rechecked') is not True):
        raise ValueError('button_scope_current_focus_contract_required')
    current, ceiling = focus_scope['current_focus'], focus_scope['propagation_ceiling']
    if (current['class']['qualified_name'] != BUTTON or
            owned_menu['class']['qualified_name'] != 'core.components::HMenu' or
            any(number(ceiling[k]) != number(owned_menu[k]) for k in ('as3', 'traits', 'display'))):
        raise ValueError('button_scope_owned_current_ceiling_mismatch')
    packet = ControlOptionsPacket(io, base)
    button = packet.instance(number(current['as3']), number(current['owner_slot']),
                             expected=current, wanted_class=BUTTON)
    parent = packet.instance(number(owned_menu['as3']), number(owned_menu['owner_slot']),
                             expected=owned_menu, wanted_class='core.components::HMenu')
    result = read_button_parent_focus(packet, chain, button, expected_parent=parent)
    result.update(interface_qname_identity_verified=False,
                  logical_chain_scope='current_button_to_owned_propagation_ceiling_only',
                  logical_propagation_boundary_verified=False)
    if result['state'] != 'pending_caller_packet_validation':
        return result
    if (result.get('getter_field_representation_verified') is not True or
            result.get('current_parent_reference_verified') is not True or
            result.get('expected_parent_identity_verified') is not True or
            result.get('all_helper_callback_dependencies_rechecked') is not True):
        raise ValueError('button_scope_parent_getter_unverified')
    method = focus_scope['current_methods']['bubbleInputThroughFocusChain']
    if method['original_body']['code_sha256'] != BUBBLE_SHA256:
        raise ValueError('button_scope_bubble_body_mismatch')
    instructions = method['instruction_symbols']['instructions']
    references = [row for row in instructions if row.get('offset') == 174]
    if len(references) != 1 or references[0].get('name') != 'getproperty':
        raise ValueError('button_scope_interface_instruction_mismatch')
    view = DomainReader(io.read, base, 500, 3)
    file, slot = number(method['abc_file']), number(method['abc_file_owner_slot'])
    abc = view.q(file + 0xa0, slot, file, 0x148)
    view.typed(abc, file + 0xa0, 0x188, 'abc')
    qname = _qname(view, file, slot, abc, references[0]['multiname'], GETTER, 0, INTERFACE)
    getter = result['metadata']['methods'][0]['binding']
    if (getter['name_node'] != qname['interned_name']['node'] or
            getter['namespace_pointer'] != qname['namespace']['address']):
        raise ValueError('button_scope_interface_name_or_namespace_identity_mismatch')
    view.finish()
    locked = focus_scope.get('rule_conditions', {}).get('locked_globally')
    result.update(interface_qname_identity_verified=True, caller_interface_qname_identity_required=False,
                  focus_manager_interface_qname=qname,
                  logical_propagation_boundary_verified=locked is False,
                  logical_boundary_reason=(None if locked is False else
                      'global_lock_current_element_only' if locked is True else 'global_lock_unknown'))
    return result
