"""One coordinator owns a game session, its inputs, evidence and assistive output."""
from __future__ import annotations
from dataclasses import asdict
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import uuid
import queue

from .accessibility import AccessibilityEngine
from .assistive_controls import AssistiveController
from .captures import NativeJobs
from .desktop import Desktop, DesktopCancelled
from .official_ingress import (
    OFFICIAL_RECEIPT_CONTRACT, append_official_sample, official_diagnostic_breaks_continuity, ordered_official_batch,
)
from .environment import discover_install, read_bindings, journal_directory, bindings_unchanged, sha256
from .official_data import JournalTailer, StatusReader
from .process_control import OwnedProcessHandle, ProcessExitWitness, process_ancestry, same_identity, terminate_verified, worker_command_line_matches
from .progress import ResearchProgress
from .runner_feedback import RunnerFeedback
from .runtime_common import (
    ATOMIC_REPLACE_MAX_ATTEMPTS,
    ATOMIC_REPLACE_TIMEOUT,
    CLOSE_TIMEOUT,
    LATE_START_TIMEOUT,
    LAUNCH_TIMEOUT,
    STATE_READ_MAX_ATTEMPTS,
    STATE_READ_TIMEOUT,
    atomic_json as _common_atomic_json,
    current_filetime,
    executable_signature,
    game_launch_provenance as _common_game_launch_provenance,
    now,
    read_json as _common_read_json,
    research_exit_classification,
    verify_executable as _common_verify_executable,
)
from .trace import TraceStore, FileLease
from .visual_evidence import development_observation
from .windows import InputGuard, StopHotkey, process_identity, processes, same_process, KEYS


def __getattr__(name: str):
    if name == 'NvdaTransport':
        from .nvda import NvdaTransport
        return NvdaTransport
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


def verify_executable(path: Path, build_id: str, expected: dict | None = None) -> dict:
    return _common_verify_executable(path, build_id, expected, digest_fn=sha256)


def game_launch_provenance(game: dict, launch: dict, executable: str) -> dict:
    return _common_game_launch_provenance(
        game, launch, executable,
        ancestry_fn=process_ancestry, same_process_fn=same_process,
    )


def atomic_json(path: Path, value: dict, *, replace_existing: bool = True):
    return _common_atomic_json(
        path, value, replace_existing=replace_existing,
        timeout=ATOMIC_REPLACE_TIMEOUT, max_attempts=ATOMIC_REPLACE_MAX_ATTEMPTS,
    )


def read_json(path: Path, *, encoding: str = 'utf-8') -> dict:
    return _common_read_json(
        path, encoding=encoding,
        timeout=STATE_READ_TIMEOUT, max_attempts=STATE_READ_MAX_ATTEMPTS,
    )


def read_state(project: Path) -> dict:
    path = project / 'runtime' / 'active.json'
    try:
        state = read_json(path, encoding='utf-8-sig')
    except FileNotFoundError:
        return {'phase': 'idle', 'running': False}
    state['running'] = bool(state.get('runner') and same_process(state['runner']))
    if not state['running'] and state['phase'] not in ('closed', 'failed'):
        state['phase'] = 'interrupted'
    return state


def send_command(project: Path, command: dict, *, mode: str = 'research') -> dict:
    state = read_state(project)
    if not state['running']:
        raise RuntimeError('실행 중인 해당 실행기가 없습니다.')
    if mode not in {'research', 'product'} or state.get('mode', 'research') != mode:
        raise RuntimeError('연구 실행기와 제품 실행기의 명령 채널이 다릅니다.')
    session = Path(state['session_directory'])
    if mode == 'product':
        from .runtime import validate_product_command
        command = {**command, 'mode': mode, 'session_id': state['session_id'],
                   'generation': state.get('generation'), 'created_at': now()}
        validate_product_command(command, state)
        saved = read_json(session / 'state.json')
        if (saved.get('mode') != 'product' or saved.get('session_id') != state['session_id']
                or saved.get('generation') != state.get('generation')
                or saved.get('phase') != state.get('phase')):
            raise RuntimeError('제품 실행기의 현재 관측 세대가 바뀌었습니다.')
    elif command.get('mode', 'research') != 'research':
        raise RuntimeError('연구 명령에 다른 실행 모드를 지정할 수 없습니다.')
    if mode == 'research' and command.get('kind') != 'stop':
        if (state.get('phase') != 'observing' or state.get('accepting_commands') is False
                or state.get('close_requested')):
            raise RuntimeError(f"현재 단계({state.get('phase', 'unknown')})에서는 새 연구 명령을 받지 않습니다.")
        if (session / 'stop.json').exists():
            raise RuntimeError('중지가 요청된 세션에는 새 연구 명령을 받지 않습니다.')
        saved_path = session / 'state.json'
        if saved_path.exists():
            saved = read_json(saved_path)
            if (saved.get('session_id') != state['session_id'] or saved.get('phase') != 'observing'
                    or saved.get('accepting_commands') is False or saved.get('close_requested')):
                raise RuntimeError('세션 기록에서 명령을 받을 수 있는 상태를 확인하지 못했습니다.')
    command = {**command, 'mode': mode, 'id': uuid.uuid4().hex, 'session_id': state['session_id'], 'created_at': now()}
    directory = session / 'commands'
    atomic_json(directory / (command['id'] + '.json'), command)
    if command.get('kind') == 'stop':
        atomic_json(session / 'stop.json', command)
    return {'queued': command['id'], 'session_id': state['session_id'],
            'acknowledgement': 'queued_only', 'game_response_verified': False}


def acknowledge_research_stop(session: Path, session_id: str, command: dict, stop: threading.Event) -> bool:
    """Acknowledge the emergency marker before the main command loop exits.

    This is acceptance of a stop request, not evidence of game exit or cleanup.
    Recovery/legacy markers without a command id still stop, but have no receipt.
    """
    if (not isinstance(command, dict) or command.get('session_id') != session_id
            or command.get('mode', 'research') != 'research'):
        return False
    stop.set()
    command_id = command.get('id')
    if (command.get('kind') == 'stop' and isinstance(command_id, str)
            and re.fullmatch('[0-9a-f]{32}', command_id)):
        atomic_json(session / 'receipts' / (command_id + '.json'), {
            'id': command_id, 'processed_at': now(), 'success': True,
            'stop_requested': True, 'cleanup_complete': None, 'game_response_verified': False,
            'acknowledged_by': 'research_stop_watcher'}, replace_existing=False)
    return True


def start(project: Path, *, install_root: str | None = None, observe_existing: bool = False,
          nvda_dll: str | None = None, duration: float | None = None, foreground: bool = False,
          mode: str = 'research') -> dict:
    project = project.resolve()
    if mode not in {'research', 'product'}:
        raise ValueError('지원하지 않는 실행 모드입니다.')
    if mode == 'product' and (observe_existing or duration is not None):
        raise ValueError('제품은 기존 보유 관리자를 통해서만 재개하며 연구 시간제한을 사용하지 않습니다.')
    if duration is not None and (not math.isfinite(duration) or duration <= 0):
        raise ValueError('duration은 유한한 양수여야 합니다.')
    runtime = project / 'runtime'
    runtime.mkdir(parents=True, exist_ok=True)
    with FileLease(runtime / 'start.lock'):
        current = read_state(project)
        terminal_idle = (
            current.get('phase') in {'closed', 'failed'}
            and not current.get('product_running')
            and not current.get('owned_game_handle_retained')
        )
        if current.get('running') and not terminal_idle:
            if mode == 'product' and current.get('mode') == 'product':
                if current.get('phase') == 'product_stopped':
                    return send_command(project, {'kind': 'resume'}, mode='product')
                if current.get('phase') in {'preflight', 'launching', 'waiting_for_game', 'product_starting', 'product_observing'}:
                    return {**current, 'already_started': True}
                raise RuntimeError('제품 보유 관리자가 정리 중이거나 복구 확인이 필요합니다.')
            raise RuntimeError('다른 연구 또는 제품 실행기가 이미 실행 중입니다.')
        # A stopped product retains this lease together with its game handle.
        # An uncertain/missing active.json cannot bypass the living owner.
        with FileLease(runtime / 'coordinator.lock'):
            pass
        session_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-') + uuid.uuid4().hex[:8]
        session = runtime / 'sessions' / session_id
        session.mkdir(parents=True)
        config = {'session_id': session_id, 'project': str(project.resolve()), 'install_root': install_root,
                  'observe_existing': observe_existing, 'nvda_dll': nvda_dll, 'duration': duration,
                  'launch_token': uuid.uuid4().hex, 'background': not foreground, 'mode': mode}
        if mode == 'product':
            from .launcher_settings import load_launcher_settings
            saved_settings = load_launcher_settings(project)
            config['attach_existing'] = True
            config['auto_launch'] = True
            config['exit_on_stop'] = True
            config['settings'] = saved_settings.to_dict()
            if not config.get('install_root') and saved_settings.install_root:
                config['install_root'] = saved_settings.install_root
        atomic_json(session / 'config.json', config)
        if foreground:
            run_worker(config)
            return read_state(project)
        log = (session / 'worker.log').open('ab', buffering=0)
        try:
            if mode == 'product':
                argv = [sys.executable, '-m', 'elite_access._product_worker', str(session / 'config.json')]
            else:
                argv = [sys.executable, str(project / 'research.py'), '_worker', str(session / 'config.json')]
            child_env = dict(os.environ)
            src_dir = str((project / 'src').resolve())
            existing_pp = child_env.get('PYTHONPATH', '')
            if src_dir not in existing_pp.split(os.pathsep):
                child_env['PYTHONPATH'] = f'{src_dir}{os.pathsep}{existing_pp}' if existing_pp else src_dir
            child = subprocess.Popen(argv,
                                     cwd=str(project), env=child_env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                     creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        finally:
            log.close()
        runner = process_identity(child.pid)
        if runner:
            atomic_json(session / 'launch.json', {
                'schema': 1, 'session_id': session_id, 'project': str(project.resolve()),
                'launch_token': config['launch_token'], 'runner': runner,
                'parent': process_identity(os.getpid()), 'argv': argv, 'launched_at': now(),
                'config_sha256': sha256(session / 'config.json'),
            })
        # The worker owns the active state; do not replace a newer worker's state.
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            state = read_state(project)
            if state.get('session_id') == session_id:
                return state
            if child.poll() is not None:
                raise RuntimeError(f'연구 실행기가 시작되지 않았습니다: {session / "worker.log"}')
            time.sleep(0.1)
        raise RuntimeError(f'실행기 시작 확인 시간 초과: {session / "worker.log"}')


def _owned_worker_record(project: Path, state: dict) -> tuple[Path, dict]:
    session_id = state.get('session_id', '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', session_id):
        raise RuntimeError('복구할 세션 식별자를 확인하지 못했습니다.')
    sessions = (project / 'runtime' / 'sessions').resolve()
    session = (sessions / session_id).resolve()
    if session.parent != sessions or Path(state.get('session_directory', '')).resolve() != session:
        raise RuntimeError('복구할 세션 경로가 프로젝트 밖이거나 일치하지 않습니다.')
    config_path = session / 'config.json'
    try:
        config = read_json(config_path)
        launch = read_json(session / 'launch.json')
    except (OSError, ValueError) as error:
        raise RuntimeError('background 실행 소유 기록이 없어 강제 복구하지 않습니다.') from error
    token = config.get('launch_token')
    if (not config.get('background') or not isinstance(token, str) or not re.fullmatch(r'[a-f0-9]{32}', token)
            or token != launch.get('launch_token') or token != state.get('launch_token')
            or config.get('session_id') != session_id or launch.get('session_id') != session_id
            or Path(config.get('project', '')).resolve() != project
            or Path(launch.get('project', '')).resolve() != project
            or launch.get('schema') != 1 or launch.get('config_sha256') != sha256(config_path)
            or not same_identity(launch.get('runner'), state.get('runner'))):
        raise RuntimeError('실행 소유 기록과 현재 세션이 일치하지 않아 복구하지 않습니다.')
    argv = launch.get('argv', [])
    if (len(argv) != 4 or argv[2] != '_worker'
            or Path(argv[0]).resolve() != Path(state['runner']['path']).resolve()
            or Path(argv[1]).resolve() != (project / 'research.py').resolve()
            or Path(argv[3]).resolve() != config_path):
        raise RuntimeError('해당 프로젝트의 worker 실행 기록이 아닙니다.')
    return session, launch


def _saved_game_ownership(state: dict) -> bool:
    game, launch, proof = state.get('game'), state.get('launch'), state.get('game_provenance')
    if not state.get('game_owned') or not game or not launch or not proof:
        return False
    if (not proof.get('verified') or not proof.get('parent_link_verified')
            or proof.get('launch_id') != launch.get('id') or not same_identity(proof.get('game'), game)
            or not same_identity(proof.get('launcher'), launch.get('launcher'))
            or game['creation'] < launch['requested_filetime'] or launch.get('preexisting_games') != []
            or game['path'].casefold() != launch.get('executable', '').casefold()):
        return False
    child = game
    for parent in proof.get('ancestry', []):
        if parent.get('child_pid') != child['pid'] or parent['creation'] > child['creation']:
            return False
        if same_identity(parent, launch['launcher']):
            return True
        child = parent
    return False


def _pending_recovery_keys(state: dict) -> list[str]:
    pending = state.get('input_in_flight')
    if not pending:
        if state.get('held_keys'):
            raise RuntimeError('눌린 키의 소유 기록이 불완전하여 강제 복구하지 않습니다.')
        return []
    keys = pending.get('keys')
    held = state.get('held_keys', [])
    if (not same_identity(pending.get('target'), state.get('game'))
            or not isinstance(keys, list) or not 1 <= len(keys) <= 8
            or any(key not in KEYS for key in keys) or not isinstance(held, list)
            or any(key not in keys for key in held)):
        raise RuntimeError('입력 소유 기록을 확인하지 못하여 강제 복구하지 않습니다.')
    return list(held or keys)


def recover(project: Path, *, grace: float = 5, stale_after: float = 30, close_timeout: float = 10) -> dict:
    """Request stop, then recover only a stale, manifest-owned background worker.

    This boundary is available to the CLI. It never force-terminates a game and
    refuses a live worker whose heartbeat or exact command line is unverified.
    "recovered" describes resource cleanup, not the original game's normal exit.
    The worker's game_exit and errors remain historical evidence; a new read-only
    witness, when available, supplies recovery.game_observation separately.
    """
    if any(not math.isfinite(value) or not 0 <= value <= 60 for value in (grace, stale_after, close_timeout)):
        raise ValueError('복구 대기 시간은 유한한 0~60초 값이어야 합니다.')
    if stale_after < 5:
        raise ValueError('응답 없음 판정에는 최소 5초의 오래된 상태가 필요합니다.')
    project = project.resolve()
    runtime = project / 'runtime'
    with FileLease(runtime / 'start.lock'), FileLease(runtime / 'recovery.lock'):
        state = read_state(project)
        if state.get('mode') == 'product':
            raise RuntimeError('제품 보유 관리자는 research recover로 종료하지 않습니다. access stop 상태를 확인하십시오.')
        if not state.get('session_id'):
            return {'status': 'idle', 'worker_terminated': False}
        session, manifest = _owned_worker_record(project, state)
        session_id = state['session_id']
        runner = dict(state['runner'])
        atomic_json(session / 'stop.json', {'kind': 'stop', 'session_id': session_id, 'created_at': now(), 'recovery': True})
        deadline = time.monotonic() + grace
        while same_process(runner) and time.monotonic() < deadline:
            time.sleep(.05)
        state = read_state(project)
        if state.get('session_id') != session_id or not same_identity(state.get('runner'), runner):
            raise RuntimeError('복구 중 활성 세션이 변경되었습니다.')
        keys = _pending_recovery_keys(state)
        forced = False
        helpers = []
        if same_process(runner):
            stamp = datetime.fromisoformat(state.get('updated_at', ''))
            if stamp.tzinfo is None or (datetime.now(timezone.utc) - stamp).total_seconds() < stale_after:
                raise RuntimeError('실행기가 아직 응답하거나 종료 중입니다. 강제 종료하지 않았습니다.')
            if not worker_command_line_matches(runner, project, session / 'config.json'):
                raise RuntimeError('실행 중 프로세스의 worker 명령행을 확인하지 못했습니다.')
            for helper_name, relative in [('desktop-helper.exe', 'build/runner/desktop-helper.exe'),
                                          ('elite-native-collector.exe', 'native/build/elite-native-collector.exe')]:
                helper_path = (project / relative).resolve()
                for candidate in processes(helper_name):
                    if Path(candidate['path']).resolve() == helper_path and any(
                            same_identity(parent, runner) for parent in process_ancestry(candidate)):
                        helpers.append(candidate)
            # Recheck after the external command-line query; a worker may have
            # recovered while that read was in progress.
            latest = read_state(project)
            if latest.get('session_id') != session_id or not same_identity(latest.get('runner'), runner):
                raise RuntimeError('복구 대상 세션이 바뀌었습니다.')
            stamp = datetime.fromisoformat(latest.get('updated_at', ''))
            if stamp.tzinfo is None or (datetime.now(timezone.utc) - stamp).total_seconds() < stale_after:
                raise RuntimeError('실행기가 다시 응답하여 강제 종료하지 않았습니다.')
            state = latest
            keys = _pending_recovery_keys(state)
            # Stop the exact owned helper first so it cannot invoke UI later.
            for helper in helpers:
                terminate_verified(helper)
            forced = terminate_verified(runner)
        if same_process(runner):
            raise RuntimeError('실행기 종료가 확인되지 않아 복구 쓰기를 중단했습니다.')
        ui_recovery = {'complete': True, 'outcome': 'not_used'}
        if state.get('ui_event_job'):
            from .ui_events import recovery_status
            ui_recovery = recovery_status(state, session)
        with FileLease(runtime / 'coordinator.lock'):
            if keys:
                release = InputGuard(state['game'], threading.Event())
                release.held = keys
                release.release_all()
                state['input_in_flight'], state['held_keys'] = None, []
            # An interrupted Play may create the game after its worker died.
            if state.get('launch') and not state.get('game') and not state.get('unowned_game'):
                deadline = time.monotonic() + LATE_START_TIMEOUT
                while True:
                    executable = state['launch'].get('executable', '')
                    found = [item for item in processes('EliteDangerous64.exe') if item['path'].casefold() == executable.casefold()]
                    if found:
                        if len(found) == 1:
                            proof = game_launch_provenance(found[0], state['launch'], executable)
                            if proof['verified']:
                                state.update(game=found[0], game_owned=True, game_provenance=proof)
                            else:
                                state['unowned_game'] = found[0]
                        else:
                            state['unowned_games'] = found
                        break
                    if time.monotonic() >= deadline:
                        break
                    time.sleep(.1)
            game = state.get('game')
            cleanup_refused = bool(state.get('unowned_game') or state.get('unowned_games') or not ui_recovery['complete'])
            identity_found = bool(game and same_process(game))
            # An unsuccessful PID lookup is not an exit witness: it may also
            # mean access denied or a different process. Preserve that scope.
            game_observation = {
                'identity': game, 'status': 'not_observed' if game else 'not_recorded',
                'running': None, 'method': 'identity_lookup', 'handle_verified': False,
                'signaled': None, 'exit_code': None, 'identity_found': identity_found,
                'scope': 'recovery_after_worker_stopped', 'observed_at': now(),
            }
            remaining = identity_found  # Legacy lookup result when no witness exists.
            close_requested, witness_closed, game_cleanup_error = False, None, None
            witness = None
            if identity_found:
                try:
                    # Acquire before requesting normal close, then retain this
                    # exact process handle even if a later PID lookup fails.
                    witness = ProcessExitWitness(game)
                    game_observation.update(witness.probe(), observed_at=now())
                    if game_observation['status'] == 'running' and ui_recovery['complete']:
                        if _saved_game_ownership(state):
                            Desktop(project).call('close', game)
                            close_requested = True
                            deadline = time.monotonic() + close_timeout
                            game_observation.update(witness.probe(), observed_at=now())
                            while game_observation['status'] == 'running' and time.monotonic() < deadline:
                                time.sleep(.1)
                                game_observation.update(witness.probe(), observed_at=now())
                        elif state.get('game_owned'):
                            cleanup_refused = True
                except Exception as error:
                    game_cleanup_error = f'{type(error).__name__}: {error}'
                    game_observation.update(status='unknown', running=None,
                                            method='verified_handle_wait', signaled=None,
                                            exit_code=None, error=game_cleanup_error,
                                            observed_at=now())
                    cleanup_refused = True
                finally:
                    if witness is not None:
                        try:
                            witness.close()
                            witness_closed = True
                        except Exception as error:
                            witness_closed = False
                            game_cleanup_error = f'exit_witness_close_failed: {error}'
                            cleanup_refused = True
                remaining = game_observation['running']
                if game_observation['status'] == 'unknown':
                    cleanup_refused = True
            game_observation['normal_exit_verified'] = bool(
                game_observation['status'] == 'exited' and game_observation['handle_verified'] is True
                and game_observation['signaled'] is True and game_observation['exit_code'] == 0
                and (close_requested or state.get('close_requested') is True))
            result = {'status': 'needs_attention' if cleanup_refused or (remaining and state.get('game_owned')) else 'recovered',
                      'session_id': session_id, 'worker_terminated': forced, 'helpers_terminated': len(helpers),
                      'keys_released': len(keys), 'game_still_running': remaining,
                      'ui_event_recovery': ui_recovery,
                      'game_observation': game_observation, 'game_close_requested': close_requested,
                      'game_exit_witness_closed': witness_closed, 'game_cleanup_error': game_cleanup_error,
                      'game_cleanup_refused': cleanup_refused, 'recovered_at': now()}
            result['resource_cleanup_complete'] = result['status'] == 'recovered'
            previous_failure = state.get('phase') == 'failed' or any(state.get(key) for key in (
                'last_error', 'trace_error', 'cleanup_error', 'capture_cleanup_error', 'state_write_error',
                'exit_verification_error'))
            observed_failure = game_observation['status'] == 'exited' and game_observation['exit_code'] != 0
            state.update(running=False, phase='failed' if previous_failure or observed_failure or forced
                         or result['status'] == 'needs_attention' else 'closed',
                         game_still_running=remaining, recovery=result, updated_at=now())
            if forced and not state.get('last_error'):
                state['last_error'] = 'unresponsive_worker_recovered'
            atomic_json(session / 'recovery.json', result)
            atomic_json(session / 'state.json', state)
            atomic_json(runtime / 'active.json', state)
            return result


def run_worker(config: dict):
    if config.get('mode') == 'product':
        from .runtime import run_product_worker
        return run_product_worker(config)
    if config.get('mode', 'research') != 'research':
        raise ValueError('지원하지 않는 실행 모드입니다.')
    project = Path(config['project'])
    session_id = config['session_id']
    session = project / 'runtime' / 'sessions' / session_id
    active_path = project / 'runtime' / 'active.json'
    stop = threading.Event()
    state = {'mode': 'research', 'session_id': session_id, 'session_directory': str(session), 'runner': process_identity(os.getpid()),
             'phase': 'preflight', 'started_at': now(), 'game': None, 'game_owned': False, 'last_error': None,
             'nvda': 'not_requested', 'events': 0, 'speech_requests': 0, 'menu_semantics': 'unknown',
             'launch_token': config.get('launch_token'), 'input_in_flight': None, 'held_keys': []}
    store = None
    guard = None
    transport = None
    feedback = None
    engine = None
    jobs = None
    exit_witness = None
    owned_game_handle = None
    install = None
    signature = None
    launch_wait_finished = False
    desktop = Desktop(project)
    watcher_done = threading.Event()

    def stop_watcher():
        while not watcher_done.wait(.02):
            try:
                marker = session / 'stop.json'
                if marker.is_file():
                    command = read_json(marker)
                    if acknowledge_research_stop(session, session_id, command, stop):
                        return
            except (OSError, ValueError):
                continue

    watcher = threading.Thread(target=stop_watcher, daemon=True)

    def publish(phase: str | None = None, *, required: bool = True):
        if phase:
            state['phase'] = phase
        if state['phase'] in {'failed', 'stopping', 'closed'}:
            stop.set()
        state['accepting_commands'] = (state['phase'] == 'observing' and not stop.is_set()
                                       and not state.get('close_requested'))
        state['updated_at'] = now()
        if feedback is not None:
            feedback.publish(state)
        first_error = None
        # Write both locations even if a reader denies replacement of one.
        # Terminal cleanup must continue after a persistent storage failure.
        for path in (active_path, session / 'state.json'):
            try:
                atomic_json(path, state)
            except OSError as error:
                if first_error is None:
                    first_error = error
                state['state_write_error'] = str(error)
        if first_error is not None and required:
            raise first_error

    def record(source, kind, payload, observed_at=None):
        event = store.append(source, kind, payload, observed_at=observed_at)
        state['events'] += 1
        return event

    def watch_game_exit(game):
        nonlocal exit_witness, owned_game_handle
        if exit_witness is None:
            exit_witness = ProcessExitWitness(game)
        if state.get('game_owned') and owned_game_handle is None:
            owned_game_handle = OwnedProcessHandle.acquire(game, launch=state['launch'], provenance=state['game_provenance'])
            state['owned_game_handle_retained'] = True

    def game_exit_state():
        if exit_witness is None:
            result = {'identity': state.get('game'), 'status': 'unknown', 'running': None,
                      'method': 'verified_handle_wait', 'handle_verified': False, 'signaled': None,
                      'exit_code': None, 'error': 'exit_witness_unavailable'}
        else:
            result = exit_witness.probe()
        classification = research_exit_classification(result, state.get('game'))
        if classification == 'unknown':
            result = {**result, 'status': 'unknown', 'running': None,
                      'error': result.get('error', 'retained_exit_witness_unverified'), 'reported_status': result.get('status')}
        state['game_exit_classification'] = classification
        state['game_exit'] = result
        state['game_still_running'] = result['running']
        return result

    def deliver(messages):
        for message in sorted(messages, key=lambda value: value.priority, reverse=True):
            record('system', 'speech_prepared', asdict(message))
            if transport and not stop.is_set() and controller.message_is_current(message):
                try:
                    speech_result = transport.speak(message.text)
                    braille_result = (transport.braille(message.text)
                                      if not stop.is_set() and controller.message_is_current(message) else None)
                    state['speech_requests'] += 1
                    record('system', 'nvda_delivery', {'key': message.key, 'speech_result': speech_result, 'braille_result': braille_result, 'user_heard': None})
                except Exception as error:
                    state['nvda'] = 'delivery_failed'
                    record('system', 'nvda_error', {'error': str(error)})

    def press_guarded(key, modifiers, seconds):
        keys = [*modifiers, key]
        if len(keys) > 8 or any(item not in KEYS for item in keys):
            raise ValueError('확인되지 않은 키 조합입니다.')
        if stop.is_set():
            raise RuntimeError('중지된 세션에는 추가 입력을 보내지 않습니다.')
        # Persist the possible down-keys before sending any. Recovery can send
        # only key-up events for this exact owned target after a worker crash.
        state['input_in_flight'] = {'target': state['game'], 'keys': keys, 'started_at': now()}
        publish()
        try:
            guard.press(key, list(modifiers), seconds)
        finally:
            state['held_keys'] = list(guard.held)
            if not guard.held:
                state['input_in_flight'] = None
            publish()

    def collect_native(result):
        records, diagnostics = result
        for item in records:
            # Raw candidates remain research data. Never pass these records to
            # AccessibilityEngine or AssistiveController.
            record('native', item['kind'], item['payload'], observed_at=item['observed_at'])
        for diagnostic in diagnostics:
            record('system', 'capture_diagnostic', diagnostic)

    def wait_for_launched_game(*, cleanup: bool = False):
        nonlocal launch_wait_finished
        deadline = time.monotonic() + LAUNCH_TIMEOUT
        stop_deadline = None
        last_heartbeat = 0
        while True:
            tick = time.monotonic()
            if stop.is_set() and stop_deadline is None:
                stop_deadline = tick + LATE_START_TIMEOUT
                publish('waiting_for_stopped_launch', required=not cleanup)
            found = [p for p in processes('EliteDangerous64.exe')
                     if p['path'].casefold() == install['executable'].casefold()]
            if found:
                launch_wait_finished = True
                if len(found) != 1:
                    state['unowned_games'] = found
                    raise RuntimeError('게임 프로세스가 여러 개 나타나 소유 대상을 확인하지 못했습니다.')
                game = found[0]
                provenance = game_launch_provenance(game, state['launch'], install['executable'])
                if not provenance['verified']:
                    state['unowned_game'] = game
                    state['game_provenance'] = provenance
                    raise RuntimeError('새 게임과 요청한 런처의 소유 관계를 확인하지 못했습니다.')
                state['game'], state['game_owned'], state['game_provenance'] = game, True, provenance
                watch_game_exit(game)
                publish(required=not cleanup)
                return game
            if tick >= min(deadline, stop_deadline if stop_deadline is not None else deadline):
                launch_wait_finished = True
                if stop.is_set():
                    state['late_start_observation_complete'] = True
                    state['late_start_limit_seconds'] = LATE_START_TIMEOUT
                    record('system', 'stopped_launch_not_observed', {'wait_seconds': LATE_START_TIMEOUT})
                    return None
                raise RuntimeError('게임 시작을 확인하지 못했습니다. 로그인·런처 상태를 확인하십시오.')
            if tick - last_heartbeat >= 1:
                publish(required=not cleanup)
                last_heartbeat = tick
            # Event.wait returns immediately once stopped; a real bounded sleep
            # avoids a busy loop while waiting only to reclaim a delayed launch.
            if stop.is_set():
                time.sleep(.1)
            else:
                stop.wait(.1)

    with FileLease(project / 'runtime' / 'coordinator.lock'):
        watcher.start()
        try:
            publish()
            if config.get('duration') is not None and (not math.isfinite(config['duration']) or config['duration'] <= 0):
                raise ValueError('duration은 유한한 양수여야 합니다.')
            install = discover_install(config.get('install_root'))
            state['build_id'] = install['build_id']
            signature = verify_executable(Path(install['executable']), install['build_id'])
            state['executable_signature'] = signature
            if install['present_additions']:
                raise RuntimeError('설치 폴더에 기존 추가 DLL이 있습니다. 초기화 완료를 확인해야 합니다.')
            bindings = read_bindings(install_root=Path(install['install_root']))
            atomic_json(session / 'environment.json', {'install': install, 'bindings': bindings, 'journal_directory': str(journal_directory())})
            store = TraceStore(session, install['build_id'], session_id)
            state['trace_path'] = str(store.path)
            engine = AccessibilityEngine(live=True, expected_build_id=install['build_id'], expected_session_id=session_id)
            controller = AssistiveController(engine)
            hotkey_commands = queue.SimpleQueue()
            tailer = JournalTailer(journal_directory())
            status_reader = StatusReader(journal_directory() / 'Status.json')
            for source, reader in [('journal', tailer), ('status', status_reader)]:
                engine.bind_official_reader(source, reader.reader_run_id)
            record('system', 'preflight', {'install': install, 'bindings_confirmed': bindings['confirmed'],
                   'official_receipt_contract': OFFICIAL_RECEIPT_CONTRACT})
            nvda_transport_cls = globals().get('NvdaTransport')
            if nvda_transport_cls is None:
                from .nvda import NvdaTransport as nvda_transport_cls
            transport = nvda_transport_cls(config.get('nvda_dll'))
            state['nvda'] = 'available' if transport.available() else 'unavailable'
            if state['nvda'] != 'available':
                transport = None
            feedback = RunnerFeedback(transport, lambda payload: record('system', 'runner_notice', payload))
            with StopHotkey(stop, hotkey_commands):
                if stop.is_set():
                    publish('closed')
                    return
                found = [p for p in processes('EliteDangerous64.exe') if p['path'].casefold() == install['executable'].casefold()]
                if config.get('observe_existing'):
                    if len(found) != 1:
                        raise RuntimeError('관찰할 실행 중 게임이 하나여야 합니다.')
                    game = found[0]
                    state['game'] = game
                    watch_game_exit(game)
                    publish()
                else:
                    if processes('EliteDangerous64.exe'):
                        raise RuntimeError('기존 게임 프로세스가 있어 새 실행을 중단했습니다.')
                    publish('launching')
                    try:
                        launcher = desktop.launcher(install['launcher'], stop=stop)
                    except DesktopCancelled:
                        if not stop.is_set():
                            raise
                        return  # The existing finally block owns normal cleanup.
                    if stop.is_set():
                        publish('closed')
                        return
                    verify_executable(Path(install['executable']), install['build_id'], signature)
                    if stop.is_set():
                        publish('closed')
                        return
                    before_games = processes('EliteDangerous64.exe')
                    if before_games:
                        raise RuntimeError('Play 직전에 기존 게임이 나타나 실행하지 않았습니다.')
                    state['launch'] = {'id': uuid.uuid4().hex, 'launcher': launcher,
                                       'requested_at': now(), 'requested_filetime': current_filetime(),
                                       'preexisting_games': before_games, 'executable': install['executable']}
                    publish('launching')
                    # An exception/stop after this point may still leave a game
                    # starting. The finally block also observes this launch.
                    response = desktop.call('play', launcher)
                    record('system', 'launcher_observation', {
                        'uia_verified': (response.get('kind') == 'launcher'
                                         and response.get('button', '').casefold() == 'play'
                                         and response.get('enabled') is True
                                         and response.get('product') == 'Elite Dangerous: Horizons (FORC-FDEV-DO-38-IN-40)'),
                        'identity': launcher, 'observation': response,
                    })
                    record('input', 'launcher_play_requested', {'launch': state['launch'], 'response': response})
                    publish('waiting_for_game')
                    game = wait_for_launched_game()
                    if game is None:
                        publish('closed')
                        return
                state['game'] = game
                verify_executable(Path(install['executable']), install['build_id'], signature)
                guard = InputGuard(game, stop)
                jobs = NativeJobs(project, session, game, install['build_id'])
                progress = ResearchProgress(project, install['build_id'], game, transport, current_session_id=session_id)
                record('system', 'game_identified', {'identity': game, 'owned': state['game_owned']})
                publish('observing')
                commands = session / 'commands'
                commands.mkdir(exist_ok=True)
                receipts = session / 'receipts'
                receipts.mkdir(exist_ok=True)
                handled = set()
                began = time.monotonic()
                last_publish = 0.0
                while not stop.is_set():
                    observed_exit = game_exit_state()
                    if observed_exit['status'] != 'running':
                        engine.end_session()
                        if observed_exit['status'] == 'unknown':
                            raise RuntimeError('game_exit_unknown: ' + observed_exit.get('error', 'unavailable'))
                        expected = state.get('close_requested', False)
                        record('system', 'game_exited', {'expected': expected})
                        if state['game_exit_classification'] != 'normal':
                            raise RuntimeError('game_exited')
                        break
                    while not stop.is_set() and not hotkey_commands.empty():
                        deliver(controller.handle_command(hotkey_commands.get()))
                    if config.get('duration') is not None and time.monotonic() - began >= config['duration']:
                        record('system', 'duration_reached', {})
                        break
                    if executable_signature(Path(install['executable'])) != signature:
                        raise RuntimeError('시험 중 게임 파일이 변경되었습니다.')
                    for source, reader in [('journal', tailer), ('status', status_reader)]:
                        if stop.is_set():
                            break
                        samples = reader.poll_samples()
                        batch = ordered_official_batch(samples, reader.drain_diagnostics(), source=source,
                                                        reader_run_id=reader.reader_run_id)
                        official_messages = []
                        for kind, item in batch:
                            if stop.is_set():
                                break
                            if kind == 'diagnostic':
                                record('system', 'reader_diagnostic', {'source': source, **item})
                                if official_diagnostic_breaks_continuity(source, item.get('code')):
                                    engine.invalidate_official_source(source, item['code'])
                                continue
                            event = append_official_sample(record, item, source=source,
                                                           reader_run_id=reader.reader_run_id)
                            official_messages.extend(controller.consume_official(event, item))
                        if official_messages:
                            deliver(official_messages)
                    collect_native(jobs.poll())
                    for file in sorted(commands.glob('*.json')):
                        if stop.is_set():
                            break
                        if file.name in handled:
                            continue
                        handled.add(file.name)
                        command = read_json(file)
                        receipt = {'id': command.get('id'), 'processed_at': now(), 'success': False}
                        try:
                            if command.get('mode', 'research') != 'research':
                                raise RuntimeError('제품 명령은 연구 실행기에서 처리하지 않습니다.')
                            if command.get('session_id') != session_id:
                                raise RuntimeError('다른 세션의 명령입니다.')
                            created = datetime.fromisoformat(command['created_at'])
                            age = (datetime.now(timezone.utc) - created).total_seconds()
                            if not 0 <= age <= 10:
                                raise RuntimeError('오래되었거나 미래 시각인 입력 요청입니다.')
                            kind = command['kind']
                            if kind == 'stop':
                                stop.set()
                            elif kind == 'focus':
                                if stop.is_set():
                                    raise RuntimeError('중지된 세션에는 추가 입력을 보내지 않습니다.')
                                record('input', 'focus_requested', desktop.call('focus', game))
                            elif kind == 'key':
                                if not command.get('evidence'):
                                    raise RuntimeError('연구 입력에는 관찰 근거가 필요합니다.')
                                record('input', 'key_requested', command)
                                press_guarded(command['key'], command.get('modifiers', []), float(command.get('seconds', .08)))
                                record('input', 'key_delivered', {'command_id': command['id'], 'game_response_verified': False})
                            elif kind == 'binding':
                                if not command.get('evidence'):
                                    raise RuntimeError('연구 입력에는 관찰 근거가 필요합니다.')
                                if not bindings_unchanged(bindings):
                                    raise RuntimeError('실행 중 키 설정이 변경되었습니다.')
                                context = command.get('context', 'general')
                                entries = bindings.get('actions_by_context', {}).get(context, {}).get(command['action'], [])
                                if not bindings['confirmed'] or not entries:
                                    raise RuntimeError('활성 키 설정을 확인하지 못했습니다.')
                                choice = next((entry for entry in entries if entry.get('binding_slot') == 'primary'), entries[0])
                                key, modifiers = choice['key'], choice['modifiers']
                                record('input', 'binding_requested', command)
                                press_guarded(key, list(modifiers), float(command.get('seconds', .08)))
                            elif kind == 'observation':
                                observation = development_observation(
                                    command, project, store.query(source='input', kind='key_delivered', limit=10000))
                                receipt['observation_seq'] = record('visual', 'development_observation', observation)['seq']
                                state['last_development_screen'] = command['screen']
                            elif kind == 'announce':
                                deliver(controller.handle_command(command['command']))
                            elif kind == 'capture':
                                if stop.is_set():
                                    raise RuntimeError('중지된 세션에는 새 수집 작업을 시작하지 않습니다.')
                                receipt['capture'] = jobs.start(command['request'])
                                state['capture_job'] = receipt['capture']
                                record('system', 'capture_started', receipt['capture'])
                            elif kind == 'ui-event':
                                from .ui_events import GAME_SHA256, UiEventOperation, read_operation_records
                                if stop.is_set() or not state['game_owned'] or owned_game_handle is None:
                                    raise RuntimeError('게임 실행 소유권과 복구 핸들이 확인된 세션에서만 UI 관측을 시작합니다.')
                                if install['build_id'] != GAME_SHA256:
                                    raise RuntimeError('UI 관측이 검증된 게임 빌드와 다릅니다.')
                                guard.release_all()
                                if guard.held:
                                    raise RuntimeError('입력 키가 해제되지 않아 UI 관측을 시작하지 않습니다.')
                                # A debugger is never handed to NativeJobs or
                                # its ordinary forced-collector cleanup path.
                                collect_native(jobs.close())
                                def publish_ui_job(metadata):
                                    state['ui_event_job'] = metadata
                                    if metadata.get('recovery_pending'):
                                        state['last_error'] = 'ui_event_recovery_pending:' + metadata['recovery_pending']
                                        publish('failed', required=False)
                                        return
                                    publish('observing_ui_event')
                                    record('system', 'ui_event_started', metadata)
                                operation = UiEventOperation(project, session, owned_game_handle, publish=publish_ui_job)
                                result = operation.run(command['request'], stop)
                                state['ui_event_result'] = result
                                receipt['ui_event'] = result
                                record('system', 'ui_event_completed', result)
                                if result.get('job'):
                                    try:
                                        for item in read_operation_records(Path(result['job']) / 'native.jsonl',
                                                                           state['ui_event_job']):
                                            record('native', item['kind'], item['payload'], item.get('observed_at'))
                                    except (OSError, ValueError) as error:
                                        record('system', 'ui_event_record_error', {'error': str(error)})
                                if (result['outcome'] not in ('not_started', 'not_attached', 'restored_target_alive')
                                        or result.get('completion_verified') is not True):
                                    stop.set()
                                    state['last_error'] = 'ui_event_recovery: ' + result['outcome']
                                    publish('failed')
                                    raise RuntimeError(state['last_error'])
                                jobs = NativeJobs(project, session, game, install['build_id'])
                                publish('stopping' if stop.is_set() else 'observing')
                            elif kind == 'progress':
                                receipt['progress'] = progress.announce(command['milestone'], command['evidence'], command.get('scope', 'common_ui'))
                                record('system', 'research_progress', receipt['progress'])
                            elif kind == 'close':
                                if not state['game_owned']:
                                    raise RuntimeError('관찰만 하는 기존 프로세스는 종료하지 않습니다.')
                                state['close_requested'] = True
                                stop.set()
                                engine.end_session()
                                publish('stopping')
                                record('input', 'close_requested', desktop.call('close', game))
                                if game_exit_state()['status'] == 'exited':
                                    record('system', 'game_exited', {'expected': True})
                            else:
                                raise RuntimeError('지원하지 않는 연구 명령입니다.')
                            receipt['success'] = True
                        except Exception as error:
                            receipt['error'] = str(error)
                            record('system', 'command_rejected', receipt)
                        atomic_json(receipts / file.name, receipt, replace_existing=False)
                    if time.monotonic() - last_publish > 1:
                        state['status_available'] = engine.status_snapshot() is not None
                        publish()
                        last_publish = time.monotonic()
                    stop.wait(.05)
                publish('stopping')
                guard.release_all()
        except Exception as error:
            stop.set()
            if engine is not None:
                engine.end_session()
            state['last_error'] = str(error)
            if store:
                try:
                    record('system', 'worker_error', {'error': str(error)})
                except Exception as trace_error:
                    state['trace_error'] = str(trace_error)
            publish('failed', required=False)
        finally:
            failed_before_cleanup = state['phase'] == 'failed'
            stop.set()
            if engine is not None:
                engine.end_session()
            watcher_done.set()
            if guard:
                for _ in range(3):
                    try:
                        guard.release_all()
                        break
                    except OSError as error:
                        state['last_error'] = 'key_release_failed: ' + str(error)
                        time.sleep(.01)
                if guard.held:
                    state['phase'] = 'failed'
                    publish(required=False)
                state['held_keys'] = list(guard.held)
                if not guard.held:
                    state['input_in_flight'] = None
            watcher.join(1)
            if jobs:
                try:
                    collect_native(jobs.close())
                except Exception as error:
                    state['capture_cleanup_error'] = str(error)
                    state['phase'] = 'failed'
            if state.get('launch') and not state.get('game') and not launch_wait_finished:
                try:
                    wait_for_launched_game(cleanup=True)
                except Exception as error:
                    state['cleanup_error'] = str(error)
                    state['phase'] = 'failed'
            if state.get('game') and exit_witness is None:
                try:
                    watch_game_exit(state['game'])
                except Exception as error:
                    state['last_error'] = 'exit_witness_unavailable: ' + str(error)
                    state['phase'] = 'failed'
            if state.get('game_owned') and state.get('game'):
                try:
                    observed_exit = game_exit_state()
                    if observed_exit['status'] == 'running':
                        state['close_requested'] = True
                        response = desktop.call('close', state['game'])
                        if store:
                            record('input', 'cleanup_close_requested', response)
                        deadline = time.monotonic() + CLOSE_TIMEOUT
                        while observed_exit['status'] == 'running' and time.monotonic() < deadline:
                            time.sleep(.1)
                            observed_exit = game_exit_state()
                    if state['game_exit_classification'] != 'normal':
                        state['exit_verification_error'] = 'normal_exit_not_confirmed: ' + observed_exit['status']
                        state['last_error'] = state.get('last_error') or state['exit_verification_error']
                        state['phase'] = 'failed'
                    publish(required=False)
                except Exception as error:
                    state['last_error'] = 'cleanup_failed: ' + str(error)
                    state['phase'] = 'failed'
                    publish(required=False)
            if install and signature:
                try:
                    verify_executable(Path(install['executable']), install['build_id'], signature)
                    state['final_build_verified'] = True
                except Exception as error:
                    state['final_build_verified'] = False
                    state['last_error'] = str(error)
                    state['phase'] = 'failed'
            state['phase'] = 'failed' if failed_before_cleanup or state['phase'] == 'failed' else 'closed'
            if state.get('game'):
                observed_exit = game_exit_state()
                if observed_exit['status'] == 'unknown':
                    state['phase'] = 'failed'
                    state['exit_verification_error'] = 'game_exit_unknown: ' + observed_exit.get('error', 'unavailable')
                    state['last_error'] = state.get('last_error') or state['exit_verification_error']
                elif state.get('game_owned') and state['game_exit_classification'] != 'normal':
                    state['phase'] = 'failed'
                    state['last_error'] = state.get('last_error') or 'normal_exit_not_confirmed'
            if exit_witness is not None:
                try:
                    exit_witness.close()
                    state['exit_witness_closed'] = True
                except Exception as error:
                    state['exit_witness_closed'] = False
                    state['phase'] = 'failed'
                    state['last_error'] = 'exit_witness_close_failed: ' + str(error)
            if owned_game_handle is not None:
                try:
                    owned_game_handle.close()
                    state['owned_game_handle_retained'] = False
                    state['owned_game_handle_closed'] = True
                except Exception as error:
                    state['owned_game_handle_closed'] = False
                    state['phase'] = 'failed'
                    state['last_error'] = state.get('last_error') or 'owned_game_handle_close_failed: ' + str(error)
            if store:
                try:
                    if state.get('game_exit', {}).get('status') == 'exited':
                        record('system', 'process_exit_verified', {
                            **state['game_exit'], 'expected': bool(state.get('close_requested')),
                            'normal_exit_verified': state.get('game_exit_classification') == 'normal',
                        })
                    if install and state.get('final_build_verified'):
                        product = Path(install.get('product_root', Path(install['executable']).parent))
                        additions = [name for name in ('d3d11.dll', 'd3d11_system.dll') if (product / name).exists()]
                        ui_result = state.get('ui_event_result')
                        ui_restored = (not state.get('ui_event_job') or bool(ui_result and
                            (ui_result.get('restoration_verified') is True or ui_result.get('no_attach_verified') is True)))
                        restored = (ui_restored and not additions and not state.get('capture_cleanup_error') and not state.get('held_keys')
                                    and (exit_witness is None or state.get('exit_witness_closed') is True)
                                    and (owned_game_handle is None or state.get('owned_game_handle_closed') is True))
                        state['instrumentation_restored'] = restored
                        record('system', 'instrumentation_restored', {
                            'verified': restored, 'mode': 'bounded_ui_debugger' if state.get('ui_event_job') else 'read_only_no_deployment',
                            'scope': 'worker_owned_collectors_and_known_project_additions',
                            'deployed_binaries': [], 'unexpected_additions': additions,
                            'executable_sha256': install['build_id'], 'final_build_verified': True,
                            'ui_event_restoration_verified': ui_restored,
                        })
                        if not restored:
                            state['phase'] = 'failed'
                            state['last_error'] = state.get('last_error') or 'instrumentation_restoration_unconfirmed'
                except Exception as error:
                    state['trace_error'] = str(error)
                    state['phase'] = 'failed'
            try:
                publish(required=False)
            finally:
                if store:
                    try:
                        store.close()
                    except Exception as error:
                        state['trace_close_error'] = str(error)
                        state['trace_error'] = state.get('trace_error') or 'trace_close_failed: ' + str(error)
                        state['phase'] = 'failed'
                        state['last_error'] = state.get('last_error') or 'trace_close_failed: ' + str(error)
                        # A failed/closed trace cannot accept a feedback event;
                        # persist terminal failure without trying to append one.
                        feedback = None
                        publish(required=False)
