"""Current parent-null MovieClip dropdown condition, callback-only research.

This is one supported closed case, not a general detached/rooted classifier.
It combines the same current original isDropDownShowing method and exact
runtime QName identities as the open reader with the frozen owned-menu
diagnostic. The menu must have a null native parent and a current MovieClip
bridge whose +8 returns I+38 and +b0 returns AL=0. With bit7 clear the native
predicate goes straight to the parent test; with bit7 set its self test is
false and falls through to the same test. 003a8409 ->003a8483 produces AL=0;
00471976 ->004719ec then produces a null result. No game function is called.

Visibility and the residual script-root pointer are recorded, never used as
closed-state evidence. Null _vMenu, nonempty/unknown parent chains, other native
branches or ambiguous names raise ValueError. The caller must complete all
uncached reads, native end and coordinator gates. Atomicity, lifetime, global
focus/modality and product eligibility remain unverified.
"""
from __future__ import annotations

from native.as3_catalog import BUILD_ID
from native.dropdown_expansion import (_read_current_condition, _check_current_stage_qname,
                                        _recheck_current_original)
from native.dropdown_detached_diagnostic import read_dropdown_detached_diagnostic
from native.focus_manager_domain import DomainReader
from native.current_object_methods import _number


def read_closed_dropdown(io, *, build_id, module_base, chain, skin, menu):
    """Return expanded=False only for the pending current parent-null case."""
    if (build_id != BUILD_ID or not all(isinstance(x, dict) for x in (chain, skin, menu))
            or not callable(getattr(io, 'read', None)) or not callable(getattr(io, 'module_read', None))):
        raise ValueError('dropdown_closed_current_items_and_readers_required')
    view = DomainReader(io.read, module_base, 1500, 3)
    condition, original = _read_current_condition(io, view, build_id=build_id, module_base=module_base,
                                                 skin=skin, menu=menu)
    diagnostic = read_dropdown_detached_diagnostic(io, build_id=build_id, module_base=module_base,
        chain=chain, skin=skin, menu=condition['vmenu'], max_parent_depth=16)
    if (diagnostic['vmenu_binding'] != condition['vmenu_binding'] or
            diagnostic['vmenu_reference_owner_slot'] != condition['vmenu_reference_owner_slot'] or
            diagnostic['vmenu'] != condition['vmenu'] or
            diagnostic['binding_namespace']['address'] != condition['qnames']['_vMenu']['namespace']['address']):
        raise ValueError('dropdown_closed_condition_and_native_owner_changed')
    stage = diagnostic['stage_metadata']
    _check_current_stage_qname(condition, stage)
    path = diagnostic['native_parent_path']
    if len(path) != 1 or diagnostic['parent_memberships']:
        raise ValueError('dropdown_closed_only_initial_parent_null_supported')
    node = path[0]
    if (node['display'] != hex(_number(menu['display'])) or node['parent'] != '0x0'
            or node['vtable_rva'] != '0x4def008' or node['bridge_vtable_rva'] != '0x4df30e0'
            or node['bridge_backlink_matches_display'] is not True
            or node['dispatch_slots']['0x8']['target_rva'] != '0x3da730'
            or node['dispatch_slots']['0xb0']['target_rva'] != '0x1f75f0'
            or node['is_current_root'] or node['is_current_stage']):
        raise ValueError('dropdown_closed_native_parent_null_branch_unsupported')
    evidence = _recheck_current_original(view, original)
    view.finish()
    view.deadline()
    return {'schema': 1, 'kind': 'current_parent_null_dropdown_closed_predicate', 'build_id': build_id,
        'state': 'pending_caller_packet_validation', 'source': 'native_research',
        'expanded': False, 'expanded_semantics_verified': True,
        'scope': 'isDropDownShowing_current_private_vmenu_public_stage_parent_null_movieclip_condition',
        **condition, 'original_file': evidence, 'detached_diagnostic': diagnostic,
        'native_null_branch': {'initial_parent_null_verified': True,
            'menu_bit7_raw': node['bit7_6a_raw'], 'self_bridge_boolean_dispatch': '0x1f75f0',
            'bit7_route': 'self_boolean_false_then_parent_null' if node['bit7_6a_raw'] else 'direct_parent_null',
            'predicate_branch_rvas': ['0x003a83fe', '0x003a8409', '0x003a8483'],
            'getter_branch_rvas': ['0x00471974', '0x00471976', '0x004719ec'],
            'evaluated_predicate_result': False, 'evaluated_getter_result': 'null',
            'interpretation': 'read_condition_matches_verified_code_not_an_executed_getter'},
        'closed_case_scope': 'nonnull_owned_vmenu_initial_native_parent_null_only',
        'all_closed_cases_supported': False, 'visibility_used_as_closed_condition': False,
        'script_root_used_as_closed_condition': False,
        'condition_additional_read_count': view.count,
        'condition_dependencies_rechecked': True,
        'qname_name_and_namespace_pointer_identity_verified': True,
        'supported_getproperty_representation_verified': True,
        'caller_uncached_recheck_required': True, 'caller_current_owner_recheck_required': True,
        'caller_native_end_required': True, 'caller_coordinator_recheck_required': True,
        'function_executed': False, 'actual_execution_verified': False, 'product_eligible': False,
        'global_focus_verified': False, 'modal_order_verified': False,
        'atomic_snapshot': False, 'aba_excluded': False, 'object_lifetime': 'unproven'}
