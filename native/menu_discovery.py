"""Prepare a fresh HelpPlan from one bounded coordinator-owned read packet.

No previous address, field offset or catalog is an input. Metadata is read from
current Traits and fields are selected by exact name/storage. Supported card views
are HMenuPanel and the observed HMenuPanelThin. Other panels remain unsupported.
This research command performs no game input, VM calls, NVDA or product registration.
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
from native.as3_catalog import catalog_slots, qualified_class_name
from native.current_menu_probe import (BUILD_ID, Limits, identity_key, number,
                                      require_current_state, state_key, utc)
from native.help_menu_probe import HelpPacket, TEXT_BRIDGE_VTABLE
from native.menu_watch_probe import BatchWatchSession, WatchPlan, WatchReads

ARTIFACT_NAMES = ('panel-summary.json', 'renderer-summary.json', 'skin-summary.json', 'catalogs.json')
KINDS = dict(zip(ARTIFACT_NAMES, ('current_panel_reference_research', 'current_help_focus_research',
                                'renderer_skin_text_research', 'current_menu_discovery_catalogs')))
TEXT_COLLECTION_CONTRACT = 'late_after_structure_recheck_v1'


class CurrentCatalogs:
    """Catalogs produced in this packet only; no source file or old process state."""
    catalog = WatchPlan.catalog

    def __init__(self):
        self.all_catalogs = []


class DiscoveryPacket(HelpPacket):
    def __init__(self, io, module_base):
        super().__init__(CurrentCatalogs(), io, module_base)
        self.instances, self.current_catalogs = {}, {}
        self.artifacts = {name: {} for name in ARTIFACT_NAMES}

    def instance(self, *args, **kwargs):
        result = super().instance(*args, **kwargs)
        self.instances[result['as3']] = result
        return result

    def class_name(self, item):
        t, s = item['traits'], item['as3']
        if t not in self.classes:
            self.classes[t] = qualified_class_name(self.io.read, build_id=BUILD_ID, module_base=self.base,
                                                   traits=t, traits_owner_slot=s + 0x28)
        return self.classes[t]['qualified_name']

    def ensure_catalog(self, traits, s):
        if traits in self.current_catalogs:
            return self.current_catalogs[traits]
        if s not in self.instances or self.instances[s]['traits'] != traits:
            raise ValueError('discovery_traits_has_no_current_instance_owner')
        item = self.instances[s]
        depth = self.menu.check_slot_chain(traits, s + 0x28)
        io = self.io
        read_many = getattr(io, 'read_many', None)
        check_abort = getattr(io, '_check_abort', None)
        if callable(read_many) and callable(check_abort):
            def _abortable_read_many(keys, _rm=read_many, _chk=check_abort):
                _chk()
                return _rm(keys)
            cap = getattr(read_many, 'max_batch_bytes', None)
            if type(cap) is not int or cap <= 0:
                sess = getattr(io, 'session', None)
                cap = getattr(sess, 'max_read_batch_bytes', None)
            if type(cap) is int and 0 < cap <= 32768:
                _abortable_read_many.max_batch_bytes = cap
            read_many_fn = _abortable_read_many
        else:
            read_many_fn = read_many if callable(read_many) else None
        catalog = catalog_slots(io.read, build_id=BUILD_ID, instance=s,
            instance_owner_slot=item['owner_slot'], traits=traits, max_depth=depth,
            max_slots=1024, read_values=False, read_many=read_many_fn,
            **self._catalog_options(traits))
        self.current_catalogs[traits] = catalog
        self.plan.all_catalogs.append(catalog)
        return catalog

    def _catalog_options(self, traits):
        return {}

    def binding(self, traits, s, name, kind):
        self.ensure_catalog(traits, s)
        return super().binding(traits, s, name, kind)

    def describe(self, item):
        result = {key: hex(item[key]) for key in ('as3', 'owner_slot', 'traits', 'display')}
        result['own_visible'] = item['own_visible']
        if item['traits'] in self.classes:
            result['class'] = self.classes[item['traits']]
        return result

    def field_result(self, item, name, kind, value):
        offset = self.binding(item['traits'], item['as3'], name, kind)
        matches = [row for group in self.current_catalogs[item['traits']]['containers']
                   for row in group['slots'] if row.get('name') == name]
        if len(matches) != 1:
            raise ValueError('discovery_field_binding_ambiguous')
        return {'offset': hex(offset), 'type': kind, 'value': value, 'row_address': matches[0]['row_address']}

    def defer_named_text(self, target, field, control, skin, text_item, name, root_path, *, read_body=True):
        text = self.describe(text_item)
        target[field + '_instance'] = text
        target[field + '_source'] = {
            'source': 'current_named_text_field_pending_late_body_read',
            'text_field': text,
            'named_path': [
                {'via': '_skin', 'instance': self.describe(skin), 'native_text_instance_verified': False,
                 'binding': self.field_result(control, '_skin', 'reference_wrapper', hex(skin['as3']))},
                {'via': name, 'instance': text, 'native_text_instance_verified': True,
                 'binding': self.field_result(skin, name, 'reference_wrapper', hex(text_item['as3']))},
            ],
            'display_path_to_root': root_path,
        }
        target[field + '_state'] = 'pending_late_text' if read_body else 'owned_field_pending_native_end'
        if read_body:
            self.io.pending_late_texts.append((self, text_item, target, field))

    @staticmethod
    def require_deferred_text(target, field, reason, *, allow_empty=False):
        value = target.get(field)
        if (target.get(field + '_state') != 'observed_text_pending_native_end'
                or not isinstance(value, str) or '\0' in value or (not allow_empty and not value)):
            raise ValueError(reason)

    def collect(self, activity):
        chain = self.menu.chain(activity)
        if chain['activation_latch_candidate'] is not True:
            raise ValueError('discovery_activity_activation_latch_false')
        return self.collect_current_chain(chain)

    def collect_current_chain(self, chain, *, defer_text=False):
        """Read a caller-verified current root; no Activity latch is inferred.

        All upstream Resource/Movie and registry ownership must be rechecked by
        the caller in the same packet before any result is accepted.
        """
        panel_out, renderer_out, skin_out, _ = (self.artifacts[name] for name in ARTIFACT_NAMES)
        panel_out['chain'] = skin_out['chain'] = chain
        root = self.from_display(number(chain['root']), number(chain['root_owner_slot']), wanted_class='MainMenuApp')
        panel_out['root_app'] = self.describe(root)
        if not self.value(root, 'isOpen', 'boolean') or self.value(root, 'isClosing', 'boolean'):
            raise ValueError('discovery_root_closed_or_closing')
        content = self.reference(root, 'content', wanted_class='components::Content')
        panel_out['content'] = self.describe(content)
        view = self.reference(content, 'viewContainer', wanted_class='core.components::VBox')
        panel_out['view_container'] = self.describe(view)
        inner = self.reference(view, '_content')
        panel_out['inner'] = self.describe(inner)
        for child, ancestor in ((content, root), (view, content), (inner, view)):
            self.ascend(child['display'], ancestor['display'])
        panels = self.children(self.nodes[inner['display']], maximum=32)
        if len(panels) != 1:
            raise ValueError('discovery_current_panel_not_unique')
        panel = self.from_display(*panels[0])
        panel_class = self.class_name(panel)
        self.ascend(panel['display'], inner['display'])
        panel_out['panels'] = [{**self.describe(panel), 'display_owner_slot': hex(panels[0][1])}]
        if panel_class not in ('components.panels::HMenuPanel', 'components.panels::HMenuPanelThin'):
            return {'chain': chain, 'status': 'unsupported_view', 'view_class': panel_class}

        menu = self.reference(panel, 'menu', wanted_class='core.components::HMenu')
        self.ascend(menu['display'], panel['display'])
        menu_values = {name: self.value(menu, name, 'boolean') for name in ('_isFocused', '_isChildFocused', '_enabled')}
        menu_values['_focusedIndex'] = self.value(menu, '_focusedIndex', 'int32')
        if menu_values['_isFocused'] or not menu_values['_isChildFocused']:
            raise ValueError('discovery_hmenu_child_focus_not_current')
        renderer = self.reference(menu, '_itemRendererContainer')
        self.ascend(renderer['display'], menu['display'])
        rows, logical_vector = self.logical_renderers(menu, renderer)
        count, index = len(rows), menu_values['_focusedIndex']
        if not 0 <= index < count:
            raise ValueError('discovery_focused_index_outside_current_count')
        renderer_out.update({'nodes': [
            {**self.describe(panel), 'values': {'menu': hex(menu['as3'])}},
            {**self.describe(menu), 'values': menu_values}],
            'scope': 'current_help_direct_renderer_skin_primary_labels',
            'controls': [], 'texts': [], 'current_renderer_count': count,
            'logical_renderer_vector': logical_vector,
            'focused_index_zero_based': index,
            'discovered_nodes': [{**self.nodes[renderer['display']], 'owner_slot': renderer['as3'] + 0x88, 'path': []}]})
        skin_out['controls'] = []
        seen, focused, row_traits, skin_traits = set(), [], set(), set()
        for position, (row, display_slot, display_index) in enumerate(rows):
            display = row['display']
            if row['as3'] in seen or self.nodes[display]['parent'] != renderer['display']:
                raise ValueError('discovery_renderer_duplicate_or_parent_changed')
            seen.add(row['as3'])
            row_traits.add(row['traits'])
            self.ascend(display, renderer['display'])
            values = {name: self.value(row, name, 'boolean') for name in ('_isFocused', '_enabled', '_selectable')}
            if values['_isFocused']:
                focused.append(position)
            skin = self.reference(row, '_skin', wanted_class='skins::HMenuGlowButtonSkin')
            skin_traits.add(skin['traits'])
            self.ascend(skin['display'], display)
            label = self.reference(skin, 'labelField', text=True)
            path = self.ascend(label['display'], display, required=skin['display'])
            text = None if defer_text else self.menu.text(self.nodes[label['display']])
            if not defer_text and (not text or '\0' in text):
                raise ValueError('discovery_primary_label_empty_or_embedded_nul')
            # Some skins expose a separate description. Its absence is explicit;
            # never substitute decorative text or a previous card's description.
            self.ensure_catalog(skin['traits'], skin['as3'])
            description_slots = [slot for group in self.current_catalogs[skin['traits']]['containers']
                                 for slot in group['slots'] if slot.get('name') == 'descriptionField']
            description, description_field, description_path = None, None, None
            if description_slots:
                if len(description_slots) != 1 or description_slots[0].get('storage') != 'reference_wrapper':
                    raise ValueError('discovery_description_binding_ambiguous_or_wrong_storage')
                description_field = self.reference(skin, 'descriptionField', text=True)
                description_path = self.ascend(description_field['display'], display, required=skin['display'])
                if not defer_text:
                    description = self.menu.text(self.nodes[description_field['display']])
                    if '\0' in description:
                        raise ValueError('discovery_description_embedded_nul')
            control = {
                'display': hex(display), 'owner_slot': hex(display_slot), 'as3': hex(row['as3']),
                'as3_owner_slot': hex(row['owner_slot']), 'traits': hex(row['traits']),
                'class': self.classes[row['traits']], 'index_zero_based': position,
                'display_child_index': display_index,
                'fields': {name: self.field_result(row, name, 'boolean', value) for name, value in values.items()},
                'label': text, 'label_display': hex(label['display']), 'description': description,
                'description_display': hex(description_field['display']) if description_field else None,
                'visible_within_root': True,
                'visible_in_game': None, 'activation_available': None,
                'label_to_renderer': [hex(node['address']) for node in path]}
            renderer_out['controls'].append(control)
            renderer_out['texts'].append({'text': text, 'display': hex(label['display']), 'focused': values['_isFocused']})
            skin_out['controls'].append({'as3': hex(row['as3']), 'display': hex(display),
                'skin': hex(skin['as3']), 'skin_traits': hex(skin['traits']), 'skin_class': self.classes[skin['traits']],
                'texts': [{'field': 'labelField', 'as3': hex(label['as3']), 'display': hex(label['display']),
                           'bridge_vtable_rva': hex(TEXT_BRIDGE_VTABLE), 'text': text,
                           'own_visible': self.nodes[label['display']]['own_visible']}], **values})
            if defer_text:
                label_path = self.ascend(label['display'], root['display'], required=display)
                control['label_to_root'] = [hex(node['address']) for node in label_path]
                self.defer_named_text(control, 'label', row, skin, label, 'labelField', control['label_to_root'])
                if description_field is None:
                    control.update(description_instance=None, description_state='absent')
                else:
                    to_root = self.ascend(description_field['display'], root['display'], required=display)
                    control['description_to_renderer'] = [hex(node['address']) for node in description_path]
                    control['description_to_root'] = [hex(node['address']) for node in to_root]
                    self.defer_named_text(control, 'description', row, skin, description_field, 'descriptionField',
                                          control['description_to_root'])
        if focused != [index]:
            raise ValueError('discovery_hmenu_index_and_unique_focus_disagree')
        renderer_out['catalogs'] = {hex(t): self.current_catalogs[t] for t in (panel['traits'], menu['traits'])}
        renderer_out['control_catalogs'] = {hex(t): self.current_catalogs[t] for t in row_traits}
        skin_out['catalogs'] = {hex(t): self.current_catalogs[t] for t in skin_traits}
        renderer_out['focused_leaf_candidate'] = renderer_out['controls'][index]['as3']
        result = {'chain': chain, 'status': ('supported_help' if panel_class == 'components.panels::HMenuPanel'
                                         else 'supported_options'), 'view_class': panel_class,
                'current_renderer_count': count, 'focused_index_zero_based': index}
        if defer_text:
            result['text_collection_contract'] = renderer_out['text_collection_contract'] = TEXT_COLLECTION_CONTRACT

            def validate_texts():
                for control in renderer_out['controls']:
                    self.require_deferred_text(control, 'label', 'discovery_primary_label_empty_or_embedded_nul')
                    if control['description_state'] != 'absent':
                        self.require_deferred_text(control, 'description', 'discovery_description_embedded_nul',
                                                   allow_empty=True)
                for control, text, skin_control in zip(renderer_out['controls'], renderer_out['texts'],
                                                       skin_out['controls']):
                    text['text'] = skin_control['texts'][0]['text'] = control['label']

            self.io.pending_text_validators.append(validate_texts)
        return result


def discover(session, *, activity, game, session_id, limits=Limits(max_requests=3000, max_seconds=15), emit=lambda item: None):
    limits.validate()
    if (limits.max_requests > 3000 or limits.max_seconds > 15 or limits.max_trait_depth > 16 or
            limits.max_depth > 32 or limits.max_children > 256):
        raise ValueError('discovery_limits_exceed_contract')
    result = {'schema': 1, 'kind': 'menu_discovery_run', 'build_id': BUILD_ID, 'session_id': session_id,
        'game': game, 'capture_epoch': uuid.uuid4().hex, 'started_at': utc(), 'complete': False,
        'status': 'unknown', 'product_eligible': False, 'runtime_semantics': None, 'focused_candidate': None,
        'active_view_verified': False, 'modal_order_verified': False, 'atomic_snapshot': False,
        'generation': None, 'aba_excluded': False, 'object_lifetime': 'unproven',
        'unknown_reasons': ['global_foreground_and_modal_order_unproven', 'frame_and_lifetime_unproven'],
        'artifacts': {name: {} for name in ARTIFACT_NAMES}}
    io = WatchReads(session, limits, emit)
    packet = None
    try:
        if identity_key(session.game) != identity_key(game) or session.build_id != BUILD_ID:
            raise ValueError('discovery_collector_identity_or_build_mismatch')
        result['module_base'] = hex(session.module_base)
        result['packet_start'] = session.begin(limits.max_requests, math.ceil(limits.max_seconds * 1000))
        packet = DiscoveryPacket(io, session.module_base)
        current = packet.collect(activity)
        io.recheck()
        io.phase = 'final_owner_chain'
        if packet.menu.chain(activity) != current['chain']:
            raise ValueError('discovery_root_chain_changed_at_end')
        result['native_packet_end'] = session.end()
        if time.monotonic() - io.started > limits.max_seconds:
            raise ValueError('discovery_deadline_exceeded_after_packet_end')
        result.update(current)
        result['complete'] = current['status'] in ('supported_help', 'supported_options')
    except Exception as error:
        result.update({'complete': False, 'status': 'failed',
                       'error': {'type': type(error).__name__, 'message': str(error)}})
    if packet is not None:
        result['artifacts'] = packet.artifacts
        result['artifacts']['catalogs.json']['catalogs'] = {hex(t): cat for t, cat in packet.current_catalogs.items()}
        result['artifacts']['catalogs.json']['classes'] = {hex(t): cls for t, cls in packet.classes.items()}
    # The direct Python return has the same acceptance boundary as the files.
    # Keep provisional fields for diagnosis, but never leave a selected candidate
    # available after end/identity/time validation failed.
    for artifact in result['artifacts'].values():
        artifact['complete'] = result['complete']
        artifact['product_eligible'] = False
        if not result['complete']:
            artifact['focused_leaf_candidate'] = None
            artifact['focused_candidate'] = None
    result.update({'request_count': io.count, 'unique_read_count': len(io.saved),
                   'elapsed_seconds': time.monotonic() - io.started, 'finished_at': utc()})
    return result


def save_artifacts(output, result, provenance):
    """Write each summary once, all referring to this directory's raw JSONL."""
    output = Path(output)
    common = {key: result[key] for key in ('schema', 'build_id', 'session_id', 'game', 'capture_epoch',
        'started_at', 'finished_at', 'complete', 'status', 'product_eligible', 'runtime_semantics',
        'active_view_verified', 'modal_order_verified', 'atomic_snapshot', 'generation', 'aba_excluded',
        'object_lifetime', 'unknown_reasons', 'request_count', 'elapsed_seconds') if key in result}
    common.update({'source': 'native_research', 'raw_file': 'reads.jsonl', 'requests_file': 'requests.jsonl',
                   'provenance': provenance})
    for key in ('native_packet_end', 'error'):
        if key in result:
            common[key] = result[key]
    for key in ('coordinator_before', 'coordinator_after'):
        if key in provenance:
            common[key] = provenance[key]
    for name in ARTIFACT_NAMES:
        value = {**result['artifacts'].get(name, {}), **common, 'kind': KINDS[name]}
        if not result['complete']:
            value['focused_leaf_candidate'] = None
        with (output / name).open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    manifest = {key: value for key, value in result.items() if key != 'artifacts'}
    manifest['artifact_files'] = list(ARTIFACT_NAMES)
    manifest['provenance'] = provenance
    with (output / 'summary.json').open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--state', type=Path, required=True)
    p.add_argument('--activity', type=number, required=True, help='newly discovered MainMenuActivity address')
    p.add_argument('--collector', type=Path, required=True, help='explicit packet protocol collector')
    p.add_argument('--output', type=Path, required=True, help='new directory for all HelpPlan inputs and raw data')
    args = p.parse_args(argv)
    state, _, before = require_current_state(ROOT, args.state)
    if not 0 < args.activity < 2**64 or args.activity & 7:
        raise ValueError('discovery_activity_invalid')
    args.output.mkdir(parents=True, exist_ok=False)
    provenance = {'coordinator_before': before, 'state_path': str(args.state.resolve()),
                  'launch_token': state['launch_token'], 'field_source': 'current_traits_exact_name_and_storage',
                  'scope': 'read_only_no_input_or_product_registration'}
    result = {'schema': 1, 'kind': 'menu_discovery_run', 'build_id': BUILD_ID,
        'session_id': state['session_id'], 'game': state['game'], 'capture_epoch': uuid.uuid4().hex,
        'started_at': utc(), 'complete': False, 'status': 'failed', 'product_eligible': False,
        'artifacts': {name: {} for name in ARTIFACT_NAMES}}
    with (args.output / 'requests.jsonl').open('x', encoding='utf-8', newline='\n') as log:
        def emit(item):
            log.write(json.dumps(item) + '\n')
            log.flush()
        try:
            latest, _, provenance['coordinator_before_open'] = require_current_state(ROOT, args.state)
            if state_key(latest) != state_key(state):
                raise ValueError('coordinator_changed_before_menu_discovery')
            with BatchWatchSession(args.collector, state['game'], BUILD_ID,
                                   output=args.output / 'reads.jsonl') as session:
                provenance['collector'] = str(args.collector.resolve())
                provenance['collector_sha256'] = session.digest
                result = discover(session, activity=args.activity, game=state['game'],
                                  session_id=state['session_id'], emit=emit)
                latest, _, provenance['coordinator_after'] = require_current_state(ROOT, args.state)
                if state_key(latest) != state_key(state):
                    raise ValueError('coordinator_changed_during_menu_discovery')
        except Exception as error:
            result.update({'complete': False, 'status': 'failed', 'focused_candidate': None,
                           'error': {'type': type(error).__name__, 'message': str(error)}})
    result.setdefault('finished_at', utc())
    save_artifacts(args.output, result, provenance)
    print(json.dumps({'output': str(args.output.resolve()), 'complete': result['complete'],
                      'status': result['status'], 'product_eligible': False, 'error': result.get('error')}))
    return 0 if result['complete'] else 3 if result['status'] == 'unsupported_view' else 2


if __name__ == '__main__':
    raise SystemExit(main())
