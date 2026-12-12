"""Cross-check saved current-menu speech, certificate and native end records."""
from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path
import re
from types import SimpleNamespace

from .accessibility_replay import _exit_proof, _identity
from .current_menu_provider import (
    _FRONTIER_CONNECTION_STATUS, _batch_chunks, _focus_batch_parts, _speech_chunks, focus_text,
)
from .observation_context import CurrentContent, _digest
from .protocol import SpeechMessage, parse_timestamp
from .trace import MAX_RECORD_BYTES, replay


_KEY = re.compile(r'current_menu:[0-9a-f]{32}:([0-9]{1,19}):([0-9]{1,19})(?::[0-9a-f]{32})?')
_UUID = re.compile(r'[0-9a-f]{32}')
_HASH = re.compile(r'[0-9a-f]{64}')
_STAGES = ('cold_native_end_return_ns', 'cold_compile_return_ns', 'prepare_return_ns',
           'verify_entry_ns', 'readback_completed_ns', 'validation_return_ns', 'pending_publication_ns')
_COLD_FINAL_RECHECKS = {
    'home_cold_final_recheck': ('home', 'current_home_cold_final_recheck'),
    'menu_cold_final_recheck': ('menu', 'current_menu_cold_final_recheck'),
}
_PAIR_FIELDS = ('context_epoch', 'observation_seq', 'context_fingerprint', 'binding_fingerprint',
                'content_digest', 'completed_ns')
_TOKEN_EVENTS = ('speech_submitting', 'speech_started', 'speech_finished',
                 'speech_cancel_requested', 'speech_cancel_returned')
_TEXT_SHAPES = {
    'supported_home': ('button', (), False), 'supported_horizontal_back': ('button', (), False),
    'supported_session_action': ('button', (), False), 'supported_help': ('button', ('description',), True),
    'supported_options': ('button', ('description',), True), 'supported_session_list': ('listitem', ('preview_title',), False),
    'local_settings_dialog': ('button', ('title', 'body'), True),
}


class _Finding(ValueError):
    def __init__(self, status, code):
        super().__init__(code)
        self.status, self.code = status, code


def _check(condition, code, *, status='invalid'):
    if not condition:
        raise _Finding(status, code)


def _integer(value, minimum=0):
    return type(value) is int and minimum <= value < 1 << 63


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _inside(directory, *parts):
    path = directory.joinpath(*parts).resolve()
    _check(path.is_relative_to(directory), 'artifact_path_outside_archive')
    return path


def _object(data):
    value = json.loads(data)
    _check(isinstance(value, dict), 'archive_object_expected')
    return value


def _read(path):
    with path.open('rb') as stream:
        data = stream.read(MAX_RECORD_BYTES + 1)
    _check(len(data) <= MAX_RECORD_BYTES, 'archive_record_too_large')
    return _object(data)


def _closed_state(state):
    _check(state.get('mode') == 'product', 'product_archive_required', status='unsupported')
    _check(state.get('phase') in ('closed', 'failed') and state.get('game_still_running') is False,
           'recorded_session_not_closed', status='partial')
    _check(state.get('product_running') is False
           and _exit_proof(state.get('game_exit'), _identity(state.get('game')), method='owned_handle_wait'),
           'recorded_game_exit_unverified', status='partial')
    speech = state.get('speech_output')
    _check(state.get('cleanup_state') == 'complete' and isinstance(speech, dict)
           and speech.get('complete') is True and type(speech.get('lost_result_records')) is int
           and speech['lost_result_records'] == 0, 'recorded_speech_cleanup_incomplete', status='partial')
    menus = state.get('menus')
    if isinstance(menus, dict) and 'lost_records' in menus:
        _check(type(menus['lost_records']) is int and menus['lost_records'] == 0,
               'recorded_menu_events_lost', status='partial')
    _check(_integer(state.get('generation'), 1) and _matches(_HASH, state.get('build_id')),
           'invalid_session_identity')


def _publications(rows):
    publications = defaultdict(list)
    for row in rows:
        if row['source'] != 'system' or row['kind'] != 'current_menu_verified':
            continue
        payload = row['payload']
        try:
            observation = payload['observation']
            cert = observation['certificate']
            revision = cert['context_epoch'], cert['speech_revision']
            _check(all(_integer(value, 1) for value in revision), 'invalid_publication_revision')
        except (ValueError, KeyError, TypeError):
            raise _Finding('invalid', 'invalid_current_menu_publication') from None
        publications[revision].append((row['seq'], cert, observation.get('content'),
                                       payload.get('context_texts'), payload.get('stage_timing')))
    return publications


def _published_certificate(publications, message, revision, submitted, started):
    lease = message.lease
    duration = parse_timestamp(lease.expires_at) - parse_timestamp(lease.issued_at)
    duration_ns = ((duration.days * 86400 + duration.seconds) * 1_000_000 + duration.microseconds) * 1000
    _check(0 < duration_ns <= 10_000_000_000, 'invalid_preparation_duration')
    matches = []
    for seq, cert, content, texts, stage in publications.get(revision, ()):
        _check(isinstance(stage, dict), 'publication_timing_unavailable', status='unsupported')
        route = stage.get('verification_route')
        _check(route is None or (type(route) is str and route in _COLD_FINAL_RECHECKS),
               'unknown_verification_route', status='unsupported')
        order = (_STAGES if route is None else ('verify_entry_ns', 'cold_native_end_return_ns',
                 'cold_compile_return_ns', 'prepare_return_ns', 'readback_completed_ns',
                 'validation_return_ns', 'pending_publication_ns'))
        times = [stage.get(field) for field in order]
        _check(all(_integer(t) for t in times) and times == sorted(times)
               and stage.get('clock') == 'worker_monotonic_ns', 'invalid_publication_timing')
        before_publish, published = times[-2:]
        _check(_integer(cert.get('expires_ns')), 'invalid_certificate_expiry')
        issuance_upper_bound = cert['expires_ns'] - duration_ns
        # The product serializes remaining monotonic lifetime rounded down to a
        # microsecond. Automatic messages and published chunks are issued within
        # this window. Repeats may have no publication for their issuing read.
        if not before_publish <= issuance_upper_bound <= published + 999 or published > submitted:
            continue
        matches.append((seq, cert, content, texts, stage))
    _check(matches, 'issuing_publication_unavailable', status='unsupported')
    _check(len(matches) == 1, 'ambiguous_issuing_publication')
    seq, cert, content, texts, stage = matches[0]
    context, source = cert['context'], cert['source']
    _check((context['build_id'], context['session_id']) == (lease.build_id, lease.session_id)
           and _matches(_UUID, context.get('run_id')) and source.get('producer_id') == 'fixed_current_menu_reader'
           and source.get('binding_id') == 'same_reader_current_dependencies'
           and all(_matches(_HASH, source.get(k)) for k in ('producer_sha256', 'recipe_sha256'))
           and all(_matches(_HASH, cert.get(k)) for k in _PAIR_FIELDS[2:5]), 'certificate_identity_mismatch')
    _check(_integer(cert.get('observation_seq'), 1) and cert['observation_seq'] == stage.get('observation_seq')
           and cert.get('clock') == 'issuer_local_monotonic_ns' and cert.get('started_ns') == stage['verify_entry_ns']
           and cert.get('completed_ns') == stage['readback_completed_ns']
           and cert.get('fence_span_ns') == cert['completed_ns'] - cert['started_ns']
           and cert['fence_span_ns'] <= 1_500_000_000
           and cert['expires_ns'] - cert['completed_ns'] == 10_000_000_000, 'certificate_timing_mismatch')
    _check(stage['pending_publication_ns'] <= submitted <= started < cert['expires_ns'],
           'certificate_not_current_at_submission_or_start')
    recorded = CurrentContent(**content)
    _check(recorded.focused is True and bool(recorded.label) and _digest(recorded) == cert['content_digest'],
           'certificate_content_mismatch')
    return seq, cert, stage, recorded, texts


def _text_match(message, content, texts, scope):
    shape = _TEXT_SHAPES.get(scope)
    _check(shape is not None and isinstance(texts, list) and all(isinstance(item, list) and len(item) == 2
           and all(isinstance(value, str) for value in item) for item in texts),
           'message_content_correspondence_unavailable', status='unsupported')
    role, fields, chunkable = shape
    _check(content.role == role and content.value is None and tuple(item[0] for item in texts) == fields,
           'message_content_correspondence_unavailable', status='unsupported')
    prepared = SimpleNamespace(content=content, context_texts=tuple(map(tuple, texts)),
                               scope=scope, displayed_value=None, expanded=None)
    variants = [('current_format', focus_text(prepared))]
    help_parts = _focus_batch_parts(prepared) if scope == 'supported_help' else None
    if scope == 'supported_help' and texts[0][1].replace('\r\n', '\n').replace('\r', '\n').endswith(
            '\n\n' + _FRONTIER_CONNECTION_STATUS):
        # Historical help cards retained this suffix within the description.
        # Options uses the same rendering without the later help-card reorder.
        prepared.scope = 'supported_options'
        legacy = focus_text(prepared)
        if legacy != variants[0][1]:
            variants.append(('legacy_connection_suffix_format', legacy))
    suffixed = message.key.count(':') == 4
    for rendering, text in variants:
        is_chunk = chunkable and len(text) > 160
        if suffixed and not is_chunk:
            continue
        if suffixed == is_chunk:
            chunks = _speech_chunks(text) if is_chunk else (text,)
            if message.text in chunks:
                return {'format': rendering, 'chunk_indices': [i for i, part in enumerate(chunks, 1)
                                                                if part == message.text],
                        'format_chunk_count': len(chunks)}
    if suffixed and help_parts is not None:
        chunks = _batch_chunks(help_parts)
        if message.text in chunks:
            return {'format': 'help_heading_then_description',
                    'chunk_indices': [i for i, part in enumerate(chunks, 1) if part == message.text],
                    'format_chunk_count': len(chunks)}
    _check(not suffixed or help_parts is not None
           or (chunkable and any(len(text) > 160 for _, text in variants)),
           'explicit_repeat_correspondence_unavailable', status='unsupported')
    raise _Finding('invalid', 'prepared_text_mismatch')


def _packet_id(end):
    value = end.get('packet_id')
    _check(_integer(value, 1), 'invalid_packet_id')
    return value


def _read_packets(path):
    starts, ends = defaultdict(list), defaultdict(list)
    with path.open('rb') as stream:
        while line := stream.readline(MAX_RECORD_BYTES + 1):
            _check(len(line) <= MAX_RECORD_BYTES and line.endswith(b'\n'), 'incomplete_native_log', status='partial')
            if b'"native_packet_finished"' not in line and b'"native_packet_started"' not in line:
                continue
            row = _object(line)
            if row.get('kind') == 'native_packet_finished':
                _check(row.get('source') == 'native' and type(row.get('schema')) is int and row['schema'] == 1,
                       'invalid_native_end_envelope')
                end = row['payload']
                ends[_packet_id(end)].append(end)
            elif row.get('kind') == 'native_packet_started' and row.get('source') == 'native' \
                    and type(row.get('schema')) is int and row['schema'] == 1:
                start = row['payload']
                if type(start) is dict and _integer(start.get('packet_id'), 1):
                    starts[start['packet_id']].append(start)
    return starts, ends


def _native_evidence(directory, state, cert, stage, content, native_cache):
    worker, capture, fence = (stage.get(k) for k in ('reader_artifact_id', 'capture_sequence', 'fence_sequence'))
    _check(_matches(_UUID, worker) and _integer(capture, 1) and _integer(fence, 1), 'invalid_reader_artifact_binding')
    reader = _inside(directory, worker)
    base = _read(_inside(reader, f'capture-{capture:06d}-raw.json'))
    artifact_stage = {k: v for k, v in stage.items() if k not in ('validation_return_ns', 'pending_publication_ns')}
    cold_stage = {k: artifact_stage[k] for k in (
        'clock', 'reader_artifact_id', 'capture_sequence', 'cold_native_end_return_ns', 'cold_compile_return_ns')}
    route = stage.get('verification_route')
    _check(route is None or (type(route) is str and route in _COLD_FINAL_RECHECKS),
           'unknown_verification_route', status='unsupported')
    raw_stage = base.get('stage_timing')
    for family, _ in _COLD_FINAL_RECHECKS.values():
        field = f'{family}_final_recheck_started_ns'
        if isinstance(raw_stage, dict) and field in raw_stage:
            mark = raw_stage[field]
            _check(_integer(mark) and mark <= cold_stage['cold_native_end_return_ns'],
                   f'invalid_{family}_cold_start')
            cold_stage[field] = mark
    if route:
        family, result_kind = _COLD_FINAL_RECHECKS[route]
        other_family = 'menu' if family == 'home' else 'home'
        _check(cold_stage.get(f'{family}_final_recheck_started_ns') == stage.get('verify_entry_ns')
               and f'{other_family}_final_recheck_started_ns' not in cold_stage,
               f'{family}_cold_start_mismatch')
    _check(base.get('kind') == 'addressless_registered_ui_research'
           and base.get('complete') is True and base.get('stage_timing') == cold_stage
           and base.get('session_id') == state['session_id'] and base.get('build_id') == state['build_id']
           and (base.get('generation') is None or base['generation'] == state['generation'])
           and _identity(base.get('game')) == _identity(state['game']),
           'baseline_capture_mismatch')
    baseline_end = base['packet_end']
    baseline_id = _packet_id(baseline_end)
    result = _read(_inside(reader, f'fence-{fence:06d}-result.json'))
    _check(result.get('complete') is True, 'reader_fence_incomplete', status='partial')
    roster_kind = result.get('kind')
    hmenu_roster = roster_kind == 'verified_current_hmenu_roster'
    settings_snapshot = roster_kind == 'verified_current_settings_snapshot'
    if route:
        _check(result.get('kind') == result_kind
               and result.get('stage_timing') == artifact_stage
               and result.get('baseline_packet_id') == baseline_id
               and result.get('packet_end') == baseline_end, f'{family}_cold_fence_mismatch')
        candidates = base.get('candidates')
        scope_mismatch = f'{family}_cold_scope_mismatch'
        _check(type(candidates) is list and len(candidates) == 1 and type(candidates[0]) is dict,
               scope_mismatch)
        candidate = candidates[0]
        details = candidate.get('details')
        _check(candidate.get('target_mask_and_gate_pass') is True and type(details) is dict
               and type(details.get('named_focus')) is dict
               and details['named_focus'].get('state') == 'current_named_reference_with_display_root_membership'
               and details['named_focus'].get('all_dependencies_rechecked') is True, scope_mismatch)
        scope = details.get('menu_state')
        if family == 'home':
            _check(candidate.get('root_class') == 'MainMenuApp' and scope == 'supported_home'
                   and details.get('named_and_content_focus_agree') is True, scope_mismatch)
        else:
            main_scopes = ('supported_help', 'supported_options', 'supported_horizontal_back',
                           'supported_session_list', 'supported_session_action')
            settings_scopes = ('local_settings_focus', 'local_settings_dialog', 'local_settings_choice_list')
            _check((scope in main_scopes and candidate.get('root_class') == 'MainMenuApp'
                    and details.get('named_and_content_focus_agree') is True)
                   or (scope in settings_scopes and candidate.get('root_class') == 'OptionScreen2App'),
                   scope_mismatch)
        packet, expected_end = baseline_id, baseline_end
    elif roster_kind in ('verified_current_home_roster', 'verified_current_hmenu_roster'):
        roster = 'hmenu' if hmenu_roster else 'home'
        scope_mismatch, certificate_mismatch, packet_mismatch = (
            f'{roster}_roster_scope_mismatch', f'{roster}_roster_certificate_mismatch',
            f'{roster}_roster_packet_mismatch')
        candidates = base.get('candidates')
        _check(type(candidates) is list and len(candidates) == 1 and type(candidates[0]) is dict,
               scope_mismatch)
        candidate = candidates[0]
        details = candidate.get('details')
        allowed_scopes = ('supported_help', 'supported_options') if hmenu_roster else ('supported_home',)
        _check(candidate.get('root_class') == 'MainMenuApp' and candidate.get('target_mask_and_gate_pass') is True
               and type(details) is dict and details.get('menu_state') in allowed_scopes,
               scope_mismatch)
        if hmenu_roster:
            menu = details.get('menu')
            expected_scope = details['menu_state']
            options = expected_scope == 'supported_options'
            panel_class = 'components.panels::HMenuPanelThin' if options else 'components.panels::HMenuPanel'
            _check(details.get('named_and_content_focus_agree') is True and type(menu) is dict
                   and menu.get('view_class') == panel_class and menu.get('status') == expected_scope,
                   scope_mismatch)
            count = result.get('row_count')
            _check(_integer(count, 1) and count <= 32 and menu.get('current_renderer_count') == count,
                   'hmenu_roster_count_mismatch')
            branch = result.get('focus_branch', 'card')
            if branch == 'footer':
                _check(not options and result.get('scope') == 'supported_horizontal_back'
                       and all(value is None for value in (
                           content.position, content.count, content.position_scope, content.local_enabled)),
                       scope_mismatch)
            else:
                _check(branch == 'card' and result.get('scope', 'supported_help') == expected_scope
                       and (type(content.local_enabled) is bool if options else content.local_enabled is None),
                       scope_mismatch)
                _check(content.count == count and content.position_scope == 'current_visibleItemRenderers_vector'
                       and _integer(content.position, 1) and content.position <= count, 'hmenu_roster_count_mismatch')
        _check(result.get('stage_timing') == artifact_stage and result.get('baseline_packet_id') == baseline_id
               and all(result.get(field) == cert[field] for field in
                       ('content_digest', 'binding_fingerprint', 'context_fingerprint', 'observation_seq')),
               certificate_mismatch)
        expected_end = result.get('packet_end')
        _check(type(expected_end) is dict, packet_mismatch)
        packet = _packet_id(expected_end)
        start = result.get('packet_start')
        _check(type(start) is dict and start.get('packet_id') == packet and start.get('command_id') == packet
               and start.get('pid') == state['game']['pid']
               and start.get('creation_filetime') == str(state['game']['creation'])
               and start.get('build_id') == state['build_id'] and start.get('pending') is True
               and start.get('validated') is False
               and start.get('mapping_validation') == 'packet_observed_pages_ranges_end_pending_v3'
               and _integer(result.get('request_count'), 1)
               and result['request_count'] == expected_end.get('commands')
               and packet > baseline_end.get('command_id', packet), packet_mismatch)
    elif result.get('kind') in ('same_reader_current_dependency_fence', 'verified_current_settings_snapshot'):
        _check(result.get('stage_timing') == artifact_stage and result.get('baseline_packet_id') == baseline_id,
               'reader_fence_mismatch')
        if settings_snapshot:
            candidates = base.get('candidates')
            _check(type(candidates) is list and len(candidates) == 1 and type(candidates[0]) is dict,
                   'settings_snapshot_fence_mismatch')
            candidate = candidates[0]
            details = candidate.get('details', {})
            _check(candidate.get('root_class') == 'OptionScreen2App'
                   and type(details) is dict
                   and result.get('scope') == details.get('menu_state')
                   and result.get('scope') in ('local_settings_focus', 'local_settings_choice_list')
                   and result.get('all_current_text_values_equal') is True
                   and all(result.get(field) == cert[field] for field in
                           ('content_digest', 'binding_fingerprint', 'context_fingerprint', 'observation_seq')),
                   'settings_snapshot_fence_mismatch')
        expected_end = result['packet_end']
        packet = _packet_id(expected_end)
        if settings_snapshot:
            start = result.get('packet_start')
            _check(type(start) is dict and start.get('packet_id') == packet and start.get('command_id') == packet
                   and start.get('pid') == state['game']['pid']
                   and start.get('creation_filetime') == str(state['game']['creation'])
                   and start.get('build_id') == state['build_id'] and start.get('pending') is True
                   and start.get('validated') is False
                   and start.get('mapping_validation') == 'packet_observed_pages_ranges_end_pending_v3'
                   and _integer(result.get('request_count'), 1) and result['request_count'] == expected_end.get('commands')
                   and packet > baseline_end.get('command_id', packet), 'settings_snapshot_packet_mismatch')
    else:
        _check(result.get('kind') == 'private_prepared_selection_research', 'unknown_reader_fence', status='unsupported')
        pair = _read(_inside(reader, f'fence-{fence:06d}-pair.json'))
        _check(pair.get('kind') == 'current_menu_projection_pair_diagnostic' and pair.get('authority') is False
               and pair.get('stage_timing') == artifact_stage
               and all(pair.get(field) == cert[field] for field in _PAIR_FIELDS), 'projection_pair_mismatch')
        packet, expected_end = pair.get('native_packet_id'), None
        _check(_integer(packet, 1) and packet == result.get('native_packet_id'), 'projection_packet_mismatch')
    if route is None:
        _check(baseline_id < packet, 'fence_packet_precedes_baseline')
    path = _inside(reader, 'reads.jsonl')
    if path not in native_cache:
        native_cache[path] = _read_packets(path)
    starts, ends = native_cache[path]
    if hmenu_roster or settings_snapshot:
        entries = starts.get(packet, [])
        contract = 'settings_snapshot' if settings_snapshot else 'hmenu_roster'
        _check(entries, f'{contract}_native_packet_start_missing', status='partial')
        _check(len(entries) == 1 and entries[0] == result['packet_start'], f'{contract}_native_packet_start_mismatch')
    commands = []
    packet_checks = ((baseline_id, baseline_end),) if route else ((baseline_id, baseline_end), (packet, expected_end))
    for packet_id, expected in packet_checks:
        entries = ends.get(packet_id, [])
        _check(entries, 'native_packet_end_missing', status='partial')
        _check(len(entries) == 1, 'duplicate_native_packet_end')
        end = entries[0]
        command, count = end.get('command_id'), end.get('commands')
        _check(end.get('validated') is True and end.get('pending') is False
               and end.get('identity_and_file_verified_at_end') is True
               and end.get('mapping_validation') == 'packet_observed_pages_initial_ranges_and_end_v3'
               and end.get('anchor_validation') == 'per_request_and_end'
               and end.get('atomic_snapshot') is False and end.get('aba_excluded') is False
               and _integer(command, packet_id + 1) and _integer(count, 1 if route else 0)
               and command == packet_id + count + 1
               and end.get('first_command_id') == (packet_id + 1 if count else 0)
               and end.get('last_command_id') == (command - 1 if count else 0) and type(end.get('pid')) is int
               and end['pid'] == state['game']['pid'] and end.get('build_id') == state['build_id']
               and end.get('creation_filetime') == str(state['game']['creation'])
               and (expected is None or expected == end), 'native_packet_end_mismatch')
        commands.append(command)
    if route:
        commands.append(commands[0])
    candidates = base.get('candidates')
    scope = None
    if isinstance(candidates, list) and len(candidates) == 1 and isinstance(candidates[0], dict):
        details = candidates[0].get('details')
        if isinstance(details, dict) and isinstance(details.get('menu_state'), str):
            scope = details['menu_state']
    if hmenu_roster and result.get('focus_branch') == 'footer':
        scope = 'supported_horizontal_back'
    return {'reader_artifact_id': worker, 'fence_sequence': fence, 'native_packet_id': packet,
            'baseline_native_end_command': commands[0], 'native_end_command': commands[1]}, scope


def _attempt(events, prepared, state, publications, directory, native_cache, input_cutoffs, info):
    _check(all(len(records) == 1 for records in events.values()), 'duplicate_speech_event')
    _check(prepared is not None and 'speech_submitting' in events, 'speech_preparation_or_submission_missing', status='partial')
    message = SpeechMessage(**prepared['payload'])
    key = _KEY.fullmatch(message.key)
    lease = message.lease
    _check(key is not None and lease is not None and message.live_eligible, 'invalid_menu_speech_preparation')
    revision = tuple(map(int, key.groups()))
    _check((lease.build_id, lease.session_id, lease.scope, lease.revision) == (
        state['build_id'], state['session_id'], 'current_menu', revision[1]), 'speech_lease_mismatch')
    _check(lease.epoch >= state['generation'], 'earlier_speech_generation', status='unsupported')
    _check(lease.epoch == state['generation'], 'speech_lease_generation_mismatch')
    _check('speech_finished' in events, 'speech_finish_missing', status='partial')
    submit, finish = (events[name][0] for name in ('speech_submitting', 'speech_finished'))
    result = finish['payload']['result']
    priority = submit['payload'].get('priority')
    _check(submit['seq'] < finish['seq'] and type(priority) is int and priority == message.priority,
           'speech_event_order_or_priority_mismatch')
    outcome = result.get('outcome')
    if outcome == 'cancelled':
        _check(type(result.get('status_code')) is int and result['status_code'] == 1223,
               'cancelled_speech_status_mismatch')
        return {'status': 'cancelled', 'recorded_outcome': outcome}
    if outcome != 'completed':
        return {'status': 'failed', 'recorded_outcome': outcome}
    _check('speech_started' in events, 'speech_start_missing', status='partial')
    start = events['speech_started'][0]
    _check(submit['seq'] < start['seq'] < finish['seq'], 'speech_event_order_or_priority_mismatch')
    submitted_at = submit['payload'].get('event_observed_at')
    _check(submitted_at is not None, 'speech_event_timing_unavailable', status='unsupported')
    _check(parse_timestamp(lease.issued_at) <= parse_timestamp(prepared['observed_at'])
           <= parse_timestamp(submitted_at) < parse_timestamp(lease.expires_at), 'speech_preparation_time_mismatch')
    expected = ('submitted', 'sync_returned', 'start_mark_received', 'callback_released')
    _check(type(result.get('status_code')) is int and result['status_code'] == 0
           and all(result.get(k) is True for k in expected) and 'callback_error' in result
           and result['callback_error'] is None and result.get('error_type') is None
           and finish['payload'].get('cleanup_verified') is True
           and all('user_heard' in p and p['user_heard'] is None for p in
                   (submit['payload'], start['payload'], finish['payload'], result)), 'unverified_speech_completion')
    times = (submit['payload'].get('event_observed_monotonic_ns'),
             start['payload'].get('start_callback_entered_monotonic_ns'),
             start['payload'].get('event_observed_monotonic_ns'), finish['payload'].get('event_observed_monotonic_ns'))
    _check(all(t is not None for t in times), 'speech_event_timing_unavailable', status='unsupported')
    _check(all(_integer(t) for t in times) and tuple(sorted(times)) == times, 'invalid_speech_event_timing')
    info.update(recorded_outcome=outcome, transport_completion_verified=True)
    for cancellation in events.get('speech_cancel_requested', ()):
        p = cancellation['payload']
        if p.get('reason') not in ('expired_native', 'stop'):
            continue
        t = p.get('event_observed_monotonic_ns')
        _check(_integer(t) and times[0] <= t <= times[-1] and type(p.get('start_mark_received')) is bool
               and p.get('lease_issued_at') == lease.issued_at, 'invalid_speech_cancellation_timing')
        # Callback entry can wait on the queue lock. A cancellation recorded
        # while the queue still has no start mark is also a pre-start conflict.
        if t < times[1] or (t <= times[2] and p['start_mark_received'] is False):
            info['pre_start_cancellation_seq'] = cancellation['seq']
            raise _Finding('invalid', 'speech_revoked_before_start')
    seq, cert, stage, content, texts = _published_certificate(publications, message, revision, times[0], times[1])
    info.update(certificate_seq=seq, certificate_observation_seq=cert['observation_seq'])
    crossings = [row for row in input_cutoffs if cert['started_ns'] <= row['payload']['cutoff_ns'] <= times[1]]
    if crossings:
        info['input_cutoff_seqs'] = [row['seq'] for row in crossings]
        _check(all(row['payload']['cutoff_ns'] == times[1] and times[0] < times[1] for row in crossings),
               'input_cutoff_invalidated_certificate')
        raise _Finding('unsupported', 'input_cutoff_shares_callback_timestamp')
    native, scope = _native_evidence(directory, state, cert, stage, content, native_cache)
    info.update(native=native, message_content_correspondence='unavailable')
    match = _text_match(message, content, texts, scope)
    return {'status': 'completed', 'message_content_correspondence': match}


def _speech_attempts(rows, state, publications, directory):
    prepared, events, discards = defaultdict(list), defaultdict(lambda: defaultdict(list)), defaultdict(list)
    token_keys = defaultdict(set)
    diagnostics, input_cutoffs = [], []
    for row in rows:
        p, kind = row['payload'], row['kind']
        key = p.get('key')
        if row['source'] != 'system':
            continue
        if kind == 'current_menu_input_epoch':
            if not _integer(p.get('epoch'), 1) or not _integer(p.get('cutoff_ns'), -1):
                diagnostics.append({'status': 'invalid', 'code': 'invalid_input_cutoff', 'seq': row['seq']})
            else:
                input_cutoffs.append(row)
        if not isinstance(key, str) or not key.startswith('current_menu:'):
            continue
        if kind == 'speech_prepared':
            prepared[key].append(row)
        elif kind == 'speech_discarded':
            discards[key].append(row)
        elif kind in _TOKEN_EVENTS:
            token = p.get('token')
            if _matches(_UUID, token):
                events[key, token][kind].append(row)
                token_keys[token].add(key)
            else:
                diagnostics.append({'status': 'invalid', 'code': 'invalid_speech_token', 'seq': row['seq']})
    used_preparations = set()
    attempts, native_cache = [], {}
    for (key, token), records in events.items():
        first = min(row['seq'] for group in records.values() for row in group)
        prep = next((row for row in reversed(prepared[key]) if row['seq'] < first), None)
        info = {'key': key, 'token': token, 'first_seq': first, 'user_heard': None,
                'event_seqs': {name: [row['seq'] for row in group] for name, group in records.items()}}
        if prep is not None:
            used_preparations.add(prep['seq'])
            info.update(prepared_seq=prep['seq'], text=prep['payload'].get('text'))
        try:
            _check(len(token_keys[token]) == 1, 'speech_token_reused_for_different_key')
            info.update(_attempt(records, prep, state, publications, directory, native_cache, input_cutoffs, info))
        except _Finding as finding:
            info.update(status=finding.status, code=finding.code)
            if finding.code == 'prepared_text_mismatch':
                info['message_content_correspondence'] = 'mismatch'
        except FileNotFoundError:
            info.update(status='partial', code='reader_artifact_missing')
        except (KeyError, TypeError, ValueError, OSError, AttributeError):
            info.update(status='invalid', code='invalid_speech_or_reader_record')
        attempts.append(info)
    for key, rows in prepared.items():
        for row in rows:
            if row['seq'] not in used_preparations:
                attempts.append({'status': 'partial', 'code': 'no_recorded_submission', 'key': key,
                                 'first_seq': row['seq'], 'prepared_seq': row['seq'], 'text': row['payload'].get('text'),
                                 'user_heard': None})
    for key, rows in discards.items():
        diagnostics.extend({'status': 'partial', 'code': 'speech_discarded', 'key': key, 'seq': row['seq'],
                            'reason': row['payload'].get('reason')} for row in rows)
    return sorted(attempts, key=lambda attempt: attempt['first_seq']), diagnostics


def audit_menu_archive(session_dir: str | Path, current_menu_dir: str | Path) -> dict:
    """Inspect a closed product session and its corresponding reader generation directory.

    Completed means recorded transport completion and linkage to saved evidence.
    The audit can reject a logged invalidation, but the archive does not preserve
    every issued lease or current-state check and it cannot prove user hearing.
    """
    report = {'status': 'unsupported', 'session_id': None, 'build_id': None, 'generation': None,
              'session_phase': None, 'evidence_scope': 'recorded_consistency_only',
              'currentness_scope': 'recorded_invalidation_signals_only',
              'user_heard': None, 'counts': {}, 'attempts': [], 'diagnostics': []}
    session_dir, current_menu_dir = (Path(path).resolve() for path in (session_dir, current_menu_dir))
    try:
        state = _read(_inside(session_dir, 'state.json'))
        report.update(session_id=state.get('session_id'), build_id=state.get('build_id'),
                      generation=state.get('generation'), session_phase=state.get('phase'))
        _closed_state(state)
        sid = state.get('session_id')
        _check(isinstance(sid, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', sid), 'invalid_session_identity')
        # Fixed archive layouts also support copies of the original directory.
        traces = [path for path in (_inside(session_dir, sid, 'observations.jsonl'),
                                    _inside(session_dir, 'observations.jsonl')) if path.is_file()]
        _check(traces, 'session_trace_missing', status='partial')
        _check(len(traces) == 1, 'ambiguous_session_trace')
        trace = replay(traces[0])
        report['diagnostics'].extend(trace.diagnostics)
        if not trace.complete:
            status = 'partial' if trace.diagnostics[-1]['code'] == 'incomplete_tail' else 'invalid'
            raise _Finding(status, 'incomplete_session_trace')
        events = state.get('events')
        _check(events is not None, 'closed_trace_count_unavailable', status='unsupported')
        _check(_integer(events), 'invalid_closed_trace_count')
        _check(len(trace.records) >= events, 'trace_shorter_than_closed_count', status='partial')
        _check(len(trace.records) == events, 'trace_longer_than_closed_count')
        _check((trace.build_id, trace.session_id) == (state['build_id'], sid), 'session_trace_identity_mismatch')
        publications = _publications(trace)
        attempts, diagnostics = _speech_attempts(trace, state, publications, current_menu_dir)
        report.update(attempts=attempts, counts=dict(Counter(attempt['status'] for attempt in attempts)))
        report['diagnostics'].extend(diagnostics)
        report['status'] = 'audited' if attempts or diagnostics else 'unsupported'
        if not attempts and not diagnostics:
            report['diagnostics'].append({'code': 'recorded_current_menu_speech_missing'})
    except _Finding as finding:
        report['status'] = finding.status
        report['diagnostics'].append({'code': finding.code})
    except FileNotFoundError:
        report['status'] = 'partial'
        report['diagnostics'].append({'code': 'session_archive_file_missing'})
    except (KeyError, TypeError, ValueError, OSError, AttributeError):
        report['status'] = 'invalid'
        report['diagnostics'].append({'code': 'invalid_session_archive'})
    return report
