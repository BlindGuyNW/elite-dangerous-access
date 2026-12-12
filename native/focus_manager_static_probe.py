"""Coordinator-only fresh callback -> FocusManager Class/getter capture.

No cached-address option, VM invocation, input or product enrollment exists.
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
from native.focus_manager_static import read_focus_manager_static
from native.ui_input_receiver_probe import InputReceiverPacket, ROOT_CLASSES
from native.menu_watch_probe import BatchWatchSession, WatchReads, Limits, number, utc
from native.current_menu_probe import require_current_state, state_key, identity_key


def invalidate(result):
    for key in ('chain', 'root_methods', 'button_ownership', 'invoke_context',
                'callback_registry', 'focus_manager_static'):
        result.pop(key, None)
    result['complete'] = False


def probe_focus_manager_static(session, *, owner, owner_kind, game, session_id,
                               emit=lambda item: None, limits=Limits(max_requests=8000, max_seconds=15)):
    limits.validate()
    if limits.max_requests > 8000 or limits.max_seconds > 15:
        raise ValueError('focus_static_probe_limits_exceed_contract')
    result = {'schema': 1, 'kind': 'current_focus_manager_static_research', 'build_id': BUILD_ID,
        'game': game, 'session_id': session_id, 'owner_kind': owner_kind,
        'complete': False, 'product_eligible': False, 'singleton_verified': False,
        'getter_executed': False, 'current_input_target_verified': False,
        'input_delivery_verified': False, 'global_activity_verified': False,
        'modal_order_verified': False, 'atomic_snapshot': False, 'aba_excluded': False,
        'object_lifetime': 'unproven', 'started_at': utc()}
    io = WatchReads(session, limits, emit)
    try:
        if identity_key(session.game) != identity_key(game) or session.build_id != BUILD_ID:
            raise ValueError('focus_static_probe_identity_mismatch')
        result['module_base'] = hex(session.module_base)
        result['packet_start'] = session.begin(limits.max_requests, math.ceil(limits.max_seconds * 1000))
        packet = InputReceiverPacket(io, session.module_base, owner_kind, callback_symbols=True)
        current = packet.collect(owner)
        callbacks = current['callback_registry']['methods']['OnInputButton']['callbacks']
        if len(callbacks) != 1:
            raise ValueError('focus_static_probe_callback_count_unverified')
        method = callbacks[0]['target']['method']
        diagnostic = read_focus_manager_static(io.read, build_id=BUILD_ID, module_base=session.module_base,
            abc_file=number(method['abc_file']), file_owner_slot=number(method['abc_file_owner_slot']), method=method)
        io.recheck()
        io.phase = 'final_owner_chain'
        if packet.chain(owner) != current['chain']:
            raise ValueError('focus_static_probe_owner_changed_at_end')
        result['packet_end'] = session.end()
        if result['packet_end'].get('validated') is not True or result['packet_end'].get('pending') is not False:
            raise ValueError('focus_static_probe_native_end_unvalidated')
        if time.monotonic() - io.started >= limits.max_seconds:
            raise ValueError('focus_static_probe_deadline_after_end')
        result.update(current, focus_manager_static=diagnostic, complete=True)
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
    args = parser.parse_args(argv)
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
                raise ValueError('focus_static_probe_coordinator_changed_before_open')
            with BatchWatchSession(args.collector, state['game'], BUILD_ID,
                                   output=args.output / 'reads.jsonl') as session:
                provenance['collector_sha256'] = session.digest
                result = probe_focus_manager_static(session, owner=args.owner, owner_kind=args.owner_kind,
                    game=state['game'], session_id=state['session_id'], emit=emit)
                current, _, provenance['coordinator_after'] = require_current_state(ROOT, args.state)
                if state_key(current) != state_key(state):
                    raise ValueError('focus_static_probe_coordinator_changed_during_read')
        except Exception as error:
            invalidate(result)
            result['error'] = {'type': type(error).__name__, 'message': str(error)}
    result['provenance'] = provenance
    (args.output / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'output': str(args.output.resolve()), 'complete': result['complete'], 'error': result.get('error')}))
    return 0 if result['complete'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
