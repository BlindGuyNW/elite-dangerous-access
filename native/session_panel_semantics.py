"""Current SessionPanel list rows from a registered, opened MainMenuApp."""
from native.current_menu_probe import BUILD_ID, number
from native.focus_manager_domain import DomainReader
from native.menu_discovery import TEXT_COLLECTION_CONTRACT


SESSION_PANEL = 'components.panels::SessionPanel'
SESSION_LIST = 'core.components::VList'
SESSION_ROW = 'components.itemRenderers::SessionPanelListButton'
SESSION_SKIN = 'skins::SessionPanelListButtonSkin'
PREVIEW_LABEL = 'core.components::Label'
PREVIEW_SKIN = 'elite.skins::TextAreaSkin'


def current_session_panel(packet):
    """Return the typed root and panel from this packet's opened unique view."""
    home = packet.artifacts['home-summary.json']
    root = packet.instances[number(home['root_app']['as3'])]
    panel = packet.instances[number(home['panel']['as3'])]
    if packet.class_name(panel) != SESSION_PANEL:
        raise ValueError('session_list_panel_unsupported')
    return root, panel, packet.memberships[panel['display'], number(home['inner']['display'])]


def preview_binding_namespace(packet, item, name, expected_kind, expected_uri):
    """Check the current unique SlotInfo QName from its own row anchor."""
    packet.binding(item['traits'], item['as3'], name, 'reference_wrapper')
    rows = [row for container in packet.current_catalogs[item['traits']]['containers']
            for row in container['slots'] if row.get('name') == name]
    if len(rows) != 1:
        raise ValueError('session_preview_binding_not_unique')
    row = rows[0]
    address, namespace = number(row['row_address']), number(row['namespace_pointer'])
    previous = packet.io.phase
    try:
        packet.io.phase = 'current_session_preview_namespace'
        view = DomainReader(packet.io.read, packet.base, 80, 3)
        proof = view.namespace(namespace, address + 24, expected_uri)
        if proof['kind_low4'] != expected_kind:
            raise ValueError('session_preview_namespace_mismatch')
        view.finish()
    finally:
        packet.io.phase = previous
    return {'name': name, 'row_address': hex(address), 'namespace': proof}


def read_session_preview(packet, root, panel):
    """Current panel-owned preview text; never a row selection inference.

    The caller must execute pending late reads, their validators, owner-chain
    recheck and native end before using this provisional research candidate.
    """
    label = packet.reference(panel, 'rightHandSubHeading', wanted_class=PREVIEW_LABEL)
    label_path = packet.ascend(label['display'], root['display'], required=panel['display'])
    panel_qname = preview_binding_namespace(packet, panel, 'rightHandSubHeading', 0, '')
    skin = packet.reference(label, '_skin', wanted_class=PREVIEW_SKIN)
    skin_path = packet.ascend(skin['display'], label['display'])
    skin_qname = preview_binding_namespace(packet, label, '_skin', 1, 'core.components:UIComponent')
    text = packet.reference(skin, 'textField', text=True)
    text_qname = preview_binding_namespace(packet, skin, 'textField', 0, '')
    text_path = packet.ascend(text['display'], root['display'], required=label['display'])
    if (skin['display'] not in [node['address'] for node in text_path]
            or panel['display'] not in [node['address'] for node in text_path]):
        raise ValueError('session_preview_display_path_disagrees')
    memberships = {}
    for path in (label_path, skin_path, text_path):
        for child, parent in zip(path, path[1:]):
            key = (child['address'], parent['address'])
            memberships[key] = packet.memberships[key]
    title = {'kind': 'current_session_preview_candidate', 'title': None,
             'selected': None, 'product_eligible': False,
             'binding_qnames': [panel_qname, skin_qname, text_qname],
             'panel_binding': packet.field_result(panel, 'rightHandSubHeading', 'reference_wrapper', hex(label['as3'])),
             'label': packet.describe(label),
             'label_to_root': [hex(node['address']) for node in label_path],
             'skin_to_label': [hex(node['address']) for node in skin_path],
             'text_to_root': [hex(node['address']) for node in text_path],
             'display_memberships': list(memberships.values())}
    packet.defer_named_text(title, 'title', label, skin, text, 'textField', title['text_to_root'])
    packet.io.pending_text_validators.append(
        lambda: packet.require_deferred_text(title, 'title', 'session_preview_title_invalid'))
    return title


def read_session_list(packet, chain, named, *, training_list_impl=False, training_provider_selection=False,
                      _focused_text_only=False):
    """Join current logical rows, display membership and the named focused row."""
    if (type(training_provider_selection) is not bool or
            training_provider_selection and training_list_impl is not True):
        raise ValueError('session_training_provider_selection_options_invalid')
    if type(_focused_text_only) is not bool or _focused_text_only and training_list_impl:
        raise ValueError('session_private_focused_text_options_invalid')
    root, panel, membership = current_session_panel(packet)
    vlist = packet.reference(panel, 'list', wanted_class=SESSION_LIST)
    list_path = packet.ascend(vlist['display'], root['display'], required=panel['display'])
    fields = {name: packet.field_result(vlist, name, kind, packet.value(vlist, name, kind))
              for name, kind in (('_isFocused', 'boolean'), ('_isChildFocused', 'boolean'), ('_focusedIndex', 'int32'))}
    if fields['_isFocused']['value'] is not False or fields['_isChildFocused']['value'] is not True:
        raise ValueError('session_list_child_focus_unverified')

    # This structural container has a verified instance/Display bridge. Its
    # Traits layout does not support the custom AS3 QName reader.
    renderer = packet.reference(vlist, '_itemRendererContainer')
    if renderer['instance_vtable_rva'] != 0x4e15998:
        raise ValueError('session_list_renderer_native_type_unsupported')
    renderer_path = packet.ascend(renderer['display'], vlist['display'])
    rows, vector = packet.logical_renderers(vlist, renderer, wanted_class=SESSION_ROW)
    index = fields['_focusedIndex']['value']
    if type(index) is not int or not 0 <= index < len(rows):
        raise ValueError('session_list_focused_index_outside_visible_rows')
    selected = rows[index][0]
    if any(selected[k] != number(named[k]) for k in ('as3', 'traits', 'display')):
        raise ValueError('session_list_named_and_indexed_focus_disagree')
    focused_parent = packet.reference(selected, '_parentFocusElement', expected=vlist, wanted_class=SESSION_LIST)
    controls, focused = [], []
    for position, (row, display_slot, display_index) in enumerate(rows):
        display = row['display']
        focus = packet.value(row, '_isFocused', 'boolean')
        if focus:
            focused.append(position)
        collect_label = not _focused_text_only or position == index
        if collect_label:
            skin = packet.reference(row, '_skin', wanted_class=SESSION_SKIN)
            packet.ascend(skin['display'], display)
            label = packet.reference(skin, 'labelField', text=True)
            to_row = packet.ascend(label['display'], display, required=skin['display'])
            to_root = packet.ascend(label['display'], root['display'], required=display)
        control = {**packet.describe(row), 'index_zero_based': position, 'display_child_index': display_index,
            'display_owner_slot': hex(display_slot), 'visible_within_root': True,
            'fields': {'_isFocused': packet.field_result(row, '_isFocused', 'boolean', focus)},
            'label': None}
        if collect_label:
            control.update(label_to_renderer=[hex(node['address']) for node in to_row],
                           label_to_root=[hex(node['address']) for node in to_root])
        else:
            # The sibling label path originally supplied this row's ancestor
            # and renderer membership evidence. Keep it from the row itself.
            packet.ascend(display, root['display'], required=renderer['display'])
        if training_list_impl:
            control['fields']['_toggled'] = packet.field_result(
                row, '_toggled', 'boolean', packet.value(row, '_toggled', 'boolean'))
        if collect_label:
            packet.defer_named_text(control, 'label', row, skin, label, 'labelField', control['label_to_root'])
        controls.append(control)
    if focused != [index]:
        raise ValueError('session_list_index_and_unique_row_focus_disagree')

    text_rows = (controls[index],) if _focused_text_only else controls

    def validate_texts():
        for control in text_rows:
            packet.require_deferred_text(control, 'label', 'session_list_label_invalid')

    packet.io.pending_text_validators.append(validate_texts)
    preview = read_session_preview(packet, root, panel)
    research = {}
    if training_list_impl:
        from native.current_training_list_impl import read_training_list_impl
        research['training_list_impl_research'] = read_training_list_impl(
            packet, vlist, _visible_rows=(rows, vector),
            **({'_provider_selection': True} if training_provider_selection else {}))
    return {'status': 'supported_session_list', 'kind': 'current_session_panel_list_candidate',
        'build_id': BUILD_ID, 'product_eligible': False, 'chain': chain, 'root': packet.describe(root),
        'text_collection_contract': TEXT_COLLECTION_CONTRACT,
        'panel': packet.describe(panel), 'list': {**packet.describe(vlist), 'fields': fields},
        'panel_membership': membership,
        'list_binding': packet.field_result(panel, 'list', 'reference_wrapper', hex(vlist['as3'])),
        'focused_row_parent': packet.describe(focused_parent),
        'focused_row_parent_binding': packet.field_result(selected, '_parentFocusElement', 'reference_wrapper',
                                                           hex(focused_parent['as3'])),
        'list_display_path': [hex(node['address']) for node in list_path],
        'renderer': {**packet.describe(renderer), 'instance_vtable_rva': hex(renderer['instance_vtable_rva']),
                     'display_vtable_rva': hex(packet.nodes[renderer['display']]['vtable_rva']),
                     'display_bridge_roundtrip_verified': True, 'class': None},
        'renderer_binding': packet.field_result(vlist, '_itemRendererContainer', 'reference_wrapper', hex(renderer['as3'])),
        'renderer_display_path': [hex(node['address']) for node in renderer_path],
        'renderer_row_memberships': [packet.memberships[row['display'], renderer['display']] for row, _, _ in rows],
        'logical_renderer_vector': vector,
        'vector_binding': packet.field_result(vlist, '_visibleItemRenderers', 'reference_wrapper', vector['address']),
        'controls': controls, 'focused_index_zero_based': index, 'focused_candidate': controls[index],
        'preview_title': preview, **research}
