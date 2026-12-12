"""Research-only bounded Activity parent enumeration; no input or game calls."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
from native.activity_lifecycle import BUILD_ID, read_activity_lifecycle
from native.current_menu_probe import Limits, PacketReads, identity_key, number, require_current_state, state_key, utc
from native.menu_watch_probe import BatchWatchSession


def _packet_identity(payload, game):
    return (payload.get('pid') == game['pid'] and
            str(payload.get('creation_filetime')) == str(game['creation']) and
            payload.get('build_id') == BUILD_ID)


def invalidate(result):
    result.update(complete=False, candidate=None, all_activity_types_verified=False,
                  started_activities_verified=False)


def probe_lifecycle(session, *, activity, activity_vtable, game, session_id,
                    emit=lambda item: None, limits=Limits(max_requests=2048, max_seconds=3),
                    max_buckets=512, max_entries=256):
    limits.validate()
    if limits.max_requests > 4096 or limits.max_seconds > 10:
        raise ValueError('activity_limits_exceed_contract')
    result = {'kind': 'activity_lifecycle_research', 'build_id': BUILD_ID,
              'session_id': session_id, 'game': game, 'started_at': utc(),
              'complete': False, 'completion_scope': 'owned_container_raw_reading',
              'candidate': None, 'product_eligible': False,
              'all_activity_types_verified': False, 'started_activities_verified': False,
              'topmost_verified': False, 'input_receiver_verified': False,
              'modal_order_verified': False, 'object_lifetime': 'unproven',
              'atomic_snapshot': False, 'aba_excluded': False}
    io = PacketReads(session, limits, emit)
    try:
        if identity_key(session.game) != identity_key(game) or session.build_id != BUILD_ID:
            raise ValueError('activity_collector_identity_or_build_mismatch')
        result['packet_start'] = session.begin(limits.max_requests, int(limits.max_seconds * 1000))
        begin = result['packet_start']
        if (not _packet_identity(begin, game) or type(begin.get('packet_id')) is not int or
                begin['packet_id'] <= 0 or begin.get('pending') is not True or
                begin.get('validated') is not False or
                begin.get('mapping_validation') != 'packet_observed_pages_ranges_end_pending_v3'):
            raise ValueError('activity_native_begin_invalid')
        candidate = read_activity_lifecycle(io.read, object_fields=io.object_fields,
            build_id=BUILD_ID, module_base=session.module_base,
            activity=activity, activity_vtable=activity_vtable,
            max_reads=limits.max_requests, max_seconds=limits.max_seconds,
            max_buckets=max_buckets, max_entries=max_entries)
        # PacketReads does not cache reads; the pure parser's entire recheck and
        # final seed/parent comparison have already reached the collector.
        result['packet_end'] = session.end()
        end = result['packet_end']
        if (not _packet_identity(end, game) or end.get('packet_id') != begin['packet_id'] or
                end.get('validated') is not True or end.get('pending') is not False or
                end.get('commands') != io.count or
                end.get('first_command_id') != begin['packet_id'] + 1 or
                end.get('last_command_id') != begin['packet_id'] + io.count or
                end.get('mapping_validation') != 'packet_observed_pages_initial_ranges_and_end_v3' or
                end.get('anchor_validation') != 'per_request_and_end' or
                end.get('identity_and_file_verified_at_end') is not True or
                end.get('atomic_snapshot') is not False or end.get('aba_excluded') is not False or
                identity_key(session.game) != identity_key(game) or session.build_id != BUILD_ID):
            raise ValueError('activity_native_end_invalid')
        if time.monotonic() - io.started >= limits.max_seconds:
            raise ValueError('activity_packet_deadline')
        result.update(candidate=candidate, complete=True,
                      all_activity_types_verified=candidate['all_activity_types_verified'])
    except Exception as error:
        invalidate(result)
        result['error'] = {'type': type(error).__name__, 'message': str(error)}
    result.update(request_count=io.count, elapsed_seconds=time.monotonic() - io.started,
                  finished_at=utc())
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--owner', type=number, required=True)
    parser.add_argument('--owner-vtable', type=number, required=True)
    parser.add_argument('--collector', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    state, raw, before = require_current_state(ROOT, args.state)
    args.output.mkdir(parents=True, exist_ok=False)
    result = {'kind': 'activity_lifecycle_research', 'build_id': BUILD_ID,
              'session_id': state['session_id'], 'game': state['game'],
              'complete': False, 'candidate': None, 'product_eligible': False,
              'completion_scope': 'owned_container_raw_reading',
              'all_activity_types_verified': False, 'started_activities_verified': False,
              'topmost_verified': False, 'input_receiver_verified': False,
              'modal_order_verified': False, 'object_lifetime': 'unproven',
              'coordinator_before': before, 'state_sha256': hashlib.sha256(raw).hexdigest()}
    with (args.output / 'requests.jsonl').open('x', encoding='utf-8') as log:
        def emit(item):
            log.write(json.dumps(item) + '\n'); log.flush()
        try:
            current, _, _ = require_current_state(ROOT, args.state)
            if state_key(current) != state_key(state):
                raise ValueError('coordinator_changed_before_read')
            with BatchWatchSession(args.collector, state['game'], BUILD_ID,
                                   output=args.output / 'reads.jsonl') as session:
                result.update(probe_lifecycle(session, activity=args.owner,
                    activity_vtable=args.owner_vtable, game=state['game'],
                    session_id=state['session_id'], emit=emit), collector_sha256=session.digest)
                current, _, after = require_current_state(ROOT, args.state)
                if state_key(current) != state_key(state):
                    raise ValueError('coordinator_changed_during_read')
                result['coordinator_after'] = after
        except Exception as error:
            invalidate(result)
            result['error'] = {'type': type(error).__name__, 'message': str(error)}
    result['finished_at'] = utc()
    (args.output / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({key: result.get(key) for key in ('complete', 'request_count', 'elapsed_seconds', 'error')}))
    return 0 if result['complete'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
