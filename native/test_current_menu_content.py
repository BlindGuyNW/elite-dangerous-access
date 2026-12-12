"""Synthetic builder records only; no process, filesystem, VM, input or NVDA."""
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
import json
import struct
import unittest
from unittest.mock import patch

from elite_access.product_provider import ProductContext
from native.current_menu_content import BUILD_ID, LATE_CARD_TEXT, VISIBLE_SCOPE, CurrentMenuUnsupported, prepare_current_menu


BASE = 0x140000000
CONTEXT = ProductContext(BUILD_ID, 'synthetic-session', 1, 111, 12345678, 'C:/synthetic/Game.exe')


class Fixture:
    def __init__(self, scope='supported_home', leaf_class='frontend.components::SliderItemRenderer', *,
                 panel_class='components.panels::HMenuPanelThin'):
        self.next = 0x100000
        self.scope = scope
        self.root = self.item('MainMenuApp' if scope.startswith('supported_') else 'OptionScreen2App')
        self.chain = dict(zip(('resource', 'resource_owner_slot', 'manager', 'holder', 'movie',
            'script_root', 'stage', 'root', 'root_owner_slot'),
            [hex(0x800000 + 0x1000 * i) for i in range(9)]))
        self.chain.update(root=self.root['display'], source_scope='registered_ui_button_group_resource')
        self.details = {'menu_state': scope, 'input_route': {'chain': deepcopy(self.chain)}}
        self.candidate = {'chain': deepcopy(self.chain), 'root': deepcopy(self.root),
            'root_class': self.root['class']['qualified_name'], 'state': 'registered_resource_root',
            'target_mask_and_gate_pass': True, 'product_eligible': False, 'details': self.details}
        self.report = {'schema': 1, 'kind': 'addressless_registered_ui_research', 'build_id': BUILD_ID,
            'game': {'pid': CONTEXT.pid, 'creation': CONTEXT.creation, 'path': CONTEXT.executable},
            'session_id': CONTEXT.session_id, 'complete': True, 'details_requested': True,
            'state': 'registered_target_roots_observed', 'manual_address_input': False,
            'product_eligible': False, 'active_input_owner_verified': False, 'input_delivery_verified': False,
            'modal_order_verified': False, 'global_uniqueness_verified': False, 'atomic_snapshot': False,
            'aba_excluded': False, 'generation': None, 'object_lifetime': 'unproven', 'module_base': hex(BASE),
            'candidate_count': 1, 'candidates': [self.candidate], 'request_count': 100}
        identity = {'pid': CONTEXT.pid, 'creation_filetime': str(CONTEXT.creation),
            'build_id': BUILD_ID, 'packet_id': 1, 'product_eligible': False, 'atomic_snapshot': False}
        self.report['packet_start'] = {**identity, 'pending': True, 'validated': False, 'command_id': 1,
            'mapping_validation': 'packet_observed_pages_ranges_end_pending_v3'}
        self.report['packet_end'] = {**identity, 'pending': False, 'validated': True,
            'identity_and_file_verified_at_end': True, 'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3',
            'anchor_validation': 'per_request_and_end', 'commands': 100, 'first_command_id': 2,
            'last_command_id': 101, 'command_id': 102}
        if scope == 'supported_home':
            self.home()
        elif scope in ('supported_help', 'supported_options'):
            self.horizontal()
        elif scope == 'supported_horizontal_back':
            self.horizontal_back(panel_class)
        elif scope == 'local_settings_focus':
            self.settings(leaf_class)
        elif scope == 'local_settings_choice_list':
            self.choice()
        elif scope == 'local_settings_dialog':
            self.dialog()
        self.input_route_gate()

    def input_route_gate(self):
        scope = self.details['focus_input_scope']
        owner = {key: self.chain[key] for key in ('resource', 'resource_owner_slot')}
        identity = {'receiver': '0x900000', 'traits': '0x901000',
                    'payload_owner_slot': '0x902030', 'tagged_payload': '0x900002'}
        prefix = struct.pack('<Q', int(identity['traits'], 0)) + bytes(0x50)
        listeners = {'kind': 'current_event_dispatcher_storage', 'build_id': BUILD_ID,
            'registered_event_storage_verified': True, 'product_eligible': False,
            'storage': '0x0', 'delegated_target': '0x0', 'dispatch_delegation_present': False,
            'tables': {}, 'prefix_hex': prefix.hex(), **identity}
        target = {'registered_receiver_metadata_verified': True, 'object_vtable_rva': '0x4e0a3d0',
            'class': {'qualified_name': 'core.input::InputManager'},
            'native_base_proof': {'native_base_class': 'flash.events::EventDispatcher'}, **identity}
        callback = {'node': '0x902000', 'value_address': '0x902010',
                    'payload_raw': identity['tagged_payload']}
        registry = {**owner, 'registry': '0x903000', 'methods': {'OnInputButton': {'callbacks': [callback]}}}
        old = deepcopy(registry)
        old['methods']['OnInputButton']['callbacks'][0]['target'] = {
            **deepcopy(target), 'event_dispatcher_listeners': deepcopy(listeners)}
        self.details['input_route']['callback_registry'] = old
        manager = scope['current_instance']
        bubble = {'value_address': '0x904000', 'value_hex': '06' + '00' * 31,
                  'original_body': {'code_sha256': 'a' * 64}}
        scope['current_methods'] = {'bubbleInputThroughFocusChain': bubble}
        self.details['input_route_gate'] = {'schema': 1, 'kind': 'current_input_manager_conditional_route',
            'native_packet_id': 1, 'build_id': BUILD_ID, 'state': 'pending_caller_packet_validation', 'pending': True,
            'condition_scope': 'if_current_onInputButton_executes_and_event_is_not_default_prevented',
            'current_conditional_route_qualified': True, 'unqualified_reasons': [],
            'current_self_listener_and_delegate_absent': True, 'same_current_focus_manager_and_bubble_verified': True,
            'default_prevention_branch_verified': True, 'all_helper_callback_dependencies_rechecked': True,
            'product_eligible': False, 'function_executed': False,
            'is_default_prevented_dispatch_implementation_verified': False, 'no_default_prevention_verified': False,
            'actual_event_delivery_verified': False, 'current_input_exclusivity_verified': False,
            'global_focus_verified': False, 'modal_order_verified': False, 'atomic_snapshot': False,
            'aba_excluded': False, 'default_prevented_value': None, 'generation': None, 'object_lifetime': 'unproven',
            **owner, 'registry': registry, 'callback': deepcopy(callback), 'current_receiver': target,
            'event_listener_storage': listeners, 'enabled': {'value': True, 'raw_hex': '01',
                'owner_slot': identity['payload_owner_slot'], 'expected_owner': identity['tagged_payload']},
            'native_dispatch': {'native_non_display_self_route_selected': True,
                'native_display_route_selected': False, 'actual_execution_verified': False},
            'focus_manager': {'current_instance': {'address': manager['as3'], 'owner_slot': manager['owner_slot'],
                'instance_traits': manager['traits']}},
            'current_scope_fields': deepcopy(scope['current_fields']), 'focus_manager_snapshot_rule': scope['snapshot_rule'],
            'current_bubble_method': deepcopy(bubble)}

    def item(self, name=None):
        s = self.next
        self.next += 0x1000
        out = {'as3': hex(s), 'traits': hex(s + 0x200), 'display': hex(s + 0x400),
               'owner_slot': hex(s + 0x800), 'own_visible': True}
        if name is not None:
            out['class'] = {'qualified_name': name, 'build_id': BUILD_ID,
                            'traits': out['traits'], 'product_eligible': False}
        return out

    @staticmethod
    def field(value):
        return {'value': value, 'type': 'boolean'}

    def focus(self, leaf):
        manager = self.item('core.focus::FocusManager')
        slot = int(manager['as3'], 0) + 0x88
        current = {**deepcopy(leaf), 'owner_slot': hex(slot), 'root': deepcopy(self.root),
            'strong_reference_verified': True, 'display_bridge_roundtrip_verified': True,
            'same_current_root_membership_verified': True}
        field = {'address': hex(slot), 'owner': manager['as3'], 'owner_slot': manager['owner_slot'],
            'value': leaf['as3'], 'raw_hex': struct.pack('<Q', int(leaf['as3'], 0)).hex(),
            'current_qname_pointer_identity_verified': True}
        self.details['named_focus'] = {'kind': 'focus_manager_current_reference_research',
            'build_id': BUILD_ID, 'state': 'current_named_reference_with_display_root_membership',
            'all_dependencies_rechecked': True, 'product_eligible': False, 'current_focus': current,
            'reference': deepcopy(field)}
        self.details['focus_input_scope'] = {'kind': 'current_movie_focus_input_scope_evidence',
            'build_id': BUILD_ID, 'source': 'native_research', 'state': 'pending_caller_packet_validation',
            'product_eligible': False, 'get_focus_field_representation_verified': True,
            'bubble_original_control_flow_verified': True, 'all_helper_callback_dependencies_rechecked': True,
            'current_focus': deepcopy(current), 'root': deepcopy(self.root), 'current_instance': manager,
            'current_fields': {'_currentFocus': deepcopy(field),
                '_focusLockedGlobally': {**deepcopy(field), 'address': hex(slot - 8), 'value': False, 'raw_hex': '00'},
                '_focusLockedAbove': {**deepcopy(field), 'address': hex(slot + 8), 'value': '0x0', 'raw_hex': '00'*8}},
            'focus_display_path': [leaf['display'], self.root['display']],
            'rule_conditions': {'locked_globally': False},
            'snapshot_rule': 'bubble_until_handled_or_matching_ceiling_or_null_parent',
            'propagation_ceiling': None}

    def text_source(self, owner, fields=('_skin', 'labelField'), *, dialog=False):
        text = self.item()
        source = {'text_field': deepcopy(text),
            'display_path_to_root': list(dict.fromkeys([text['display'], owner['display'], self.root['display']]))}
        if dialog:
            source.update(source='current_named_owner_and_native_TextField', owner=deepcopy(owner),
                          field_name=fields[-1], native_textfield_type_and_bridge_verified=True)
        else:
            source['source'] = 'current_native_text_and_named_owner_bindings'
            source['named_path'] = [{'via': field,
                'instance': deepcopy(text) if i == len(fields) - 1 else self.item('synthetic::Skin'),
                'native_text_instance_verified': i == len(fields) - 1} for i,field in enumerate(fields)]
            source['display_path_to_root'] = list(dict.fromkeys(
                [n['instance']['display'] for n in reversed(source['named_path'])]
                + [owner['display'], self.root['display']]))
        return source

    def late(self, target, field, text, source):
        target[field], target[field + '_state'] = text, 'observed_text_pending_native_end'
        target[field + '_late_observation'] = {'state': 'pending_native_packet_end', 'build_id': BUILD_ID,
            'module_base': hex(BASE), 'native_packet_id': 1, 'dependency_rechecks_complete': True,
            'product_eligible': False, 'text': text, 'instance': deepcopy(source['text_field'])}

    def horizontal_back(self, panel_class):
        content = self.item('components::Content')
        view = self.item('core.components::VBox')
        inner = self.item()
        panel = self.item(panel_class)
        cards = self.item('core.components::HMenu')
        container = self.item('core.components::Container')
        button = self.item('components.itemRenderers::HomeButton')
        logical_panel = deepcopy(panel)
        def bind(owner, target, offset, row):
            target['owner_slot'] = hex(int(owner['as3'], 0) + offset)
            return {'type': 'reference_wrapper', 'offset': hex(offset), 'value': target['as3'],
                    'row_address': hex(row)}
        back_binding = bind(panel, button, 0x318, 0x920000)
        menu_binding = bind(panel, cards, 0x320, 0x920040)
        button_parent_binding = bind(button, container, 0x328, 0x920080)
        container_parent_binding = bind(container, logical_panel, 0x330, 0x9200c0)
        button['fields'] = {'_isFocused': self.field(True)}
        cards['fields'] = {'_isFocused': self.field(False), '_isChildFocused': self.field(False)}
        self.focus(button)
        upper = [node['display'] for node in (panel, inner, view, content, self.root)]
        path = [button['display'], container['display'], *upper]
        self.details['focus_input_scope']['focus_display_path'] = list(path)
        skin = self.item('frontend.skins::GlowingButtonSkin')
        text = self.item()
        label_source = {'source': 'current_named_text_field_pending_late_body_read',
            'text_field': text, 'named_path': [{'via': '_skin', 'instance': skin,
                'native_text_instance_verified': False}, {'via': 'labelField', 'instance': deepcopy(text),
                'native_text_instance_verified': True}],
            'display_path_to_root': [text['display'], skin['display'], *path]}
        menu = {'status': 'supported_horizontal_back', 'kind': 'current_horizontal_panel_back_candidate',
            'build_id': BUILD_ID, 'chain': deepcopy(self.chain), 'product_eligible': False,
            'current_root_view_links_verified': True, 'root': deepcopy(self.root), 'panel': panel,
            'logical_container': container, 'logical_panel': logical_panel, 'back_binding': back_binding,
            'menu_binding': menu_binding, 'button_parent_binding': button_parent_binding,
            'container_parent_binding': container_parent_binding, 'focused_candidate': button,
            'panel_membership': {'child': panel['display'], 'parent': inner['display'],
                'child_slot': '0x930000', 'parent_child_array': '0x930000', 'parent_child_count': 1},
            'card_menu': cards, 'button_display_path': path,
            'card_display_path': [cards['display'], *upper],
            'label_source': label_source}
        self.late(menu, 'label', 'First footer', label_source)
        artifacts = {'home-summary.json': {'chain': deepcopy(self.chain), 'root_app': deepcopy(self.root),
            'panel': deepcopy(panel), 'inner': inner, 'view_container': view, 'content': content}}
        self.details.update(menu=menu, artifacts=artifacts, named_and_content_focus_agree=True)

    def vector(self, rows, *, wrapped=False):
        return {'address': '0x900000', 'owner_slot': '0x900100', 'data': '0x900200', 'count': len(rows),
            'order_source': 'current_visible_item_renderers_vector', 'current_display_membership_verified': True,
            'elements': [{'index_zero_based': i, 'as3': (r['instance'] if wrapped else r)['as3'],
                         'display': (r['instance'] if wrapped else r)['display']} for i,r in enumerate(rows)]}

    def card_text(self, row, skin, text, field, label):
        field_name, offset = ('labelField', 0x230) if field == 'label' else ('descriptionField', 0x238)
        def binding(owner, target, offset):
            target['owner_slot'] = hex(int(owner['as3'], 0) + offset)
            return {'offset': hex(offset), 'type': 'reference_wrapper', 'value': target['as3'],
                    'row_address': hex(int(owner['traits'], 0) + offset)}
        skin_binding = binding(row, skin, 0x228)
        text_binding = binding(skin, text, offset)
        to_renderer = [text['display'], skin['display'], row['display']]
        to_root = [*to_renderer, self.root['display']]
        source = {'source': 'current_named_text_field_pending_late_body_read', 'text_field': deepcopy(text),
            'named_path': [{'via': '_skin', 'instance': deepcopy(skin), 'binding': skin_binding,
                            'native_text_instance_verified': False},
                           {'via': field_name, 'instance': deepcopy(text), 'binding': text_binding,
                            'native_text_instance_verified': True}], 'display_path_to_root': to_root}
        row.update({field + '_source': source, field + '_instance': text, field + '_display': text['display'],
                    field + '_to_renderer': to_renderer, field + '_to_root': to_root})
        self.late(row, field, label, source)

    def home(self):
        rows = []
        for i, label in enumerate(('Continue\r', 'Exit')):
            row = self.item('components.itemRenderers::HomeButton')
            skin, text = self.item('skins::GlowingHomeButtonSkin'), self.item()
            row.update(fields={'_isFocused': self.field(i == 0)}, skin=skin,
                       visible_within_root=True, position=None, raw_enabled=True)
            self.card_text(row, skin, text, 'label', label)
            rows.append(row)
        self.focus(rows[0])
        panel = self.item('components.panels::Home')
        self.details.update(named_and_content_focus_agree=True,
            menu={'chain': deepcopy(self.chain), 'status': self.scope, 'view_class': panel['class']['qualified_name'],
                'current_root_view_links_verified': True, 'current_renderer_count': 2,
                'focused_candidate': deepcopy(rows[0]), 'focused_leaf_candidate': rows[0]['as3'],
                'text_collection_contract': LATE_CARD_TEXT},
            artifacts={'home-summary.json': {'root_app': deepcopy(self.root), 'panel': panel,
                'text_collection_contract': LATE_CARD_TEXT,
                'controls': rows, 'current_renderer_count': 2, 'focused_candidate': deepcopy(rows[0])}})

    def horizontal(self):
        rows, skins = [], []
        for i, label in enumerate(('Controls', 'Graphics')):
            row = self.item('components::HMenuGlowButton')
            skin, text = self.item('skins::HMenuGlowButtonSkin'), self.item()
            row.update(index_zero_based=i, fields={'_isFocused': self.field(i == 0)}, visible_within_root=True)
            self.card_text(row, skin, text, 'label', label)
            if i == 0:
                self.card_text(row, skin, self.item(), 'description', 'Current description\r')
            else:
                row.update(description=None, description_display=None, description_instance=None, description_state='absent')
            skins.append({'as3': row['as3'], 'display': row['display'], 'skin': skin['as3'],
                'skin_traits': skin['traits'], 'skin_class': skin['class'],
                'texts': [{'field': 'labelField', 'as3': text['as3'], 'display': text['display'], 'text': label}]})
            rows.append(row)
        self.focus(rows[0])
        panel = self.item('components.panels::HMenuPanel' if self.scope == 'supported_help' else 'components.panels::HMenuPanelThin')
        self.details.update(named_and_content_focus_agree=True,
            menu={'chain': deepcopy(self.chain), 'status': self.scope, 'view_class': panel['class']['qualified_name'],
                'current_renderer_count': 2, 'focused_index_zero_based': 0, 'text_collection_contract': LATE_CARD_TEXT},
            artifacts={'panel-summary.json': {'panels': [panel], 'root_app': deepcopy(self.root)},
                'renderer-summary.json': {'controls': rows, 'logical_renderer_vector': self.vector(rows),
                    'text_collection_contract': LATE_CARD_TEXT,
                    'focused_index_zero_based': 0, 'focused_leaf_candidate': rows[0]['as3']},
                'skin-summary.json': {'controls': skins}})

    def settings(self, leaf_class):
        row = self.item('frontend.components::OptionItemRenderer')
        leaf = row if leaf_class == row['class']['qualified_name'] else self.item(leaf_class)
        option_list = self.item('frontend.components::OptionList')
        self.focus(leaf)
        row_for_vector = {**deepcopy(row), 'index_zero_based': 0}
        chain = [deepcopy(self.root), deepcopy(option_list), deepcopy(row)]
        if leaf is not row:
            chain.append(deepcopy(leaf))
        summary = {'kind': 'control_options_focused_control_candidate', 'build_id': BUILD_ID,
            'product_eligible': False, 'native_class': leaf_class, 'leaf': deepcopy(leaf),
            'row': deepcopy(row), 'option_list': option_list, 'focused': True, 'fields': {'_isFocused': self.field(True)},
            'logical_order_verified': True, 'current_row_membership_verified': True, 'visible_within_root': True,
            'logical_renderer_vector': self.vector([row_for_vector]), 'index_zero_based': 0,
            'position': 1, 'count': 1, 'position_scope': VISIBLE_SCOPE,
            'total_count': None, 'full_list_extent_verified': False, 'focus_chain': chain,
            'label': 'Field of view\r' if leaf_class.endswith('SliderItemRenderer') else 'Setting\r',
            'label_source': self.text_source(row, ('_skin','label','_skin','textField')),
            'value': None, 'value_state': 'unknown', 'enabled': True, 'selected': True, 'visible_in_game': True}
        if leaf_class.endswith('SliderItemRenderer'):
            values = {'current_value': 0.25, 'minimum': 0.0, 'maximum': 1.0, 'increment': 0.1}
            fields, proofs = {}, {}
            for i,(getter,private,name) in enumerate((('currValue','_currValue','current_value'),
                    ('minValue','_minValue','minimum'),('maxValue','_maxValue','maximum'),
                    ('incrementValue','_incrementValue','increment'))):
                field = {'name': private, 'storage': 'number', 'size': 8,
                    'offset': hex(0x200+i*8), 'field_address': hex(int(leaf['as3'],0)+0x200+i*8),
                    'row_address': hex(0xa00000+i*64), 'namespace_pointer': '0xa10000',
                    'expected_owner': leaf['as3'], 'value': values[name], 'raw_hex': struct.pack('<d',values[name]).hex()}
                fields[private] = field
                proofs[getter] = {'current_qname_pointer_identity_verified': True, 'field': deepcopy(field),
                                 'getter': {'current_row_and_dispatch_rechecked': True}}
            summary.update(value=0.25, value_state='observed_numeric_getter_pending_packet_end',
                numeric_range=deepcopy(values), value_unit=None,
                value_evidence={'kind': 'current_slider_numeric_getter_evidence', 'build_id': BUILD_ID,
                    'state': 'pending_caller_packet_validation', 'unit': None,
                    'supported_getter_field_representation_verified': True,
                    'all_helper_callback_dependencies_rechecked': True, 'range_consistent': True,
                    'item': deepcopy(leaf), 'chain': deepcopy(self.chain), 'values': values,
                    'getter_field_proofs': proofs, 'raw_fields': {'item': deepcopy(leaf), 'fields': fields}})
        elif leaf_class.endswith(('ComboBoxItemRenderer','MenuListButton')):
            field = 'labelField' if leaf_class.endswith('ComboBoxItemRenderer') else 'bindingIconField'
            summary.update(value='[W]\r',value_state='observed_text',
                value_source=self.text_source(leaf, ('_skin',field)))
            if leaf_class.endswith('ComboBoxItemRenderer'):
                summary.update(expanded=False, expanded_evidence={'expanded': False,
                    'expanded_semantics_verified': True, 'build_id': BUILD_ID})
            else:
                summary['binding_focus_scope'] = {'unique_local_focus_verified': True,
                    'buttons': [{**deepcopy(leaf), 'fields': {'_isFocused': self.field(True)}}],
                    'focused_as3': leaf['as3']}
        self.details.update(named_and_content_focus_agree=True, menu={'chain':deepcopy(self.chain),
            'focused_leaf_candidate':deepcopy(leaf), 'current':deepcopy(leaf), 'focused_summary':summary})

    def button_rows(self, *, dialog):
        rows = []
        for i,label in enumerate(('Cancel','Confirm') if dialog else ('800 x 600','1,280 x 720')):
            row = self.item('core.components::Button' if dialog else 'frontend.components::MenuListButton')
            source = self.text_source(row, ('labelField',) if dialog else ('_skin','labelField'), dialog=dialog)
            value = {'instance':row, 'index_zero_based':i, 'position':i+1,
                'fields':{'_isFocused':self.field(i == (0 if dialog else 1))},
                'label':label,'label_source':source,'selected':None,'activation_available':None}
            if dialog:
                self.late(value,'label',label,source)
            rows.append(value)
        return rows

    def choice(self):
        rows = self.button_rows(dialog=False)
        self.focus(rows[1]['instance'])
        combo, skin, menu, renderer = (self.item(name) for name in
            ('frontend.components::ComboBoxItemRenderer','frontend.skins::OptionComboBoxSkin','core.components::VMenu',None))
        source = self.text_source(combo)
        m = {'kind':'control_options_dropdown_candidate','build_id':BUILD_ID,
            'unique_local_focus_verified':True,'named_focus_reference_match':True,
            'logical_owner_and_skin_menu_roundtrip_verified':True,'visible_within_root':True,
            'root':deepcopy(self.root),'options':rows,'focused_option':deepcopy(rows[1]),
            'logical_renderer_vector':self.vector(rows,wrapped=True),'focused_index_zero_based':1,
            'position':2,'count':2,'position_scope':VISIBLE_SCOPE,'total_count':None,'full_list_extent_verified':False,
            'label':'Resolution\r','label_source':self.text_source(combo,('_skin','label','_skin','textField')),
            'displayed_value_source':source,'expanded':True,
            'expanded_evidence':{'expanded':True,'expanded_semantics_verified':True,'build_id':BUILD_ID},
            'combo':combo,'combo_skin':skin,'menu':menu,'renderer':renderer,
            'menu_focus_index_raw':8,'selected_index_raw':8}
        self.late(m,'displayed_value','1,280 x 720\r',source)
        self.details['menu'] = m

    def dialog(self):
        rows = self.button_rows(dialog=True)
        self.focus(rows[0]['instance'])
        parts = {k:self.item(name) for k,name in (('content','components::Content'),
            ('dialog','frontend.components::DialogBox'),('skin','frontend.skins::AbstractDialogBoxSkin'),
            ('menu','core.components::HMenu'),('renderer',None))}
        m = {'kind':'current_settings_dialog_candidate','build_id':BUILD_ID,'native_packet_id':1,
            'root':deepcopy(self.root),**parts,'buttons':rows,'focused_button':deepcopy(rows[0]),
            'logical_renderer_vector':self.vector(rows,wrapped=True),'focused_index_zero_based':0,
            'position':1,'count':2,'position_scope':VISIBLE_SCOPE,'total_count':None,'full_list_extent_verified':False}
        for key in ('current_root_dialog_ownership_verified','current_skin_owner_backlinks_verified',
                    'current_menu_and_renderer_membership_verified','unique_local_button_focus_verified',
                    'named_focus_and_owned_button_agree','text_validation_complete','all_helper_dependencies_rechecked'):
            m[key] = True
        for key,text in (('title','Are you sure?\r'),('body','Discard these changes?\r')):
            source = self.text_source(parts['skin'],('textField',),dialog=True)
            m[key+'_source'] = source
            self.late(m,key,text,source)
        scope=self.details['focus_input_scope']
        scope.update(logical_parent_getter_verified=True,logical_propagation_chain_verified=True,
            expected_owned_scope_identity_matched=True,propagation_ceiling=deepcopy(parts['menu']),
            logical_chain_scope='current_button_to_owned_propagation_ceiling_only',
            button_parent_relation={'interface_qname_identity_verified':True,'logical_propagation_boundary_verified':True,
                'all_helper_callback_dependencies_rechecked':True,'item':deepcopy(rows[0]['instance']),
                'parent':deepcopy(parts['menu']),'chain':deepcopy(self.chain)})
        scope['current_fields']['_focusLockedAbove'].update(value=parts['menu']['as3'],
            raw_hex=struct.pack('<Q',int(parts['menu']['as3'],0)).hex())
        self.details['menu'] = m

    def prepare(self, **kwargs):
        return prepare_current_menu(self.report,context=kwargs.get('context',CONTEXT),
                                    expected_module_base=kwargs.get('expected_module_base',BASE))


class CurrentMenuContentTests(unittest.TestCase):
    def setUp(self):
        blocked=patch('subprocess.Popen',side_effect=AssertionError('process_forbidden'))
        blocked.start();self.addCleanup(blocked.stop)

    def test_supported_scopes_are_only_partial_local_content(self):
        for scope in ('supported_home','supported_help','supported_options','local_settings_focus',
                      'local_settings_choice_list','local_settings_dialog','supported_horizontal_back'):
            with self.subTest(scope=scope):
                out=Fixture(scope).prepare()
                self.assertEqual(out.scope,scope)
                self.assertFalse(out.product_eligible)
                self.assertIsNone(out.content.enabled)
                self.assertIsNone(out.content.visible)
                self.assertIsNone(out.content.selected)
                self.assertIn('object_lifetime_unknown',out.limitations)
                self.assertIn('actual_input_delivery_unknown',out.limitations)
                self.assertIn('conditional_input_route_only',out.limitations)
                self.assertIn('default_prevention_unknown',out.limitations)
                self.assertNotEqual(out.context_fingerprint,out.binding_fingerprint)
                json.dumps(out.to_record())

    def test_horizontal_back_uses_current_label_even_with_identical_bindings(self):
        f = Fixture('supported_horizontal_back')
        first = f.prepare()
        menu = f.details['menu']
        f.late(menu, 'label', 'Second footer\r', menu['label_source'])
        second = f.prepare()
        self.assertEqual(first.content.label, 'First footer')
        self.assertEqual(second.content.label, 'Second footer\r')
        self.assertEqual(first.content.control_id, second.content.control_id)
        self.assertEqual(first.binding_fingerprint, second.binding_fingerprint)
        self.assertEqual(second.content.role, 'button')
        self.assertIsNone(second.content.position)
        self.assertIsNone(second.content.count)
        self.assertIsNone(second.content.position_scope)

    def test_horizontal_back_full_panel_requires_exact_current_class_and_inactive_cards(self):
        panel = 'components.panels::HMenuPanel'
        fixture = Fixture('supported_horizontal_back', panel_class=panel)
        prepared = fixture.prepare()
        self.assertEqual(prepared.content.role, 'button')
        self.assertTrue(prepared.content.focused)
        self.assertIsNone(prepared.content.position)
        self.assertIsNone(prepared.content.enabled)
        for change in ('type', 'owner', 'card_self', 'card_child'):
            fixture = Fixture('supported_horizontal_back', panel_class=panel)
            menu = fixture.details['menu']
            if change == 'type':
                menu['logical_panel']['class']['qualified_name'] = 'components.panels::HMenuPanelThin'
            elif change == 'owner':
                menu['focused_candidate']['owner_slot'] = menu['card_menu']['owner_slot']
            else:
                field = '_isFocused' if change == 'card_self' else '_isChildFocused'
                menu['card_menu']['fields'][field]['value'] = True
            with self.subTest(change=change), self.assertRaises(CurrentMenuUnsupported):
                fixture.prepare()
        with self.assertRaisesRegex(CurrentMenuUnsupported, 'horizontal_back_panel_unsupported'):
            Fixture('supported_horizontal_back', panel_class='fixture::OtherPanel').prepare()

    def test_horizontal_back_requires_owned_binding_card_branch_and_current_late_label(self):
        for change in ('back_value', 'back_slot', 'button_focus', 'card_focus', 'card_child_focus',
                       'branch', 'skin', 'label_packet', 'label_text'):
            f = Fixture('supported_horizontal_back')
            m = f.details['menu']
            if change == 'back_value':
                m['back_binding']['value'] = m['card_menu']['as3']
            elif change == 'back_slot':
                m['focused_candidate']['owner_slot'] = '0xdead0000'
            elif change == 'button_focus':
                m['focused_candidate']['fields']['_isFocused']['value'] = False
            elif change == 'card_focus':
                m['card_menu']['fields']['_isFocused']['value'] = True
            elif change == 'card_child_focus':
                m['card_menu']['fields']['_isChildFocused']['value'] = True
            elif change == 'branch':
                m['card_display_path'].insert(1, m['focused_candidate']['display'])
            elif change == 'skin':
                m['label_source']['named_path'][0]['instance']['class']['qualified_name'] = 'fixture::OtherSkin'
            elif change == 'label_packet':
                m['label_late_observation']['native_packet_id'] = 2
            else:
                m['label_late_observation']['text'] = 'Stale text'
            with self.subTest(change=change), self.assertRaises(CurrentMenuUnsupported):
                f.prepare()

    def test_horizontal_back_rejects_mixed_artifacts_or_named_reference_evidence(self):
        for field in ('back_binding', 'menu_binding', 'button_parent_binding', 'container_parent_binding'):
            for key, value in (('offset', '0x340'), ('type', 'int32'), ('value', '0xdead0000')):
                f = Fixture('supported_horizontal_back')
                f.details['menu'][field][key] = value
                with self.subTest(field=field, key=key), self.assertRaises(CurrentMenuUnsupported):
                    f.prepare()
        for field, key, value in (('card_menu', 'owner_slot', '0xdead0000'),
                ('logical_container', 'owner_slot', '0xdead0000'), ('logical_panel', 'owner_slot', '0xdead0000'),
                ('logical_panel', 'display', '0xdead0000'), ('panel_membership', 'parent_child_count', 2),
                ('panel_membership', 'parent', '0xdead0000'), ('panel_membership', 'child_slot', '0xdead0000')):
            f = Fixture('supported_horizontal_back')
            f.details['menu'][field][key] = value
            with self.subTest(field=field, key=key), self.assertRaises(CurrentMenuUnsupported):
                f.prepare()
        for field in ('root_app', 'panel', 'inner', 'view_container', 'content'):
            f = Fixture('supported_horizontal_back')
            f.details['artifacts']['home-summary.json'][field]['display'] = '0xdead0000'
            with self.subTest(field=field), self.assertRaises(CurrentMenuUnsupported):
                f.prepare()

    def test_settings_supported_leaf_classes_do_not_infer_availability(self):
        for kind in ('OptionItemRenderer','ComboBoxItemRenderer','MenuListButton','SliderItemRenderer'):
            with self.subTest(kind=kind):
                f=Fixture('local_settings_focus','frontend.components::'+kind)
                out=f.prepare()
                self.assertIsNone(out.content.enabled)
                self.assertIsNone(out.content.selected)
                self.assertEqual(out.content.position_scope,VISIBLE_SCOPE)
                if kind=='MenuListButton':self.assertEqual(out.content.value,'[W]\r')

    def test_exact_cr_and_dialog_roles_remain_separate(self):
        out=Fixture('local_settings_dialog').prepare()
        self.assertEqual(out.content.label,'Cancel')
        self.assertIsNone(out.content.value)
        self.assertEqual(out.context_texts,(('title','Are you sure?\r'),('body','Discard these changes?\r')))
        with self.assertRaises(FrozenInstanceError):out.displayed_value='invented'

    def test_visible_choice_position_is_not_raw_global_index_or_selection(self):
        out=Fixture('local_settings_choice_list').prepare()
        self.assertEqual((out.content.position,out.content.count),(2,2))
        self.assertEqual(out.content.position_scope,VISIBLE_SCOPE)
        self.assertEqual(out.content.label,'1,280 x 720')
        self.assertIsNone(out.content.selected)
        self.assertIsNone(out.content.value)
        self.assertEqual(out.displayed_value,'1,280 x 720\r')
        self.assertEqual(out.context_texts,(('caption','Resolution\r'),))
        self.assertTrue(out.expanded)

    def test_home_display_child_order_never_becomes_position(self):
        f=Fixture();out=f.prepare()
        self.assertIsNone(out.content.position)
        self.assertIsNone(out.content.count)
        self.assertEqual(out.content.label,'Continue\r')

    def test_home_and_cards_require_current_late_text_contract_on_both_outputs(self):
        for scope, artifact in (('supported_home', 'home-summary.json'),
                                ('supported_help', 'renderer-summary.json'),
                                ('supported_options', 'renderer-summary.json')):
            for missing in ('menu', 'artifact'):
                fixture = Fixture(scope)
                record = (fixture.details['menu'] if missing == 'menu' else fixture.details['artifacts'][artifact])
                record.pop('text_collection_contract')
                with self.subTest(scope=scope, missing=missing), \
                        self.assertRaisesRegex(CurrentMenuUnsupported, 'late_card_text_contract_missing'):
                    fixture.prepare()

    def test_legacy_or_mixed_text_never_supplies_current_card_label(self):
        for scope, artifact in (('supported_home', 'home-summary.json'), ('supported_options', 'renderer-summary.json')):
            for mismatch in ('missing_proof', 'packet', 'owner', 'label_text', 'named_binding', 'skin_order'):
                fixture = Fixture(scope)
                canonical = fixture.details['artifacts'][artifact]
                selected = canonical['controls'][0]
                if mismatch == 'missing_proof':
                    selected.pop('label_late_observation')
                elif mismatch == 'packet':
                    selected['label_late_observation']['native_packet_id'] = 2
                elif mismatch == 'owner':
                    selected['label_late_observation']['instance']['owner_slot'] = '0xdead0000'
                elif mismatch == 'label_text':
                    selected['label_late_observation']['text'] = 'Earlier label'
                elif mismatch == 'named_binding':
                    selected['label_source']['named_path'][1]['binding']['offset'] = '0x2e0'
                else:
                    path = selected['label_source']['display_path_to_root']
                    path[1], path[2] = path[2], path[1]
                if scope == 'supported_home':
                    fixture.details['menu']['focused_candidate'] = deepcopy(selected)
                    canonical['focused_candidate'] = deepcopy(selected)
                with self.subTest(scope=scope, mismatch=mismatch), self.assertRaises(CurrentMenuUnsupported):
                    fixture.prepare()

    def test_horizontal_text_mirror_and_description_must_agree(self):
        fixture = Fixture('supported_options')
        artifacts = fixture.details['artifacts']
        artifacts['skin-summary.json']['controls'][0]['texts'][0]['text'] = 'Old mirrored text'
        with self.assertRaisesRegex(CurrentMenuUnsupported, 'horizontal_label_disagrees'):
            fixture.prepare()
        fixture = Fixture('supported_options')
        selected = fixture.details['artifacts']['renderer-summary.json']['controls'][0]
        selected['description_state'] = 'absent'
        with self.assertRaisesRegex(CurrentMenuUnsupported, 'horizontal_description_absence_unverified'):
            fixture.prepare()
        for field in ('description', 'description_display', 'description_instance', 'description_source',
                      'description_late_observation', 'description_to_renderer', 'description_to_root'):
            selected[field] = None
        with self.assertRaisesRegex(CurrentMenuUnsupported, 'horizontal_description_absence_unverified'):
            fixture.prepare()
        fixture = Fixture('supported_options')
        selected = fixture.details['artifacts']['renderer-summary.json']['controls'][0]
        selected['description_late_observation']['instance']['traits'] = '0xdead0000'
        with self.assertRaisesRegex(CurrentMenuUnsupported, 'late_text_owner_disagrees'):
            fixture.prepare()

    def test_slider_numeric_getter_is_not_angle_percent_or_key_delta(self):
        out=Fixture('local_settings_focus').prepare()
        self.assertEqual(out.content.value,0.25)
        self.assertEqual(dict(out.numeric_range)['increment'],0.1)
        self.assertIn('numeric_value_unit_unknown',out.limitations)
        self.assertIn('increment_not_actual_key_delta',out.limitations)

    def test_complete_count_end_and_builder_identity_are_required(self):
        mutations=(lambda r:r.update(complete=False),lambda r:r.update(candidate_count=True),
            lambda r:r.update(candidate_count=2),lambda r:r['candidates'].append(deepcopy(r['candidates'][0])),
            lambda r:r.update(kind='home_discovery_run'),lambda r:r.update(schema=True),
            lambda r:r.update(product_eligible=True),lambda r:r.update(object_lifetime='verified'),
            lambda r:r.update(active_input_owner_verified=True),lambda r:r.update(generation=7),
            lambda r:r.update(error={'type':'stale'}),lambda r:r['packet_end'].update(validated=False),
            lambda r:r['packet_end'].update(pending=True),lambda r:r['packet_end'].update(commands=99),
            lambda r:r['packet_end'].update(packet_id=2),lambda r:r['packet_end'].update(pid=222),
            lambda r:r['packet_end'].update(creation_filetime='wrong'),
            lambda r:r['packet_end'].update(anchor_validation='per_request_only'))
        for mutate in mutations:
            f=Fixture();mutate(f.report)
            with self.subTest(mutate=mutate),self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_expected_host_identity_and_module_are_bound_without_claiming_authentication(self):
        f=Fixture()
        for c in (replace(CONTEXT,pid=222),replace(CONTEXT,creation=999),replace(CONTEXT,session_id='other'),
                  replace(CONTEXT,executable='C:/other.exe'),replace(CONTEXT,build_id='f'*64)):
            with self.subTest(context=c),self.assertRaises(CurrentMenuUnsupported):f.prepare(context=c)
        with self.assertRaises(CurrentMenuUnsupported):f.prepare(expected_module_base=BASE+0x10000)

    def test_unknown_or_missing_named_focus_and_scope_never_fall_back(self):
        for remove in ('named_focus','focus_input_scope'):
            f=Fixture();f.details.pop(remove)
            with self.subTest(remove=remove),self.assertRaises(CurrentMenuUnsupported):f.prepare()
        f=Fixture();f.details['named_focus']['current_focus']=None
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()
        f=Fixture();f.details['menu_state']='not_requested_focus_diagnostic_only'
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_named_scope_s_t_d_and_same_resource_root_must_agree(self):
        for field in ('as3','traits','display'):
            f=Fixture();f.details['focus_input_scope']['current_focus'][field]='0xdead0000'
            with self.subTest(field=field),self.assertRaises(CurrentMenuUnsupported):f.prepare()
        f=Fixture();f.details['input_route']['chain']['resource']='0xdead0000'
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()
        f=Fixture();f.details['focus_input_scope']['root']['display']='0xdead0000'
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_missing_or_unqualified_route_is_never_admitted(self):
        f = Fixture()
        f.details.pop('input_route_gate')
        with self.assertRaisesRegex(CurrentMenuUnsupported, 'conditional_route_missing'):
            f.prepare()
        for reason in ('current_enabled_condition_false', 'current_listener_storage_nonnull',
                       'current_dispatch_delegate_nonnull', 'native_display_propagation_route_not_qualified'):
            f = Fixture()
            f.details['input_route_gate'].update(current_conditional_route_qualified=False,
                                                 unqualified_reasons=[reason])
            with self.subTest(reason=reason), self.assertRaisesRegex(CurrentMenuUnsupported, 'conditional_route_unqualified'):
                f.prepare()

    def test_qualified_route_requires_current_packet_owner_receiver_and_scope(self):
        mutations = {
            'packet': lambda g: g.update(native_packet_id=2),
            'boolean_packet': lambda g: g.update(native_packet_id=True),
            'resource': lambda g: g['registry'].update(resource='0xdead0000'),
            'registry': lambda g: g['registry'].update(registry='0xdead0000'),
            'callback': lambda g: g['callback'].update(node='0xdead0000'),
            'duplicate_callback': lambda g: g['registry']['methods']['OnInputButton']['callbacks'].append(g['callback']),
            'receiver': lambda g: g['current_receiver'].update(receiver='0xdead0000'),
            'native_parent': lambda g: g['current_receiver']['native_base_proof'].update(native_base_class='Other'),
            'listener_owner': lambda g: g['event_listener_storage'].update(receiver='0xdead0000'),
            'listener_storage': lambda g: g['event_listener_storage'].update(storage='0xdead0000'),
            'listener_bytes': lambda g: g['event_listener_storage'].update(prefix_hex='00' * 0x58),
            'delegate': lambda g: g['event_listener_storage'].update(delegated_target='0xdead0000'),
            'enabled': lambda g: g['enabled'].update(raw_hex='00'),
            'dispatch': lambda g: g['native_dispatch'].update(native_display_route_selected=True),
            'manager': lambda g: g['focus_manager']['current_instance'].update(instance_traits='0xdead0000'),
            'bubble': lambda g: g['current_bubble_method'].update(value_hex='00' * 32),
            'scope_fields': lambda g: g['current_scope_fields']['_currentFocus'].update(value='0xdead0000'),
            'lifecycle': lambda g: g.update(object_lifetime='proven'),
            'exclusive': lambda g: g.update(current_input_exclusivity_verified=True),
            'delivered': lambda g: g.update(actual_event_delivery_verified=True),
            'prevention': lambda g: g.update(default_prevented_value=False),
        }
        for case, mutate in mutations.items():
            f = Fixture()
            mutate(f.details['input_route_gate'])
            with self.subTest(case=case), self.assertRaisesRegex(CurrentMenuUnsupported, 'conditional_route_'):
                f.prepare()

    def test_current_field_owner_raw_bytes_and_named_reference_must_agree(self):
        for field in ('address','owner','owner_slot','raw_hex'):
            f=Fixture();r=f.details['named_focus']['reference'];r[field]='00'*8 if field=='raw_hex' else '0xdead0000'
            with self.subTest(field=field),self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_home_and_horizontal_need_new_named_content_agreement_flag(self):
        for scope in ('supported_home','supported_help','supported_options'):
            f=Fixture(scope);f.details.pop('named_and_content_focus_agree')
            with self.subTest(scope=scope),self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_duplicate_or_contradictory_local_focus_is_rejected(self):
        for scope in ('supported_home','supported_options','local_settings_choice_list','local_settings_dialog'):
            f=Fixture(scope)
            if scope=='supported_home':rows=f.details['artifacts']['home-summary.json']['controls']
            elif scope=='supported_options':rows=f.details['artifacts']['renderer-summary.json']['controls']
            else:rows=f.details['menu']['options' if scope.endswith('choice_list') else 'buttons']
            for row in rows:row['fields']['_isFocused']['value']=True
            with self.subTest(scope=scope),self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_visible_vector_membership_order_and_count_cannot_be_fabricated(self):
        for change in ('duplicate','order','display','count','scope','total','boolean_position'):
            f=Fixture('local_settings_choice_list');m=f.details['menu'];v=m['logical_renderer_vector']
            if change=='duplicate':v['elements'][1]['as3']=v['elements'][0]['as3']
            elif change=='order':v['elements'].reverse()
            elif change=='display':v['elements'][1]['display']='0xdead0000'
            elif change=='count':v['count']=3
            elif change=='scope':m['position_scope']='entire_game_list'
            elif change=='total':m['total_count']=100
            else:m['position']=True
            with self.subTest(change=change),self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_current_input_scope_lock_and_ceiling_bytes_are_not_boolean_claims(self):
        for change in ('lock_bytes','lock_owner','lock_qname','ceiling_bytes','ceiling_value','ceiling_slot'):
            f=Fixture('local_settings_dialog')
            fields=f.details['focus_input_scope']['current_fields']
            if change=='lock_bytes':fields['_focusLockedGlobally']['raw_hex']='01'
            elif change=='lock_owner':fields['_focusLockedGlobally']['owner']='0xdead0000'
            elif change=='lock_qname':fields['_focusLockedGlobally']['current_qname_pointer_identity_verified']=False
            elif change=='ceiling_bytes':fields['_focusLockedAbove']['raw_hex']='00'*8
            elif change=='ceiling_value':fields['_focusLockedAbove']['value']='0x0'
            else:fields['_focusLockedAbove']['address']='0xdead0000'
            with self.subTest(change=change),self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_locked_scope_remains_local_and_does_not_claim_modal_or_input_delivery(self):
        f=Fixture();scope=f.details['focus_input_scope']
        scope['current_fields']['_focusLockedGlobally'].update(value=True,raw_hex='01')
        scope['rule_conditions']['locked_globally']=True
        scope['snapshot_rule']='current_element_only'
        f.input_route_gate()
        result=f.prepare()
        self.assertIsNone(result.to_record()['modal_order'])
        self.assertIsNone(result.to_record()['actual_input_delivery'])
        self.assertFalse(result.product_eligible)

    def test_settings_focus_cannot_borrow_caption_from_unrelated_row(self):
        f=Fixture('local_settings_focus');s=f.details['menu']['focused_summary']
        s['focus_chain'].pop(-2)
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()
        f=Fixture('local_settings_focus');s=f.details['menu']['focused_summary']
        s['label_source']['display_path_to_root'].remove(s['row']['display'])
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_exact_named_text_fields_are_required(self):
        f=Fixture('local_settings_focus');s=f.details['menu']['focused_summary']
        s['label_source']['named_path'][1]['via']='description'
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()
        f=Fixture('local_settings_dialog');m=f.details['menu']
        m['title_source']['field_name']='labelField'
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_dialog_text_without_named_owner_cannot_use_generic_late_text_fallback(self):
        f=Fixture('local_settings_dialog');m=f.details['menu']
        m['title_source'].pop('owner')
        m['title_source']['source']='current_named_text_field_pending_late_body_read'
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_text_named_skin_and_label_owners_must_join_display_ancestry_in_order(self):
        f=Fixture('local_settings_focus');s=f.details['menu']['focused_summary']['label_source']
        s['named_path'][0]['instance']['display']='0xdead0000'
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()
        f=Fixture('local_settings_focus');s=f.details['menu']['focused_summary']['label_source']
        s['named_path'][0]['instance'],s['named_path'][1]['instance']=s['named_path'][1]['instance'],s['named_path'][0]['instance']
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()
        f=Fixture('local_settings_dialog');s=f.details['menu']['title_source']
        s['owner']['display']='0xdead0000'
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_settings_position_requires_current_visible_vector_scope(self):
        f=Fixture('local_settings_focus')
        f.details['menu']['focused_summary']['logical_renderer_vector']['order_source']='whole_data_provider'
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_dialog_packet_and_scope_cannot_be_substituted_by_truthy_values(self):
        f=Fixture('local_settings_dialog');f.details['menu']['native_packet_id']=True
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()
        f=Fixture('local_settings_dialog');f.details['focus_input_scope']['logical_chain_scope']='global_input_owner'
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_late_text_must_match_current_text_owner_and_same_packet(self):
        for change in ('text','owner','packet','bodyvalidation'):
            f=Fixture('local_settings_dialog');m=f.details['menu'];late=m['title_late_observation']
            if change=='text':late['text']='Unrelated'
            elif change=='owner':late['instance']['as3']='0xdead0000'
            elif change=='packet':late['native_packet_id']=True
            else:m['text_validation_complete']=False
            with self.subTest(change=change),self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_dialog_scope_must_join_current_button_to_owned_menu(self):
        for field in ('logical_parent_getter_verified','logical_propagation_chain_verified','expected_owned_scope_identity_matched'):
            f=Fixture('local_settings_dialog');f.details['focus_input_scope'][field]=False
            with self.subTest(field=field),self.assertRaises(CurrentMenuUnsupported):f.prepare()
        f=Fixture('local_settings_dialog');f.details['focus_input_scope']['button_parent_relation']['parent']['as3']='0xdead0000'
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_slider_raw_field_proof_and_finite_range_are_required(self):
        for change in ('qname','owner','raw','nonfinite','boolean','unit','missingproof'):
            f=Fixture('local_settings_focus');s=f.details['menu']['focused_summary'];v=s['value_evidence']
            if change=='qname':v['getter_field_proofs']['currValue']['current_qname_pointer_identity_verified']=False
            elif change=='owner':v['getter_field_proofs']['currValue']['field']['expected_owner']='0xdead0000'
            elif change=='raw':v['getter_field_proofs']['currValue']['field']['raw_hex']='00'*8
            elif change=='nonfinite':v['values']['current_value']=float('nan')
            elif change=='boolean':s['value']=True
            elif change=='unit':s['value_unit']='degrees'
            else:v.pop('getter_field_proofs')
            with self.subTest(change=change),self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_unknown_expansion_is_not_filled_from_presence_or_reader_failure(self):
        for scope,leaf in (('local_settings_choice_list',None),('local_settings_focus','frontend.components::ComboBoxItemRenderer')):
            f=Fixture(scope,leaf) if leaf else Fixture(scope)
            m=f.details['menu'];m=m.get('focused_summary',m);m.pop('expanded_evidence')
            with self.subTest(scope=scope),self.assertRaises(CurrentMenuUnsupported):f.prepare()

    def test_fingerprints_ignore_diagnostic_timing_catalogs_and_display_order(self):
        f=Fixture();first=f.prepare()
        f.report.update(elapsed_seconds=9,finished_at='later',source_sha256={'unrelated':'changed'})
        f.details['artifacts']['catalogs.json']={'unrelated_rows':[1,2,3]}
        for row in f.details['artifacts']['home-summary.json']['controls']:row['display_child_index']=999
        # Builder retains the same row in three places. Change diagnostic-only
        # fields consistently, without manufacturing contradictory row copies.
        f.details['menu']['focused_candidate']['display_child_index']=999
        f.details['artifacts']['home-summary.json']['focused_candidate']['display_child_index']=999
        second=f.prepare()
        self.assertEqual(first.context_fingerprint,second.context_fingerprint)
        self.assertEqual(first.binding_fingerprint,second.binding_fingerprint)
        self.assertEqual(first.content,second.content)

    def test_dialog_extra_spoken_text_is_in_lease_binding_projection(self):
        f=Fixture('local_settings_dialog');before=f.prepare();m=f.details['menu']
        m['body']=m['body_late_observation']['text']='Different current body\r'
        after=f.prepare()
        self.assertEqual(before.context_fingerprint,after.context_fingerprint)
        self.assertEqual(before.content,after.content)
        self.assertNotEqual(before.binding_fingerprint,after.binding_fingerprint)

    def test_changed_root_control_or_label_owner_changes_relevant_identity(self):
        first=Fixture('local_settings_focus').prepare()
        f=Fixture('local_settings_focus');s=f.details['menu']['focused_summary']
        source=s['label_source'];source['text_field']['owner_slot']='0xbeef0000';source['named_path'][-1]['instance']['owner_slot']='0xbeef0000'
        other=f.prepare()
        self.assertEqual(first.context_fingerprint,other.context_fingerprint)
        self.assertNotEqual(first.binding_fingerprint,other.binding_fingerprint)
        f=Fixture('local_settings_focus');other=f.prepare(context=replace(CONTEXT,generation=2))
        self.assertNotEqual(first.context_fingerprint,other.context_fingerprint)

    def test_result_does_not_retain_mutable_raw_dicts(self):
        f=Fixture('local_settings_dialog');out=f.prepare();before=out.to_record()
        f.report.clear()
        self.assertEqual(out.to_record(),before)

    def test_malformed_shapes_and_noncanonical_values_are_rejected(self):
        for value in (None,[],True,'packet'):
            with self.subTest(value=value),self.assertRaises(CurrentMenuUnsupported):
                prepare_current_menu(value,context=CONTEXT,expected_module_base=BASE)
        f=Fixture();f.details['focus_input_scope']['rule_conditions']=[]
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()
        f=Fixture();f.details['menu']['focused_candidate']['label']='bad\0text'
        with self.assertRaises(CurrentMenuUnsupported):f.prepare()


if __name__=='__main__':unittest.main()
