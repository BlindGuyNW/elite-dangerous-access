"""Coordinator-only original ABC diagnostic with current Dialog owner links.

Run only by the coordinator. This program uses read-only collector requests;
it never sends input, calls a game function, emits NVDA output or enrolls a
product source. A complete result proves the reads, not behavior semantics.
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

from native.current_menu_probe import BUILD_ID, Limits, identity_key, number, require_current_state, state_key, utc
from native.dialog_menu_probe import DialogPacket
from native.menu_watch_probe import BatchWatchSession, WatchReads
from native.dialog_focus_original_abc import read_dialog_original_focus


def link_original_timeline_focus(controls, handler_candidate, proofs):
    """A research-only join after current membership and bytecode proof.

    An idle/disabled row is negative only within this fully read button set.
    Transitions, zero/multiple focused rows, or missing proofs stay unknown.
    A current handler contradicting the unique timeline rejects the packet.
    """
    if not isinstance(controls, list) or not 1 <= len(controls) <= 32:
        raise ValueError('original_focus_controls_invalid')
    seen, focused, states, undecided = set(), [], [], False
    for control in controls:
        address = number(control['as3'])
        if address <= 0 or address in seen:
            raise ValueError('original_focus_duplicate_or_invalid_control')
        seen.add(address)
        proof = proofs.get(control['traits'])
        if (not proof or proof.get('behavior_mapping_verified') is not True or
                number(proof.get('traits', 0)) != number(control['traits']) or
                proof.get('class', {}).get('qualified_name') != 'components::DialogButton' or
                proof.get('methods', {}).get('focusOn', {}).get('labels') != ['focus', 'focusDisabled'] or
                proof.get('methods', {}).get('focusOff', {}).get('labels') != ['idle', 'disabled']):
            return None, 'unknown_original_behavior_proof', 'unknown', []
        label = control.get('timeline', {}).get('current_label')
        value = True if label in ('focus', 'focusDisabled') else False if label in ('idle', 'disabled') else None
        if (control.get('visible_within_root') is not True or
                not isinstance(control.get('label'), str) or not control['label']):
            value = None
        states.append({'as3': control['as3'], 'current_label': label, 'focused': value})
        if value is True:
            focused.append(control)
        elif value is None:
            undecided = True
    if undecided:
        return None, 'unknown_timeline_transition_or_visibility', 'unknown', states
    if len(focused) != 1:
        return None, 'unknown_nonunique_timeline_focus', 'unknown', states
    current = focused[0]
    if handler_candidate is not None and number(handler_candidate['as3']) != number(current['as3']):
        raise ValueError('original_handler_and_timeline_focus_disagree')
    source = 'handler_and_verified_original_abc_timeline' if handler_candidate else 'verified_original_abc_timeline'
    return current, 'linked_original_timeline_candidate', source, states


def probe_original(session, *, owner, game, session_id, emit=lambda item: None,
                   limits=Limits(max_requests=3000, max_seconds=15), include_verified_focus=False):
    limits.validate()
    if limits.max_requests > 3000 or limits.max_seconds > 15:
        raise ValueError('original_abc_limits_exceed_contract')
    if type(include_verified_focus) is not bool:
        raise ValueError('original_focus_option_not_boolean')
    result = {'schema': 1, 'kind': 'dialog_original_abc_packet', 'build_id': BUILD_ID,
              'session_id': session_id, 'game': game, 'complete': False,
              'focused_candidate': None, 'product_eligible': False,
              'behavior_mapping_verified': False, 'atomic_snapshot': False,
              'aba_excluded': False, 'object_lifetime': 'unproven',
              'global_activity_verified': False, 'modal_order_verified': False,
              'started_at': utc()}
    io = WatchReads(session, limits, emit)
    try:
        if identity_key(session.game) != identity_key(game) or session.build_id != BUILD_ID:
            raise ValueError('original_abc_collector_identity_or_build_mismatch')
        result['module_base'] = hex(session.module_base)
        result['packet_start'] = session.begin(limits.max_requests, math.ceil(limits.max_seconds * 1000))
        packet = DialogPacket(io, session.module_base, include_timeline=True)
        current = packet.collect(owner)
        proofs = {}
        for control in current['controls']:
            key = control['traits']
            if key not in proofs:
                proofs[key] = read_dialog_original_focus(io.read, build_id=BUILD_ID,
                    module_base=session.module_base, as3=number(control['as3']),
                    as3_owner_slot=number(control['owner_slot']),
                    expected_display=number(control['display']))
        linked = (None, 'unknown_original_behavior_semantics', 'unknown', [])
        if include_verified_focus:
            linked = link_original_timeline_focus(current['controls'], current['focused_candidate'], proofs)
        io.recheck()
        io.phase = 'final_owner_chain'
        if packet.chain(owner) != current['chain']:
            raise ValueError('original_abc_owner_chain_changed_at_end')
        result['packet_end'] = session.end()
        if time.monotonic() - io.started >= limits.max_seconds:
            raise ValueError('original_abc_deadline_exceeded_after_end')
        # Keep the source handler report but do not promote the original
        # decoder's strings into a focus candidate before CFG/namespace proof.
        current['handler_candidate'] = current.pop('focused_candidate')
        result.update(current, original_focus_methods=proofs, complete=True,
                      focused_candidate=linked[0], focus_state=linked[1], focus_source=linked[2],
                      original_timeline_control_states=linked[3],
                      behavior_mapping_verified=include_verified_focus and all(
                          proof.get('behavior_mapping_verified') is True for proof in proofs.values()))
    except Exception as error:
        result.update(complete=False, focused_candidate=None,
                      error={'type': type(error).__name__, 'message': str(error)})
    result.update(request_count=io.count, elapsed_seconds=time.monotonic() - io.started,
                  finished_at=utc())
    return result


def invalidate(result):
    for name in ('chain', 'root_app', 'dialog', 'button_list', 'renderer_vector',
                 'controls', 'title', 'body', 'focus_handler', 'original_focus_methods',
                 'handler_candidate', 'focus_behaviors', 'button_ownership'):
        result.pop(name, None)
    result.pop('original_timeline_control_states', None)
    result.update(complete=False, focused_candidate=None, behavior_mapping_verified=False,
                  current_root_view_links_verified=False, current_renderer_membership_verified=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--owner', type=number, required=True)
    parser.add_argument('--collector', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--verified-focus', action='store_true',
                        help='join current timeline to strict original ABC proof; research only')
    args = parser.parse_args(argv)
    state, _, before = require_current_state(ROOT, args.state)
    args.output.mkdir(parents=True, exist_ok=False)
    result = {'complete': False, 'product_eligible': False, 'focused_candidate': None}
    provenance = {'coordinator_before': before, 'state_path': str(args.state.resolve()),
                  'coordinator_gate_scope': 'before_and_after_not_continuous_lease'}
    with (args.output / 'requests.jsonl').open('x', encoding='utf-8') as log:
        def emit(item):
            log.write(json.dumps(item) + '\n')
            log.flush()
        try:
            latest, _, provenance['coordinator_before_open'] = require_current_state(ROOT, args.state)
            if state_key(latest) != state_key(state):
                raise ValueError('coordinator_changed_before_original_abc')
            with BatchWatchSession(args.collector, state['game'], BUILD_ID,
                                   output=args.output / 'reads.jsonl') as session:
                provenance['collector_sha256'] = session.digest
                result = probe_original(session, owner=args.owner, game=state['game'],
                    session_id=state['session_id'], emit=emit, include_verified_focus=args.verified_focus)
                latest, _, provenance['coordinator_after'] = require_current_state(ROOT, args.state)
                if state_key(latest) != state_key(state):
                    raise ValueError('coordinator_changed_during_original_abc')
        except Exception as error:
            invalidate(result)
            result['error'] = {'type': type(error).__name__, 'message': str(error)}
    result['provenance'] = provenance
    (args.output / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'output': str(args.output.resolve()), 'complete': result['complete'],
                     'error': result.get('error'), 'product_eligible': False}))
    return 0 if result['complete'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
