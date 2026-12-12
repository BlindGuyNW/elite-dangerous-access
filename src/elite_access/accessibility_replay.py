"""File-only accessibility replay; no transport, process or input capability.

Recorded file receipts and host lifecycle records are checked for consistency.
Replay never authenticates the writer, enrolls a live reader, or repeats an
operating-system observation.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import ntpath
from pathlib import Path
from typing import Any

from .accessibility import AccessibilityEngine, _MAX_DELAYED_JOURNAL_SHUTDOWN_SECONDS
from .official_data import OfficialOrigin, OfficialSample
from .official_ingress import OFFICIAL_RECEIPT_CONTRACT, official_diagnostic_breaks_continuity
from .protocol import parse_timestamp
from .trace import replay


def _identity(value: Any) -> tuple[int, int, str] | None:
    if (not isinstance(value, dict) or type(value.get('pid')) is not int or value['pid'] <= 0
            or type(value.get('creation')) is not int or value['creation'] <= 0
            or not isinstance(value.get('path'), str) or not value['path']
            or '\x00' in value['path'] or not ntpath.isabs(value['path'])):
        return None
    return value['pid'], value['creation'], ntpath.normcase(ntpath.normpath(value['path']))


def _exit_proof(payload: Any, identity: tuple[int, int, str] | None, *,
                method: str = 'verified_handle_wait') -> bool:
    return (identity is not None and isinstance(payload, dict)
            and _identity(payload.get('identity')) == identity
            and payload.get('status') == 'exited' and payload.get('running') is False
            and payload.get('method') == method
            and payload.get('handle_verified') is True and payload.get('signaled') is True
            and type(payload.get('exit_code')) is int and 0 <= payload['exit_code'] <= 0xffffffff)


def _index_receipts(rows: list[dict]) -> tuple[Counter[int], list[dict]]:
    claims: Counter[int] = Counter()
    diagnostics = []
    for row in rows:
        if (row['source'], row['kind']) != ('system', 'official_source_receipt'):
            continue
        claim = row['payload']
        target = claim.get('observation_seq')
        if type(target) is int and 1 <= target < len(rows):
            claims[target] += 1
            if target == row['seq'] - 1 and rows[target - 1]['source'] in {'journal', 'status'}:
                continue
        diagnostics.append({'code': 'unpaired_official_receipt', 'seq': row['seq']})
    return claims, diagnostics


def _recorded_sample(row: dict, next_row: dict | None, claims: Counter[int]) -> OfficialSample:
    if next_row is None or (next_row['source'], next_row['kind']) != ('system', 'official_source_receipt'):
        raise ValueError('missing_official_receipt')
    receipt = next_row['payload']
    seq = receipt.get('observation_seq')
    if (type(seq) is not int or seq != row['seq'] or claims[seq] != 1
            or receipt.get('source') != row['source'] or receipt.get('writer_process_verified') is not False):
        raise ValueError('inconsistent_official_receipt')
    origin = receipt.get('origin')
    if (not isinstance(origin, dict) or origin.get('source') != row['source']
            or origin.get('writer_process_verified') is not False
            or origin.get('canonical_payload_sha256') != receipt.get('canonical_payload_sha256')):
        raise ValueError('inconsistent_official_receipt')
    sample = OfficialSample(row['payload'], OfficialOrigin(**origin))
    if row['kind'] != row['payload'].get('event'):
        raise ValueError('official_receipt_event_mismatch')
    if parse_timestamp(sample.origin.read_completed_at) > parse_timestamp(row['observed_at']):
        raise ValueError('official_receipt_after_ingress')
    return sample


def _cycle_generation(row: dict, identity: tuple[int, int, str] | None, previous: int) -> int | None:
    context = row['payload'].get('context')
    if not isinstance(context, dict):
        return None
    generation = context.get('generation')
    game = _identity({'pid': context.get('pid'), 'creation': context.get('creation'), 'path': context.get('executable')})
    if (type(generation) is not int or generation <= previous or identity is None or game != identity
            or context.get('session_id') != row['session_id'] or context.get('build_id') != row['build_id']):
        return None
    return generation


def replay_accessibility(path: str | Path, *, strict: bool = False,
                         state_path: str | Path | None = None, require_official_receipts: bool = False) -> dict:
    """Inspect an entire verified prefix and optionally its explicit final state.

    An incomplete prefix is reported as such; it cannot certify anything after
    the last complete envelope. A paired receipt describes a recorded reader.
    """
    path = Path(path)
    if path.is_dir():
        path = path / 'observations.jsonl'
    records = replay(path, strict=strict)
    result = records.summary()
    engine = AccessibilityEngine(live=False, expected_build_id=records.build_id,
                                 expected_session_id=records.session_id)
    identity = None
    identity_conflicted = False
    claims, diagnostics = _index_receipts(records.records)
    receipt_era = require_official_receipts or bool(claims or diagnostics) or any(
        row['source'] == 'system' and row['kind'] in {'preflight', 'product_cycle_started'}
        and row['payload'].get('official_receipt_contract') == OFFICIAL_RECEIPT_CONTRACT for row in records)
    rejections: Counter[str] = Counter()
    official_rows: Counter[str] = Counter()
    messages = []
    ended = None
    expired_before_exit = []
    generation = 0
    official_shutdown_seq = None
    official_boundary_uncertain = False
    product_paused = False
    for index, row in enumerate(records):
        if not engine.advance_replay_time(row):
            diagnostics.append({'code': 'timeline_timestamp_regressed', 'seq': row['seq']})
        source, kind, payload = row['source'], row['kind'], row['payload']
        if source == 'system' and kind == 'game_identified':
            candidate = _identity(payload.get('identity'))
            if candidate is None:
                diagnostics.append({'code': 'invalid_game_identity', 'seq': row['seq']})
            elif identity is not None and candidate != identity:
                identity_conflicted = True
                engine.end_session()
                ended = {'reason': 'game_identity_conflict', 'seq': row['seq']}
            elif not identity_conflicted:
                identity = candidate
        if (source, kind) == ('system', 'product_cycle_started'):
            new_generation = _cycle_generation(row, identity, generation)
            if new_generation is None or ended is not None:
                diagnostics.append({'code': 'unverified_product_cycle', 'seq': row['seq']})
                engine.end_session()
                continue
            clock = engine._clock()
            engine.reset_session(records.build_id, records.session_id)
            engine.advance_replay_time({**row, 'observed_at': clock.isoformat()})
            generation, official_shutdown_seq = new_generation, None
            official_boundary_uncertain = False
            product_paused = False
            continue
        if (source, kind) == ('system', 'product_cycle_stopped'):
            if (generation > 0 and ended is None and not product_paused
                    and type(payload.get('generation')) is int and payload['generation'] == generation):
                engine.end_session()
                product_paused = True
            else:
                diagnostics.append({'code': 'unverified_product_stop', 'seq': row['seq']})
                engine.end_session()
            continue
        if (source, kind) == ('system', 'process_exit_verified'):
            if not identity_conflicted and _exit_proof(payload, identity):
                expected = payload.get('expected') is True
                if ended is not None:
                    if ended.get('exit_code') != payload['exit_code'] or ended.get('expected') is not expected:
                        diagnostics.append({'code': 'conflicting_process_exit', 'seq': row['seq']})
                    continue
                expired_before_exit = [item.id for item in engine.list_states() if item.status == 'last_known']
                engine.end_session()
                ended = {'reason': 'recorded_process_exit', 'seq': row['seq'],
                         'exit_code': payload['exit_code'], 'expected': expected,
                         'normal_exit_recorded': expected and payload['exit_code'] == 0}
            else:
                diagnostics.append({'code': 'unverified_process_exit', 'seq': row['seq']})
            continue
        if (source, kind) == ('system', 'reader_diagnostic'):
            reader_source, code = payload.get('source'), payload.get('code')
            if (reader_source in ('journal', 'status') and official_diagnostic_breaks_continuity(reader_source, code)
                    and engine.session_active):
                revision = payload.get('after_revision')
                if receipt_era and (type(revision) is not int or revision < 0):
                    diagnostics.append({'code': 'unverified_official_diagnostic_position', 'seq': row['seq']})
                else:
                    engine.invalidate_official_source(reader_source, code)
            continue
        if source == 'system' and kind in {'game_identified', 'official_source_receipt'}:
            continue
        if source in {'journal', 'status'} and (receipt_era or not records.complete and row['seq'] == len(records.records)):
            next_row = records.records[index + 1] if index + 1 < len(records.records) else None
            shutdown = (source, kind) == ('journal', 'Shutdown')
            try:
                sample = _recorded_sample(row, next_row, claims)
                if not official_boundary_uncertain and engine.session_active:
                    engine.bind_official_reader(source, sample.origin.reader_run_id)
            except (TypeError, ValueError) as error:
                diagnostics.append({'code': 'unverified_official_receipt', 'seq': row['seq'], 'reason': str(error)})
                official_rows['unverified'] += 1
                if engine.session_active:
                    affected = ('journal', 'status') if shutdown else (source,)
                    for official_source in affected:
                        engine.invalidate_official_source(official_source, 'recorded_official_receipt_unverified')
                    official_boundary_uncertain = official_boundary_uncertain or shutdown
                continue
            official_rows['paired_receipts'] += 1
            if official_boundary_uncertain and engine.session_active:
                rejections['unverified_official_shutdown_boundary'] += 1
                continue
            messages.extend(engine.consume_official(row, sample))
            if shutdown:
                if engine.last_rejection is None:
                    official_shutdown_seq = row['seq']
                elif engine.last_rejection == 'official_event_stale_or_future':
                    age = (engine._clock() - parse_timestamp(payload['timestamp'])).total_seconds()
                    if engine.max_age_seconds < age <= _MAX_DELAYED_JOURNAL_SHUTDOWN_SECONDS:
                        # The exact live reader enrollment time is absent. Report
                        # the ambiguity and retire old values without claiming exit.
                        for official_source in ('journal', 'status'):
                            engine.invalidate_official_source(official_source, 'delayed_journal_shutdown_unverified')
                        diagnostics.append({'code': 'delayed_journal_shutdown_unverified', 'seq': row['seq']})
                        official_boundary_uncertain = True
        else:
            if source in {'journal', 'status'}:
                official_rows['legacy_ingress_only'] += 1
            messages.extend(engine.consume(row))
        if engine.last_rejection is not None:
            rejections[engine.last_rejection] += 1
    if state_path is not None:
        state_path = Path(state_path)
        raw = state_path.read_bytes()
        state = json.loads(raw.decode('utf-8-sig'))
        product_state = isinstance(state, dict) and state.get('mode') == 'product'
        verified = (records.complete and isinstance(state, dict) and state.get('phase') in {'closed', 'failed'}
                    and state.get('session_id') == records.session_id and state.get('build_id') == records.build_id
                    and isinstance(state.get('trace_path'), str)
                    and Path(state['trace_path']).resolve() == path.resolve()
                    and not identity_conflicted and _identity(state.get('game')) == identity
                    and (not product_state or (type(state.get('generation')) is int and state['generation'] == generation
                                               and type(state.get('events')) is int and state['events'] == len(records.records)
                                               and state.get('product_running') is False
                                               and state.get('game_still_running') is False))
                    and _exit_proof(state.get('game_exit'), identity,
                                    method='owned_handle_wait' if product_state else 'verified_handle_wait'))
        if verified and ended is None:
            expired_before_exit = [item.id for item in engine.list_states() if item.status == 'last_known']
            engine.end_session()
            ended = {'reason': 'recorded_final_state_exit', 'path': str(state_path),
                     'sha256': hashlib.sha256(raw).hexdigest(),
                     'exit_code': state['game_exit']['exit_code']}
        elif verified and ended['exit_code'] != state['game_exit']['exit_code']:
            diagnostics.append({'code': 'conflicting_final_state_exit', 'path': str(state_path)})
        elif not verified:
            diagnostics.append({'code': 'unverified_final_state_exit', 'path': str(state_path)})
    result['accessibility'] = {
        'session_active': engine.session_active,
        'timeline_at': engine._clock().isoformat() if records.records else None,
        'states': [item.to_dict() for item in engine.list_states()],
        'speech': [message.to_dict() for message in messages],
        'live_output_allowed': False,
        'lifecycle_end': ended,
        'last_known_before_recorded_exit': expired_before_exit,
        'product_generation': generation or None,
        'product_paused': product_paused,
        'official_shutdown_seq': official_shutdown_seq,
        'official_boundary_uncertain': official_boundary_uncertain,
        'official_receipts': dict(official_rows),
        'official_receipt_contract': OFFICIAL_RECEIPT_CONTRACT if receipt_era else 'unknown_or_legacy',
        'rejections': dict(rejections),
        'diagnostics': diagnostics,
        'evidence_scope': 'recorded_consistency_only',
    }
    return result
