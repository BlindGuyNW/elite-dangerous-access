"""Current ControlOptionsActivity reference research; never product enrollment.

The owner recipe is tied to the current-build constructor at RVA 0x0477dfa0.
Every path step uses the current AS3 metadata and a checked display backlink.
No game function, input, or NVDA call is made.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
from native.current_menu_probe import BUILD_ID, Limits, MenuPacket, identity_key, number, require_current_state, state_key, u64, utc
from native.home_discovery import HomeDiscoveryPacket
from native.menu_watch_probe import BatchWatchSession, WatchReads

OWNER_VTABLE = 0x0560e3b0
OWNER_FIELDS = ((0x20, 8), (0x70, 8), (0x79, 1), (0x80, 8), (0x88, 8), (0x90, 8))
SUBOBJECTS = {0x20: 0x0560e460, 0x80: 0x0560e478, 0x88: 0x0560e4d8, 0x90: 0x0560e4f8}
# Exact current-metadata types observed without a child-focus slot. This only
# permits a local focus leaf candidate; it does not prove global input ownership.
FOCUS_LEAVES_WITHOUT_CHILD_SLOT = frozenset((
    'frontend.components::ComboBoxItemRenderer',
    'frontend.components::MenuListButton',
    'frontend.components::SliderItemRenderer',
))


class ControlOptionsChain(MenuPacket):
    def chain(self, activity):
        fields = self.io.object_fields(activity, OWNER_VTABLE, OWNER_FIELDS)
        for offset, expected in SUBOBJECTS.items():
            if u64(fields[(offset, 8)]) != self.base + expected:
                raise ValueError('control_options_subobject_vtable_mismatch')
        wrapper = u64(fields[(0x70, 8)])
        self.typed(wrapper, activity + 0x70, 0x30, 'wrapper')
        resource = self.pointer(wrapper, 0x28, activity + 0x70, 0x30)
        self.typed(resource, wrapper + 0x28, 0x3b0, 'resource')
        holder = self.pointer(resource, 0x3a8, wrapper + 0x28, 0x3b0)
        self.typed(holder, resource + 0x3a8, 0x20, 'holder')
        movie = self.pointer(holder, 0x18, resource + 0x3a8, 0x20)
        self.typed(movie, holder + 0x18, 0x20, 'movie')
        script_root = self.pointer(movie, 0x18, holder + 0x18, 0x20)
        self.typed(script_root, movie + 0x18, 0x1a0, 'script_root')
        if self.pointer(script_root, 0x10, movie + 0x18, 0x1a0) != movie:
            raise ValueError('control_options_movie_backlink_mismatch')
        stage = self.pointer(script_root, 0x198, movie + 0x18, 0x1a0)
        stage_vtable = u64(self.io.read(stage, 8, script_root + 0x198, stage, 0x118))
        if stage_vtable != self.base + 0x04ea1938:
            raise ValueError('control_options_stage_type_unknown')
        root = self.pointer(stage, 0x110, script_root + 0x198, 0x118)
        self.typed(root, stage + 0x110, 0xe8, 'container')
        if self.pointer(root, 0x38, stage + 0x110, 0xe8) != stage:
            raise ValueError('control_options_root_stage_backlink_mismatch')
        return {'activity': hex(activity), 'wrapper': hex(wrapper), 'resource': hex(resource),
                'holder': hex(holder), 'movie': hex(movie), 'script_root': hex(script_root),
                'stage': hex(stage), 'root': hex(root), 'root_owner_slot': hex(stage + 0x110),
                'owner_flag_79_raw': fields[(0x79, 1)].hex(), 'active_view_verified': False}


class ControlOptionsPacket(HomeDiscoveryPacket):
    def __init__(self, io, module_base):
        super().__init__(io, module_base)
        self.menu = ControlOptionsChain(io, module_base, [])

    def inspect(self, item):
        self.class_name(item)
        catalog = self.ensure_catalog(item['traits'], item['as3'])
        slots = [row for container in catalog['containers'] for row in container['slots']]
        values = {}
        for name in ('_isFocused', '_isChildFocused', '_enabled', '_focusable', '_selectable',
                     '_toggled', '_disabledState', '_focusedIndex', '_selectedIndex', 'isOpen', 'isClosing'):
            matches = [row for row in slots if row.get('name') == name]
            if not matches:
                continue
            if len(matches) != 1 or matches[0]['storage'] not in ('boolean', 'int32'):
                values[name] = {'state': 'unknown', 'reason': 'ambiguous_or_unsupported_storage'}
                continue
            values[name] = self.value(item, name, matches[0]['storage'])
        return {**self.describe(item), 'fields': [
            {'name': row.get('name'), 'storage': row['storage'], 'offset_or_index': row['offset_or_index']}
            for row in slots], 'values': values}

    def collect_path(self, activity, path, follow_focus=False, tail=()):
        chain = self.menu.chain(activity)
        return self.collect_current_chain(chain, path, follow_focus, tail)

    def collect_current_chain(self, chain, path, follow_focus=False, tail=()):
        """Caller revalidates this current Resource/Movie chain in this packet.

        This entry does not assert an Activity latch or global input ownership.
        It also supports a registry-owned Resource without inventing an Activity.
        """
        root = self.from_display(number(chain['root']), number(chain['root_owner_slot']),
                                 wanted_class='OptionScreen2App')
        nodes = [{'via': 'current_activity_movie_root', **self.inspect(root)}]
        self.diagnostic_nodes = nodes
        if nodes[0]['values'].get('isOpen') is not True or nodes[0]['values'].get('isClosing') is not False:
            raise ValueError('control_options_root_not_open')
        item = root
        for name in path:
            child = self.reference(item, name, text=name.endswith('Field'))
            self.ascend(child['display'], root['display'])
            nodes.append(self.path_node(child, name))
            item = child
        focused = None
        if follow_focus:
            seen = set()
            for _ in range(16):
                if item['as3'] in seen:
                    raise ValueError('control_options_focus_cycle')
                seen.add(item['as3'])
                values = nodes[-1]['values']
                child_focus = values.get('_isChildFocused')
                # Missing metadata is allowed only for these observed types.
                # Present-but-unknown or contradictory child focus still fails.
                leaf_scope = child_focus is False or (
                    '_isChildFocused' not in values and
                    self.class_name(item) in FOCUS_LEAVES_WITHOUT_CHILD_SLOT)
                if values.get('_isFocused') is True and leaf_scope:
                    focused = self.describe(item)
                    break
                if values.get('_isFocused') is not False or values.get('_isChildFocused') is not True:
                    raise ValueError('control_options_focus_scope_unknown')
                if self.class_name(item) == 'frontend.components::OptionList':
                    renderer = self.reference(item, '_itemRendererContainer')
                    self.ascend(renderer['display'], item['display'])
                    rows, vector = self.logical_renderers(item, renderer, wanted_class=None)
                    index = values.get('_focusedIndex')
                    if type(index) is not int or not 0 <= index < len(rows):
                        raise ValueError('control_options_focused_index_invalid')
                    nodes[-1]['logical_renderer_vector'] = vector
                    child = rows[index][0]
                    via = '_visibleItemRenderers[_focusedIndex]'
                else:
                    child = self.reference(item, '_mostRecentlyFocusedChild')
                    via = '_mostRecentlyFocusedChild'
                self.ascend(child['display'], item['display'])
                nodes.append({'via': via, **self.inspect(child)})
                item = child
            else:
                raise ValueError('control_options_focus_depth_exceeded')
        for name in tail:
            child = self.reference(item, name, text=name.endswith('Field'))
            self.ascend(child['display'], item['display'])
            nodes.append(self.path_node(child, name))
            item = child
        return {'chain': chain, 'nodes': nodes, 'current': self.describe(item),
                'focused_leaf_candidate': focused}

    def path_node(self, child, name):
        if name.endswith('Field'):
            return {'via': name, **self.describe(child),
                    'text': self.menu.text(self.nodes[child['display']])}
        return {'via': name, **self.inspect(child)}


def probe_options(session, *, activity, game, session_id, path=(), follow_focus=False,
                  tail=(), focused_summary=False, emit=lambda item: None,
                  limits=Limits(max_requests=8000, max_seconds=15)):
    limits.validate()
    if limits.max_requests > 8000 or limits.max_seconds > 15 or len(path) + len(tail) > 16:
        raise ValueError('control_options_limits_exceed_contract')
    if focused_summary and (list(path) != ['content'] or not follow_focus or tail):
        raise ValueError('control_options_summary_requires_current_content_focus')
    result = {'kind': 'control_options_reference_research', 'build_id': BUILD_ID,
              'session_id': session_id, 'game': game, 'started_at': utc(), 'path': list(path),
              'follow_focus': follow_focus, 'tail': list(tail), 'focused_summary_requested': focused_summary,
              'complete': False, 'product_eligible': False, 'active_view_verified': False,
              'modal_order_verified': False, 'atomic_snapshot': False, 'object_lifetime': 'unproven',
              'focused_leaf_candidate': None}
    io, packet = WatchReads(session, limits, emit), None
    try:
        if identity_key(session.game) != identity_key(game) or session.build_id != BUILD_ID:
            raise ValueError('control_options_collector_identity_or_build_mismatch')
        result['packet_start'] = session.begin(limits.max_requests, int(limits.max_seconds * 1000))
        packet = ControlOptionsPacket(io, session.module_base)
        collected = packet.collect_path(activity, path, follow_focus, tail)
        if focused_summary:
            from native.control_options_semantics import read_focused_control
            collected['focused_summary'] = read_focused_control(packet, collected)
        io.recheck()
        if packet.menu.chain(activity) != collected['chain']:
            raise ValueError('control_options_owner_changed_at_end')
        result['packet_end'] = session.end()
        if time.monotonic() - io.started > limits.max_seconds:
            raise ValueError('control_options_packet_deadline')
        result.update(collected, complete=True, catalogs=packet.current_catalogs)
    except Exception as error:
        result['error'] = {'type': type(error).__name__, 'message': str(error)}
        if packet is not None:
            result['diagnostic_nodes'] = getattr(packet, 'diagnostic_nodes', [])
    result.update(request_count=io.count, elapsed_seconds=time.monotonic() - io.started,
                  finished_at=utc())
    return result


def invalidate(result):
    for key in ('chain', 'nodes', 'current', 'catalogs', 'focused_summary'):
        result.pop(key, None)
    result.update(complete=False, focused_leaf_candidate=None)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--owner', type=number, required=True)
    parser.add_argument('--collector', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--path', action='append', default=[])
    parser.add_argument('--follow-focus', action='store_true')
    parser.add_argument('--tail', action='append', default=[])
    parser.add_argument('--focused-summary', action='store_true',
                        help='Read the current focused row caption and value in the same packet; research only.')
    args = parser.parse_args(argv)
    if len(args.path) + len(args.tail) > 16:
        raise ValueError('reference_path_too_deep')
    state, state_raw, before = require_current_state(ROOT, args.state)
    args.output.mkdir(parents=True, exist_ok=False)
    result = {'kind': 'control_options_reference_research', 'build_id': BUILD_ID,
              'session_id': state['session_id'], 'game': state['game'], 'started_at': utc(),
              'complete': False, 'product_eligible': False, 'active_view_verified': False,
              'modal_order_verified': False, 'atomic_snapshot': False, 'object_lifetime': 'unproven',
              'path': args.path, 'follow_focus': args.follow_focus, 'tail': args.tail,
              'focused_summary_requested': args.focused_summary, 'coordinator_before': before,
              'state_sha256': hashlib.sha256(state_raw).hexdigest()}
    with (args.output / 'requests.jsonl').open('x', encoding='utf-8') as log:
        def emit(item):
            log.write(json.dumps(item) + '\n')
            log.flush()
        try:
            current, _, _ = require_current_state(ROOT, args.state)
            if state_key(current) != state_key(state):
                raise ValueError('coordinator_changed_before_read')
            with BatchWatchSession(args.collector, state['game'], BUILD_ID,
                                   output=args.output / 'reads.jsonl') as session:
                result.update(probe_options(session, activity=args.owner, game=state['game'],
                    session_id=state['session_id'], path=args.path, follow_focus=args.follow_focus,
                    tail=args.tail, focused_summary=args.focused_summary, emit=emit), collector_sha256=session.digest)
                current, _, after = require_current_state(ROOT, args.state)
                if state_key(current) != state_key(state):
                    raise ValueError('coordinator_changed_during_read')
                result['coordinator_after'] = after
        except Exception as error:
            invalidate(result)
            result.update(error={'type': type(error).__name__, 'message': str(error)})
    result['finished_at'] = utc()
    (args.output / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({key: result.get(key) for key in ('complete', 'request_count', 'elapsed_seconds', 'error')}))
    return 0 if result['complete'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
