"""Research a fresh Resync DialogBox owner, current buttons and focus handler.

The native Movie focus slot and DialogButtonList._current are not selection
sources for this UI. A current ListLinearFocusInputHandler reference can supply
a candidate after joining it to current renderer membership and label fields.
The optional behavior path verifies current focusOn/Off code before joining
timeline states, including an initially null handler. Product gates stay shut.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import struct
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'src'))
from native.current_menu_probe import (BUILD_ID, VT, Limits, MenuPacket,
    identity_key, number, require_current_state, state_key, u64, utc)
from native.help_menu_probe import VECTOR_OBJECT_VTABLE, VECTOR_STORAGE_VTABLE
from native.menu_discovery import DiscoveryPacket
from native.menu_watch_probe import BatchWatchSession, WatchReads
from native.as3_object_reference import discover_object, field_binding
from native.movie_timeline import read_movie_timeline
from native.dialog_focus_behavior import read_dialog_focus_behavior
from native.ui_button_ownership import read_ui_button_ownership

OWNER_VTABLE = 0x0528dcb8
OWNER_AUX = 0x0528dd28
HANDLE_VTABLE = 0x055dbd30
HANDLE_AUX = 0x055df9b0
HANDLER_CLASS = 'core.focus::ListLinearFocusInputHandler'


def join_timeline_focus(controls, handler_candidate, behaviors):
    """Join current state to verified behavior; never infer activation or order."""
    focused, undecided = [], []
    for control in controls:
        proof = behaviors[control['traits']]
        state = control['timeline']['current_label']
        if state in proof['methods']['focusOn']['labels']:
            focused.append(control)
        elif state not in proof['methods']['focusOff']['labels']:
            undecided.append(control)
    if undecided:
        return None, 'unknown_timeline_transition', 'unknown'
    if len(focused) != 1:
        return None, 'unknown_nonunique_timeline_focus', 'unknown'
    current = focused[0]
    if handler_candidate is not None and handler_candidate['as3'] != current['as3']:
        raise ValueError('dialog_handler_and_timeline_focus_disagree')
    source = 'handler_and_verified_timeline' if handler_candidate else 'verified_timeline'
    return current, 'linked_timeline_candidate', source


class DialogPacket(DiscoveryPacket):
    def __init__(self, io, module_base, *, include_timeline=False, include_focus_behavior=False,
                 include_button_ownership=False, include_selectable=False):
        super().__init__(io, module_base)
        self.include_timeline = include_timeline or include_focus_behavior or include_selectable
        self.include_focus_behavior = include_focus_behavior or include_selectable
        self.include_button_ownership = include_button_ownership
        self.include_selectable = include_selectable

    def chain(self, owner):
        m, io, base = self.menu, self.io, self.base
        raw = io.object_fields(owner, OWNER_VTABLE, [(0x20, 8), (0x88, 8), (0xb0, 8), (0x108, 8)])
        if u64(raw[0x20, 8]) != base + OWNER_AUX or u64(raw[0x88, 8]) != base + VT['wrapper']:
            raise ValueError('dialog_owner_auxiliary_type_mismatch')
        resource, handle = u64(raw[0xb0, 8]), u64(raw[0x108, 8])
        m.typed(resource, owner + 0xb0, 0x3b0, 'resource')
        h = io.read(handle, 24, owner + 0x108, handle, 24)
        if (u64(h) != base + HANDLE_VTABLE or u64(h, 16) != base + HANDLE_AUX or
                u64(h, 8) != resource):
            raise ValueError('dialog_handle_resource_mismatch')
        holder = m.pointer(resource, 0x3a8, owner + 0xb0, 0x3b0)
        m.typed(holder, resource + 0x3a8, 0x20, 'holder')
        movie = m.pointer(holder, 0x18, resource + 0x3a8, 0x20)
        m.typed(movie, holder + 0x18, 0x20, 'movie')
        script = m.pointer(movie, 0x18, holder + 0x18, 0x20)
        m.typed(script, movie + 0x18, 0x1a0, 'script_root')
        if m.pointer(script, 0x10, movie + 0x18, 0x1a0) != movie:
            raise ValueError('dialog_script_movie_backlink_mismatch')
        stage = m.pointer(script, 0x198, movie + 0x18, 0x1a0)
        root = m.pointer(stage, 0x110, script + 0x198, 0x118)
        m.typed(root, stage + 0x110, 0xe8, 'container')
        if m.pointer(root, 0x38, stage + 0x110, 0xe8) != stage:
            raise ValueError('dialog_root_stage_backlink_mismatch')
        return dict(zip(('owner', 'embedded_wrapper', 'resource', 'handle', 'holder',
                         'movie', 'script_root', 'stage', 'root', 'root_owner_slot'),
                        map(hex, (owner, owner + 0x88, resource, handle, holder, movie,
                                  script, stage, root, stage + 0x110))))

    def generic_reference(self, parent, field, expected_class):
        offset = self.binding(parent['traits'], parent['as3'], field, 'reference_wrapper')
        item = discover_object(self.io.read, build_id=BUILD_ID, module_base=self.base,
            owner_slot=parent['as3'] + offset, expected_class=expected_class,
            owner_read=(parent['owner_slot'], parent['as3'], offset + 8))
        if item.get('state') == 'null':
            raise ValueError('dialog_focus_handler_absent')
        # Only metadata made in this packet enters the shared field verifier.
        s, traits = item['as3'], item['traits']
        self.instances[s] = item
        self.classes[traits] = item['class']
        self.current_catalogs[traits] = item['catalog']
        self.plan.all_catalogs.append(item['catalog'])
        return item

    def renderer_vector(self, button_list):
        offset = self.binding(button_list['traits'], button_list['as3'],
                              '_allItemRenderers', 'reference_wrapper')
        slot = button_list['as3'] + offset
        pointer = self.value(button_list, '_allItemRenderers', 'reference_wrapper')
        if pointer & 7:
            raise ValueError('dialog_vector_alignment_invalid')
        vt = u64(self.io.read(pointer, 8, slot, pointer, 0x78)) - self.base
        storage = u64(self.io.read(pointer + 0x40, 8, slot, pointer, 0x78)) - self.base
        if vt != VECTOR_OBJECT_VTABLE or storage != VECTOR_STORAGE_VTABLE:
            raise ValueError('dialog_vector_type_unverified')
        data, count = struct.unpack('<2Q', self.io.read(pointer + 0x58, 16, slot, pointer, 0x78))
        if not 1 <= count <= 32 or not data or data & 7:
            raise ValueError('dialog_vector_data_or_count_invalid')
        raw = self.io.read(data, count * 32, pointer + 0x58, data, count * 32)
        rows, seen = [], set()
        for index in range(count):
            value = raw[index * 32:(index + 1) * 32]
            flags, s = int.from_bytes(value[:4], 'little'), u64(value, 16)
            if flags & 0x1f != 0xc or flags & 0x200 or not s or s & 7:
                raise ValueError('dialog_vector_value_not_strong_instance')
            if s in seen:
                raise ValueError('dialog_vector_duplicate_instance')
            seen.add(s)
            row = self.instance(s, data + index * 32 + 16, wanted_class='components::DialogButton')
            self.ascend(row['display'], button_list['display'])
            rows.append(row)
        return rows, {'address': hex(pointer), 'owner_slot': hex(slot), 'data': hex(data),
            'count': count, 'order_source': 'current_all_item_renderers_vector',
            'screen_navigation_order_verified': False}

    def primary_text(self, parent, field, *, allow_empty=False):
        s = self.value(parent, field, 'reference_wrapper')
        slot = parent['as3'] + self.binding(parent['traits'], parent['as3'], field, 'reference_wrapper')
        vt = u64(self.io.read(s, 8, slot, s, 8)) - self.base
        child = self.reference(parent, field, text=vt == 0x04eca5c0)
        self.ascend(child['display'], parent['display'])
        root = self.menu.node(child['display'], child['as3'] + 0x88,
                              self.nodes[child['display']]['parent'], [])
        queue, seen, texts = [root], set(), []
        while queue:
            node = queue.pop(0)
            if node['address'] in seen or len(seen) >= 16 or len(node['path']) > 6:
                raise ValueError('dialog_text_subtree_cycle_or_limit')
            seen.add(node['address'])
            if node['own_visible'] is not True:
                raise ValueError('dialog_primary_text_ancestor_visibility_unverified')
            if node['kind'] == 'text':
                value = self.menu.text(node)
                if (not value and not allow_empty) or '\0' in value:
                    raise ValueError('dialog_primary_text_empty_or_embedded_nul')
                texts.append({'display': hex(node['address']), 'text': value})
            elif node['kind'] == 'container':
                queue.extend(self.menu.children(node))
            else:
                raise ValueError('dialog_primary_text_subtree_type_unknown')
        if len(texts) != 1:
            raise ValueError('dialog_primary_text_not_unique')
        return texts[0]

    def read_registered_text(self, chain, expected_root):
        """Read title and body from the caller's current registered Display root."""
        app = self.from_display(number(chain['root']), number(chain['root_owner_slot']),
                                expected=expected_root, wanted_class='DialogBoxApp')
        if self.describe(app) != expected_root:
            raise ValueError('dialog_registered_root_changed')
        if not self.value(app, 'isOpen', 'boolean') or self.value(app, 'isClosing', 'boolean'):
            raise ValueError('dialog_root_closed_or_closing')
        box = self.reference(app, '_dialogBox', wanted_class='components::DialogBox')
        self.ascend(box['display'], app['display'])
        return {'root_app': self.describe(app), 'dialog': self.describe(box),
                'dialog_binding': self.field_result(app, '_dialogBox', 'reference_wrapper', hex(box['as3'])),
                'title': self.primary_text(box, 'titleField', allow_empty=True),
                'body': self.primary_text(box, 'dialogText', allow_empty=True)}

    def collect(self, owner):
        chain = self.chain(owner)
        ownership = None
        if self.include_button_ownership:
            # W is embedded at owner+0x88; read W+0x10 through that current
            # typed owner, rather than inventing an owner pointer for W.
            interface = u64(self.io.object_fields(owner, OWNER_VTABLE, [(0x98, 8)])[0x98, 8])
            ownership = read_ui_button_ownership(self.io.read, build_id=BUILD_ID,
                module_base=self.base, resource=number(chain['resource']), owner_slot=owner + 0xb0,
                expected_wrapper_interface=interface,
                deadline=self.io.started + self.io.limits.max_seconds)
        app = self.from_display(number(chain['root']), number(chain['root_owner_slot']),
                                wanted_class='DialogBoxApp')
        if not self.value(app, 'isOpen', 'boolean') or self.value(app, 'isClosing', 'boolean'):
            raise ValueError('dialog_root_closed_or_closing')
        box = self.reference(app, '_dialogBox', wanted_class='components::DialogBox')
        self.ascend(box['display'], app['display'])
        button_list = self.reference(box, 'dialogButtonList', wanted_class='components::DialogButtonList')
        self.ascend(button_list['display'], box['display'])
        rows, vector = self.renderer_vector(button_list)
        controls, behaviors = [], {}
        for index, row in enumerate(rows):
            label = self.reference(row, 'labelField', text=True)
            self.ascend(label['display'], row['display'])
            text = self.menu.text(self.nodes[label['display']])
            if not text or '\0' in text:
                raise ValueError('dialog_button_label_empty_or_embedded_nul')
            controls.append({**self.describe(row), 'renderer_vector_index': index,
                'index_zero_based': None, 'label': text, 'label_as3': hex(label['as3']),
                'label_display': hex(label['display']), 'visible_within_root': True,
                'visible_in_game': None, 'activation_available': None})
            if self.include_timeline:
                controls[-1]['timeline'] = read_movie_timeline(self.io.read,
                    build_id=BUILD_ID, module_base=self.base, display=row['display'],
                    display_owner_slot=row['as3'] + 0x88)
            if self.include_focus_behavior and hex(row['traits']) not in behaviors:
                behaviors[hex(row['traits'])] = read_dialog_focus_behavior(self.io.read,
                    build_id=BUILD_ID, module_base=self.base, as3=row['as3'],
                    as3_owner_slot=row['owner_slot'], expected_display=row['display'],
                    **({'include_predicate': True} if self.include_selectable else {}))
            if self.include_selectable:
                from native.as3_dynamic_property import read_dynamic_property
                proof = behaviors[hex(row['traits'])]
                offset = proof['data_binding']['offset']
                raw_value = self.io.read(row['as3'] + offset, 32, row['owner_slot'],
                                         row['as3'], offset + 32)
                flags, data = int.from_bytes(raw_value[:4], 'little'), u64(raw_value, 16)
                if flags & 0x1f != 0xc or flags & 0x200:
                    raise ValueError('dialog_data_not_strong_object')
                predicate = proof['predicate']
                value = read_dynamic_property(self.io.read, build_id=BUILD_ID,
                    module_base=self.base, object_address=data,
                    object_owner_slot=row['as3'] + offset + 16,
                    name_node=number(predicate['name_node']),
                    name_owner_slot=number(predicate['name_owner_slot']),
                    expected_name=predicate['property_name'])
                controls[-1]['selectable_evidence'] = value
                # Own dynamic storage is observed. Fixed Traits/getter lookup
                # precedes dynamic fallback and is not resolved by this path.
                controls[-1]['own_dynamic_selectable_value'] = value['boolean_value']
                controls[-1]['method_property_resolution_verified'] = False
                controls[-1]['method_predicate_result'] = None
        handler = self.generic_reference(button_list, '_focusInputHandler', HANDLER_CLASS)
        # Generic objects have data slots below the display instance's 0x90
        # lower bound. Use the just-discovered generic catalog, not the display
        # field verifier; io.recheck() validates these exact rows and names too.
        binding = field_binding(handler, '_focusedItem', 'reference_wrapper')
        offset = binding['offset_or_index']
        if type(offset) is not int or not 0x40 <= offset <= 4088:
            raise ValueError('dialog_focused_item_offset_outside_generic_instance')
        slot = handler['as3'] + offset
        pointer = u64(self.io.read(slot, 8, handler['owner_slot'], handler['as3'], offset + 8))
        focused = None
        if pointer:
            if pointer & 7:
                raise ValueError('dialog_focused_reference_tagged')
            selected = self.instance(pointer, slot, wanted_class='components::DialogButton')
            matches = [row for row in controls if number(row['as3']) == pointer and
                       number(row['display']) == selected['display']]
            if len(matches) != 1:
                raise ValueError('dialog_focused_item_not_current_renderer')
            self.ascend(selected['display'], button_list['display'])
            focused = matches[0]
        focus_state = 'linked_candidate' if focused else 'unknown_null_handler_item'
        focus_source = 'current_handler_reference' if focused else 'unknown'
        if self.include_focus_behavior:
            focused, focus_state, focus_source = join_timeline_focus(controls, focused, behaviors)
        return {'chain': chain, 'root_app': self.describe(app), 'dialog': self.describe(box),
            'button_list': self.describe(button_list), 'renderer_vector': vector, 'controls': controls,
            'title': self.primary_text(box, 'titleField'), 'body': self.primary_text(box, 'dialogText'),
            'focus_handler': {'as3': hex(handler['as3']), 'owner_slot': hex(handler['owner_slot']),
                'traits': hex(handler['traits']), 'class': handler['class'],
                'focused_item_offset': hex(offset), 'focused_item_binding_row': binding['row_address'],
                'focused_item_owner': hex(slot),
                'focused_item': hex(pointer)},
            'focused_candidate': focused, 'focus_state': focus_state, 'focus_source': focus_source,
            'focus_behaviors': behaviors,
            'button_ownership': ownership,
            'timeline_collected': self.include_timeline,
            'current_root_view_links_verified': True, 'current_renderer_membership_verified': True}


def probe_dialog(session, *, owner, game, session_id, include_timeline=False, include_focus_behavior=False,
                 include_button_ownership=False, include_selectable=False,
                 limits=Limits(max_requests=3000, max_seconds=15), emit=lambda item: None):
    limits.validate()
    if any(type(option) is not bool for option in
           (include_timeline, include_focus_behavior, include_button_ownership, include_selectable)):
        raise ValueError('dialog_timeline_option_invalid')
    if limits.max_requests > 3000 or limits.max_seconds > 15:
        raise ValueError('dialog_limits_exceed_contract')
    if type(owner) is not int or not 0 < owner < 2**64 - 0x380 or owner & 7:
        raise ValueError('dialog_owner_address_invalid')
    result = {'schema': 1, 'kind': 'dialog_menu_packet', 'build_id': BUILD_ID,
        'source': 'native_research', 'session_id': session_id, 'game': game,
        'capture_epoch': uuid.uuid4().hex, 'started_at': utc(), 'complete': False,
        'focused_candidate': None, 'focus_state': 'unknown', 'focus_source': 'unknown', 'product_eligible': False,
        'runtime_semantics': None, 'atomic_snapshot': False, 'aba_excluded': False,
        'active_view_verified': False, 'modal_order_verified': False, 'generation': None,
        'current_root_view_links_verified': False, 'current_renderer_membership_verified': False,
        'object_lifetime': 'unproven', 'controls_usable': False,
        'timeline_requested': include_timeline or include_focus_behavior or include_selectable, 'timeline_collected': False,
        'focus_behavior_requested': include_focus_behavior or include_selectable,
        'button_ownership_requested': include_button_ownership,
        'selectable_requested': include_selectable,
        'unknown_reasons': ['global_activity_and_modal_order_unproven', 'frame_and_lifetime_unproven']}
    io = WatchReads(session, limits, emit)
    try:
        if identity_key(session.game) != identity_key(game) or session.build_id != BUILD_ID:
            raise ValueError('dialog_collector_identity_or_build_mismatch')
        result['module_base'] = hex(session.module_base)
        result['packet_start'] = session.begin(limits.max_requests, math.ceil(limits.max_seconds * 1000))
        packet = DialogPacket(io, session.module_base, include_timeline=include_timeline,
                              include_focus_behavior=include_focus_behavior,
                              include_button_ownership=include_button_ownership,
                              include_selectable=include_selectable)
        current = packet.collect(owner)
        io.recheck()
        io.phase = 'final_owner_chain'
        if packet.chain(owner) != current['chain']:
            raise ValueError('dialog_owner_chain_changed_at_end')
        result['packet_end'] = session.end()
        if time.monotonic() - io.started > limits.max_seconds:
            raise ValueError('dialog_deadline_exceeded_after_packet_end')
        result.update(current)
        result['catalogs'] = {hex(t): cat for t, cat in packet.current_catalogs.items()}
        result['complete'] = True
        if not result['focused_candidate']:
            result['unknown_reasons'].append('current_focus_unverified:' + result['focus_state'])
    except Exception as error:
        result.update({'complete': False, 'focused_candidate': None, 'focus_state': 'unknown',
                       'error': {'type': type(error).__name__, 'message': str(error)}})
    result.update({'request_count': io.count, 'elapsed_seconds': time.monotonic() - io.started,
                   'finished_at': utc()})
    return result


def discard_current_observation(result):
    """An outer coordinator failure invalidates even a completed read packet."""
    for name in ('chain', 'root_app', 'dialog', 'button_list', 'renderer_vector',
                 'controls', 'title', 'body', 'focus_handler', 'catalogs', 'focus_behaviors',
                 'button_ownership'):
        result.pop(name, None)
    result.update(complete=False, focused_candidate=None, focus_state='unknown', focus_source='unknown',
        current_root_view_links_verified=False, current_renderer_membership_verified=False,
        timeline_collected=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--owner', type=number, required=True)
    parser.add_argument('--collector', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--timeline', action='store_true',
                        help='Read current MovieClip labels as research data, without deriving focus from them')
    parser.add_argument('--focus-behavior', action='store_true',
                        help='Verify current focus methods and join their labels to current timeline states')
    parser.add_argument('--button-ownership', action='store_true',
                        help='Research the current UI Button list, target mask and separate Resource gate')
    parser.add_argument('--selectable', action='store_true',
                        help='Verify the current predicate name and own dynamic selectable value, without activation claims')
    args = parser.parse_args(argv)
    state, _, before = require_current_state(ROOT, args.state)
    args.output.mkdir(parents=True, exist_ok=False)
    result = {'complete': False, 'product_eligible': False, 'focused_candidate': None, 'focus_state': 'unknown'}
    provenance = {'coordinator_before': before, 'state_path': str(args.state.resolve()),
                  'coordinator_gate_scope': 'before_and_after_not_a_continuous_worker_lease'}
    with (args.output / 'requests.jsonl').open('x', encoding='utf-8') as log:
        def emit(item):
            log.write(json.dumps(item) + '\n')
            log.flush()
        try:
            latest, _, provenance['coordinator_before_open'] = require_current_state(ROOT, args.state)
            if state_key(latest) != state_key(state):
                raise ValueError('coordinator_changed_before_dialog_probe')
            with BatchWatchSession(args.collector, state['game'], BUILD_ID,
                                   output=args.output / 'reads.jsonl') as session:
                provenance['collector_sha256'] = session.digest
                result = probe_dialog(session, owner=args.owner, game=state['game'],
                                      session_id=state['session_id'], include_timeline=args.timeline,
                                      include_focus_behavior=args.focus_behavior,
                                      include_button_ownership=args.button_ownership,
                                      include_selectable=args.selectable, emit=emit)
                latest, _, provenance['coordinator_after'] = require_current_state(ROOT, args.state)
                if state_key(latest) != state_key(state):
                    raise ValueError('coordinator_changed_during_dialog_probe')
        except Exception as error:
            discard_current_observation(result)
            result.update({'complete': False, 'focused_candidate': None, 'focus_state': 'unknown',
                           'current_root_view_links_verified': False, 'current_renderer_membership_verified': False,
                           'error': {'type': type(error).__name__, 'message': str(error)}})
    result['provenance'] = provenance
    (args.output / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'output': str(args.output.resolve()), 'complete': result['complete'],
                     'focus_state': result['focus_state'], 'error': result.get('error')}))
    return 0 if result['complete'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
