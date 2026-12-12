"""Current focused action inside a registered SessionPanel."""
from native.current_menu_probe import BUILD_ID, number
from native.menu_discovery import TEXT_COLLECTION_CONTRACT
from native.session_panel_semantics import SESSION_LIST, SESSION_PANEL, current_session_panel


INFO_BUTTON = 'components.itemRenderers::InfoPaneButton'
INFO_SKIN = 'elite.skins::ButtonSkin'
INFO_PANE = 'core.components::VDataPane'
FOCUS_BOX = 'core.components::Box'
BACK_BUTTON = 'components.itemRenderers::HomeButton'
BACK_SKIN = 'frontend.skins::GlowingButtonSkin'
BACK_CONTAINER = 'core.components::Container'


def _branch_focus(packet, item, *, child_focused, reason):
    fields = {name: packet.field_result(item, name, 'boolean', packet.value(item, name, 'boolean'))
              for name in ('_isFocused', '_isChildFocused')}
    if fields['_isFocused']['value'] is not False or fields['_isChildFocused']['value'] is not child_focused:
        raise ValueError(reason)
    return fields


def _memberships(packet, path):
    return [packet.memberships[child['address'], parent['address']] for child, parent in zip(path, path[1:])]


def read_session_action(packet, chain, named):
    """Join current named focus, logical parents, owned pane and display members."""
    root, panel, membership = current_session_panel(packet)
    button_class = named['class']['qualified_name']
    if button_class not in (INFO_BUTTON, BACK_BUTTON):
        raise ValueError('session_action_class_unsupported')
    info_action = button_class == INFO_BUTTON

    vlist = packet.reference(panel, 'list', wanted_class=SESSION_LIST)
    list_path = packet.ascend(vlist['display'], root['display'], required=panel['display'])
    list_fields = _branch_focus(packet, vlist, child_focused=False, reason='session_action_list_still_focused')
    pane = packet.reference(panel, 'infoPane', wanted_class=INFO_PANE)
    pane_fields = _branch_focus(packet, pane, child_focused=info_action,
                                reason='session_action_info_pane_focus_unverified')
    pane_path = packet.ascend(pane['display'], root['display'], required=panel['display'])

    button = packet.instance(number(named['as3']), number(named['owner_slot']),
                             expected=named, wanted_class=button_class)
    if not info_action:
        button = packet.reference(panel, 'back', expected=button, wanted_class=BACK_BUTTON)
    focused = packet.value(button, '_isFocused', 'boolean')
    if focused is not True:
        raise ValueError('session_action_button_focus_unverified')
    parent = packet.reference(button, '_parentFocusElement', wanted_class=FOCUS_BOX if info_action else BACK_CONTAINER)
    parent_fields = _branch_focus(packet, parent, child_focused=True,
                                  reason='session_action_parent_focus_unverified')
    if info_action:
        logical_pane = packet.reference(parent, '_parentFocusElement', expected=pane, wanted_class=INFO_PANE)
        active_branch = (button['display'], parent['display'], pane['display'])
        skin_class = INFO_SKIN
        evidence = {'action_scope': 'info_pane', 'box': {**packet.describe(parent), 'fields': parent_fields},
                    'logical_info_pane': packet.describe(logical_pane),
                    'box_parent_binding': packet.field_result(parent, '_parentFocusElement', 'reference_wrapper',
                                                             hex(pane['as3']))}
    else:
        logical_panel = packet.reference(parent, '_parentFocusElement', expected=panel, wanted_class=SESSION_PANEL)
        active_branch = (button['display'], parent['display'])
        skin_class = BACK_SKIN
        evidence = {'action_scope': 'panel_back', 'container': {**packet.describe(parent), 'fields': parent_fields},
                    'logical_panel': packet.describe(logical_panel),
                    'container_parent_binding': packet.field_result(parent, '_parentFocusElement',
                                                                     'reference_wrapper', hex(panel['as3'])),
                    'back_binding': packet.field_result(panel, 'back', 'reference_wrapper', hex(button['as3']))}

    action_path = packet.ascend(button['display'], root['display'], required=panel['display'])
    action_displays = tuple(node['address'] for node in action_path)
    list_displays = tuple(node['address'] for node in list_path)
    pane_displays = tuple(node['address'] for node in pane_path)
    required = (*active_branch, panel['display'])
    if (tuple(address for address in action_displays if address in required) != required
            or vlist['display'] in action_displays
            or any(address in list_displays for address in active_branch)
            or (info_action and action_displays[action_displays.index(pane['display']):] != pane_displays)
            or (not info_action and (pane['display'] in action_displays or
                                     any(address in pane_displays for address in active_branch)))):
        raise ValueError('session_action_display_branch_disagrees')

    skin = packet.reference(button, '_skin', wanted_class=skin_class)
    label = packet.reference(skin, 'labelField', text=True)
    text_path = packet.ascend(label['display'], root['display'], required=button['display'])
    text_displays = tuple(node['address'] for node in text_path)
    button_index = text_displays.index(button['display'])
    if skin['display'] not in text_displays[1:button_index] or text_displays[button_index:] != action_displays:
        raise ValueError('session_action_label_ancestry_disagrees')

    selected = {**packet.describe(button), 'visible_within_root': True,
        'fields': {'_isFocused': packet.field_result(button, '_isFocused', 'boolean', focused)},
        'label': None, 'label_to_renderer': [hex(address) for address in text_displays[:button_index + 1]],
        'label_to_root': [hex(address) for address in text_displays]}
    packet.defer_named_text(selected, 'label', button, skin, label, 'labelField', selected['label_to_root'])

    def validate_text():
        packet.require_deferred_text(selected, 'label', 'session_action_label_invalid')

    packet.io.pending_text_validators.append(validate_text)
    return {'status': 'supported_session_action', 'kind': 'current_session_panel_action_candidate',
        **evidence, 'build_id': BUILD_ID, 'product_eligible': False,
        'text_collection_contract': TEXT_COLLECTION_CONTRACT, 'chain': chain,
        'root': packet.describe(root), 'panel': packet.describe(panel), 'panel_membership': membership,
        'list': {**packet.describe(vlist), 'fields': list_fields},
        'list_binding': packet.field_result(panel, 'list', 'reference_wrapper', hex(vlist['as3'])),
        'list_display_path': [hex(address) for address in list_displays],
        'list_display_memberships': _memberships(packet, list_path),
        'info_pane': {**packet.describe(pane), 'fields': pane_fields},
        'info_pane_binding': packet.field_result(panel, 'infoPane', 'reference_wrapper', hex(pane['as3'])),
        'info_pane_display_path': [hex(address) for address in pane_displays],
        'info_pane_display_memberships': _memberships(packet, pane_path),
        'button_parent_binding': packet.field_result(button, '_parentFocusElement', 'reference_wrapper',
                                                     hex(parent['as3'])),
        'action_display_path': [hex(address) for address in action_displays],
        'action_display_memberships': _memberships(packet, action_path),
        'focused_candidate': selected}
