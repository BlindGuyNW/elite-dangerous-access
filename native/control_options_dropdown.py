"""Current ControlOptions dropdown research, using named bindings only.

``read_focused_dropdown(packet, chain, focus)`` consumes a ControlOptionsPacket,
the caller's freshly checked Resource/Movie/root chain, and the current named
FocusManager reference.  It makes no process, input, VM, or output call.

The closed 2026-11-04 preset observations establish the exact class path:
MenuListButton -> _parentFocusElement VMenu -> _parentFocusElement
ComboBoxItemRenderer -> _skin OptionComboBoxSkin.  The skin has _vMenu,
_comboBoxItemRenderer and labelField bindings.  The menu can be displayed in a
separate popup branch: its display is NOT assumed to descend from the Combo.
Both branches must currently belong to the same checked root.

The first dropdown capture rejected the assumed _menuVisible==true condition:
the currently read Boolean was false while the coordinator observed the list.
That unfinished packet stays diagnostic only.  _menuVisible is preserved as a
raw named field, not interpreted as expansion; expanded remains unknown.
The completed caption-parent captures establish the separate logical chain
Combo -> Box -> HSqueezePane -> HBox -> OptionItemRenderer.  Every edge must
also agree with current display ancestry, followed by the typed caption path.

The existing build-locked logical_renderers and _text_path helpers check native
Vector/AS3/display/TextField layouts.  This module never supplies field offsets,
saved object addresses, child indices, a preset name, or a fixed row count.

Every return is pending.  The caller must discard it if uncached dependency and
owner-chain rechecks, native packet end, or coordinator checks fail.  A selected
Combo index is not automatically a visible Vector index or a persisted game
setting.  A displayed value, local menu focus, and raw selection state remain
separate evidence; global focus, modality, lifetime and product use stay unknown.
"""
from __future__ import annotations

import math
import time

from native.control_options_semantics import _join_checked_paths, _text_path
from native.current_menu_probe import BUILD_ID, number

ROOT_CLASS = 'OptionScreen2App'
BUTTON_CLASS = 'frontend.components::MenuListButton'
MENU_CLASS = 'core.components::VMenu'
COMBO_CLASS = 'frontend.components::ComboBoxItemRenderer'
COMBO_SKIN_CLASS = 'frontend.skins::OptionComboBoxSkin'
BUTTON_SKIN_CLASS = 'frontend.skins::MenuListButtonSkin'
CAPTION_PARENTS = ('core.components::Box', 'core.components::HSqueezePane',
                   'core.components::HBox', 'frontend.components::OptionItemRenderer')


def _fail(reason):
    raise ValueError('control_options_dropdown_' + reason)


def _identity(item):
    if not isinstance(item, dict):
        _fail('instance_description_invalid')
    try:
        result = tuple(number(item[key]) for key in ('as3', 'traits', 'display'))
    except (KeyError, ValueError, TypeError):
        _fail('instance_description_invalid')
    if any(value <= 0 or value & 7 for value in result):
        _fail('instance_description_invalid')
    return result


def _same(left, right):
    if _identity(left) != _identity(right):
        _fail('current_reference_identity_mismatch')


def _field(packet, item, name, kind):
    value = packet.value(item, name, kind)
    if (kind == 'boolean' and type(value) is not bool or
            kind == 'int32' and type(value) is not int):
        _fail('current_field_value_unknown')
    return {'name': name, 'state': 'observed',
            **packet.field_result(item, name, kind, value)}


def _no_child_focus(packet, item):
    """An absent child-focus field is supported only for the exact leaf class."""
    catalog = packet.ensure_catalog(item['traits'], item['as3'])
    matches = [row for group in catalog['containers'] for row in group['slots']
               if row.get('name') == '_isChildFocused']
    if not matches:
        return {'state': 'absent_on_exact_supported_leaf'}
    if len(matches) != 1 or matches[0]['storage'] != 'boolean':
        _fail('leaf_child_focus_metadata_ambiguous')
    field = _field(packet, item, '_isChildFocused', 'boolean')
    if field['value'] is not False:
        _fail('leaf_has_child_focus')
    return field


def _caption(packet, combo, combo_path, root):
    current, current_path = combo, combo_path
    owners = [packet.describe(combo)]
    for wanted_class in CAPTION_PARENTS:
        parent = packet.reference(current, '_parentFocusElement', wanted_class=wanted_class)
        parent_path = packet.ascend(parent['display'], root['display'])
        joined = _join_checked_paths(packet, packet.ascend(current['display'], parent['display']), parent_path)
        if [node['address'] for node in joined] != [node['address'] for node in current_path]:
            _fail('caption_logical_parent_not_in_current_display_path')
        fields = {name: _field(packet, parent, name, 'boolean')
                  for name in ('_isFocused', '_isChildFocused')}
        if fields['_isFocused']['value'] is not False or fields['_isChildFocused']['value'] is not True:
            _fail('caption_parent_child_focus_scope_unknown')
        owners.append({'via': '_parentFocusElement', **packet.describe(parent), 'fields': fields})
        current, current_path = parent, parent_path
    text, source = _text_path(packet, current, current_path, (
        ('_skin', 'frontend.skins::AbstractOptionItemSkin', False),
        ('label', 'core.components::Label', False),
        ('_skin', 'elite.skins::TextAreaSkin', False),
        ('textField', None, True),
    ), allow_empty=False)
    source.update(caption_owner=packet.describe(current), logical_owner_path=owners,
                  logical_parent_display_membership_verified=True)
    return text, source


def read_focused_dropdown(packet, chain, focus, *, max_rows=32,
                          max_reads=4096, max_seconds=3, defer_displayed_value=False):
    """Return a pending local dropdown candidate or raise; never guess selection.

    ``focus`` is the whole current_focus dictionary from the named FocusManager
    reader, not an address supplied by a user or a saved capture.  All references
    are reacquired through their actual owner slots in this packet.  Limits are
    additional to, and cannot enlarge, the caller's packet limits.
    """
    if (type(defer_displayed_value) is not bool or
            type(max_rows) is not int or not 1 <= max_rows <= 32 or
            type(max_reads) is not int or not 1 <= max_reads <= 6000 or
            isinstance(max_seconds, bool) or not isinstance(max_seconds, (int, float)) or
            not math.isfinite(max_seconds) or not 0 < max_seconds <= 3):
        _fail('limits_invalid')
    started, first_read = time.monotonic(), packet.io.count

    def budget():
        if packet.io.count - first_read > max_reads or time.monotonic() - started >= max_seconds:
            _fail('read_or_time_budget_exceeded')

    if (not isinstance(chain, dict) or not isinstance(focus, dict) or
            focus.get('source') != 'current_named_FocusManager_reference' or
            any(focus.get(key) is not True for key in (
                'strong_reference_verified', 'display_bridge_roundtrip_verified',
                'same_current_root_membership_verified'))):
        _fail('current_named_focus_required')
    evidence = focus.get('class', {})
    if (not isinstance(evidence, dict) or evidence.get('build_id') != BUILD_ID or
            evidence.get('qualified_name') != BUTTON_CLASS):
        _fail('current_focus_class_or_build_unknown')
    root = packet.from_display(number(chain['root']), number(chain['root_owner_slot']),
                               wanted_class=ROOT_CLASS)
    _same(root, focus.get('root'))
    root_fields = {name: _field(packet, root, name, 'boolean')
                   for name in ('isOpen', 'isClosing')}
    if root_fields['isOpen']['value'] is not True or root_fields['isClosing']['value'] is not False:
        _fail('root_not_open')
    leaf = packet.instance(number(focus['as3']), number(focus['owner_slot']),
                           expected=focus, wanted_class=BUTTON_CLASS)
    # The checked local popup hierarchy and its logical owner are independent.
    menu = packet.reference(leaf, '_parentFocusElement', wanted_class=MENU_CLASS)
    menu_path = packet.ascend(menu['display'], root['display'])
    packet.ascend(leaf['display'], menu['display'])
    combo = packet.reference(menu, '_parentFocusElement', wanted_class=COMBO_CLASS)
    combo_path = packet.ascend(combo['display'], root['display'])
    skin = packet.reference(combo, '_skin', wanted_class=COMBO_SKIN_CLASS)
    skin_path = _join_checked_paths(packet, packet.ascend(skin['display'], combo['display']), combo_path)
    _same(packet.reference(skin, '_vMenu', wanted_class=MENU_CLASS), menu)
    _same(packet.reference(skin, '_comboBoxItemRenderer', wanted_class=COMBO_CLASS), combo)
    combo_fields = {name: _field(packet, combo, name, 'boolean')
                    for name in ('_menuVisible', '_isFocused', '_enabled', '_focusable', '_selectable')}
    combo_fields['_selectedIndex'] = _field(packet, combo, '_selectedIndex', 'int32')
    combo_fields['_menuVisible']['semantic_meaning'] = 'unknown_not_equated_to_expansion'
    if combo_fields['_isFocused']['value'] is not False:
        _fail('combo_own_focus_conflicts_with_menu_leaf_scope')
    if combo_fields['_selectedIndex']['value'] < -1:
        _fail('combo_selected_index_invalid')
    menu_fields = {name: _field(packet, menu, name, 'boolean')
                   for name in ('_isFocused', '_isChildFocused', '_enabled', '_focusable', '_filteredItemsInvalid')}
    menu_fields['_focusedIndex'] = _field(packet, menu, '_focusedIndex', 'int32')
    if menu_fields['_isFocused']['value'] is not False or menu_fields['_isChildFocused']['value'] is not True:
        _fail('menu_child_focus_scope_unknown')
    if menu_fields['_filteredItemsInvalid']['value'] is not False:
        _fail('menu_filtered_items_pending')
    renderer = packet.reference(menu, '_itemRendererContainer')
    renderer_path = _join_checked_paths(packet, packet.ascend(renderer['display'], menu['display']), menu_path)
    rows, vector = packet.logical_renderers(menu, renderer, wanted_class=BUTTON_CLASS)
    raw_index = menu_fields['_focusedIndex']['value']
    if not rows or len(rows) > max_rows or raw_index < 0:
        _fail('visible_vector_count_or_focus_index_invalid')
    # The menu index may address filtered data, while this Vector contains only
    # the currently materialized rows. Find the current named focus by exact
    # identity; do not clamp/subtract the raw index or infer a total position.
    matches = [i for i, (item, _, _) in enumerate(rows) if _identity(item) == _identity(leaf)]
    if len(matches) != 1:
        _fail('named_focus_visible_renderer_not_unique')
    index = matches[0]
    budget()
    options, focused_indices = [], []
    for logical_index, (item, _, _) in enumerate(rows):
        budget()
        _same(packet.reference(item, '_parentFocusElement', wanted_class=MENU_CLASS), menu)
        row_path = _join_checked_paths(packet, packet.ascend(item['display'], renderer['display']), renderer_path)
        fields = {name: _field(packet, item, name, 'boolean')
                  for name in ('_isFocused', '_enabled', '_focusable', '_selectable', '_toggled')}
        fields['_disabledState'] = _field(packet, item, '_disabledState', 'int32')
        child_focus = _no_child_focus(packet, item)
        if fields['_isFocused']['value']:
            focused_indices.append(logical_index)
        text, source = _text_path(packet, item, row_path, (
            ('_skin', BUTTON_SKIN_CLASS, False), ('labelField', None, True)), allow_empty=False)
        row_skin = packet.instances[number(source['named_path'][0]['instance']['as3'])]
        _same(packet.reference(row_skin, '_button', wanted_class=BUTTON_CLASS), item)
        options.append({'instance': packet.describe(item), 'label': text, 'label_source': source,
                        'index_zero_based': logical_index, 'position': logical_index + 1,
                        'fields': fields, 'child_focus': child_focus,
                        'focused': fields['_isFocused']['value'], 'selected': None,
                        'activation_available': None})
    if focused_indices != [index]:
        _fail('unique_focus_and_named_visible_renderer_disagree')
    _same(rows[index][0], leaf)
    caption, caption_source = _caption(packet, combo, combo_path, root)
    if defer_displayed_value:
        field = packet.reference(skin, 'labelField', text=True)
        field_path = _join_checked_paths(packet, packet.ascend(field['display'], skin['display']), skin_path)
        displayed_value = None
        displayed_source = {'text_field': packet.describe(field),
            'display_path_to_root': [hex(node['address']) for node in field_path],
            'parent_path_validation': 'joined_checked_parent_membership_segments',
            'source': 'current_named_text_field_pending_late_body_read'}
    else:
        displayed_value, displayed_source = _text_path(packet, skin, skin_path,
            (('labelField', None, True),), allow_empty=True)
    budget()
    return {
        'schema': 1, 'kind': 'control_options_dropdown_candidate', 'build_id': BUILD_ID,
        'source': 'native_research', 'status': 'pending_packet_validation',
        'product_eligible': False, 'root': packet.describe(root), 'root_fields': root_fields,
        'combo': packet.describe(combo), 'combo_skin': packet.describe(skin),
        'menu': packet.describe(menu), 'renderer': packet.describe(renderer),
        'combo_fields': combo_fields, 'menu_fields': menu_fields,
        'label': caption, 'label_source': caption_source, 'label_state': 'observed_current_caption_owner',
        'role_candidate': 'choice', 'expanded': None, 'expanded_state': 'unknown',
        'linked_visible_menu_present': True,
        'linked_visible_menu_source': 'current_named_focus_menu_skin_and_root_membership',
        'displayed_value': displayed_value, 'displayed_value_source': displayed_source,
        'displayed_value_state': 'pending_late_text' if defer_displayed_value else 'observed_text',
        'selected_index_raw': combo_fields['_selectedIndex']['value'],
        'selected_index_scope': 'current_ComboBoxItemRenderer_selectedIndex',
        'selected_option_index_zero_based': None, 'selection_to_visible_vector_verified': False,
        'persisted_setting_value': None, 'persisted_setting_verified': False,
        'options': options, 'focused_option': options[index],
        'focused_index_zero_based': index, 'position': index + 1, 'count': len(options),
        'menu_focus_index_raw': raw_index, 'menu_focus_index_semantics_verified': False,
        'menu_index_to_visible_vector_verified': False,
        'position_scope': 'current_visibleItemRenderers_vector', 'total_count': None,
        'full_list_extent_verified': False, 'logical_renderer_vector': vector,
        'unique_local_focus_verified': True, 'named_focus_reference_match': True,
        'visible_within_root': True, 'visible_in_game': None,
        'logical_owner_and_skin_menu_roundtrip_verified': True,
        'menu_display_descends_from_combo_required': False,
        'activation_available': None, 'current_input_target_verified': False,
        'global_focus_verified': False, 'active_view_verified': False, 'modal_order_verified': False,
        'generation': None, 'object_lifetime': 'unproven', 'atomic_snapshot': False, 'aba_excluded': False,
        'caller_native_end_required': True, 'caller_dependency_recheck_required': True,
        'caller_owner_recheck_required': True, 'caller_coordinator_recheck_required': True,
        'helper_read_count': packet.io.count - first_read,
    }
