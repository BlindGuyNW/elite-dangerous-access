"""Current settings-owned DialogBox research, independent of DialogBoxApp.

The 2026-11-04 closed metadata observations establish this supported path:
OptionScreen2App.content -> components::Content.dialogBox ->
frontend.components::DialogBox._skin -> AbstractDialogBoxSkin.buttons HMenu.
This reader reacquires those named fields and both skin owner backlinks now.
It never reuses an Activity address, assumes every HMenu is a dropdown, or
uses the unrelated DialogBoxApp handler/timeline implementation.

``read_settings_dialog(packet, chain, named_focus)`` returns (result, pending).
Each pending entry is (packet, typed_text_item, target_dict, field_name), ready
for the caller's existing pending_late_texts list. The result is JSON-safe;
no TextField body is read here. After io.recheck(), use read_late_text for every
entry and validate_settings_dialog_text(result). All metadata and text remain
provisional until the same caller rechecks the current owner/root, validates
native packet end and coordinator identity, and discards the whole result on
failure. Rechecks do not establish atomicity, ABA exclusion, or global modality.

Raw Boolean/int fields are observations, not effective activation permission.
Visible-Vector positions are not full-list positions. No process, VM function,
input, speech, filesystem, or cached capture is accessed by this module.
"""
from __future__ import annotations

import math
import time
from types import SimpleNamespace

from native.control_options_probe import ControlOptionsPacket
from native.control_options_semantics import _join_checked_paths
from native.current_menu_probe import BUILD_ID, number
from native.current_object_fields import read_current_object_fields
from native.menu_watch_probe import _SourceBlocks

ROOT_CLASS = 'OptionScreen2App'
CONTENT_CLASS = 'components::Content'
DIALOG_CLASS = 'frontend.components::DialogBox'
DIALOG_SKIN_CLASS = 'frontend.skins::AbstractDialogBoxSkin'
MENU_CLASS = 'core.components::HMenu'
BUTTON_CLASS = 'core.components::Button'
BUTTON_SKIN_CLASS = 'elite.skins::ButtonSkin'
LABEL_CLASS = 'core.components::Label'
TEXT_SKIN_CLASS = 'elite.skins::TextAreaSkin'


def _fail(reason):
    raise ValueError('settings_dialog_' + reason)


def _identity(item):
    if not isinstance(item, dict):
        _fail('identity_missing')
    try:
        identity = tuple(number(item[key]) for key in ('as3', 'traits', 'display'))
    except (KeyError, TypeError, ValueError):
        _fail('identity_invalid')
    if any(type(value) is not int or not 0 < value < 1 << 47 or value & 7 for value in identity):
        _fail('identity_invalid')
    return identity


def _same(left, right):
    # A reference may reach the same current instance through a different real
    # owner slot. All slots are read/checked; identity is S, Traits and display.
    if _identity(left) != _identity(right):
        _fail('owner_reference_identity_mismatch')


class _Reads:
    """One bounded metadata slice with a separate uncached reverse recheck."""
    def __init__(self, io, maximum, seconds):
        if (type(maximum) is not int or not 1 <= maximum <= 6000 or
                type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0 < seconds <= 3):
            _fail('limits_invalid')
        self.io, self.maximum, self.seconds = io, maximum, seconds
        self.started, self.count = time.monotonic(), 0
        self.dependencies, self.blocks = {}, _SourceBlocks()

    def deadline(self):
        elapsed = time.monotonic() - self.started
        if elapsed < 0 or elapsed >= self.seconds:
            _fail('time_budget_exceeded')

    def read(self, address, size, slot, owner, span):
        self.deadline()
        if (any(type(value) is not int for value in (address, size, slot, owner, span)) or
                not 0 < slot < 1 << 47 or slot & 7 or
                not 1 <= size <= 4096 or not 1 <= span <= 1048576 or
                not 0 < owner <= address < address + size <= owner + span < 1 << 47):
            _fail('read_bounds_invalid')
        key = address, size, slot, owner, span
        if key not in self.dependencies:
            self.dependencies[key] = self._read_uncached(key)
        return self.dependencies[key]

    def _read_uncached(self, key):
        self.deadline()
        if self.count >= self.maximum:
            _fail('read_budget_exceeded')
        self.count += 1
        raw = self.io.read(*key)
        self.deadline()
        address, size = key[:2]
        if not isinstance(raw, bytes) or len(raw) != size:
            _fail('short_or_invalid_read')
        try:
            self.blocks.remember((address, size), raw)
        except ValueError as error:
            raise ValueError('settings_dialog_dependency_bytes_changed') from error
        return raw

    def finish(self):
        for key, expected in reversed(tuple(self.dependencies.items())):
            if self._read_uncached(key) != expected:
                _fail('dependency_changed')
        self.deadline()


def _fields(packet, item, names, *, integers=()):
    fields = read_current_object_fields(packet, item, names)['fields']
    for name, field in fields.items():
        storage, value_type = ('int32', int) if name in integers else ('boolean', bool)
        if field['storage'] != storage or type(field['value']) is not value_type:
            _fail('field_storage_or_value_unknown:' + name)
    return fields


def _leaf_child_state(packet, item):
    catalog = packet.ensure_catalog(item['traits'], item['as3'])
    rows = [row for group in catalog['containers'] for row in group['slots']
            if row.get('name') == '_isChildFocused']
    if not rows:
        return {'state': 'absent_on_exact_core_Button'}
    field = _fields(packet, item, ['_isChildFocused'])['_isChildFocused']
    if field['value'] is not False:
        _fail('button_has_child_focus')
    return {'state': 'observed_false', 'field': field}


def _joined(packet, child, parent, parent_path):
    return _join_checked_paths(packet,
        packet.ascend(child['display'], parent['display']), parent_path)


def _text_field(packet, owner, path, field):
    item = packet.reference(owner, field, text=True)
    text_path = _joined(packet, item, owner, path)
    return item, {'text_field': packet.describe(item),
        'owner': packet.describe(owner), 'field_name': field,
        'display_path_to_root': [hex(node['address']) for node in text_path],
        'native_textfield_type_and_bridge_verified': True,
        'parent_path_validation': 'joined_checked_parent_membership_segments',
        'source': 'current_named_owner_and_native_TextField', 'text_body_read': False}


def read_settings_dialog(packet, chain, named_focus, *, max_rows=16,
                         max_reads=6000, max_seconds=3):
    """Return a metadata candidate and late-text work, never a ready dialog.

    The supplied named_focus must come from the current named FocusManager in
    this same chain/packet. The root and leaf identities are reread; the caller
    owns the upstream Resource/registry and final native/coordinator checks.
    This helper uses a fresh packet-local metadata cache keyed by the full
    owner read request. It rereads every dependency uncached in reverse order
    before returning. It restores the caller's phase even on failure.
    """
    if not isinstance(packet, ControlOptionsPacket) or not isinstance(chain, dict):
        _fail('current_options_packet_and_chain_required')
    if type(max_rows) is not int or not 1 <= max_rows <= 32:
        _fail('row_limit_invalid')
    io = packet.io
    session = getattr(io, 'session', None)
    packet_id = getattr(session, 'packet_id', None)
    if (type(packet_id) is not int or packet_id <= 0 or
            getattr(session, 'build_id', None) != BUILD_ID or
            getattr(session, 'module_base', None) != packet.base):
        _fail('current_native_packet_required')
    if (not isinstance(named_focus, dict) or
            named_focus.get('source') != 'current_named_FocusManager_reference' or
            any(named_focus.get(key) is not True for key in (
                'strong_reference_verified', 'display_bridge_roundtrip_verified',
                'same_current_root_membership_verified'))):
        _fail('current_named_focus_required')
    evidence = named_focus.get('class')
    if (not isinstance(evidence, dict) or evidence.get('build_id') != BUILD_ID or
            evidence.get('qualified_name') != BUTTON_CLASS):
        _fail('current_named_focus_class_or_build_mismatch')
    _identity(named_focus)
    view = _Reads(io, max_reads, max_seconds)
    fresh = ControlOptionsPacket(SimpleNamespace(read=view.read, limits=io.limits), packet.base)
    original_phase = io.phase
    io.phase = 'settings_dialog_collection'
    pending = []
    try:
        root = fresh.from_display(number(chain['root']), number(chain['root_owner_slot']),
                                  wanted_class=ROOT_CLASS)
        _same(root, named_focus.get('root'))
        root_fields = _fields(fresh, root, ['isOpen', 'isClosing'])
        if root_fields['isOpen']['value'] is not True or root_fields['isClosing']['value'] is not False:
            _fail('root_not_open')
        stage = number(chain['stage'])
        if (number(chain['root_owner_slot']) != stage + 0x110 or
                fresh.nodes[root['display']]['parent'] != stage or
                fresh.menu.pointer(stage, 0x110, root['display'] + 0x38, 0x118) != root['display']):
            _fail('current_root_stage_link_changed')
        root_path = fresh.ascend(root['display'], root['display'])
        content = fresh.reference(root, 'content', wanted_class=CONTENT_CLASS)
        content_path = _joined(fresh, content, root, root_path)
        dialog = fresh.reference(content, 'dialogBox', wanted_class=DIALOG_CLASS)
        dialog_path = _joined(fresh, dialog, content, content_path)
        dialog_fields = _fields(fresh, dialog, ['_isFocused', '_enabled', '_focusable'])
        if dialog_fields['_isFocused']['value'] is not False:
            _fail('dialog_own_focus_conflicts_with_button')
        skin = fresh.reference(dialog, '_skin', wanted_class=DIALOG_SKIN_CLASS)
        skin_path = _joined(fresh, skin, dialog, dialog_path)
        for name in ('_dialogBox', '_component'):
            _same(fresh.reference(skin, name, wanted_class=DIALOG_CLASS), dialog)
        menu = fresh.reference(skin, 'buttons', wanted_class=MENU_CLASS)
        menu_path = _joined(fresh, menu, skin, skin_path)
        menu_fields = _fields(fresh, menu,
            ['_isFocused', '_isChildFocused', '_enabled', '_focusable', '_filteredItemsInvalid', '_focusedIndex'],
            integers=('_focusedIndex',))
        if (menu_fields['_isFocused']['value'] is not False or
                menu_fields['_isChildFocused']['value'] is not True or
                menu_fields['_filteredItemsInvalid']['value'] is not False or
                menu_fields['_focusedIndex']['value'] < 0):
            _fail('menu_focus_or_filter_scope_unknown')
        leaf = fresh.instance(number(named_focus['as3']), number(named_focus['owner_slot']),
            expected=named_focus, wanted_class=BUTTON_CLASS)
        _same(fresh.reference(leaf, '_parentFocusElement', wanted_class=MENU_CLASS), menu)
        renderer = fresh.reference(menu, '_itemRendererContainer')
        renderer_path = _joined(fresh, renderer, menu, menu_path)
        rows, vector = fresh.logical_renderers(menu, renderer, wanted_class=BUTTON_CLASS)
        if not 1 <= len(rows) <= max_rows:
            _fail('current_visible_vector_count_limit')
        buttons, focused = [], []
        for index, (button, _display_slot, _display_index) in enumerate(rows):
            view.deadline()
            _same(fresh.reference(button, '_parentFocusElement', wanted_class=MENU_CLASS), menu)
            button_path = _joined(fresh, button, renderer, renderer_path)
            fields = _fields(fresh, button,
                ['_isFocused', '_enabled', '_focusable', '_selectable', '_toggled', '_disabledState'],
                integers=('_disabledState',))
            child_focus = _leaf_child_state(fresh, button)
            if fields['_isFocused']['value']:
                focused.append(index)
            button_skin = fresh.reference(button, '_skin', wanted_class=BUTTON_SKIN_CLASS)
            button_skin_path = _joined(fresh, button_skin, button, button_path)
            for name in ('_button', '_component'):
                _same(fresh.reference(button_skin, name, wanted_class=BUTTON_CLASS), button)
            text, text_source = _text_field(fresh, button_skin, button_skin_path, 'labelField')
            row = {'instance': fresh.describe(button), 'skin': fresh.describe(button_skin),
                'label': None, 'label_state': 'pending_late_text', 'label_source': text_source,
                'index_zero_based': index, 'position': index + 1, 'fields': fields,
                'child_focus': child_focus, 'focused': fields['_isFocused']['value'],
                'raw_enabled': fields['_enabled']['value'],
                'raw_focusable': fields['_focusable']['value'],
                'raw_selectable': fields['_selectable']['value'],
                'selected': None, 'activation_available': None}
            buttons.append(row)
            pending.append((fresh, text, row, 'label'))
        if len(focused) != 1 or _identity(rows[focused[0]][0]) != _identity(leaf):
            _fail('unique_button_focus_and_named_focus_disagree')
        result = {'schema': 1, 'kind': 'current_settings_dialog_candidate',
            'build_id': BUILD_ID, 'source': 'native_research',
            'state': 'pending_packet_validation', 'complete': False, 'pending': True,
            'native_packet_id': packet_id, 'root': fresh.describe(root), 'root_fields': root_fields,
            'content': fresh.describe(content), 'dialog': fresh.describe(dialog),
            'dialog_fields': dialog_fields, 'skin': fresh.describe(skin),
            'menu': fresh.describe(menu), 'menu_fields': menu_fields,
            'renderer': fresh.describe(renderer), 'logical_renderer_vector': vector,
            'title': None, 'title_state': 'pending_late_text',
            'body': None, 'body_state': 'pending_late_text',
            'buttons': buttons, 'focused_button': buttons[focused[0]],
            'focused_index_zero_based': focused[0], 'position': focused[0] + 1,
            'count': len(buttons), 'position_scope': 'current_visibleItemRenderers_vector',
            'total_count': None, 'full_list_extent_verified': False,
            'menu_focus_index_raw': menu_fields['_focusedIndex']['value'],
            'menu_index_to_visible_vector_verified': False,
            'current_root_dialog_ownership_verified': True,
            'current_skin_owner_backlinks_verified': True,
            'current_menu_and_renderer_membership_verified': True,
            'unique_local_button_focus_verified': True,
            'named_focus_and_owned_button_agree': True,
            'visible_within_root': True, 'visible_in_game': None,
            'role_candidate': 'dialog', 'role_source': 'current_exact_class_and_owned_button_menu',
            'text_validation_complete': False, 'activation_available': None,
            'active_input_owner_verified': False, 'input_delivery_verified': False,
            'global_focus_verified': False, 'modal_order_verified': False,
            'product_eligible': False, 'atomic_snapshot': False, 'aba_excluded': False,
            'object_lifetime': 'unproven', 'generation': None,
            'caller_uncached_recheck_required': True, 'caller_current_owner_recheck_required': True,
            'caller_late_text_required': True, 'caller_text_validation_required': True,
            'caller_native_end_required': True, 'caller_coordinator_recheck_required': True}
        for source_name, output_name in (('title', 'title'), ('dialog', 'body')):
            label = fresh.reference(skin, source_name, wanted_class=LABEL_CLASS)
            label_path = _joined(fresh, label, skin, skin_path)
            text_skin = fresh.reference(label, '_skin', wanted_class=TEXT_SKIN_CLASS)
            text_skin_path = _joined(fresh, text_skin, label, label_path)
            for name in ('_textArea', '_component'):
                _same(fresh.reference(text_skin, name, wanted_class=LABEL_CLASS), label)
            text, source = _text_field(fresh, text_skin, text_skin_path, 'textField')
            source.update(label=fresh.describe(label), skin=fresh.describe(text_skin),
                          dialog_skin_field=source_name)
            result[output_name + '_source'] = source
            pending.append((fresh, text, result, output_name))
        text_ids = [_identity(item) for _p, item, _target, _field in pending]
        if len(set(text_ids)) != len(text_ids):
            _fail('distinct_text_roles_share_current_textfield')
        view.finish()
        if (io.session is not session or session.packet_id != packet_id or
                session.module_base != packet.base or session.build_id != BUILD_ID):
            _fail('native_packet_changed')
        result.update(read_count=view.count, elapsed_seconds=time.monotonic() - view.started,
            all_helper_dependencies_rechecked=True,
            used_bindings=list(fresh.used_bindings.values()))
        view.deadline()
        # Late TextField reads must use the caller's original io/session and
        # saved-byte set, not an independent reader or a replacement packet.
        fresh.io = io
        fresh.menu.io = io
        return result, pending
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError('settings_dialog_current_evidence_shape_invalid') from error
    finally:
        io.phase = original_phase


def validate_settings_dialog_text(result):
    """Validate completed late slices; still requires outer end/owner gates.

    Caller uses the existing late loop to fill field, field_state and
    field_late_observation for every pending tuple, then calls this function.
    This never changes complete/product flags or authenticates supplied JSON.
    """
    try:
        if (result.get('kind') != 'current_settings_dialog_candidate' or
                result.get('build_id') != BUILD_ID or result.get('complete') is not False or
                result.get('product_eligible') is not False or result.get('pending') is not True):
            _fail('text_candidate_scope_invalid')
        packet_id = result['native_packet_id']
        buttons = result['buttons']
        if type(packet_id) is not int or packet_id <= 0 or not isinstance(buttons, list) or not 1 <= len(buttons) <= 32:
            _fail('text_candidate_shape_invalid')
        targets = [(result, 'title'), (result, 'body')] + [(row, 'label') for row in buttons]
        text_ids = []
        for target, field in targets:
            value = target[field]
            observed = target[field + '_late_observation']
            source = target[field + '_source']['text_field']
            text_ids.append(_identity(source))
            if (not isinstance(value, str) or not value.strip() or '\0' in value or
                    target[field + '_state'] != 'observed_text_pending_native_end' or
                    not isinstance(observed, dict) or observed.get('text') != value or
                    observed.get('build_id') != BUILD_ID or
                    observed.get('native_packet_id') != packet_id or
                    observed.get('dependency_rechecks_complete') is not True or
                    observed.get('state') != 'pending_native_packet_end' or
                    observed.get('product_eligible') is not False):
                _fail('late_text_missing_invalid_or_wrong_packet')
            for name in ('as3', 'owner_slot', 'traits', 'display'):
                if number(source[name]) != number(observed['instance'][name]):
                    _fail('late_text_source_identity_changed')
        if len(set(text_ids)) != len(text_ids):
            _fail('late_text_roles_share_source')
        focused = [row for row in buttons if row.get('focused') is True]
        if len(focused) != 1 or _identity(focused[0]['instance']) != _identity(result['focused_button']['instance']):
            _fail('late_text_focused_button_changed')
        if result['focused_button'].get('label') != focused[0]['label']:
            _fail('late_text_focused_label_disagrees')
        result['text_validation_complete'] = True
        return result
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError('settings_dialog_late_text_evidence_shape_invalid') from error
