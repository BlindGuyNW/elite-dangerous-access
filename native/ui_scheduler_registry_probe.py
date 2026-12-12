"""Fresh Activity -> UI component -> current module scheduler registration.

This coordinator-only read path does not execute a callback, send input, or
certify active input ownership. All module and heap reads share one packet.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
from native.current_menu_probe import BUILD_ID, Limits, identity_key, number, require_current_state, state_key, utc
from native.module_watch import ModuleWatchReads, ModuleWatchSession
from native.ui_input_receiver_probe import InputReceiverPacket, ROOT_CLASSES
from native.ui_scheduler_registry import read_ui_scheduler_registry


def invalidate(result):
    for key in ('chain', 'root_methods', 'button_ownership', 'invoke_context', 'scheduler_registry'):
        result.pop(key, None)
    result['complete'] = False


def probe_registry(session, *, owner, owner_kind, game, session_id, emit=lambda item: None,
                   limits=Limits(max_requests=6000, max_seconds=15)):
    limits.validate()
    if limits.max_requests > 6000 or limits.max_seconds > 15 or owner_kind not in ROOT_CLASSES:
        raise ValueError('scheduler_probe_limits_or_owner_invalid')
    result = {'kind': 'current_ui_scheduler_registration_research', 'build_id': BUILD_ID,
        'game': game, 'session_id': session_id, 'owner_kind': owner_kind, 'complete': False,
        'product_eligible': False, 'global_uniqueness_verified': False,
        'input_delivery_verified': False, 'modal_order_verified': False,
        'object_lifetime': 'unproven', 'atomic_snapshot': False, 'aba_excluded': False,
        'started_at': utc()}
    io = ModuleWatchReads(session, limits, emit)
    try:
        if identity_key(session.game) != identity_key(game) or session.build_id != BUILD_ID:
            raise ValueError('scheduler_probe_identity_mismatch')
        result['module_base'] = hex(session.module_base)
        result['packet_start'] = session.begin(limits.max_requests, math.ceil(limits.max_seconds * 1000))
        packet = InputReceiverPacket(io, session.module_base, owner_kind)
        current = packet.collect(owner)
        ownership = current['button_ownership']
        io.phase = 'registry_collection'  # Helper's own rereads must bypass discovery caching.
        registry = read_ui_scheduler_registry(io.read, io.module_read, build_id=BUILD_ID,
            module_base=session.module_base, component=number(ownership['component']),
            component_owner_slot=number(ownership['manager']) + 0x760)
        io.recheck()
        io.phase = 'final_owner_chain'
        if packet.chain(owner) != current['chain']:
            raise ValueError('scheduler_probe_owner_changed_at_end')
        result['packet_end'] = session.end()
        if (result['packet_end'].get('validated') is not True or
                result['packet_end'].get('pending') is not False or
                time.monotonic() - io.started >= limits.max_seconds):
            raise ValueError('scheduler_probe_end_unvalidated_or_late')
        result.update(current, scheduler_registry=registry, complete=True)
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
    provenance = {'coordinator_before': before}
    result = {'complete': False, 'product_eligible': False}
    with (args.output / 'requests.jsonl').open('x', encoding='utf-8') as log:
        def emit(item):
            log.write(json.dumps(item) + '\n')
            log.flush()
        try:
            current, _, provenance['coordinator_before_open'] = require_current_state(ROOT, args.state)
            if state_key(current) != state_key(state):
                raise ValueError('scheduler_probe_coordinator_changed_before_open')
            with ModuleWatchSession(args.collector, state['game'], BUILD_ID,
                    output=args.output / 'reads.jsonl') as session:
                provenance['collector_sha256'] = session.digest
                result = probe_registry(session, owner=args.owner, owner_kind=args.owner_kind,
                    game=state['game'], session_id=state['session_id'], emit=emit)
                current, _, provenance['coordinator_after'] = require_current_state(ROOT, args.state)
                if state_key(current) != state_key(state):
                    raise ValueError('scheduler_probe_coordinator_changed_during_read')
        except Exception as error:
            invalidate(result)
            result['error'] = {'type': type(error).__name__, 'message': str(error)}
    result['provenance'] = provenance
    (args.output / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: result.get(key) for key in ('complete', 'request_count', 'elapsed_seconds', 'error')}))
    return 0 if result['complete'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
