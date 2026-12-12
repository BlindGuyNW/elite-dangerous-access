"""Real two-supervisor tests using only explicitly created fixture children.

This file never discovers a game, opens an external process by PID, sends game
input, or uses NVDA. Thread suspension is limited to verified helper/guardian
children created by the operation under test. Test-owned emergency cleanup is
recorded as a test failure, never counted as successful product recovery.
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes as W
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from elite_access import ui_events as ui
from elite_access.process_control import OwnedProcessHandle, same_identity

BINARY = ROOT / ui.HELPER_RELATIVE
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
K = ctypes.WinDLL('kernel32', use_last_error=True) if os.name == 'nt' else None


class ThreadEntry(ctypes.Structure):
    _fields_ = [('dwSize', W.DWORD), ('cntUsage', W.DWORD), ('th32ThreadID', W.DWORD),
                ('th32OwnerProcessID', W.DWORD), ('tpBasePri', W.LONG),
                ('tpDeltaPri', W.LONG), ('dwFlags', W.DWORD)]


if K is not None:
    for name, args, result in (
        ('GetCurrentProcess', [], W.HANDLE),
        ('DuplicateHandle', [W.HANDLE, W.HANDLE, W.HANDLE, ctypes.POINTER(W.HANDLE),
                             W.DWORD, W.BOOL, W.DWORD], W.BOOL),
        ('CreateToolhelp32Snapshot', [W.DWORD, W.DWORD], W.HANDLE),
        ('Thread32First', [W.HANDLE, ctypes.POINTER(ThreadEntry)], W.BOOL),
        ('Thread32Next', [W.HANDLE, ctypes.POINTER(ThreadEntry)], W.BOOL),
        ('OpenThread', [W.DWORD, W.BOOL, W.DWORD], W.HANDLE),
        ('GetProcessIdOfThread', [W.HANDLE], W.DWORD),
        ('SuspendThread', [W.HANDLE], W.DWORD),
        ('CreateEventW', [ctypes.c_void_p, W.BOOL, W.BOOL, W.LPCWSTR], W.HANDLE),
        ('WaitForSingleObject', [W.HANDLE, W.DWORD], W.DWORD),
        ('CheckRemoteDebuggerPresent', [W.HANDLE, ctypes.POINTER(W.BOOL)], W.BOOL),
        ('CloseHandle', [W.HANDLE], W.BOOL),
    ):
        fn = getattr(K, name)
        fn.argtypes, fn.restype = args, result


class ParentTransfer:
    """Fixture-only right to duplicate handles into the current test process."""
    def __init__(self):
        current, handle = K.GetCurrentProcess(), W.HANDLE()
        assert K.DuplicateHandle(current, current, current, ctypes.byref(handle), 0x40, True, 0)
        self.handle = handle.value

    def close(self):
        if self.handle is not None:
            assert K.CloseHandle(self.handle)
            self.handle = None


def export_test_child(cap, parent_handle):
    """Retain backup recovery authority in this fixture harness, not by PID."""
    assert cap.matches() and cap.status() == 'running'
    handle = W.HANDLE()
    assert K.DuplicateHandle(K.GetCurrentProcess(), cap.handle, parent_handle,
                             ctypes.byref(handle), 0x100401, False, 0)
    return handle.value


def frozen_child(cap):
    """Inject a hang only into one exact, already-held operation child."""
    assert cap.matches() and cap.status() == 'running'
    identity = cap.identity
    assert Path(identity['path']).resolve() in (BINARY.resolve(), Path(sys.executable).resolve())
    assert identity['pid'] != os.getpid()
    snap = K.CreateToolhelp32Snapshot(4, 0)
    assert snap not in (None, ctypes.c_void_p(-1).value)
    handles = []
    tids = []
    try:
        entry = ThreadEntry()
        entry.dwSize = ctypes.sizeof(entry)
        present = K.Thread32First(snap, ctypes.byref(entry))
        while present:
            if entry.th32OwnerProcessID == identity['pid']:
                h = K.OpenThread(0x100000 | 0x800 | 2, False, entry.th32ThreadID)
                assert h and K.GetProcessIdOfThread(h) == identity['pid']
                handles.append(h)
                tids.append(entry.th32ThreadID)
            present = K.Thread32Next(snap, ctypes.byref(entry))
        assert 1 <= len(handles) <= 16 and cap.matches()
        for h in handles:
            assert K.SuspendThread(h) != 0xffffffff
        return {'identity': identity, 'thread_ids': tids, 'injected': 'thread_suspend'}
    finally:
        for h in handles:
            K.CloseHandle(h)
        K.CloseHandle(snap)


def end_child(cap):
    request = cap.request_termination()
    assert request.get('request_accepted') or request.get('signaled'), request
    result = cap.wait_exit(timeout=3)
    assert result.get('signaled') is True, result
    return {'request': request, 'exit': result}


class Fixture:
    def __init__(self, expected_hash):
        assert BINARY.resolve() == (ROOT / ui.HELPER_RELATIVE).resolve()
        assert re.fullmatch('[0-9a-f]{64}', expected_hash)
        assert ui.digest(BINARY) == expected_hash, 'fixture_binary_hash_changed'
        self.child = subprocess.Popen([str(BINARY), '--fixture'], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, encoding='utf-8', creationflags=NO_WINDOW)
        self.cap = OwnedProcessHandle.from_child(self.child, termination=True, read_memory=True)
        self.queue = queue.Queue()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.ready = self.receive()['payload']
        expected = {'pid': self.ready['pid'], 'creation': int(self.ready['creation_filetime']),
                    'path': self.ready['path'].removeprefix('\\\\?\\')}
        assert same_identity(expected, self.cap.identity), (expected, self.cap.identity)
        assert self.cap.matches() and self.cap.status() == 'running'
        self.spec = {'path': str(BINARY), 'hash': expected_hash, 'nonce': self.ready['nonce'],
                     'arguments': ['--expected-holder', self.ready['holder'],
                                   '--expected-movie', self.ready['movie'],
                                   '--target-rva', self.ready['target_rva'],
                                   '--expected-code', self.ready['code_hex'],
                                   '--max-ms', '2000', '--max-hits', '8']}

    def _read(self):
        try:
            for line in self.child.stdout:
                self.queue.put(json.loads(line))
        except BaseException as error:
            self.queue.put(error)
        finally:
            self.queue.put(None)

    def receive(self, timeout=5):
        row = self.queue.get(timeout=timeout)
        if isinstance(row, BaseException):
            raise row
        assert row is not None, 'fixture_ended_before_response'
        return row

    def send(self, command):
        self.child.stdin.write(command + '\n')
        self.child.stdin.flush()
        return self.receive()['payload']

    def close(self):
        try:
            if self.cap.status() == 'running':
                try:
                    self.child.stdin.write('quit\n')
                    self.child.stdin.flush()
                    self.child.wait(timeout=6)
                except (OSError, subprocess.TimeoutExpired):
                    end_child(self.cap)
            self.child.wait(timeout=3)
        finally:
            self.cap.close()
            self.reader.join(timeout=2)
            for stream in (self.child.stdin, self.child.stdout, self.child.stderr):
                try:
                    stream.close()
                except OSError:
                    pass


def same_register_state(before, after):
    """CPU reserved bits are ignored; programmed DR and suspend state are not."""
    assert after['debugger_present'] is False, after
    old = {t['thread_id']: t for t in before['threads']}
    new = {t['thread_id']: t for t in after['threads']}
    assert old.keys() == new.keys(), (old, new)
    for tid, a in old.items():
        b = new[tid]
        assert a['suspend_count_before'] == b['suspend_count_before'], (a, b)
        assert all(a['registers'][key] == b['registers'][key] for key in ('dr0', 'dr1', 'dr2', 'dr3'))
        assert int(a['registers']['dr7'], 16) & ~0x400 == int(b['registers']['dr7'], 16) & ~0x400
        assert int(a['registers']['dr6'], 16) & 0xe00f == int(b['registers']['dr6'], 16) & 0xe00f
        assert int(b['eflags'], 16) & 0x100 == 0


def read_optional(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def wait_file(path, *, timeout=20, child=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = read_optional(path)
        if value is not None:
            return value
        if child is not None and child.poll() is not None:
            raise AssertionError(f'child_exited_before_file:{path}:{child.returncode}')
        time.sleep(.02)
    raise AssertionError(f'bounded_file_wait_expired:{path}')


def rescue_operation(op, stop):
    """Test containment only; any call marks the measured operation as failed."""
    stop.set()
    if op.events:
        try:
            op.events.signal('cancel')
        except Exception:
            pass
    time.sleep(.2)
    request = op.target.request_termination()
    if not request.get('request_accepted') and not request.get('signaled'):
        raise AssertionError(('test_rescue_target_request_failed', request))
    for cap in (op.helper,):
        if cap and cap.handle is not None:
            end_child(cap)
    ended = op.target.wait_exit(timeout=3)
    assert ended.get('signaled'), ended
    if op.guardian and op.guardian.handle is not None:
        end_child(op.guardian)
    return {'target_request': request, 'target_exit': ended, 'test_rescue_used': True}


def run_bounded(op, request, stop, **kwargs):
    result = queue.Queue()
    def work():
        try:
            result.put(('result', op.run(request, stop, **kwargs)))
        except BaseException as error:
            result.put(('error', error))
    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(timeout=23)
    if worker.is_alive():
        rescue = rescue_operation(op, stop)
        worker.join(timeout=5)
        raise AssertionError(('operation_exceeded_23_seconds', rescue))
    kind, value = result.get_nowait()
    if kind == 'error':
        raise value
    return value


def operation_evidence(op):
    if not op.config:
        return {'helper_started': False}
    job = Path(op.config['job'])
    raw_path = Path(op.config['raw_path'])
    raw = raw_path.read_bytes() if raw_path.exists() else b''
    return {'config': {k: v for k, v in op.config.items() if k != 'handles'},
            'raw_sha256': hashlib.sha256(raw).hexdigest(), 'raw_bytes': len(raw),
            'records': ui.read_records(raw_path) if raw_path.exists() else [],
            'guardian_result': read_optional(job / 'guardian-result.json'),
            'helper_returncode': op.helper_child.poll() if op.helper_child else None,
            'guardian_returncode': op.guardian_child.poll() if op.guardian_child else None}


def failure_evidence(op):
    try:
        return operation_evidence(op)
    except Exception as error:
        raw = Path(op.config['raw_path']) if op.config else None
        return {'evidence_error': str(error),
                'raw_prefix': raw.read_bytes()[:ui.MAX_LOG_BYTES].decode('utf-8', errors='replace')
                if raw and raw.exists() else None}


def assert_operation_ended(op):
    for child in (op.helper_child, op.guardian_child):
        assert child is None or child.poll() is not None, 'supervision_child_still_running'
    for cap in (op.helper, op.guardian, op.owner):
        assert cap is None or cap.handle is None, 'operation_capability_not_closed'


def assert_not_attached(evidence):
    rows = evidence.get('records', [])
    forbidden = {'ui_probe_attached', 'ui_probe_thread_saved', 'ui_probe_thread_restored',
                 'ui_probe_armed', 'ui_probe_hit'}
    assert not any(row['kind'] in forbidden for row in rows), rows
    for row in rows:
        if row['kind'] in ('ui_probe_finished', 'ui_probe_rejected'):
            assert row['payload']['attach_attempted'] is False, row


def verify_saved_recovery(session, target, job=None):
    state = {'session_id': session.name, 'game': target}
    if job is not None:
        state['ui_event_job'] = json.loads((Path(job) / 'job.json').read_text(encoding='utf-8'))
    result = ui.recovery_status(state, session, timeout=0)
    assert result.get('complete') is True, result
    return {'complete': result['complete'], 'outcome': result['outcome'], 'report': result.get('report')}


DRAIN_FAILURE_CASES = {'drain_timeout_requires_target_containment',
                       'drain_event_requires_target_containment',
                       'final_restore_requires_target_containment'}


class RecoveryHoldObservation:
    """Observe the fixture-only nonce event without resuming its frozen threads."""
    def __init__(self, fixture, operation):
        self.fixture, self.operation = fixture, operation
        self.name = 'Local\\EliteUiProbe_' + fixture.spec['nonce'][:32] + '_recovery'
        ctypes.set_last_error(0)
        self.handle = K.CreateEventW(None, True, False, self.name)
        assert self.handle and ctypes.get_last_error() != 183, 'fixture_recovery_event_not_fresh'
        self.result = queue.Queue()
        self.thread = threading.Thread(target=self._observe, daemon=True)
        self.thread.start()

    def _observe(self):
        try:
            status = K.WaitForSingleObject(self.handle, 6000)
            assert status == 0, ('fixture_recovery_hold_not_observed', status)
            target = self.fixture.cap.probe()
            present = W.BOOL()
            assert K.CheckRemoteDebuggerPresent(self.fixture.cap.handle, ctypes.byref(present))
            assert same_identity(target['identity'], self.fixture.cap.identity)
            assert target['status'] == 'running' and target['signaled'] is False, target
            assert present.value, 'helper_detached_instead_of_recovery_hold'
            self.result.put(('result', {'event': self.name, 'event_observed': True,
                'observed_monotonic': time.monotonic(), 'target': target,
                'debugger_present': bool(present.value),
                'helper': self.operation.helper.probe(),
                'guardian': self.operation.guardian.probe(),
                'scope': 'fresh fixture nonce event plus original held target query'}))
        except BaseException as error:
            self.result.put(('error', error))

    def finish(self):
        self.thread.join(timeout=7)
        assert not self.thread.is_alive(), 'fixture_recovery_observer_unfinished'
        kind, value = self.result.get_nowait()
        if kind == 'error':
            raise value
        return value

    def close(self):
        self.thread.join(timeout=7)
        assert not self.thread.is_alive(), 'fixture_recovery_observer_unfinished'
        assert K.CloseHandle(self.handle)
        self.handle = None


def assert_drain_containment(report, evidence, target_identity, helper_identity):
    """Do not equate killing a helper with restoring the target process."""
    candidates = [report, evidence.get('guardian_result')]
    proofs = []
    for candidate in candidates:
        if not isinstance(candidate, dict) or 'target_termination_request' not in candidate:
            continue
        assert candidate['outcome'] == 'contained_by_target_termination', candidate
        assert candidate.get('restoration_verified') is False, candidate
        request = candidate['target_termination_request']
        assert same_identity(request['identity'], target_identity), request
        if request.get('signaled') is True or request.get('native_call_performed') is not True:
            # The other supervisor can finish first. A later already-exited
            # observation is valid but cannot establish the required ordering.
            continue
        assert request['native_call_performed'] is True, request
        accepted = request.get('request_accepted') is True and request.get('native_status') == 0
        pending = (request.get('request_accepted') is False
                   and request.get('termination_pending_verified') is True
                   and request.get('native_status') == 0xc000010a)
        assert accepted or pending, ('target_must_be_accepted_or_exact_nt_pending', request)
        # At least one supervisor must have accepted/pending evidence while the
        # target is still blocked by the debugger. A later absence is not that proof.
        assert request.get('signaled') is False, request
        helper_request = candidate.get('helper_termination_request')
        assert isinstance(helper_request, dict), candidate
        assert same_identity(helper_request['identity'], helper_identity), helper_request
        assert (helper_request.get('request_accepted') is True
                or helper_request.get('termination_pending_verified') is True
                or helper_request.get('signaled') is True), helper_request
        for key, identity in [('helper_exit', helper_identity), ('target_exit', target_identity)]:
            proof = candidate[key]
            assert same_identity(proof['identity'], identity), proof
            assert proof['method'] == 'owned_handle_wait' and proof['handle_verified'] is True, proof
            assert proof['status'] == 'exited' and proof['signaled'] is True and proof['running'] is False, proof
            assert type(proof['exit_code']) is int, proof
        proofs.append({'reporter': candidate.get('reporter', 'runner'),
                       'target_termination_request': request,
                       'helper_termination_request': helper_request,
                       'helper_exit': candidate['helper_exit'], 'target_exit': candidate['target_exit']})
    assert proofs, 'no_target_request_then_helper_then_target_exit_evidence'
    assert not any(r['kind'] == 'ui_probe_finished' and
                   (r['payload'].get('cleanup_verified') is True
                    or r['payload'].get('detached') is True
                    or r['payload'].get('restoration_verified') is True)
                   for r in evidence['records']), 'cleanup_failure_was_promoted_to_restoration'
    return {'supervisor_proofs': proofs,
            'order_scope': 'contain() sequential held-handle evidence; no cross-process call timestamp claim'}


def local_case(name, session, expected_hash):
    f = Fixture(expected_hash)
    stop = threading.Event()
    op = ui.UiEventOperation(ROOT, session, f.cap)
    injections = []
    before = f.send('snapshot')
    spec = {**f.spec, 'arguments': list(f.spec['arguments'])}
    ready = armed = None
    hold_observer = None
    hold_observation = containment = None
    try:
        if name == 'stop_before_spawn':
            stop.set()
        elif name == 'stop_after_ready_before_go':
            ready = lambda _: stop.set()
        elif name == 'cancel_after_ready_before_go':
            ready = lambda item: item.events.signal('cancel')
        elif name == 'guardian_dies_before_go':
            ready = lambda item: injections.append(end_child(item.guardian))
        elif name == 'helper_dies_before_go':
            ready = lambda item: injections.append(end_child(item.helper))
        elif name == 'normal_eight_hits':
            armed = lambda _: f.send('run')
        elif name == 'quiet_native_timeout':
            spec['arguments'][spec['arguments'].index('--max-ms') + 1] = '150'
        elif name == 'stop_after_armed':
            armed = lambda _: stop.set()
        elif name == 'observation_failure_keeps_restored_target':
            armed = lambda _: f.send('wrong-owner')
        elif name == 'guardian_dies_after_armed':
            armed = lambda item: injections.append(end_child(item.guardian))
        elif name == 'helper_dies_after_armed':
            armed = lambda item: injections.append(end_child(item.helper))
        elif name == 'helper_hangs_cancel_containment':
            def armed(item):
                injections.append(frozen_child(item.helper))
                stop.set()
        elif name == 'guardian_hangs_runner_cancels_and_reaps':
            def armed(item):
                injections.append(frozen_child(item.guardian))
                stop.set()
        elif name == 'guardian_dies_helper_hangs':
            def armed(item):
                injections.append(frozen_child(item.helper))
                injections.append(end_child(item.guardian))
        elif name == 'guardian_hangs_helper_hangs_runner_deadline':
            def armed(item):
                injections.append(frozen_child(item.helper))
                injections.append(frozen_child(item.guardian))
        elif name == 'second_holder_pending_termination':
            def armed(item):
                injections.append(frozen_child(item.helper))
                second = f.cap.duplicate(termination=True, inheritable=False)
                try:
                    first = f.cap.request_termination()
                    repeat = second.request_termination_native()
                    injections.append({'first_holder': first, 'second_holder': repeat})
                finally:
                    second.close()
                stop.set()
        elif name in DRAIN_FAILURE_CASES:
            fault = {'drain_timeout_requires_target_containment': 'drain-timeout',
                     'drain_event_requires_target_containment': 'drain-event',
                     'final_restore_requires_target_containment': 'final-restore'}[name]
            spec['arguments'] += ['--fixture-cleanup-fault', fault]
            injections.append({'fixture_cleanup_fault': fault})
            hold_observer = RecoveryHoldObservation(f, op)
            if fault in {'drain-timeout', 'final-restore'}:
                armed = lambda _: stop.set()
            else:
                prepared = f.send('prepare-burst')
                assert prepared == {'command': 'prepare-burst', 'workers': 16}, prepared
                injections.append({'fixture_prepared': prepared})
                spec['arguments'] += ['--fixture-cancel-at-own-hit', '1']
                def armed(_):
                    # The recovery hold freezes the command thread too. Do not
                    # wait for a response from a deliberately frozen target.
                    f.child.stdin.write('run-burst\n')
                    f.child.stdin.flush()
        else:
            raise AssertionError(('unknown_local_case', name))
        began = time.monotonic()
        report = run_bounded(op, {}, stop, _fixture=spec, _on_ready=ready, _on_armed=armed)
        elapsed = time.monotonic() - began
        evidence = operation_evidence(op)
        assert_operation_ended(op)
        target = f.cap.probe()
        after = None
        if name in {'helper_dies_after_armed', 'helper_hangs_cancel_containment',
                    'guardian_dies_helper_hangs', 'second_holder_pending_termination',
                    'guardian_hangs_helper_hangs_runner_deadline'} | DRAIN_FAILURE_CASES:
            assert report['outcome'] == 'contained_by_target_termination', report
            assert report.get('restoration_verified') is False, report
            assert target['signaled'] is True and target['status'] == 'exited', target
        else:
            assert target['status'] == 'running' and f.cap.matches(), target
            after = f.send('snapshot')
            same_register_state(before, after)
            if name in {'stop_before_spawn', 'stop_after_ready_before_go', 'cancel_after_ready_before_go',
                        'guardian_dies_before_go', 'helper_dies_before_go'}:
                assert report['outcome'] in {'not_started', 'not_attached'}, report
                assert report.get('no_attach_verified') is True, report
                assert_not_attached(evidence)
            else:
                assert report['outcome'] == 'restored_target_alive', report
                assert report.get('restoration_verified') is True, report
        if name == 'normal_eight_hits':
            assert report['observation_success'] is True and report['hits'] == 8, report
            hits = [r['payload'] for r in evidence['records'] if r['kind'] == 'ui_probe_hit']
            assert len(hits) == 8 and all(h['thread_id'] == f.ready['worker_tid'] for h in hits)
        if name in {'quiet_native_timeout', 'observation_failure_keeps_restored_target'}:
            assert report['observation_success'] is False, report
        assert report.get('completion_verified') is True, report
        if name == 'guardian_hangs_helper_hangs_runner_deadline':
            assert report['reason'] == 'worker_absolute_deadline', report
        if name == 'second_holder_pending_termination':
            handoff = injections[-1]
            assert handoff['first_holder'].get('request_accepted') is True, handoff
            assert handoff['first_holder'].get('signaled') is False, handoff
            assert handoff['second_holder'].get('request_accepted') is False, handoff
            assert handoff['second_holder'].get('termination_pending_verified') is True, handoff
            assert handoff['second_holder'].get('native_status') == 0xc000010a, handoff
            assert handoff['second_holder'].get('signaled') is False, handoff
        if name in DRAIN_FAILURE_CASES:
            hold_observation = hold_observer.finish()
            containment = assert_drain_containment(report, evidence, f.cap.identity,
                                                   op.config['helper'])
        recovery = verify_saved_recovery(session, f.cap.identity, op.config['job'] if op.config else None)
        result = {'name': name, 'passed': True, 'elapsed_seconds': elapsed, 'report': report,
                'before': before, 'after': after, 'independent_target_state': target,
                'injections': injections, 'evidence': evidence, 'saved_recovery': recovery}
        if name in DRAIN_FAILURE_CASES:
            result.update(recovery_hold_observation=hold_observation,
                          containment_order_evidence=containment)
        return result
    except BaseException as error:
        error.fixture_evidence = {'name': name, 'operation': failure_evidence(op),
                                  'injections': injections, 'target': f.cap.probe()}
        raise
    finally:
        try:
            if hold_observer:
                hold_observer.close()
        finally:
            f.close()


def runner_child(manifest_path):
    """Private child mode: capability is inherited from this test's own target."""
    manifest = json.loads(Path(manifest_path).read_text(encoding='utf-8'))
    assert Path(manifest['fixture']['path']).resolve() == BINARY.resolve()
    cap = OwnedProcessHandle.from_inherited(manifest['handle'], manifest['identity'],
                                           termination=True, read_memory=True)
    parent_handle = manifest['test_parent_handle']
    session = Path(manifest['session'])
    mode = manifest['case']
    op = ui.UiEventOperation(ROOT, session, cap)
    def pause(item):
        injection = None
        if mode in ('runner_dies_helper_hangs', 'runner_hangs_helper_hangs_deadline',
                    'runner_dies_after_target_termination_accepted'):
            injection = frozen_child(item.helper)
        if mode == 'runner_dies_after_target_termination_accepted':
            request = cap.request_termination()
            assert request.get('request_accepted') is True and request.get('signaled') is False, request
            injection['first_target_termination_request'] = request
        ui.save_json(session / 'stage.json', {'stage': 'ready' if mode == 'runner_dies_before_go' else 'armed',
                     'job': item.config['job'], 'target': cap.identity, 'helper': item.helper.identity,
                     'guardian': item.guardian.identity, 'injection': injection,
                     'test_handles': {'helper': export_test_child(item.helper, parent_handle),
                                      'guardian': export_test_child(item.guardian, parent_handle)}})
        # The outer test has the original Popen runner handle. It either kills
        # this runner or releases this deliberately blocked callback.
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not (session / 'release.json').exists():
            time.sleep(.02)
        if not (session / 'release.json').exists():
            raise RuntimeError('fixture_runner_pause_expired')
    try:
        result = op.run({}, threading.Event(), _fixture=manifest['fixture'],
                        _on_ready=pause if mode == 'runner_dies_before_go' else None,
                        _on_armed=pause if mode != 'runner_dies_before_go' else None)
        ui.save_json(session / 'runner-returned.json', result)
    finally:
        cap.close()
        K.CloseHandle(parent_handle)
    return 0


def external_runner_case(name, session, expected_hash):
    f = Fixture(expected_hash)
    before = f.send('snapshot')
    runner = runner_cap = None
    backups = {}
    stage = None
    try:
        transferred = f.cap.duplicate(termination=True, read_memory=True, inheritable=True)
        parent_transfer = ParentTransfer()
        try:
            manifest = session / 'runner-manifest.json'
            ui.save_json(manifest, {'case': name, 'session': str(session), 'handle': transferred.handle,
                                   'identity': f.cap.identity, 'fixture': f.spec,
                                   'test_parent_handle': parent_transfer.handle})
            log = open(session / 'runner.log', 'xb')
            runner = ui.spawn_with_handles([sys.executable, '-B', str(Path(__file__).resolve()),
                                            '--runner-child', str(manifest)], [transferred, parent_transfer],
                                           stdin=subprocess.DEVNULL, stdout=log, stderr=log)
            runner_cap = OwnedProcessHandle.from_child(runner, termination=True)
        finally:
            transferred.close()
            parent_transfer.close()
        began = time.monotonic()
        stage = wait_file(session / 'stage.json', child=runner)
        for key in ('helper', 'guardian'):
            backups[key] = OwnedProcessHandle.from_inherited(stage['test_handles'][key], stage[key],
                                                             termination=True)
        if name != 'runner_hangs_helper_hangs_deadline':
            runner_exit = end_child(runner_cap)
        else:
            runner_exit = None
        guardian_result = wait_file(Path(stage['job']) / 'guardian-result.json', timeout=19)
        while guardian_result.get('outcome') == 'uncontained_failure':
            if time.monotonic() - began >= 22:
                raise AssertionError(('guardian_failed_to_contain_within_bound', guardian_result))
            time.sleep(.1)
            guardian_result = read_optional(Path(stage['job']) / 'guardian-result.json') or guardian_result
        after = None
        if name in ('runner_dies_helper_hangs', 'runner_hangs_helper_hangs_deadline',
                    'runner_dies_after_target_termination_accepted'):
            assert guardian_result['outcome'] == 'contained_by_target_termination', guardian_result
            assert f.cap.wait_exit(timeout=3)['signaled'] is True
        else:
            assert guardian_result['outcome'] in ('not_attached', 'not_started', 'restored_target_alive'), guardian_result
            assert f.cap.status() == 'running' and f.cap.matches()
            after = f.send('snapshot')
            same_register_state(before, after)
        if name == 'runner_dies_before_go':
            assert guardian_result.get('no_attach_verified') is True, guardian_result
            assert_not_attached({'records': ui.read_records(Path(stage['job']) / 'native.jsonl')})
        if name == 'runner_dies_after_target_termination_accepted':
            request = guardian_result['target_termination_request']
            assert request['request_accepted'] is False and request['termination_pending_verified'] is True, request
            assert request['native_status'] == 0xc000010a and request['signaled'] is False, request
            assert guardian_result['helper_exit']['signaled'] is True
            assert guardian_result['target_exit']['signaled'] is True
            assert guardian_result['restoration_verified'] is False
        if name == 'runner_hangs_helper_hangs_deadline':
            assert guardian_result['reason'] == 'guardian_absolute_deadline', guardian_result
            ui.save_json(session / 'release.json', {'release': True})
            runner.wait(timeout=8)
            assert runner.returncode == 0, (runner.returncode, (session / 'runner.log').read_text())
        for key, cap in backups.items():
            assert cap.wait_exit(timeout=3)['signaled'] is True, (key, cap.probe())
        recovery = verify_saved_recovery(session, f.cap.identity, stage['job'])
        return {'name': name, 'passed': True, 'elapsed_seconds': time.monotonic() - began,
                'stage': stage, 'guardian_result': guardian_result, 'runner_exit': runner_exit,
                'runner_returncode': runner.poll(), 'before': before, 'after': after,
                'independent_target_state': f.cap.probe(),
                'independent_child_states': {key: cap.probe() for key, cap in backups.items()},
                'saved_recovery': recovery,
                'records': ui.read_records(Path(stage['job']) / 'native.jsonl')}
    except BaseException as error:
        error.fixture_evidence = {'name': name, 'stage': stage, 'target': f.cap.probe(),
                                  'runner_returncode': runner.poll() if runner else None,
                                  'runner_log': (session / 'runner.log').read_text(encoding='utf-8', errors='replace')
                                  if (session / 'runner.log').exists() else None,
                                  'guardian_result': read_optional(Path(stage['job']) / 'guardian-result.json')
                                  if stage else None}
        raise
    finally:
        if runner_cap and runner_cap.status() == 'running':
            end_child(runner_cap)
        # A failed assertion must not abandon an armed fixture. Signal only
        # this fixture's nonce event and let the independent guardian recover.
        if stage:
            try:
                events = ui.Events(f.spec['nonce'])
                try:
                    events.signal('cancel')
                finally:
                    events.close()
                time.sleep(.2)
            except (OSError, RuntimeError):
                pass
        helper = backups.get('helper')
        if helper and helper.wait_exit(timeout=2).get('signaled') is not True:
            # The operation did not finish itself: retain only the exact own
            # child capabilities, request target termination, then helper.
            request = f.cap.request_termination()
            assert request.get('request_accepted') or request.get('signaled'), request
            end_child(helper)
            assert f.cap.wait_exit(timeout=3).get('signaled') is True
        guardian = backups.get('guardian')
        if guardian and guardian.status() != 'exited':
            end_child(guardian)
        for cap in backups.values():
            cap.close()
        if runner_cap:
            runner_cap.close()
        if runner:
            runner.wait(timeout=3)
            log.close()
        f.close()


CASES = ('stop_before_spawn', 'stop_after_ready_before_go', 'cancel_after_ready_before_go',
         'guardian_dies_before_go', 'helper_dies_before_go', 'normal_eight_hits',
         'quiet_native_timeout', 'stop_after_armed', 'observation_failure_keeps_restored_target',
         'guardian_dies_after_armed', 'helper_dies_after_armed', 'helper_hangs_cancel_containment',
         'guardian_hangs_runner_cancels_and_reaps', 'guardian_dies_helper_hangs',
         'guardian_hangs_helper_hangs_runner_deadline',
         'second_holder_pending_termination', 'runner_dies_before_go', 'runner_dies_after_armed',
         'runner_dies_helper_hangs', 'runner_hangs_helper_hangs_deadline',
         'runner_dies_after_target_termination_accepted',
         'drain_timeout_requires_target_containment', 'drain_event_requires_target_containment',
         'final_restore_requires_target_containment')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--runner-child', type=Path)
    parser.add_argument('--expected-sha256')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--case', action='append', choices=CASES)
    args = parser.parse_args()
    if args.runner_child:
        return runner_child(args.runner_child)
    if os.name != 'nt':
        parser.error('Windows fixture tests only')
    if not args.expected_sha256 or not args.output:
        parser.error('--expected-sha256 and --output are required')
    if args.output.exists():
        parser.error('output already exists; preserve prior evidence')
    assert ui.digest(BINARY) == args.expected_sha256, 'fixture_binary_hash_changed'
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = {'schema': 1, 'game_connected': False, 'scope': 'locally_created_fixture_children_only',
              'fixture_sha256': args.expected_sha256, 'complete': False, 'tests': [],
              'atomic_frame': False, 'lifetime_proven': False, 'product_eligible': False,
              'two_supervisors_simultaneously_lost_supported': False}
    report['sources_before'] = {str(path.relative_to(ROOT)): ui.digest(path) for path in (
        ROOT / 'src/elite_access/ui_events.py', ROOT / 'src/elite_access/process_control.py',
        ROOT / 'src/elite_access/runtime_manager.py', ROOT / 'src/elite_access/cli.py',
        ROOT / 'src/elite_access/windows.py', ROOT / 'research.py',
        ROOT / 'native/ui_event_probe.cpp', Path(__file__).resolve())}
    started = time.monotonic()
    def checkpoint():
        report.update(passed=sum(t.get('passed', False) for t in report['tests']),
                      elapsed_seconds=time.monotonic() - started)
        args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    try:
        with tempfile.TemporaryDirectory(prefix='elite-ui-integration-') as temp:
            for index, name in enumerate(args.case or CASES):
                session = Path(temp) / ('fixture_' + str(index))
                session.mkdir()
                handler = external_runner_case if name.startswith('runner_') else local_case
                result = handler(name, session, args.expected_sha256)
                report['tests'].append(result)
                checkpoint()
        report['sources_after'] = {path: ui.digest(ROOT / path) for path in report['sources_before']}
        report['sources_unchanged'] = report['sources_before'] == report['sources_after']
        assert report['sources_unchanged'], 'source_changed_during_fixture_matrix'
        report['complete'] = True
        checkpoint()
    except BaseException as error:
        report['failure'] = {'type': type(error).__name__, 'message': str(error),
                             'traceback': traceback.format_exc(),
                             'case_evidence': getattr(error, 'fixture_evidence', None)}
        checkpoint()
        raise
    print(json.dumps({k: v for k, v in report.items() if k != 'tests'}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
