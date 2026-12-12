"""Pending-packet ControlOptions row/label/value research; no product output.

Call immediately after collect_path(activity, ['content'], follow_focus=True),
before the caller's uncached recheck, owner-chain recheck, native packet end and
coordinator check. Any failure in those checks must discard this result too.
This module follows current named bindings; it contains no object offsets.
"""
from __future__ import annotations

from native.current_menu_probe import BUILD_ID, number

OPTION_LIST = 'frontend.components::OptionList'
OPTION_ROW = 'frontend.components::OptionItemRenderer'
COMBO = 'frontend.components::ComboBoxItemRenderer'
BINDING_BUTTON = 'frontend.components::MenuListButton'
SLIDER = 'frontend.components::SliderItemRenderer'
LEAF_ROLES = {OPTION_ROW: 'group', COMBO: 'choice', BINDING_BUTTON: 'key_binding', SLIDER: 'slider'}


def _fail(reason):
    raise ValueError('control_options_summary_' + reason)


def _identity(item):
    if not isinstance(item, dict):
        _fail('instance_description_invalid')
    try:
        return tuple(number(item[key]) for key in ('as3', 'traits', 'display'))
    except (KeyError, TypeError, ValueError):
        _fail('instance_description_invalid')


def _class(description):
    evidence = description.get('class')
    if not isinstance(evidence, dict) or not isinstance(evidence.get('qualified_name'), str):
        _fail('class_evidence_missing')
    if evidence.get('build_id') != BUILD_ID:
        _fail('class_evidence_build_mismatch')
    return evidence['qualified_name']


def _known_item(packet, description):
    identity = _identity(description)
    item = packet.instances.get(identity[0])
    if item is None or _identity(item) != identity:
        _fail('instance_not_from_current_packet')
    return item


def _inspect_again(packet, item, description):
    if _identity(item) != _identity(description) or packet.class_name(item) != _class(description):
        _fail('current_identity_or_class_changed')
    inspection = packet.inspect(item)
    if inspection['values'] != description.get('values'):
        _fail('current_values_changed')
    return inspection


def _child_scope(values):
    if values.get('_isFocused') is not False or values.get('_isChildFocused') is not True:
        _fail('current_child_focus_scope_invalid')


def _join_checked_paths(packet, lower, upper):
    """Join two already checked parent/membership paths at their shared node.

    Each packet.ascend still enforces max_depth, exact parent membership and
    visibility. A long semantic path can cross several independently checked
    focus/skin boundaries; applying max_depth a second time to their sum would
    incorrectly reject a consistent 27-node path with a 24-node segment limit.
    The union remains bounded by the packet's total node budget, and a repeated
    node or incompatible junction is a failure, never a shortcut.
    """
    if not lower or not upper or lower[-1]['address'] != upper[0]['address']:
        _fail('parent_path_junction_missing')
    if any(lower[-1][key] != upper[0][key]
           for key in ('parent', 'vtable_rva', 'own_visible', 'bridge_index')):
        _fail('parent_path_junction_changed')
    joined = lower[:-1] + upper
    if len(joined) > packet.io.limits.max_nodes:
        _fail('joined_parent_path_node_budget_exceeded')
    addresses = [node['address'] for node in joined]
    if len(set(addresses)) != len(addresses):
        _fail('joined_parent_path_cycle')
    if any(child['parent'] != parent['address'] for child, parent in zip(joined, joined[1:])):
        _fail('joined_parent_relationship_changed')
    if any(node['own_visible'] is not True for node in joined):
        _fail('joined_parent_path_hidden')
    return joined


def _text_path(packet, owner, owner_to_root, steps, *, allow_empty):
    if not owner_to_root or owner_to_root[0]['address'] != owner['display']:
        _fail('text_owner_root_path_missing')
    item, nodes, path = owner, [], owner_to_root
    for field, wanted_class, text in steps:
        child = packet.reference(item, field, wanted_class=wanted_class, text=text)
        if wanted_class is not None and packet.class_name(child) != wanted_class:
            _fail('text_path_class_mismatch')
        segment = packet.ascend(child['display'], item['display'])
        path = _join_checked_paths(packet, segment, path)
        nodes.append({'via': field, 'instance': packet.describe(child),
                      'native_text_instance_verified': text})
        item = child
    value = packet.menu.text(packet.nodes[item['display']])
    if not isinstance(value, str) or '\0' in value or (not allow_empty and not value.strip()):
        _fail('caption_empty_or_text_invalid')
    return value, {'named_path': nodes, 'text_field': packet.describe(item),
                   'display_path_to_root': [hex(node['address']) for node in path],
                   'parent_path_validation': 'joined_checked_parent_membership_segments',
                   'source': 'current_native_text_and_named_owner_bindings'}


def _boolean_field(packet, item, inspection, name):
    values = inspection['values']
    if name not in values:
        return {'value': None, 'state': 'unknown', 'reason': 'metadata_field_absent'}
    value = values[name]
    if type(value) is not bool:
        return {'value': None, 'state': 'unknown', 'reason': 'metadata_field_not_unique_boolean'}
    return {'state': 'observed', **packet.field_result(item, name, 'boolean', value)}


def _binding_focus_peers(packet, descriptions, row, leaf):
    """Check every button in the current named binding renderer container.

    The supported route to verify is HSqueezePane._rendererContainer ->
    Box._content. These named references must be read now; their values cannot be
    inferred from a previous focus path. The display children form an unordered
    membership set, never primary/secondary indices. Unknown, hidden or non-button
    children are not skipped. This does not establish global focus or modal order.
    """
    row_position = next(i for i, desc in enumerate(descriptions) if _identity(desc) == _identity(row))
    scope = descriptions[row_position + 1:-1]
    squeezes = [(i, desc) for i, desc in enumerate(scope)
                if _class(desc) == 'core.components::HSqueezePane']
    if (len(squeezes) != 1 or squeezes[0][0] != len(scope) - 2 or
            not scope or _class(scope[-1]) != 'core.components::Box'):
        _fail('binding_renderer_scope_unsupported')
    squeeze = _known_item(packet, squeezes[0][1])
    box = packet.reference(squeeze, '_rendererContainer', expected=scope[-1],
                           wanted_class='core.components::Box')
    packet.ascend(box['display'], squeeze['display'])
    packet.ascend(squeeze['display'], row['display'])
    content = packet.reference(box, '_content')
    if content['display'] == box['display']:
        _fail('binding_content_self_reference')
    packet.ascend(content['display'], box['display'])
    children = packet.children(packet.nodes[content['display']], maximum=16)
    if not children:
        _fail('binding_renderer_children_empty')
    peers, focused, seen = [], [], set()
    for display, owner_slot in children:
        peer = packet.from_display(display, owner_slot, wanted_class=BINDING_BUTTON)
        if peer['as3'] in seen:
            _fail('binding_renderer_instance_duplicated')
        seen.add(peer['as3'])
        if packet.nodes[display]['parent'] != content['display']:
            _fail('binding_renderer_parent_not_current_content')
        packet.ascend(peer['display'], content['display'])
        state = packet.inspect(peer)
        values = state['values']
        own = values.get('_isFocused')
        child = values.get('_isChildFocused')
        if type(own) is not bool or ('_isChildFocused' in values and child is not False):
            _fail('binding_renderer_focus_state_unknown')
        if own:
            focused.append(peer['as3'])
        peers.append({**packet.describe(peer), 'fields': {
            '_isFocused': _boolean_field(packet, peer, state, '_isFocused')}})
    if leaf['as3'] not in seen or focused != [leaf['as3']]:
        _fail('binding_renderer_unique_focus_disagrees')
    return {
        'source': 'current_named_renderer_and_content_membership',
        'squeeze': packet.describe(squeeze), 'renderer': packet.describe(box),
        'content': packet.describe(content), 'buttons': peers,
        'unique_local_focus_verified': True, 'focused_as3': hex(leaf['as3']),
        'slot_order_verified': False, 'primary_or_secondary': None,
        'global_focus_verified': False,
    }


def read_focused_control(packet, collected):
    """Join one current focus leaf to its unique OptionList row and text.

    Returns a research candidate pending the enclosing packet's acceptance.
    It never ends a packet, opens a process, speaks, guesses a key name, or
    turns the visible binding string into an input command. Unsupported or
    contradictory focus/membership/text sources raise ValueError.
    """
    if not isinstance(collected, dict):
        _fail('collection_invalid')
    descriptions = collected.get('nodes')
    if not isinstance(descriptions, list) or not 3 <= len(descriptions) <= 18:
        _fail('focus_path_shape_invalid')
    focused = collected.get('focused_leaf_candidate')
    if focused is None or _identity(focused) != _identity(descriptions[-1]):
        _fail('focus_leaf_missing_or_not_path_end')
    if _identity(collected.get('current')) != _identity(focused):
        _fail('current_is_not_focus_leaf')
    for description in descriptions:
        _known_item(packet, description)
    if (_class(descriptions[0]) != 'OptionScreen2App' or
            descriptions[0].get('via') != 'current_activity_movie_root' or
            descriptions[1].get('via') != 'content'):
        _fail('root_content_path_invalid')
    list_positions = [i for i, desc in enumerate(descriptions) if _class(desc) == OPTION_LIST]
    if len(list_positions) != 1 or not 1 < list_positions[0] < len(descriptions) - 1:
        _fail('option_list_not_unique_in_focus_path')
    leaf_class = _class(descriptions[-1])
    if leaf_class not in LEAF_ROLES:
        _fail('leaf_class_unsupported')

    chain = collected.get('chain')
    if not isinstance(chain, dict):
        _fail('owner_chain_missing')
    root = packet.from_display(number(chain['root']), number(chain['root_owner_slot']),
                               expected=descriptions[0], wanted_class='OptionScreen2App')
    root_state = _inspect_again(packet, root, descriptions[0])
    if root_state['values'].get('isOpen') is not True or root_state['values'].get('isClosing') is not False:
        _fail('root_not_open')

    current, current_state = root, root_state
    option_list = row = row_state = vector = None
    rows, index = [], None
    path = [packet.describe(root)]
    paths_to_root = {root['display']: packet.ascend(root['display'], root['display'])}
    for position, description in enumerate(descriptions[1:], 1):
        if position == 1:
            child = packet.reference(current, 'content', expected=description)
        else:
            _child_scope(current_state['values'])
            if packet.class_name(current) == OPTION_LIST:
                if description.get('via') != '_visibleItemRenderers[_focusedIndex]':
                    _fail('row_not_reached_by_current_logical_vector')
                option_list = current
                renderer = packet.reference(option_list, '_itemRendererContainer')
                packet.ascend(renderer['display'], option_list['display'])
                rows, vector = packet.logical_renderers(option_list, renderer, wanted_class=OPTION_ROW)
                if vector != descriptions[position - 1].get('logical_renderer_vector'):
                    _fail('logical_vector_changed')
                index = current_state['values'].get('_focusedIndex')
                if type(index) is not int or not 0 <= index < len(rows):
                    _fail('logical_index_invalid')
                active, seen = [], set()
                states = []
                for logical_index, (candidate, _, _) in enumerate(rows):
                    key = _identity(candidate)
                    if key[0] in seen or packet.class_name(candidate) != OPTION_ROW:
                        _fail('row_class_or_identity_not_unique')
                    seen.add(key[0])
                    packet.ascend(candidate['display'], renderer['display'])
                    state = packet.inspect(candidate)
                    own, child_focus = (state['values'].get(name) for name in ('_isFocused', '_isChildFocused'))
                    if type(own) is not bool or type(child_focus) is not bool or own and child_focus:
                        _fail('row_focus_state_ambiguous')
                    if own or child_focus:
                        active.append(logical_index)
                    states.append(state)
                if active != [index]:
                    _fail('unique_focused_row_and_logical_index_disagree')
                row, row_state = rows[index][0], states[index]
                child = row
            else:
                if description.get('via') != '_mostRecentlyFocusedChild':
                    _fail('focus_path_reference_unsupported')
                child = packet.reference(current, '_mostRecentlyFocusedChild', expected=description)
        segment = packet.ascend(child['display'], current['display'])
        paths_to_root[child['display']] = _join_checked_paths(
            packet, segment, paths_to_root[current['display']])
        current_state = _inspect_again(packet, child, description)
        current = child
        path.append(packet.describe(current))

    if row is None or option_list is None or vector is None or _identity(current) != _identity(focused):
        _fail('row_leaf_connection_missing')
    values = current_state['values']
    child_absent = '_isChildFocused' not in values and leaf_class in (COMBO, BINDING_BUTTON, SLIDER)
    if values.get('_isFocused') is not True or not (values.get('_isChildFocused') is False or child_absent):
        _fail('current_leaf_focus_not_verified')
    if (leaf_class == OPTION_ROW) != (_identity(current) == _identity(row)):
        _fail('group_leaf_is_not_selected_logical_row')
    if row['display'] not in {node['address'] for node in paths_to_root[current['display']]}:
        _fail('focus_leaf_not_in_selected_row_parent_path')

    binding_scope = (_binding_focus_peers(packet, descriptions, row, current)
                     if leaf_class == BINDING_BUTTON else None)
    caption, caption_source = _text_path(packet, row, paths_to_root[row['display']], (
        ('_skin', 'frontend.skins::AbstractOptionItemSkin', False),
        ('label', 'core.components::Label', False),
        ('_skin', 'elite.skins::TextAreaSkin', False),
        ('textField', None, True),
    ), allow_empty=False)
    value, value_source, value_state = None, None, 'unknown'
    if leaf_class in (COMBO, BINDING_BUTTON):
        skin_class, field = (('frontend.skins::OptionComboBoxSkin', 'labelField') if leaf_class == COMBO else
                             ('frontend.skins::MenuListButtonSkin', 'bindingIconField'))
        value, value_source = _text_path(packet, current, paths_to_root[current['display']],
            (('_skin', skin_class, False), (field, None, True)), allow_empty=True)
        value_state = 'observed_text' if value else 'observed_empty_text'
    fields = {name: _boolean_field(packet, current, current_state, name)
              for name in ('_enabled', '_isFocused', '_selectable')}
    return {
        'schema': 1, 'kind': 'control_options_focused_control_candidate',
        'build_id': BUILD_ID, 'source': 'native_research',
        'status': 'pending_packet_validation', 'product_eligible': False,
        'native_class': leaf_class, 'role_candidate': LEAF_ROLES[leaf_class],
        'role_source': 'exact_current_class_research_mapping',
        'label': caption, 'label_source': caption_source,
        'value': value, 'value_state': value_state, 'value_source': value_source,
        'expanded': None, 'expanded_state': 'unknown',
        'enabled': fields['_enabled']['value'], 'focused': fields['_isFocused']['value'],
        'selectable': fields['_selectable']['value'], 'fields': fields,
        'row': {**packet.describe(row), 'values': row_state['values']},
        'leaf': packet.describe(current), 'option_list': packet.describe(option_list),
        'index_zero_based': index, 'position': index + 1, 'count': len(rows),
        'position_scope': 'current_visibleItemRenderers_vector',
        'total_count': None, 'full_list_extent_verified': False,
        'logical_order_verified': True, 'current_row_membership_verified': True,
        'logical_renderer_vector': vector, 'focus_chain': path,
        'binding_focus_scope': binding_scope,
        'visible_within_root': True, 'visible_in_game': None,
        'active_view_verified': False, 'modal_order_verified': False, 'controls_usable': False,
        'generation': None, 'object_lifetime': 'unproven', 'atomic_snapshot': False, 'aba_excluded': False,
        'caller_native_end_required': True, 'caller_dependency_recheck_required': True,
        'caller_owner_recheck_required': True, 'caller_coordinator_recheck_required': True,
    }
