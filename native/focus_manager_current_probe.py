"""Coordinator-only current FocusManager/ABC/display capture; no input or VM call.

Every invocation reacquires callback, domain and instance from a fresh Activity.
--compare-control-options joins the independent current content focus/label
reader in the same native packet. It is not a product or input-owner claim.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'src'))
from native.as3_catalog import BUILD_ID
from native.focus_manager_current import read_focus_manager_current
from native.ui_input_receiver_probe import InputReceiverPacket, ROOT_CLASSES
from native.control_options_probe import ControlOptionsPacket
from native.control_options_semantics import read_focused_control
from native.menu_watch_probe import BatchWatchSession, WatchReads, Limits, number, utc
from native.current_menu_probe import require_current_state, state_key, identity_key

DEFAULT_LIMITS = Limits(max_requests=12000, max_seconds=20, max_depth=32, max_children=256)


def invalidate(result):
    for key in ('chain', 'root_methods', 'button_ownership', 'invoke_context',
                'callback_registry', 'focus_manager_current', 'control_options', 'focus_comparison'):
        result.pop(key, None)
    result['complete'] = False


def compare_control_options(current, diagnostic, options):
    """Exact same-packet identities, never a cross-capture address comparison."""
    for key in ('activity', 'resource', 'holder', 'movie', 'script_root', 'root', 'root_owner_slot'):
        if number(current['chain'][key]) != number(options['chain'][key]):
            raise ValueError('focus_current_options_owner_chain_disagrees:' + key)
    reference, leaf = diagnostic.get('current_focus'), options.get('focused_leaf_candidate')
    if not reference or not leaf:
        raise ValueError('focus_current_options_reference_or_leaf_unknown')
    for key in ('as3', 'traits', 'display'):
        if number(reference[key]) != number(leaf[key]):
            raise ValueError('focus_current_options_leaf_identity_disagrees:' + key)
    if reference['class']['qualified_name'] != leaf['class']['qualified_name']:
        raise ValueError('focus_current_options_leaf_class_disagrees')
    if number(reference['root']['display']) != number(options['chain']['root']):
        raise ValueError('focus_current_options_root_disagrees')
    return {'same_packet': True, 'same_owner_resource_movie_root': True,
        'same_as3_traits_display': True, 'same_qualified_class': True,
        'named_focus_and_current_content_leaf_agree': True,
        'source': 'independent_named_reference_and_current_content_focus_paths',
        'global_focus_verified': False, 'current_input_target_verified': False,
        'product_eligible': False}


def probe_focus_manager_current(session, *, owner, owner_kind, game, session_id,
                                compare_options=False, emit=lambda item: None,
                                limits=DEFAULT_LIMITS):
    limits.validate()
    if (limits.max_requests > 12000 or limits.max_seconds > 20 or limits.max_depth > 32 or
            limits.max_nodes > 192 or limits.max_children > 256 or owner_kind not in ROOT_CLASSES or
            type(compare_options) is not bool or compare_options and owner_kind != 'control_options'):
        raise ValueError('focus_current_probe_contract_invalid')
    result = {'schema': 1, 'kind': 'current_focus_manager_reference_research', 'build_id': BUILD_ID,
        'game': game, 'session_id': session_id, 'owner_kind': owner_kind,
        'compare_control_options_requested': compare_options, 'complete': False,
        'product_eligible': False, 'global_uniqueness_verified': False,
        'current_input_target_verified': False, 'input_delivery_verified': False,
        'global_focus_verified': False, 'global_activity_verified': False,
        'modal_order_verified': False, 'atomic_snapshot': False, 'aba_excluded': False,
        'object_lifetime': 'unproven', 'started_at': utc()}
    io = WatchReads(session, limits, emit)
    try:
        if identity_key(session.game) != identity_key(game) or session.build_id != BUILD_ID:
            raise ValueError('focus_current_probe_identity_mismatch')
        result['module_base'] = hex(session.module_base)
        result['packet_start'] = session.begin(limits.max_requests, math.ceil(limits.max_seconds * 1000))
        packet = InputReceiverPacket(io, session.module_base, owner_kind, callback_symbols=True)
        current = packet.collect(owner)
        callbacks = current['callback_registry']['methods']['OnInputButton']['callbacks']
        if len(callbacks) != 1:
            raise ValueError('focus_current_probe_callback_count_unverified')
        method = callbacks[0]['target']['method']
        diagnostic = read_focus_manager_current(io.read, build_id=BUILD_ID, module_base=session.module_base,
            abc_file=number(method['abc_file']), file_owner_slot=number(method['abc_file_owner_slot']),
            method=method, root=number(current['chain']['root']),
            root_owner_slot=number(current['chain']['root_owner_slot']), root_class=ROOT_CLASSES[owner_kind])
        options = comparison = options_packet = None
        if compare_options:
            options_packet = ControlOptionsPacket(io, session.module_base)
            options = options_packet.collect_path(owner, ['content'], follow_focus=True)
            options['focused_summary'] = read_focused_control(options_packet, options)
            comparison = compare_control_options(current, diagnostic, options)
        io.recheck()
        io.phase = 'final_owner_chain'
        if packet.chain(owner) != current['chain']:
            raise ValueError('focus_current_probe_owner_changed_at_end')
        if options_packet is not None and options_packet.menu.chain(owner) != options['chain']:
            raise ValueError('focus_current_probe_options_owner_changed_at_end')
        result['packet_end'] = session.end()
        if result['packet_end'].get('validated') is not True or result['packet_end'].get('pending') is not False:
            raise ValueError('focus_current_probe_native_end_unvalidated')
        if time.monotonic() - io.started >= limits.max_seconds:
            raise ValueError('focus_current_probe_deadline_after_end')
        result.update(current, focus_manager_current=diagnostic, complete=True)
        if compare_options:
            result.update(control_options=options, focus_comparison=comparison)
    except Exception as error:
        invalidate(result)
        result['error'] = {'type': type(error).__name__, 'message': str(error)}
    result.update(request_count=io.count, elapsed_seconds=time.monotonic() - io.started, finished_at=utc())
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--owner', type=number, required=True)
    parser.add_argument('--owner-kind', choices=tuple(ROOT_CLASSES), required=True)
    parser.add_argument('--collector', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compare-control-options', action='store_true')
    args = parser.parse_args(argv)
    if args.compare_control_options and args.owner_kind != 'control_options':
        parser.error('--compare-control-options requires --owner-kind control_options')
    state, _, before = require_current_state(ROOT, args.state)
    args.output.mkdir(parents=True, exist_ok=False)
    result = {'complete': False, 'product_eligible': False}
    provenance = {'coordinator_before': before, 'state_path': str(args.state.resolve())}
    with (args.output / 'requests.jsonl').open('x', encoding='utf-8') as log:
        def emit(item):
            log.write(json.dumps(item) + '\n')
            log.flush()
        try:
            current, _, provenance['coordinator_before_open'] = require_current_state(ROOT, args.state)
            if state_key(current) != state_key(state):
                raise ValueError('focus_current_probe_coordinator_changed_before_open')
            with BatchWatchSession(args.collector, state['game'], BUILD_ID,
                                   output=args.output / 'reads.jsonl') as session:
                provenance['collector_sha256'] = session.digest
                result = probe_focus_manager_current(session, owner=args.owner, owner_kind=args.owner_kind,
                    game=state['game'], session_id=state['session_id'], emit=emit,
                    compare_options=args.compare_control_options)
                current, _, provenance['coordinator_after'] = require_current_state(ROOT, args.state)
                if state_key(current) != state_key(state):
                    raise ValueError('focus_current_probe_coordinator_changed_during_read')
        except Exception as error:
            invalidate(result)
            result['error'] = {'type': type(error).__name__, 'message': str(error)}
    result['provenance'] = provenance
    (args.output / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'output': str(args.output.resolve()), 'complete': result['complete'], 'error': result.get('error')}))
    return 0 if result['complete'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
