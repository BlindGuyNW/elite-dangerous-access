"""Validate and explicitly finalize a coordinator-attested training cycle.

The six classifications come from the coordinator, not from this validator.
Consistent records do not authenticate a screenshot, prove user acceptance,
or themselves perform a live trial. Only finalize_cycle appends a result.
Image bytes are hashed, never decoded or interpreted. No game/output APIs run.
"""
from __future__ import annotations

import argparse
import copy
from contextlib import ExitStack, contextmanager
import ctypes
import hashlib
import json
import contextlib
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import sqlite3
from typing import Iterable

from .process_control import same_identity
from .protocol import Observation, parse_timestamp, utc_now
@contextlib.contextmanager
def locked_binary(path):
    """Deny write/delete sharing on Windows while hashing a binary image."""
    if os.name != 'nt':
        with open(path, 'rb') as file:
            yield file
        return
    import ctypes
    import msvcrt
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
    ]
    kernel.CreateFileW.restype = ctypes.c_void_p
    handle = kernel.CreateFileW(str(path), 0x80000000, 1, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise OSError(ctypes.get_last_error(), 'Cannot lock the image against write/delete')
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.CloseHandle(handle)
        raise
    with os.fdopen(fd, 'rb') as file:
        yield file
from .trace import FileLease, MAX_RECORD_BYTES, TraceBusyError, TraceStore, replay


STAGES = ('launcher', 'menu', 'training', 'gameplay', 'exit', 'restoration')
BUILD_FAILURES = frozenset({'build_changed', 'build_update', 'build_updated',
                            'build_mismatch', 'executable_changed'})
NATIVE_OBSERVATIONS = frozenset({'native_sample', 'native_object_snapshot',
                                'scenegraph_candidate', 'semantic_state'})
VALIDATOR = 'scenario_v2'


def _identity(value) -> bool:
    return (isinstance(value, dict) and type(value.get('pid')) is int and value['pid'] > 0
            and type(value.get('creation')) is int and value['creation'] > 0
            and isinstance(value.get('path'), str) and bool(value['path'].strip()))


def _artifact(value) -> bool:
    if not isinstance(value, dict):
        return False
    path = value.get('path')
    if not isinstance(path, str) or not path.strip():
        return False
    windows, posix = PureWindowsPath(path), PurePosixPath(path)
    return (not windows.drive and not windows.root and not posix.is_absolute()
            and '..' not in windows.parts and '..' not in posix.parts
            and bool(re.fullmatch(r'[0-9a-fA-F]{64}', str(value.get('sha256', ''))))
            and type(value.get('bytes')) is int and value['bytes'] > 0)


def _normal_exit(value, game) -> bool:
    return (isinstance(value, dict) and _identity(value.get('identity'))
            and same_identity(value['identity'], game) and value.get('status') == 'exited'
            and value.get('running') is False and value.get('method') == 'verified_handle_wait'
            and value.get('handle_verified') is True and value.get('signaled') is True
            and type(value.get('exit_code')) is int and value['exit_code'] == 0)


def validate_cycle(records: Iterable[dict | Observation], *, closed_state: dict,
                   stage_evidence: dict, coordinator_attested: bool = False) -> dict:
    """Return a report and an appendable scenario_result payload, without I/O.

    Supply the complete, contiguous trace for one closed worker session. Stage
    sequence numbers are chosen explicitly by the coordinator. Gameplay must
    reference an earlier key_delivered record, linked to its key_requested id.
    Visual records follow visual_evidence.development_observation's contract.
    Their artifact metadata is checked here; report_session rechecks file bytes.
    """
    errors, checked, index = [], [], {}

    def fail(code, *, stage=None, seq=None):
        item = {'code': code}
        if stage is not None:
            item['stage'] = stage
        if seq is not None:
            item['seq'] = seq
        errors.append(item)

    state = copy.deepcopy(closed_state) if isinstance(closed_state, dict) else {}
    build, session, game = state.get('build_id'), state.get('session_id'), state.get('game')
    if not isinstance(build, str) or not build.strip() or not isinstance(session, str) or not session.strip():
        fail('closed_session_identity_missing')
    if not _identity(game):
        fail('game_identity_invalid')
        game = {}
    if coordinator_attested is not True:
        fail('coordinator_attestation_required')
    if (state.get('phase') != 'closed' or state.get('game_owned') is not True
            or state.get('game_still_running') is not False or state.get('running') is True
            or state.get('accepting_commands') is True):
        fail('owned_session_not_closed')
    if state.get('final_build_verified') is not True:
        fail('final_build_not_verified')
    if (state.get('close_requested') is not True or state.get('exit_witness_closed') is not True
            or not _normal_exit(state.get('game_exit'), game)):
        fail('normal_owned_exit_not_verified')
    if (state.get('held_keys') != [] or 'input_in_flight' not in state
            or state.get('input_in_flight') is not None):
        fail('input_restoration_not_verified')
    for key in ('last_error', 'trace_error', 'cleanup_error', 'capture_cleanup_error', 'state_write_error',
                'exit_verification_error'):
        if state.get(key):
            fail('closed_state_' + key)

    for position, item in enumerate(records, 1):
        try:
            observation = item if isinstance(item, Observation) else Observation.from_dict(item)
            row = observation.to_dict()
        except (ValueError, TypeError, AttributeError):
            fail('invalid_observation', seq=position)
            continue
        checked.append(row)
        seq, body = row['seq'], row['payload']
        if seq != position or seq in index:
            fail('trace_not_contiguous', seq=seq)
        else:
            index[seq] = row
        if (row['build_id'], row['session_id']) != (build, session):
            fail('trace_build_or_session_mismatch', seq=seq)
        if row['source'] == 'system':
            if row['kind'] == 'worker_error' or row['kind'] in BUILD_FAILURES:
                fail('session_failure_recorded', seq=seq)
            if row['kind'] == 'scenario_result':
                fail('session_already_has_scenario_result', seq=seq)
        if row['source'] == 'native':
            declared = body.get('build_id', body.get('image_sha256'))
            if declared is not None and declared != build:
                fail('native_build_mismatch', seq=seq)
    if not checked:
        fail('empty_trace')

    identifications = [row for row in checked if row['source'] == 'system' and row['kind'] == 'game_identified']
    if not identifications:
        fail('owned_game_identification_missing')
    for row in identifications:
        body = row['payload']
        if (body.get('owned') is not True or not _identity(body.get('identity'))
                or not same_identity(body.get('identity'), game)):
            fail('owned_game_identity_mismatch', seq=row['seq'])

    refs = copy.deepcopy(stage_evidence) if isinstance(stage_evidence, dict) else {}
    if set(refs) != set(STAGES):
        fail('all_six_stage_references_required')
    selected, details = {}, []
    previous_seq, previous_time = 0, None
    for stage in STAGES:
        seq = refs.get(stage)
        if type(seq) is not int or seq < 1 or seq not in index:
            fail('stage_reference_invalid', stage=stage)
            continue
        row = index[seq]
        selected[stage] = row
        stamp = parse_timestamp(row['observed_at'])
        if seq <= previous_seq or previous_time is not None and stamp < previous_time:
            fail('stage_order_invalid', stage=stage, seq=seq)
        previous_seq, previous_time = seq, stamp
        source, kind, body = row['source'], row['kind'], row['payload']
        details.append({'stage': stage, 'seq': seq, 'source': source, 'kind': kind,
                        'observed_at': row['observed_at'], 'classification': 'coordinator_attested'})
        if stage == 'launcher':
            valid = source == 'system' and kind == 'launcher_observation' and body.get('uia_verified') is True
        elif stage == 'exit':
            valid = (source == 'system' and kind == 'process_exit_verified'
                     and _normal_exit(body, game) and body.get('expected') is True
                     and _normal_exit(state.get('game_exit'), game)
                     and all(body.get(key) == state.get('game_exit', {}).get(key) for key in
                             ('status', 'running', 'method', 'handle_verified', 'signaled', 'exit_code')))
        elif stage == 'restoration':
            valid = source == 'system' and kind == 'instrumentation_restored' and body.get('verified') is True
        else:
            valid = source in {'visual', 'native', 'journal', 'status'}
            if body.get('stage') is not None and body['stage'] != stage:
                valid = False
            if source == 'visual':
                valid = (valid and kind == 'development_observation' and body.get('stage') == stage
                         and body.get('observer') == 'coordinator_direct_view'
                         and body.get('interpretation') == 'coordinator_attested'
                         and body.get('product_source') is False
                         and isinstance(body.get('screen'), str) and bool(body['screen'].strip())
                         and isinstance(body.get('evidence'), str) and bool(body['evidence'].strip()))
                if stage == 'gameplay' or 'artifact' in body:
                    valid = valid and _artifact(body.get('artifact'))
            elif source == 'native':
                valid = (valid and kind in NATIVE_OBSERVATIONS and type(body.get('pid')) is int
                         and body['pid'] == game.get('pid')
                         and str(body.get('creation_filetime')) == str(game.get('creation')))
                if kind == 'native_sample':
                    try:
                        raw = bytes.fromhex(body.get('bytes_hex', ''))
                        sample_valid = (body.get('double_read_equal') is True
                                        and type(body.get('size')) is int and len(raw) == body['size'] > 0)
                    except (TypeError, ValueError):
                        sample_valid = False
                    valid = valid and sample_valid
            elif source in {'journal', 'status'}:
                valid = valid and isinstance(body.get('event'), str) and body['event'] == kind
            if not identifications or any(row['seq'] < owner['seq'] for owner in identifications):
                valid = False
        if not valid:
            fail('stage_observation_invalid', stage=stage, seq=seq)

    gameplay = selected.get('gameplay')
    training = selected.get('training')
    if gameplay:
        body = gameplay['payload']
        delivered_seq = body.get('key_delivered_seq')
        delivered = index.get(delivered_seq) if type(delivered_seq) is int else None
        if (body.get('game_response_verified') is not True or not delivered
                or delivered['source'] != 'input' or delivered['kind'] != 'key_delivered'
                or not training or not training['seq'] < delivered_seq < gameplay['seq']):
            fail('game_response_delivery_link_invalid', stage='gameplay', seq=gameplay['seq'])
        else:
            command_id = delivered['payload'].get('command_id')
            if (not isinstance(command_id, str) or not command_id.strip()
                    or body.get('response_to') != command_id):
                fail('game_response_command_mismatch', stage='gameplay', seq=gameplay['seq'])
            deliveries = [row for row in checked if row['source'] == 'input' and row['kind'] == 'key_delivered'
                          and row['payload'].get('command_id') == command_id]
            if len(deliveries) != 1:
                fail('game_response_delivery_ambiguous', stage='gameplay', seq=gameplay['seq'])
            delivery_time = parse_timestamp(delivered['observed_at'])
            if not parse_timestamp(training['observed_at']) <= delivery_time <= parse_timestamp(gameplay['observed_at']):
                fail('game_response_time_invalid', stage='gameplay', seq=delivered_seq)
            requests = [row for row in checked if row['source'] == 'input' and row['kind'] == 'key_requested'
                        and row['payload'].get('id') == command_id and training['seq'] < row['seq'] < delivered_seq]
            if (len(requests) != 1 or not parse_timestamp(training['observed_at'])
                    <= parse_timestamp(requests[0]['observed_at']) <= delivery_time):
                fail('delivered_key_request_missing_or_ambiguous', stage='gameplay', seq=delivered_seq)

    began = selected.get('launcher', {}).get('observed_at')
    ended = selected.get('restoration', {}).get('observed_at')
    outcome = 'fail' if errors else 'pass'
    payload = {'scenario_id': 'launcher_training_cycle', 'evidence_type': 'runtime',
               'outcome': outcome, 'game': copy.deepcopy(game), 'started_at': began, 'ended_at': ended,
               'stage_evidence': refs, 'interpretation': 'coordinator_attested',
               'product_semantics': False, 'validator': VALIDATOR}
    if errors:
        payload['validation_errors'] = copy.deepcopy(errors)
    return {'schema': 1, 'build_id': build, 'session_id': session, 'valid': not errors,
            'outcome': outcome, 'interpretation': 'coordinator_attested',
            'verification_scope': 'record_consistency_and_required_attestations',
            'authenticates_observations': False, 'artifact_hashes_rechecked': False,
            'product_semantics': False, 'records_checked': len(checked),
            'game_identification_seqs': [row['seq'] for row in identifications],
            'stages': details, 'errors': errors, 'result_payload': payload}


def _json(path: Path):
    def invalid_constant(value):
        raise ValueError('nonfinite JSON: ' + value)
    return json.loads(path.read_text(encoding='utf-8-sig'), parse_constant=invalid_constant)


def _failure(report, code, **details):
    report = report if report is not None else {'schema': 1, 'errors': [], 'result_payload': {}}
    report['errors'].append({'code': code, **details})
    report.update(valid=False, outcome='fail')
    report['result_payload'].update(outcome='fail', validation_errors=copy.deepcopy(report['errors']))
    return report


def _signature(value):
    # Cross-API (fstat vs path.stat) comparison omits st_ctime_ns because
    # Python 3.12+ on Windows reports ChangeTime from fstat and CreationTime
    # from FindFirstFile fallback when locked_binary denies write/delete share.
    return (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns)


def _session_paths(trace_path, state_path, project_root, state):
    """Bind paths to the worker's explicit layout, never to guessed trace ancestry."""
    if not isinstance(state, dict):
        raise ValueError('closed_state_object_required')
    session_id = state.get('session_id', '')
    if not isinstance(session_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', session_id):
        raise ValueError('invalid_session_directory_identity')
    declared = Path(state.get('session_directory', ''))
    if not declared.is_absolute():
        raise ValueError('absolute_session_directory_required')
    session = declared.resolve(strict=True)
    if project_root is None:
        if session.parent.name != 'sessions' or session.parent.parent.name != 'runtime':
            raise ValueError('session_directory_layout_invalid')
        project = session.parent.parent.parent
    else:
        project = Path(project_root).resolve(strict=True)
    expected_session = project / 'runtime' / 'sessions' / session_id
    if (session != expected_session.resolve(strict=True) or not session.is_relative_to(project)
            or session.name != session_id):
        raise ValueError('session_directory_outside_project')
    trace = Path(trace_path)
    if trace.is_dir():
        trace = trace / 'observations.jsonl'
    trace, state_path = trace.resolve(strict=True), Path(state_path).resolve(strict=True)
    expected_trace = (session / session_id / 'observations.jsonl').resolve(strict=True)
    if (trace != expected_trace or not trace.is_relative_to(session)
            or state_path != (session / 'state.json').resolve(strict=True)):
        raise ValueError('trace_or_state_not_canonical_for_session')
    if state.get('trace_path') is not None and Path(state['trace_path']).resolve(strict=True) != trace:
        raise ValueError('state_trace_path_mismatch')
    return project, session, trace, state_path


def _fingerprint(stream, path: Path, *, limit=None):
    before = os.fstat(stream.fileno())
    if limit is not None and before.st_size > limit:
        raise ValueError('artifact_size_limit')
    stream.seek(0)
    digest, count = hashlib.sha256(), 0
    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
        count += len(chunk)
        digest.update(chunk)
        if limit is not None and count > limit:
            raise ValueError('artifact_size_limit')
    after = os.fstat(stream.fileno())
    if (count != before.st_size or _signature(before) != _signature(after)
            or before.st_ctime_ns != after.st_ctime_ns
            or _signature(after) != _signature(path.stat())):
        raise ValueError('file_changed_during_hash')
    return {'sha256': digest.hexdigest(), 'bytes': count}


def _prefix_fingerprint(stream, records: int):
    stream.seek(0)
    digest, size = hashlib.sha256(), 0
    for _ in range(records):
        raw = stream.readline(MAX_RECORD_BYTES + 1)
        if len(raw) > MAX_RECORD_BYTES or not raw.endswith(b'\n'):
            raise ValueError('trace_prefix_incomplete')
        digest.update(raw)
        size += len(raw)
    return {'sha256': digest.hexdigest(), 'bytes': size, 'records': records}


def _artifact_path(project: Path, declared: dict) -> Path:
    if not _artifact(declared):
        raise ValueError('artifact_metadata_invalid')
    # Backslashes in recorded Windows relative paths also work in offline Unix tests.
    path = project.joinpath(*PureWindowsPath(declared['path']).parts).resolve(strict=True)
    if (not path.is_relative_to(project) or not path.is_file()
            or path.suffix.lower() not in {'.png', '.jpg', '.jpeg'}):
        raise ValueError('artifact_path_outside_project_or_not_image')
    return path


def _inspect_session(trace_path, state_path, *, stage_evidence, coordinator_attested,
                     project_root, stack: ExitStack, trace_stream=None, finalized=False,
                     expected_result_seq=None):
    state = _json(Path(state_path))
    project, session, trace_path, state_path = _session_paths(trace_path, state_path, project_root, state)
    # On Windows these read handles deny write/delete until this entire
    # inspection (or the enclosing finalization) has finished.
    state_stream = stack.enter_context(locked_binary(state_path))
    state_fingerprint = _fingerprint(state_stream, state_path, limit=4 * 1024 * 1024)
    state_stream.seek(0)
    state = json.loads(state_stream.read().decode('utf-8-sig'))
    if (project, session, trace_path, state_path) != _session_paths(trace_path, state_path, project, state):
        raise ValueError('session_paths_changed_during_read')
    if trace_stream is None:
        trace_stream = stack.enter_context(locked_binary(trace_path))
    trace_before = _fingerprint(trace_stream, trace_path)
    played = replay(trace_path)
    rows, result_record, additional = played.records, None, []
    if finalized:
        results = [row for row in rows if row['source'] == 'system' and row['kind'] == 'scenario_result']
        if len(results) != 1 or not rows or results[0] is not rows[-1]:
            additional.append({'code': 'one_terminal_scenario_result_required'})
        else:
            result_record, rows = results[0], rows[:-1]
            stage_evidence = result_record['payload'].get('stage_evidence')
            coordinator_attested = result_record['payload'].get('interpretation') == 'coordinator_attested'
            if (expected_result_seq is not None and
                    (type(expected_result_seq) is not int or result_record['seq'] != expected_result_seq)):
                additional.append({'code': 'final_result_sequence_mismatch'})
    report = validate_cycle(rows, closed_state=state, stage_evidence=stage_evidence,
                            coordinator_attested=coordinator_attested)
    if not played.complete:
        additional.append({'code': 'trace_incomplete', 'diagnostics': played.diagnostics})
    checks, artifact_streams = [], {}
    for row in rows:
        if row['source'] != 'visual' or 'artifact' not in row['payload']:
            continue
        declared = row['payload']['artifact']
        try:
            artifact = _artifact_path(project, declared)
            if artifact not in artifact_streams:
                artifact_streams[artifact] = stack.enter_context(locked_binary(artifact))
            actual = _fingerprint(artifact_streams[artifact], artifact, limit=10 * 1024 * 1024)
            if actual['bytes'] != declared['bytes'] or actual['sha256'] != declared['sha256'].lower():
                raise ValueError('artifact_hash_or_size_mismatch')
            checks.append({'seq': row['seq'], 'path': declared['path'], **actual})
        except (OSError, ValueError, TypeError) as error:
            additional.append({'code': 'visual_artifact_verification_failed', 'seq': row['seq'], 'detail': str(error)})
    # Recheck while the same guarded handles remain open, including name-to-file
    # resolution. No image decoder, OCR, or screenshot viewer is involved.
    for check in checks:
        try:
            artifact = _artifact_path(project, check)
            if artifact not in artifact_streams or _fingerprint(artifact_streams[artifact], artifact) != {
                    'sha256': check['sha256'], 'bytes': check['bytes']}:
                raise ValueError('artifact_changed')
        except (OSError, ValueError, TypeError) as error:
            additional.append({'code': 'visual_artifact_changed_during_validation', 'seq': check['seq'], 'detail': str(error)})
    trace_after = _fingerprint(trace_stream, trace_path)
    if trace_before != trace_after or _fingerprint(state_stream, state_path) != state_fingerprint:
        additional.append({'code': 'session_files_changed_during_read'})
    prefix = _prefix_fingerprint(trace_stream, len(rows))
    manifest = {'trace_prefix': {'path': trace_path.relative_to(project).as_posix(), **prefix},
                'closed_state': {'path': state_path.relative_to(project).as_posix(), **state_fingerprint},
                'artifacts': checks}
    report['result_payload']['validation'] = copy.deepcopy(manifest)
    report.update(trace={'path': str(trace_path), **trace_after, 'complete': played.complete},
                  closed_state_path=str(state_path), project_root=str(project),
                  artifact_hashes_rechecked=not any('artifact' in error['code'] for error in additional),
                  artifact_checks=checks, finalization_manifest=manifest)
    if finalized and result_record is not None:
        if result_record['payload'] != report['result_payload']:
            additional.append({'code': 'finalized_payload_or_evidence_changed'})
        if rows and parse_timestamp(result_record['observed_at']) < parse_timestamp(rows[-1]['observed_at']):
            additional.append({'code': 'final_result_precedes_trace'})
        report['result_record'] = result_record
    for error in additional:
        _failure(report, **error)
    return report


def report_session(trace_path: str | Path, state_path: str | Path, *, stage_evidence: dict,
                   coordinator_attested: bool = False, project_root: str | Path | None = None) -> dict:
    """Read-only consistency and current artifact hash/size validation."""
    with ExitStack() as stack:
        return _inspect_session(trace_path, state_path, stage_evidence=stage_evidence,
                                coordinator_attested=coordinator_attested, project_root=project_root, stack=stack)


def verify_finalized_cycle(trace_path: str | Path, state_path: str | Path, *,
                           project_root: str | Path | None = None, expected_result_seq: int | None = None) -> dict:
    """Recheck the canonical terminal result, prefix, state and all image bytes.

    The recorded attestation remains an attestation, not automatic image truth.
    This function never finalizes, repairs, or appends anything.
    """
    with ExitStack() as stack:
        return _inspect_session(trace_path, state_path, stage_evidence={}, coordinator_attested=False,
                                project_root=project_root, stack=stack, finalized=True,
                                expected_result_seq=expected_result_seq)


@contextmanager
def _exclusive_trace(path: Path):
    """Open the existing file, denying other write/delete handles on Windows."""
    if os.name != 'nt':
        import fcntl
        with path.open('r+b') as stream:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield stream
        return
    import msvcrt
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                                  ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    kernel.CreateFileW.restype = ctypes.c_void_p
    handle = kernel.CreateFileW(str(path), 0xC0000000, 1, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise OSError(ctypes.get_last_error(), 'Cannot guard trace against concurrent writes/deletion')
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
    except BaseException:
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.CloseHandle(handle)
        raise
    with os.fdopen(fd, 'r+b') as stream:
        yield stream


def _append_result(stream, record):
    raw = (json.dumps(Observation.from_dict(record).to_dict(), ensure_ascii=False, allow_nan=False,
                      separators=(',', ':')) + '\n').encode('utf-8')
    if len(raw) > MAX_RECORD_BYTES:
        raise ValueError('result_record_too_large')
    stream.seek(0, os.SEEK_END)
    if stream.write(raw) != len(raw):
        raise OSError('Incomplete scenario result append')
    stream.flush()
    os.fsync(stream.fileno())


def finalize_cycle(trace_path: str | Path, state_path: str | Path, *, stage_evidence: dict,
                   coordinator_attested: bool = False, project_root: str | Path | None = None) -> dict:
    """Append one validated result to a closed owned trace under worker leases.

    No launch, process-control, game, or speech call occurs. JSONL is the durable
    authority; TraceStore rebuilds only its derived SQLite index afterwards.
    """
    report, appended, result_record = None, False, None
    try:
        initial_state = _json(Path(state_path))
        project, session, trace, state = _session_paths(trace_path, state_path, project_root, initial_state)
        with FileLease(project / 'runtime' / 'start.lock'), FileLease(project / 'runtime' / 'coordinator.lock'):
            with FileLease(trace.parent / '.writer.lock'), ExitStack() as snapshots:
                stream = snapshots.enter_context(_exclusive_trace(trace))
                report = _inspect_session(trace, state, stage_evidence=stage_evidence,
                    coordinator_attested=coordinator_attested, project_root=project, stack=snapshots, trace_stream=stream)
                if not report['valid']:
                    report['recorded'] = False
                    return report
                # The state/artifact handles remain guarded through the append;
                # this final pass also catches changes on advisory-lock platforms.
                again = _inspect_session(trace, state, stage_evidence=stage_evidence,
                    coordinator_attested=coordinator_attested, project_root=project, stack=snapshots, trace_stream=stream)
                if not again['valid'] or again['result_payload'] != report['result_payload']:
                    report = _failure(again, 'evidence_changed_before_append')
                    report['recorded'] = False
                    return report
                result_record = Observation(report['build_id'], report['session_id'], report['records_checked'] + 1,
                                            utc_now(), 'system', 'scenario_result', report['result_payload']).to_dict()
                try:
                    _append_result(stream, result_record)
                except (OSError, ValueError) as error:
                    report = _failure(report, 'result_append_unconfirmed', detail=str(error))
                    report['recorded'] = None  # A failed fsync may follow a complete write; never retry blindly.
                    report['result_record'] = result_record
                    return report
                appended = True
            # Writer lease is transferred to TraceStore while start/coordinator
            # leases still exclude workers, recovery, and another finalizer.
            try:
                with TraceStore(session, report['build_id'], report['session_id']):
                    pass
                index_synchronized = True
            except (OSError, RuntimeError, ValueError, sqlite3.Error) as error:
                index_synchronized = False
                index_error = str(error)
            verified = verify_finalized_cycle(trace, state, project_root=project,
                                               expected_result_seq=result_record['seq'])
            verified.update(recorded=True, index_synchronized=index_synchronized)
            if not index_synchronized:
                verified['index_diagnostic'] = index_error
            return verified
    except (OSError, ValueError, TypeError, RuntimeError) as error:
        code = 'session_writer_busy' if isinstance(error, TraceBusyError) else 'finalization_input_or_guard_failed'
        report = _failure(report, code, detail=str(error))
        report['recorded'] = True if appended else False
        if appended:
            report['result_record'] = result_record
        return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', type=Path)
    parser.add_argument('--state', required=True, type=Path)
    parser.add_argument('--stages', required=True, type=Path, help='JSON object mapping all six stages to sequence numbers')
    parser.add_argument('--attest-coordinator', action='store_true',
                        help='explicitly attest the stage classifications; this is not automatic image recognition')
    args = parser.parse_args(argv)
    try:
        result = report_session(args.trace, args.state, stage_evidence=_json(args.stages),
                                coordinator_attested=args.attest_coordinator)
    except (OSError, ValueError, TypeError) as error:
        result = {'schema': 1, 'valid': False, 'outcome': 'fail',
                  'errors': [{'code': 'report_input_invalid', 'detail': str(error)}]}
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if result['valid'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
