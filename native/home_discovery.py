"""Discover the current Home references and focus on a coordinator-owned reader.

The only address input is a newly found MainMenuActivity. Field offsets and
owners come from current metadata. Display order is diagnostic, never logical
menu order. Outputs are a separate home_direct_reference_plan, not WatchPlan.
No input, game function invocation, NVDA or product registration is performed.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT))
from native.current_menu_probe import (BUILD_ID, FIELD_TYPES, Limits, identity_key,
    number, require_current_state, state_key, utc)
from native.menu_discovery import DiscoveryPacket, TEXT_COLLECTION_CONTRACT
from native.menu_watch_probe import BatchWatchSession, WatchReads

ARTIFACT_NAMES = ('home-summary.json', 'focus-chain.json', 'catalogs.json')
KINDS = dict(zip(ARTIFACT_NAMES, ('home_direct_reference_plan',
    'home_current_reference_focus_chain', 'home_current_metadata_catalogs')))
ROW_CLASSES = frozenset(('components::GlowingHomeButtonLarge',
                        'components.itemRenderers::HomeButton'))
HOME_LABEL_SKIN = 'skins::GlowingHomeButtonSkin'
MAX_ROWS = 32
DEFAULT_LIMITS = Limits(max_requests=3000, max_seconds=15)


class HomeDiscoveryPacket(DiscoveryPacket):
    """Reuse current-byte verifiers without modifying Help or legacy watch."""

    def __init__(self, io, module_base):
        super().__init__(io, module_base)
        self.artifacts = {name: {} for name in ARTIFACT_NAMES}
        self.used_bindings, self.memberships = {}, {}
        self._slot_name_full_header_nodes = None

    def _catalog_options(self, traits):
        proof = self.classes.get(traits, {})
        if (self._slot_name_full_header_nodes is not None
                and proof.get('traits') == hex(traits) and proof.get('qualified_name') == HOME_LABEL_SKIN):
            return {'_slot_name_full_header_nodes': self._slot_name_full_header_nodes}
        return {}

    def binding(self, traits, instance, name, kind):
        offset = super().binding(traits, instance, name, kind)
        rows = [row for container in self.current_catalogs[traits]['containers']
                for row in container['slots'] if row.get('name') == name]
        if len(rows) != 1:
            raise ValueError('home_used_binding_ambiguous')
        key = traits, name, kind
        if key not in self.used_bindings:
            self.used_bindings[key] = {'traits': hex(traits), 'name': name, 'storage': kind,
                'offset': hex(offset), 'row_address': rows[0]['row_address'],
                'raw_hex': rows[0]['raw_hex'], 'instances': []}
        instances = self.used_bindings[key]['instances']
        if hex(instance) not in instances:
            instances.append(hex(instance))
        return offset

    def display(self, address, owner_slot, *, expected_type=None):
        if address not in self.nodes and len(self.nodes) >= self.io.limits.max_nodes:
            raise ValueError('home_display_node_budget_exceeded')
        return super().display(address, owner_slot, expected_type=expected_type)

    def ascend(self, child, ancestor, *, required=None):
        path = super().ascend(child, ancestor, required=required)
        for node, parent in zip(path, path[1:]):
            children = self.children(parent)
            members = [slot for address, slot in children if address == node['address']]
            if len(members) != 1:
                raise ValueError('home_current_parent_membership_ambiguous')
            key = node['address'], parent['address']
            self.memberships[key] = {'child': hex(node['address']), 'parent': hex(parent['address']),
                'child_slot': hex(members[0]), 'parent_child_array': hex(children[0][1]),
                'parent_child_count': len(children)}
        return path

    def focus_scope(self, item, *, allow_inactive_navigation=False):
        values = {name: self.value(item, name, 'boolean') for name in ('_isFocused', '_isChildFocused')}
        if allow_inactive_navigation and values == {'_isFocused': False, '_isChildFocused': False}:
            return None, {**self.describe(item), 'values': values}
        if values['_isFocused'] or not values['_isChildFocused']:
            raise ValueError('home_current_scope_does_not_have_child_focus')
        child = self.reference(item, '_mostRecentlyFocusedChild')
        return child, {**self.describe(item), 'values': {
            **values, '_mostRecentlyFocusedChild': hex(child['as3'])}}

    @staticmethod
    def same_instance(left, right):
        return all(left[key] == right[key] for key in ('as3', 'traits', 'display'))

    def collect(self, activity):
        chain = self.menu.chain(activity)
        if chain['activation_latch_candidate'] is not True:
            raise ValueError('home_activity_activation_latch_false')
        return self.collect_current_chain(chain)

    def collect_current_chain(self, chain, *, defer_text=False, focused_text_only=False,
                              _slot_name_full_header_nodes=None, _allow_inactive_navigation=False,
                              _enroll_label_fields=False):
        """Caller owns the upstream current root and final packet recheck.

        No Activity latch is supplied for a registry-owned Resource. This method
        reads local Home semantics only; active input and lifetime remain unknown.
        The product can defer only the current label, with all row ownership and
        focus reads still required to prove the current row.
        """
        if _slot_name_full_header_nodes is not None and (defer_text is not True or focused_text_only is not True):
            raise ValueError('home_private_slot_name_options_invalid')
        self._slot_name_full_header_nodes = None
        home = self.artifacts['home-summary.json']
        focus = self.artifacts['focus-chain.json']
        home['chain'] = focus['chain'] = chain
        root = self.from_display(number(chain['root']), number(chain['root_owner_slot']),
                                 wanted_class='MainMenuApp')
        home['root_app'] = self.describe(root)
        if not self.value(root, 'isOpen', 'boolean') or self.value(root, 'isClosing', 'boolean'):
            raise ValueError('home_root_closed_or_closing')
        content = self.reference(root, 'content', wanted_class='components::Content')
        view = self.reference(content, 'viewContainer', wanted_class='core.components::VBox')
        inner = self.reference(view, '_content')
        home.update({'content': self.describe(content), 'view_container': self.describe(view),
                     'inner': self.describe(inner)})
        for child, parent in ((content, root), (view, content), (inner, view)):
            self.ascend(child['display'], parent['display'])
        panel_children = self.children(self.nodes[inner['display']], maximum=MAX_ROWS)
        if len(panel_children) != 1:
            raise ValueError('home_current_panel_not_unique')
        panel = self.from_display(*panel_children[0])
        panel_class = self.class_name(panel)
        self.ascend(panel['display'], inner['display'])
        home['panel'] = self.describe(panel)
        if panel_class != 'components.panels::Home':
            return {'chain': chain, 'status': 'unsupported_view', 'view_class': panel_class}
        self._slot_name_full_header_nodes = _slot_name_full_header_nodes

        navigation = self.reference(panel, 'navigation', wanted_class='core.components::VDataPane')
        box = self.reference(navigation, '_rendererContainer', wanted_class='core.components::Box')
        rows_inner = self.reference(box, '_content')
        home.update({'navigation': self.describe(navigation), 'renderer_container': self.describe(box),
                     'renderer_inner': self.describe(rows_inner)})
        for child, parent in ((navigation, panel), (box, navigation), (rows_inner, box)):
            self.ascend(child['display'], parent['display'])

        scope_box, nav_scope = self.focus_scope(navigation, allow_inactive_navigation=_allow_inactive_navigation)
        if scope_box is None:
            return {'chain': chain, 'status': 'home_no_named_focus', 'view_class': panel_class,
                    'navigation_focus': nav_scope, 'focused_candidate': None}
        if not self.same_instance(scope_box, box):
            raise ValueError('home_navigation_focus_does_not_reach_current_renderer_box')
        leaf, box_scope = self.focus_scope(box)
        leaf_class = self.class_name(leaf)
        if leaf_class not in ROW_CLASSES:
            raise ValueError('home_current_focus_leaf_class_unsupported')
        focus['nodes'] = [nav_scope, box_scope]

        children = self.children(self.nodes[rows_inner['display']], maximum=MAX_ROWS)
        if not children:
            raise ValueError('home_current_renderer_list_empty')
        controls, seen = [], set()
        home.update({'controls': controls, 'current_renderer_count': len(children),
                     'controls_order': 'display_child_array_diagnostic_only', 'logical_order_verified': False})
        for display_index, (d, slot) in enumerate(children):
            row = self.from_display(d, slot)
            row_class = self.class_name(row)
            if row_class not in ROW_CLASSES or row['as3'] in seen:
                raise ValueError('home_renderer_class_unsupported_or_instance_duplicated')
            seen.add(row['as3'])
            if self.nodes[d]['parent'] != rows_inner['display']:
                raise ValueError('home_renderer_current_parent_mismatch')
            self.ascend(d, rows_inner['display'])
            values = {name: self.value(row, name, kind) for name, kind in FIELD_TYPES.items()}
            control = {**self.describe(row), 'display_owner_slot': hex(slot),
                'display_child_index': display_index, 'index_zero_based': None,
                'position': None, 'logical_order_verified': False,
                'fields': {name: self.field_result(row, name, FIELD_TYPES[name], value)
                           for name, value in values.items()}, 'values': values,
                'label': None,
                'visible_within_root': True, 'visible_in_game': None, 'activation_available': None}
            controls.append(control)
            read_body = not focused_text_only or row['as3'] == leaf['as3']
            if not read_body and not _enroll_label_fields:
                continue
            if not read_body:
                self.io.home_row_enrollment_attempted = True
            skin = self.reference(row, '_skin', wanted_class=HOME_LABEL_SKIN)
            self.ascend(skin['display'], d)
            label = self.reference(skin, 'labelField', text=True)
            label_path = self.ascend(label['display'], d, required=skin['display'])
            root_path = self.ascend(label['display'], root['display'], required=d)
            text = None if defer_text else self.menu.text(self.nodes[label['display']])
            if not defer_text and (not text or '\0' in text):
                raise ValueError('home_primary_label_empty_or_embedded_nul')
            control.update(skin=self.describe(skin), label_instance=self.describe(label), label=text,
                           label_to_renderer=[hex(node['address']) for node in label_path],
                           label_to_root=[hex(node['address']) for node in root_path])
            if defer_text:
                self.defer_named_text(control, 'label', row, skin, label, 'labelField',
                                      control['label_to_root'], read_body=read_body)
        focused = [row for row in controls if row['values']['_isFocused']]
        if len(focused) != 1 or number(focused[0]['as3']) != leaf['as3']:
            raise ValueError('home_current_focus_chain_and_unique_row_disagree')
        selected = focused[0]
        if (number(selected['traits']), number(selected['display'])) != (leaf['traits'], leaf['display']):
            raise ValueError('home_focus_leaf_identity_changed_between_owner_paths')
        # Authenticate the focus-reference owner as well as the display owner.
        self.ascend(leaf['display'], rows_inner['display'])
        focus['nodes'].append({**self.describe(leaf), 'values': {'_isFocused': True}})
        focus['focused_leaf_candidate'] = selected['as3']
        home['focused_candidate'] = selected
        result = {'chain': chain, 'status': 'supported_home', 'view_class': panel_class,
                'current_renderer_count': len(controls), 'focused_candidate': selected,
                'focused_leaf_candidate': selected['as3'], 'current_root_view_links_verified': True}
        if defer_text:
            result['text_collection_contract'] = home['text_collection_contract'] = TEXT_COLLECTION_CONTRACT
            text_rows = (selected,) if focused_text_only else controls

            def validate_texts():
                for control in text_rows:
                    self.require_deferred_text(control, 'label', 'home_primary_label_empty_or_embedded_nul')

            self.io.pending_text_validators.append(validate_texts)
        return result


def empty_result(game, session_id):
    return {'schema': 1, 'kind': 'home_discovery_run', 'build_id': BUILD_ID,
        'session_id': session_id, 'game': game, 'capture_epoch': uuid.uuid4().hex, 'started_at': utc(),
        'complete': False, 'status': 'unknown', 'product_eligible': False, 'runtime_semantics': None,
        'focused_candidate': None, 'focused_leaf_candidate': None,
        'plan_format': 'home_direct_reference_plan', 'legacy_watch_plan_compatible': False,
        'plan_consumer': 'requires_home_reference_watch_adapter',
        'active_view_verified': False, 'modal_order_verified': False,
        'current_root_view_links_verified': False, 'logical_order_verified': False,
        'atomic_snapshot': False, 'aba_excluded': False, 'frame_verified': False,
        'generation': None, 'object_lifetime': 'unproven', 'controls_usable': False,
        'unknown_reasons': ['global_foreground_and_modal_order_unproven',
                            'frame_and_lifetime_unproven', 'home_logical_order_unproven'],
        'artifacts': {name: {} for name in ARTIFACT_NAMES}}


def finalize_artifacts(result):
    """One acceptance boundary for the API return and all serialized artifacts."""
    if not result['complete']:
        result.update({'focused_candidate': None, 'focused_leaf_candidate': None,
                       'current_root_view_links_verified': False})
    for artifact in result['artifacts'].values():
        artifact['complete'] = result['complete']
        artifact['product_eligible'] = False
        if not result['complete']:
            artifact['focused_candidate'] = None
            artifact['focused_leaf_candidate'] = None


def discover_home(session, *, activity, game, session_id, limits=DEFAULT_LIMITS, emit=lambda item: None):
    limits.validate()
    if (limits.max_requests > 3000 or limits.max_seconds > 15 or limits.max_nodes > 192 or
            limits.max_depth > 32 or limits.max_children > 256 or limits.max_trait_depth > 16 or
            limits.max_string_bytes > 256 or limits.max_paragraphs > 32):
        raise ValueError('home_discovery_limits_exceed_contract')
    activity = number(activity)
    if not 0 < activity < 2**64 or activity & 7:
        raise ValueError('home_discovery_activity_invalid')
    result, packet = empty_result(game, session_id), None
    io = WatchReads(session, limits, emit)
    try:
        if identity_key(session.game) != identity_key(game) or session.build_id != BUILD_ID:
            raise ValueError('home_discovery_collector_identity_or_build_mismatch')
        result['module_base'] = hex(session.module_base)
        result['packet_start'] = session.begin(limits.max_requests, math.ceil(limits.max_seconds * 1000))
        packet = HomeDiscoveryPacket(io, session.module_base)
        current = packet.collect(activity)
        io.recheck()
        io.phase = 'final_owner_chain'
        if packet.menu.chain(activity) != current['chain']:
            raise ValueError('home_discovery_owner_chain_changed_at_end')
        result['native_packet_end'] = session.end()
        if time.monotonic() - io.started > limits.max_seconds:
            raise ValueError('home_discovery_deadline_exceeded_after_end')
        result.update(current)
        result['complete'] = current['status'] == 'supported_home'
    except Exception as error:
        result.update({'complete': False, 'status': 'failed',
                       'error': {'type': type(error).__name__, 'message': str(error)}})
    if packet is not None:
        result['artifacts'] = packet.artifacts
        result['artifacts']['catalogs.json'].update({
            'catalogs': {hex(t): value for t, value in packet.current_catalogs.items()},
            'classes': {hex(t): value for t, value in packet.classes.items()},
            'used_bindings': list(packet.used_bindings.values())})
        result['artifacts']['home-summary.json'].update({
            'display_memberships': list(packet.memberships.values()),
            'used_binding_count': len(packet.used_bindings)})
    finalize_artifacts(result)
    result.update({'request_count': io.count, 'unique_read_count': len(io.saved),
                   'elapsed_seconds': time.monotonic() - io.started, 'finished_at': utc()})
    return result


def save_artifacts(output, result, provenance):
    finalize_artifacts(result)
    common = {key: value for key, value in result.items()
              if key not in ('artifacts', 'focused_candidate', 'focused_leaf_candidate', 'kind')}
    common.update({'source': 'native_research', 'provenance': provenance,
                   'raw_file': 'reads.jsonl', 'requests_file': 'requests.jsonl'})
    for key in ('coordinator_before', 'coordinator_after'):
        if key in provenance:
            common[key] = provenance[key]
    output = Path(output)
    for name in ARTIFACT_NAMES:
        value = {**result['artifacts'][name], **common, 'kind': KINDS[name]}
        with (output / name).open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    manifest = {key: value for key, value in result.items() if key != 'artifacts'}
    manifest.update({'artifact_files': list(ARTIFACT_NAMES), 'provenance': provenance})
    with (output / 'summary.json').open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--activity', type=number, required=True, help='freshly discovered MainMenuActivity')
    parser.add_argument('--collector', type=Path, required=True, help='explicit packet protocol collector')
    parser.add_argument('--output', type=Path, required=True, help='new directory for the separate Home plan and raw records')
    args = parser.parse_args(argv)
    state, _, before = require_current_state(ROOT, args.state)
    if not 0 < args.activity < 2**64 or args.activity & 7:
        raise ValueError('home_discovery_activity_invalid')
    output = args.output.resolve()
    if not output.is_relative_to(Path(state['session_directory']).resolve(strict=True)):
        raise ValueError('home_discovery_output_outside_current_session')
    output.mkdir(parents=True, exist_ok=False)
    provenance = {'coordinator_before': before, 'state_path': str(args.state.resolve()),
        'launch_token': state['launch_token'], 'scope': 'read_only_no_input_or_product_registration',
        'field_source': 'current_traits_exact_name_and_storage'}
    result = empty_result(state['game'], state['session_id'])
    with (output / 'requests.jsonl').open('x', encoding='utf-8', newline='\n') as log:
        def emit(item):
            log.write(json.dumps(item) + '\n')
            log.flush()
        try:
            latest, _, provenance['coordinator_before_open'] = require_current_state(ROOT, args.state)
            if state_key(latest) != state_key(state):
                raise ValueError('coordinator_changed_before_home_discovery')
            with BatchWatchSession(args.collector, state['game'], BUILD_ID, output=output / 'reads.jsonl') as session:
                provenance.update({'collector': str(args.collector.resolve()), 'collector_sha256': session.digest})
                result = discover_home(session, activity=args.activity, game=state['game'],
                                       session_id=state['session_id'], emit=emit)
                latest, _, provenance['coordinator_after'] = require_current_state(ROOT, args.state)
                if state_key(latest) != state_key(state):
                    raise ValueError('coordinator_changed_during_home_discovery')
        except Exception as error:
            result.update({'complete': False, 'status': 'failed',
                           'error': {'type': type(error).__name__, 'message': str(error)}})
    result.setdefault('finished_at', utc())
    save_artifacts(output, result, provenance)
    print(json.dumps({'output': str(output), 'complete': result['complete'], 'status': result['status'],
        'plan_format': result['plan_format'], 'legacy_watch_plan_compatible': False,
        'product_eligible': False, 'error': result.get('error')}))
    return 0 if result['complete'] else 3 if result['status'] == 'unsupported_view' else 2


if __name__ == '__main__':
    raise SystemExit(main())
