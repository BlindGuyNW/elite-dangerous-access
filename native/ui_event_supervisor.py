"""Own-fixture supervisor. No external PID, game attach, memory read, or DR write.

The pinned fixture is created here. All later termination uses its retained
process handle, never an OpenProcess lookup. Runtime/game integration is absent.
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes as W
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import queue
import re
import subprocess
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_PATH = ROOT / 'native/build-ui-event-probe/elite-ui-event-probe.exe'
FIXTURE_SHA256 = '055fc17b858643fb8c15e0165d4a70b7cf3746056ad22143b825e5e797f2bbb8'
FALLBACK_EXIT = 0xE0425355
NO_WINDOW = subprocess.CREATE_NO_WINDOW
WAIT_OBJECT_0, WAIT_TIMEOUT, WAIT_FAILED = 0, 258, 0xffffffff
K = ctypes.WinDLL('kernel32', use_last_error=True)


def api(name, args, result):
    fn = getattr(K, name)
    fn.argtypes, fn.restype = args, result
    return fn


api('GetCurrentProcess', [], W.HANDLE)
api('DuplicateHandle', [W.HANDLE, W.HANDLE, W.HANDLE, ctypes.POINTER(W.HANDLE), W.DWORD, W.BOOL, W.DWORD], W.BOOL)
api('CloseHandle', [W.HANDLE], W.BOOL)
api('GetProcessId', [W.HANDLE], W.DWORD)
api('GetProcessTimes', [W.HANDLE, ctypes.POINTER(W.FILETIME), ctypes.POINTER(W.FILETIME), ctypes.POINTER(W.FILETIME), ctypes.POINTER(W.FILETIME)], W.BOOL)
api('QueryFullProcessImageNameW', [W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD)], W.BOOL)
api('WaitForSingleObject', [W.HANDLE, W.DWORD], W.DWORD)
api('GetExitCodeProcess', [W.HANDLE, ctypes.POINTER(W.DWORD)], W.BOOL)
api('TerminateProcess', [W.HANDLE, W.UINT], W.BOOL)
api('CreateEventW', [ctypes.c_void_p, W.BOOL, W.BOOL, W.LPCWSTR], W.HANDLE)
api('SetEvent', [W.HANDLE], W.BOOL)
api('CreateFileW', [W.LPCWSTR, W.DWORD, W.DWORD, ctypes.c_void_p, W.DWORD, W.DWORD, W.HANDLE], W.HANDLE)
api('GetFinalPathNameByHandleW', [W.HANDLE, W.LPWSTR, W.DWORD, W.DWORD], W.DWORD)


class SupervisorError(RuntimeError):
    pass


def checked(value, reason):
    if not value:
        raise SupervisorError(f'{reason}:{ctypes.get_last_error()}')
    return value


def path_key(value):
    return str(Path(value).resolve()).casefold()


@dataclass(frozen=True)
class Identity:
    pid: int
    creation: int
    path: str

    def json(self):
        result = asdict(self)
        result['creation'] = str(self.creation)
        return result


def identity(handle):
    pid = checked(K.GetProcessId(handle), 'process_id')
    creation, exit_time, kernel, user = (W.FILETIME() for _ in range(4))
    checked(K.GetProcessTimes(handle, ctypes.byref(creation), ctypes.byref(exit_time), ctypes.byref(kernel), ctypes.byref(user)), 'process_times')
    text, size = ctypes.create_unicode_buffer(32768), W.DWORD(32768)
    checked(K.QueryFullProcessImageNameW(handle, 0, text, ctypes.byref(size)), 'process_image')
    return Identity(pid, (creation.dwHighDateTime << 32) | creation.dwLowDateTime, path_key(text.value))


class HeldProcess:
    """A capability duplicated only from a locally created Popen child."""
    def __init__(self, child, *, termination=False):
        if not isinstance(child, subprocess.Popen):
            raise SupervisorError('popen_child_required')
        handle = W.HANDLE()
        # Limited identity/synchronize rights for owners; termination only for
        # the explicit locally created fixture/helper capabilities.
        rights = 0x100000 | 0x1000 | (1 if termination else 0)
        checked(K.DuplicateHandle(K.GetCurrentProcess(), int(child._handle), K.GetCurrentProcess(), ctypes.byref(handle), rights, False, 0), 'duplicate_owned_child')
        self.handle, self.child, self.can_terminate = handle.value, child, termination
        self.termination_requested = False
        try:
            self.expected = identity(self.handle)
        except Exception:
            self.close()
            raise
        if self.expected.pid != child.pid:
            self.close()
            raise SupervisorError('owned_child_pid_mismatch')

    def status(self):
        state = K.WaitForSingleObject(self.handle, 0)
        if state == WAIT_TIMEOUT:
            return 'running'
        if state == WAIT_OBJECT_0:
            return 'exited'
        return 'unknown'

    def matches(self, expected=None):
        try:
            return identity(self.handle) == (expected or self.expected)
        except SupervisorError:
            return False

    def exit_code(self):
        if self.status() != 'exited':
            return None
        code = W.DWORD()
        checked(K.GetExitCodeProcess(self.handle, ctypes.byref(code)), 'exit_code')
        return code.value

    def request_termination(self, expected):
        """A successful request is not a signaled/terminated-process proof."""
        if not self.can_terminate or expected != self.expected:
            raise SupervisorError('termination_identity_mismatch_or_unverified')
        state = self.status()
        if state == 'exited':
            return {'request_accepted': self.termination_requested, 'already_signaled': True}
        if state != 'running':
            raise SupervisorError('termination_liveness_unknown')
        if self.termination_requested:
            # The accepted request belongs to this still-held kernel object.
            # A terminating image may no longer answer path queries; never
            # issue a second request or reopen its PID in that situation.
            return {'request_accepted': True, 'already_signaled': False}
        if not self.matches(expected):
            if self.status() == 'exited':
                return {'request_accepted': False, 'already_signaled': True}
            raise SupervisorError('termination_identity_mismatch_or_unverified')
        if not K.TerminateProcess(self.handle, FALLBACK_EXIT):
            error = ctypes.get_last_error()
            # Natural exit can win the race after the live identity check.
            # Only the original held object's signal resolves that race.
            if self.status() == 'exited':
                return {'request_accepted': False, 'already_signaled': True}
            raise SupervisorError(f'terminate_owned_fixture:{error}')
        self.termination_requested = True
        return {'request_accepted': True, 'already_signaled': self.status() == 'exited'}

    def wait_exit(self, *, timeout=3.0):
        if K.WaitForSingleObject(self.handle, int(timeout * 1000)) != WAIT_OBJECT_0:
            raise SupervisorError('termination_not_confirmed')
        return {'request_accepted': self.termination_requested, 'signaled': True, 'exit_code': self.exit_code()}

    def terminate_verified(self, expected, *, timeout=3.0):
        self.request_termination(expected)
        return self.wait_exit(timeout=timeout)

    def close(self):
        if self.handle:
            K.CloseHandle(self.handle)
            self.handle = None


class PinnedFixtureFile:
    def __init__(self, path):
        supplied = Path(path)
        if not supplied.is_absolute() or supplied.resolve() != FIXTURE_PATH.resolve():
            raise SupervisorError('only_pinned_fixture_path_permitted')
        self.path = supplied.resolve(strict=True)
        self.handle = K.CreateFileW(str(self.path), 0x80000000, 1, None, 3, 0x80, None)
        if self.handle in (None, ctypes.c_void_p(-1).value):
            raise SupervisorError('fixture_file_lock_failed')
        try:
            actual = ctypes.create_unicode_buffer(32768)
            checked(K.GetFinalPathNameByHandleW(self.handle, actual, 32768, 0), 'fixture_final_path')
            if path_key(actual.value.removeprefix('\\\\?\\')) != path_key(self.path):
                raise SupervisorError('fixture_file_path_changed')
            self.sha256 = hashlib.sha256(self.path.read_bytes()).hexdigest()
            if self.sha256 != FIXTURE_SHA256:
                raise SupervisorError('fixture_sha256_not_pinned')
        except Exception:
            self.close()
            raise

    def close(self):
        if self.handle:
            K.CloseHandle(self.handle)
            self.handle = None


class JsonPipe:
    def __init__(self, stream):
        self.stream, self.queue, self.rows, self.error = stream, queue.Queue(), [], None
        self.done = threading.Event()
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()

    def _read(self):
        total = 0
        try:
            while True:
                raw = self.stream.readline(131073)
                if not raw:
                    break
                total += len(raw)
                if len(raw) > 131072 or total > 2 * 1024 * 1024 or len(self.rows) >= 4096:
                    raise SupervisorError('bounded_helper_output_exceeded')
                row = json.loads(raw)
                if not isinstance(row, dict):
                    raise SupervisorError('nonobject_helper_record')
                self.rows.append(row)
                self.queue.put(row)
        except Exception as error:
            self.error = str(error)
        finally:
            self.done.set()
            self.queue.put(None)

    def next(self, timeout=3.0):
        try:
            row = self.queue.get(timeout=timeout)
        except queue.Empty as error:
            raise SupervisorError('fixture_response_timeout') from error
        if row is None:
            raise SupervisorError(self.error or 'fixture_output_closed')
        return row


def verified_cleanup(rows, expected, digest, returncode):
    """Only a complete result from the pinned helper can certify restoration."""
    if (returncode != 0 or not isinstance(rows, list) or not rows or
            any(not isinstance(r, dict) or r.get('source') != 'fixture' or type(r.get('schema')) is not int or r.get('schema') != 1 or
                not isinstance(r.get('payload'), dict) for r in rows)):
        return False
    identities = [r['payload'] for r in rows if r.get('kind') == 'ui_probe_identity']
    finished = [r['payload'] for r in rows if r.get('kind') == 'ui_probe_finished']
    if len(identities) != 1 or len(finished) != 1 or rows[-1].get('kind') != 'ui_probe_finished':
        return False
    ident, final = identities[0], finished[0]
    try:
        actual_path = path_key(str(ident.get('path', '')).removeprefix('\\\\?\\'))
    except (OSError, ValueError):
        return False
    if (ident.get('pid') != expected.pid or str(ident.get('creation_filetime')) != str(expected.creation) or
            actual_path != expected.path or ident.get('sha256') != digest):
        return False
    if (final.get('cleanup_verified') is not True or final.get('detached') is not True or final.get('target_exited') is not False or
            final.get('game_attach_enabled') is not False or final.get('product_eligible') is not False or
            any(r.get('kind') in ('ui_probe_error', 'ui_probe_cleanup_error', 'ui_probe_rejected') for r in rows)):
        return False
    saved = {}
    restored = set()
    for row in rows:
        item = row.get('payload', {})
        key = item.get('thread_id'), str(item.get('creation_filetime'))
        if row.get('kind') in ('ui_probe_thread_saved', 'ui_probe_thread_restored') and (
                type(key[0]) is not int or key[0] <= 0 or not key[1].isdigit() or
                not isinstance(item.get('registers'), dict) or
                set(item['registers']) != {'dr0', 'dr1', 'dr2', 'dr3', 'dr6', 'dr7'} or
                any(not isinstance(value, str) or not re.fullmatch(r'0x[0-9a-fA-F]{1,16}', value)
                    for value in item['registers'].values())):
            return False
        if row.get('kind') == 'ui_probe_thread_saved':
            if key in saved:
                return False
            saved[key] = item.get('registers')
        elif row.get('kind') == 'ui_probe_thread_restored':
            if key in restored or key not in saved or item.get('verified') is not True or item.get('registers') != saved[key]:
                return False
            restored.add(key)
    return (type(final.get('restored_threads')) is int and final['restored_threads'] == len(restored) and
            type(final.get('modified_threads_exited')) is int and final['modified_threads_exited'] >= 0 and
            len(restored) + final['modified_threads_exited'] == len(saved))


class FixtureSupervisor:
    def __init__(self, binary=FIXTURE_PATH):
        self.file = PinnedFixtureFile(Path(binary))
        self.target = self.helper = self.target_child = self.helper_child = None
        self.target_pipe = self.helper_pipe = None
        self.events = []
        self.report = None
        self.ready = None
        self.resources_retained = False

    def __enter__(self):
        try:
            return self._enter()
        except Exception:
            # Preserve handles when identity/nonce is unknown; never turn a
            # failed startup check into permission to terminate another image.
            self.__exit__(None, None, None)
            raise

    def _enter(self):
        self.target_child = subprocess.Popen([str(self.file.path), '--fixture'], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, creationflags=NO_WINDOW)
        self.target = HeldProcess(self.target_child, termination=True)
        if self.target.expected.path != path_key(self.file.path):
            raise SupervisorError('created_fixture_image_mismatch')
        self.target_pipe = JsonPipe(self.target_child.stdout)
        row = self.target_pipe.next()
        ready = row.get('payload', {})
        if (not isinstance(ready, dict) or row.get('kind') != 'fixture_ready' or ready.get('pid') != self.target.expected.pid or
                str(ready.get('creation_filetime')) != str(self.target.expected.creation) or
                path_key(ready.get('path', '')) != self.target.expected.path or
                not isinstance(ready.get('nonce'), str) or not re.fullmatch('[a-f0-9]{64}', ready['nonce']) or
                not self.target.matches()):
            raise SupervisorError('fixture_ready_identity_or_nonce_mismatch')
        self.ready = ready
        prefix = 'Local\\EliteUiProbe_' + ready['nonce'][:32]
        for suffix in ('cancel', 'armed'):
            ctypes.set_last_error(0)
            event = checked(K.CreateEventW(None, True, False, prefix + '_' + suffix), 'fixture_event')
            self.events.append(event)
            if ctypes.get_last_error() == 183:
                raise SupervisorError('fixture_event_already_exists')
        return self

    def fixture_command(self, command):
        if (not self.ready or command not in ('run', 'snapshot', 'quit') or
                self.target.termination_requested or not self.target.matches() or self.target.status() != 'running'):
            raise SupervisorError('fixture_command_unverified')
        self.target_child.stdin.write(command + '\n')
        self.target_child.stdin.flush()
        return None if command == 'quit' else self.target_pipe.next()['payload']

    def _start_helper(self):
        if not self.ready or not self.target.matches() or self.target.status() != 'running':
            raise SupervisorError('fixture_gate_not_current')
        r = self.ready
        args = {'--pid': str(r['pid']), '--expected-creation': r['creation_filetime'], '--expected-path': str(self.file.path),
            '--expected-sha256': self.file.sha256, '--nonce': r['nonce'], '--expected-holder': r['holder'],
            '--expected-movie': r['movie'], '--target-rva': r['target_rva'], '--expected-code': r['code_hex']}
        self.helper_child = subprocess.Popen([str(self.file.path), '--probe-fixture'] + [str(x) for pair in args.items() for x in pair],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, creationflags=NO_WINDOW)
        self.helper = HeldProcess(self.helper_child, termination=True)
        if self.helper.expected.path != self.target.expected.path:
            raise SupervisorError('created_helper_image_mismatch')
        self.helper_pipe = JsonPipe(self.helper_child.stdout)

    def _fallback(self, reason):
        result = self.report
        result.setdefault('failure_reasons', []).append(reason)
        result['reason'] = result.get('reason') or reason
        result['restoration_verified'] = False
        result['outcome'] = 'uncontained_failure'
        try:
            # The target capability, creation and path must still match. Never
            # replace this handle with a PID lookup, even if a PID was reused.
            result['events'].append({'event': 'target_termination_check', 'at': time.monotonic()})
            if not self.ready or self.target.expected.path != path_key(self.file.path):
                raise SupervisorError('termination_fixture_gate_not_complete')
            request = self.target.request_termination(self.target.expected)
            result['target_termination_request'] = request
            result['events'].append({'event': 'target_termination_request_verified', 'at': time.monotonic(), **request})
        except Exception as error:
            result['target_exit'] = {'signaled': None, 'state': self.target.status(), 'error': str(error)}
            result['helper_cleanup_deferred'] = True
            return result
        # EXIT_PROCESS_DEBUG_EVENT can prevent the target from signaling until
        # its debugger continues it. A hung debugger cannot do that. Only after
        # an accepted target request (or already signaled target), stop this
        # locally created helper, then verify the same target handle signaled.
        result['target_state_before_helper_cleanup'] = self.target.status()
        if self.helper:
            try:
                helper_state = self.helper.status()
                # An already signaled retained handle requires no termination.
                # QueryFullProcessImageName can fail after helper death; do not
                # confuse that with an uncertain object or a running helper.
                if helper_state == 'running':
                    if not self.helper.matches() or self.helper.expected.path != path_key(self.file.path):
                        raise SupervisorError('helper_identity_mismatch_or_unverified')
                    if K.WaitForSingleObject(self.helper.handle, 150) != WAIT_OBJECT_0:
                        self.helper.terminate_verified(self.helper.expected)
                if self.helper.status() != 'exited':
                    raise SupervisorError('helper_exit_unknown')
                self.helper_child.wait(timeout=1)
                if self.helper_pipe:
                    self.helper_pipe.done.wait(0.5)
                    result['helper_records'] = list(self.helper_pipe.rows)
                result['helper_exit_code'] = self.helper.exit_code()
                result['events'].append({'event': 'helper_cleanup_verified', 'at': time.monotonic(),
                    'termination_requested': self.helper.termination_requested})
            except Exception as error:
                result['helper_cleanup_error'] = str(error)
                return result
        try:
            proof = self.target.wait_exit()
            result['target_exit'] = proof
            result['events'].append({'event': 'target_exit_verified', 'at': time.monotonic(), **proof})
        except Exception as error:
            result['target_exit'] = {'signaled': None, 'state': self.target.status(), 'error': str(error)}
            return result
        result['outcome'] = 'contained_by_fixture_termination'
        return result

    def supervise(self, *, owners=(), stop=None, timeout=3.0, cancel_grace=0.5, poll=0.01, on_armed=None):
        if self.report is not None or self.helper is not None:
            raise SupervisorError('one_observation_per_owned_fixture')
        owners = tuple(owners)
        if (not 0.05 <= timeout <= 10 or not 0.05 <= cancel_grace <= 3 or not 0.001 <= poll <= 0.05 or
                any(not isinstance(owner, HeldProcess) or owner.can_terminate for owner in owners)):
            raise SupervisorError('invalid_supervision_contract')
        self.report = {'schema': 1, 'scope': 'pinned_owned_fixture_only', 'target': self.target.expected.json(),
            'fixture_sha256': self.file.sha256, 'outcome': 'unknown', 'reason': None, 'restoration_verified': False,
            'game_connected': False, 'game_gate_enabled': False, 'product_eligible': False,
            'hard_realtime_bound': False, 'supervisor_abrupt_exit_recovery': 'unimplemented',
            'no_pid_reopen': True, 'owners': [owner.expected.json() for owner in owners], 'events': []}
        for owner in owners:
            if not owner.matches() or owner.status() != 'running':
                self.report.update(outcome='not_started', reason='owner_not_live_and_verified')
                return self.report
        if stop is not None and stop.is_set():
            self.report.update(outcome='not_started', reason='stop_before_start')
            return self.report
        try:
            self._start_helper()
            self.report['helper'] = self.helper.expected.json()
            return self._watch(owners=owners, stop=stop, timeout=timeout, cancel_grace=cancel_grace,
                poll=poll, on_armed=on_armed)
        except Exception as error:
            self.report['supervisor_error'] = str(error)
            # A Python exception must not abandon an attached helper. Request
            # ordinary cleanup first; a bounded fallback retains failure facts.
            if self.helper:
                return self._cancel_after_error()
            self.report.update(outcome='uncontained_failure' if self.helper_child else 'not_started',
                reason='helper_handle_not_verified' if self.helper_child else 'helper_start_failed')
            return self.report

    def _collect_cleanup(self, reason):
        self.helper_child.wait(timeout=1)
        self.helper_pipe.done.wait(0.5)
        code = self.helper.exit_code()
        self.report['helper_exit_code'] = code
        self.report['helper_records'] = list(self.helper_pipe.rows)
        if (self.helper_pipe.done.is_set() and not self.helper_pipe.error and
                verified_cleanup(self.helper_pipe.rows, self.target.expected, self.file.sha256, code) and
                not self.target.termination_requested and self.target.matches() and self.target.status() == 'running'):
            self.report.update(outcome='restored_target_alive', reason=reason, restoration_verified=True,
                target_alive_verified=True)
            self.report['events'].append({'event': 'restoration_and_target_liveness_verified', 'at': time.monotonic()})
            return True
        return False

    def _cancel_after_error(self):
        if self.events and K.SetEvent(self.events[0]):
            self.report['events'].append({'event': 'cancel_requested', 'at': time.monotonic(), 'reason': 'supervisor_error'})
            if K.WaitForSingleObject(self.helper.handle, 500) == WAIT_OBJECT_0 and self.helper_pipe:
                if self._collect_cleanup('supervisor_error_cancelled'):
                    return self.report
        return self._fallback('supervisor_error_cleanup_failed')

    def _watch(self, *, owners, stop, timeout, cancel_grace, poll, on_armed):
        started, cancelled, armed_seen = time.monotonic(), None, False
        reason = None
        while True:
            now = time.monotonic()
            if not armed_seen and K.WaitForSingleObject(self.events[1], 0) == WAIT_OBJECT_0:
                armed_seen = True
                self.report['events'].append({'event': 'helper_armed', 'at': now})
                if on_armed:
                    on_armed(self)
            helper_state = self.helper.status()
            if helper_state == 'exited':
                if self._collect_cleanup(reason or 'helper_completed'):
                    return self.report
                return self._fallback('helper_exit_without_verified_cleanup')
            if helper_state != 'running':
                return self._fallback('helper_liveness_unknown')
            if reason is None:
                for owner in owners:
                    if owner.status() != 'running' or not owner.matches():
                        reason = 'owner_ended_or_unverified'
                        break
                if reason is None and stop is not None and stop.is_set():
                    reason = 'stop_requested'
                if reason is None and now - started >= timeout:
                    reason = 'observation_timeout'
                if reason:
                    if not K.SetEvent(self.events[0]):
                        return self._fallback('cancel_signal_failed')
                    cancelled = now
                    self.report['events'].append({'event': 'cancel_requested', 'at': now, 'reason': reason})
            if cancelled is not None and now - cancelled >= cancel_grace:
                return self._fallback('helper_cancel_timeout')
            time.sleep(poll)

    def __exit__(self, kind, error, traceback):
        # Unknown containment retains the original capabilities in this object.
        # It never closes them and then reopens a PID, retries a failed request,
        # sends fixture commands after an accepted termination, or masks the
        # primary error with a broken-pipe teardown exception.
        try:
            if self.helper and self.helper.status() != 'exited':
                if self.report is None:
                    self.report = {'events': [], 'restoration_verified': False}
                if self.report.get('outcome') != 'uncontained_failure':
                    self._cancel_after_error()
            can_quit = (self.ready and self.target and not self.target.termination_requested and
                self.target.status() == 'running' and self.target.matches() and
                (not self.helper_child or (self.helper and self.helper.status() == 'exited')))
            if can_quit:
                self.fixture_command('quit')
                self.target.wait_exit()
            if self.report is not None and self.target:
                self.report['fixture_teardown'] = {'state': self.target.status(), 'exit_code': self.target.exit_code(),
                    'separate_from_restoration_verdict': True}
        except Exception as teardown_error:
            if self.report is None:
                self.report = {'outcome': 'uncontained_failure', 'restoration_verified': False, 'events': []}
            self.report['fixture_teardown'] = {'error': str(teardown_error), 'separate_from_restoration_verdict': True}
        finally:
            self.resources_retained = any((held and held.status() != 'exited') or
                (child and held is None and child.poll() is None)
                for held, child in ((self.helper, self.helper_child), (self.target, self.target_child)))
            if self.resources_retained and self.report is None:
                self.report = {'outcome': 'uncontained_failure', 'reason': 'startup_identity_or_nonce_not_verified',
                    'restoration_verified': False, 'events': []}
            if self.report is not None:
                self.report['resources_retained_for_explicit_recovery'] = self.resources_retained
                self.report['completion_verified'] = (not self.resources_retained and
                    'error' not in self.report.get('fixture_teardown', {}))
            if not self.resources_retained:
                for child, pipe in ((self.helper_child, self.helper_pipe), (self.target_child, self.target_pipe)):
                    if child and child.poll() is not None:
                        if pipe:
                            pipe.thread.join(timeout=1)
                        for stream in (child.stdin, child.stdout, child.stderr):
                            if stream:
                                stream.close()
                for event in self.events:
                    K.CloseHandle(event)
                self.events = []
                for item in (self.helper, self.target):
                    if item:
                        item.close()
                self.file.close()
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--timeout', type=float, default=0.5)
    args = parser.parse_args(argv)
    if args.output.exists():
        raise SupervisorError('output_exists')
    with FixtureSupervisor() as supervisor:
        result = supervisor.supervise(timeout=args.timeout)
    result['invocation_mode'] = 'standalone_owned_fixture'
    result['recovery_handles_survive_cli_exit'] = False
    result['standalone_recovery_after_exit_supported'] = False
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'output': str(args.output.resolve()), 'outcome': result['outcome']}))
    return 0 if (result['outcome'] == 'restored_target_alive' and result.get('completion_verified') is True and
        result.get('resources_retained_for_explicit_recovery') is False) else 2


if __name__ == '__main__':
    raise SystemExit(main())
