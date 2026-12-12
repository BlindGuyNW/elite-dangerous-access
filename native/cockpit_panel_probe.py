"""Read-only Scaleform AS3 probe for in-game cockpit panels (GuiFocus 1..5).

Starts strictly from the verified main-image UI scheduler, discovers all active
registered UI roots (including cockpit roots such as Elite4CockpitServicesPanelApp,
ChatWindowApp, and any Left/Right/Comms/Role/StationServices panels), reads each
root's FocusManager._currentFocus and bounded visible TextField labels around
the focused branch, and validates the packet end before returning.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]

from native.current_menu_probe import BUILD_ID, Limits, identity_key, number, utc
from native.focus_manager_current import read_focus_manager_current
from native.late_text_probe import read_late_text_batch
from native.menu_discovery import DiscoveryPacket
from native.module_watch import ModuleWatchReads, ModuleWatchSession
from native.registered_ui import RegisteredResourceChain, read_registered_buttons
from native.ui_scheduler_discovery import read_ui_scheduler_components


COCKPIT_IGNORED_MENU_ROOTS = frozenset({'MainMenuApp', 'OptionScreen2App', 'DialogBoxApp'})


def _walk_visible_texts(graph: DiscoveryPacket, start_display: int, start_owner_slot: int,
                        *, max_nodes: int = 48, max_depth: int = 8) -> list[dict]:
    """Walk bounded display descendants of a focused control or container to collect TextFields."""
    found = []
    queue = [(start_display, start_owner_slot, 0)]
    visited = set()
    while queue and len(visited) < max_nodes:
        disp, slot, depth = queue.pop(0)
        if disp in visited or depth > max_depth:
            continue
        visited.add(disp)
        try:
            item = graph.from_display(disp, slot)
        except Exception:
            continue
        if item.get('own_visible') is False:
            continue
        cls = item.get('class', {}).get('qualified_name')
        is_text = cls in ('flash.text::TextField', 'scaleform.gfx::TextFieldEx') or item.get('is_text_field') is True
        if is_text:
            found.append(item)
            continue
        try:
            children = graph.children(disp, item.get('display_owner_slot', slot))
        except Exception:
            children = ()
        for child_disp, child_slot in children[:32]:
            if child_disp not in visited:
                queue.append((child_disp, child_slot, depth + 1))
    return found


def extract_cockpit_focus_summary(report: dict) -> list[dict]:
    """Extract clean, normalized focus summaries from a completed cockpit probe report."""
    if not isinstance(report, dict) or report.get('complete') is not True:
        return []
    summaries = []
    for panel in report.get('cockpit_roots', ()):
        if not isinstance(panel, dict):
            continue
        focus = panel.get('focused_control')
        focus_class = None
        if isinstance(focus, dict):
            focus_class = focus.get('class', {}).get('qualified_name')
        texts = [t for t in panel.get('focused_texts', ()) if isinstance(t, str) and t.strip()]
        summaries.append({
            'root_class': panel.get('root_class'),
            'focus_class': focus_class,
            'texts': texts,
            'has_focus': focus is not None,
        })
    return summaries


def probe_cockpit_panels(session: ModuleWatchSession, *, game: dict, session_id: str,
                         limits: Limits | None = None, include_menu_roots: bool = False) -> dict:
    """Inspect all registered cockpit Scaleform roots within one validated native packet."""
    limits = limits or Limits(max_requests=8000, max_seconds=12.0)
    result = {
        'schema': 1,
        'kind': 'cockpit_panel_scaleform_research',
        'build_id': BUILD_ID,
        'game': game,
        'session_id': session_id,
        'complete': False,
        'product_eligible': False,
        'started_at': utc(),
        'cockpit_roots': [],
    }
    io = ModuleWatchReads(session, limits)
    io.pending_late_texts = []
    io.pending_text_validators = []
    try:
        if identity_key(session.game) != identity_key(game) or session.build_id != BUILD_ID:
            raise ValueError('cockpit_probe_identity_mismatch')
        result['module_base'] = hex(session.module_base)
        result['packet_start'] = session.begin(limits.max_requests, math.ceil(limits.max_seconds * 1000))
        io.phase = 'registry_collection'
        registry = read_ui_scheduler_components(io.read, io.module_read, build_id=BUILD_ID,
                                                module_base=session.module_base)
        io.phase = 'discovery'
        chain_packet = RegisteredResourceChain(io, session.module_base, [])
        graph = DiscoveryPacket(io, session.module_base)
        resources_seen = set()
        pending_texts = []
        for component in registry['components']:
            group = read_registered_buttons(io, session.module_base, component)
            if not group['settled']:
                continue
            for row in group['resources']:
                resource = number(row['resource'])
                if resource in resources_seen:
                    continue
                resources_seen.add(resource)
                if not row['target_mask_set'] or not row['passes_resource_dispatch_gate']:
                    continue
                chain = chain_packet.chain(resource, number(row['node']) + 16, number(group['manager']))
                root = graph.from_display(number(chain['root']), number(chain['root_owner_slot']))
                root_class = graph.class_name(root)
                if not include_menu_roots and root_class in COCKPIT_IGNORED_MENU_ROOTS:
                    continue
                entry = {
                    'root_class': root_class,
                    'chain': chain,
                    'root': graph.describe(root),
                    'focused_control': None,
                    'focused_texts': [],
                    'focus_error': None,
                }
                try:
                    named = read_focus_manager_current(io, session.module_base, chain, root)
                    entry['named_focus_state'] = named.get('state')
                    focused = named.get('current_focus')
                    if isinstance(focused, dict) and focused.get('display') and focused.get('display_owner_slot'):
                        entry['focused_control'] = focused
                        text_items = _walk_visible_texts(
                            graph, number(focused['display']), number(focused['display_owner_slot']),
                        )
                        if text_items:
                            pending_texts.append((entry, text_items[:12]))
                except Exception as exc:
                    entry['focus_error'] = f'{type(exc).__name__}:{exc}'
                result['cockpit_roots'].append(entry)
        if pending_texts:
            io.recheck()
            for entry, text_items in pending_texts:
                try:
                    observations = read_late_text_batch([(graph, item) for item in text_items], io=io)
                    entry['focused_texts'] = [
                        obs['text'] for obs in observations
                        if isinstance(obs.get('text'), str) and obs['text'].strip()
                    ]
                except Exception as exc:
                    entry['focus_error'] = f'late_text:{type(exc).__name__}:{exc}'
        result['packet_end'] = session.end_retry()
        result['request_count'] = io.count
        result['complete'] = result['packet_end'].get('validated') is True
        result['finished_at'] = utc()
        return result
    except Exception as exc:
        result['error'] = f'{type(exc).__name__}:{exc}'
        result['finished_at'] = utc()
        return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Read-only cockpit Scaleform root probe')
    parser.add_argument('--collector', type=Path, required=True)
    parser.add_argument('--pid', type=int, required=True)
    parser.add_argument('--creation', type=int, required=True)
    parser.add_argument('--exe', type=str, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--include-menus', action='store_true')
    args = parser.parse_args(argv)
    game = {'pid': args.pid, 'creation': args.creation, 'path': args.exe}
    with ModuleWatchSession(args.collector, game, BUILD_ID, output=args.output.with_suffix('.raw.jsonl')) as session:
        session.max_pipeline_reads = 128
        session.max_pipeline_bytes = 12288
        report = probe_cockpit_panels(session, game=game, session_id='cockpit-cli',
                                      include_menu_roots=args.include_menus)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({'complete': report['complete'], 'roots': extract_cockpit_focus_summary(report)}, ensure_ascii=False))
    return 0 if report['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
