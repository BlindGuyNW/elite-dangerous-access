"""Windows-only delivery diagnostics on exact Popen-owned fixture children.

No game discovery or access. Observer uncertainty is not restoration success.
Any attached failure is contained by the ORIGINAL target handle first, then
the ORIGINAL observer handle; no PID-based termination or settings bypass.
The self-hide case is an incompatibility experiment, not proof about a game.
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes as W
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import time
from unittest.mock import patch

from native.test_ui_event_probe import Fixture, K, select, verify_cleanup, dr_effective_equal


def api(name, args, result):
    function = getattr(K, name)
    function.argtypes, function.restype = args, result
    return function


api('OpenThread', [W.DWORD, W.BOOL, W.DWORD], W.HANDLE)
api('GetThreadId', [W.HANDLE], W.DWORD)
api('GetProcessIdOfThread', [W.HANDLE], W.DWORD)
api('GetThreadTimes', [W.HANDLE] + [ctypes.POINTER(W.FILETIME)] * 4, W.BOOL)
api('GetHandleInformation', [W.HANDLE, ctypes.POINTER(W.DWORD)], W.BOOL)
api('SuspendThread', [W.HANDLE], W.DWORD)
api('ResumeThread', [W.HANDLE], W.DWORD)
api('GetThreadContext', [W.HANDLE, ctypes.c_void_p], W.BOOL)
api('ReadProcessMemory', [W.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                        ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)], W.BOOL)
api('TerminateProcess', [W.HANDLE, W.UINT], W.BOOL)
api('CheckRemoteDebuggerPresent', [W.HANDLE, ctypes.POINTER(W.BOOL)], W.BOOL)


class DeliveryFixture(Fixture):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def __init__(self, binary):
        super().__init__(binary)
        self.worker = None
        try:
            self.diagnostics = {}
            prefix = 'Local\\EliteUiProbe_' + self.ready['nonce'][:32]
            for suffix in ('recovery', 'uncertain_site', 'uncertain_suspend', 'uncertain_dr_restored'):
                handle = K.CreateEventW(None, True, False, prefix + '_' + suffix)
                assert handle
                self.events.append(handle)
                self.diagnostics[suffix] = handle
            # This TID was returned by our exact child. Retain one handle before
            # attach; every context check validates its owner and creation time.
            self.worker = K.OpenThread(0x100000 | 0x800 | 8 | 2, False, self.ready['worker_tid'])
            assert self.worker and K.GetProcessIdOfThread(self.worker) == self.process.pid
            self.worker_creation = self._creation()
        except BaseException:
            # __enter__ was never reached. There are no observer children yet;
            # close the original fixture and every handle acquired so far.
            self.close()
            raise

    def _creation(self):
        fields = [W.FILETIME() for _ in range(4)]
        assert K.GetThreadTimes(self.worker, *(ctypes.byref(value) for value in fields))
        return fields[0].dwHighDateTime << 32 | fields[0].dwLowDateTime

    def context(self):
        assert K.GetProcessIdOfThread(self.worker) == self.process.pid
        assert K.GetThreadId(self.worker) == self.ready['worker_tid']
        assert self._creation() == self.worker_creation
        prior = K.SuspendThread(self.worker)
        assert prior != 0xffffffff
        try:
            # Windows x64 CONTEXT layout: an aligned 1232-byte buffer; offsets
            # are the SDK's DebugRegisters/Control fields, not target memory.
            backing = ctypes.create_string_buffer(1232 + 16)
            address = (ctypes.addressof(backing) + 15) & ~15
            ctypes.c_uint32.from_address(address + 48).value = 0x100011
            assert K.GetThreadContext(self.worker, address), ctypes.get_last_error()
            raw = ctypes.string_at(address, 1232)
            values = dict(zip(('dr0', 'dr1', 'dr2', 'dr3', 'dr6', 'dr7'), struct.unpack_from('<6Q', raw, 72)))
            result = {'thread_id': self.ready['worker_tid'], 'creation_filetime': str(self.worker_creation),
                      'registers': {k: hex(v) for k, v in values.items()},
                      'rip': hex(struct.unpack_from('<Q', raw, 248)[0]),
                      'eflags': hex(struct.unpack_from('<I', raw, 68)[0]),
                      'suspend_count_before': prior}
        finally:
            resumed = K.ResumeThread(self.worker)
            assert resumed == prior + 1, (prior, resumed)
        result['resume_prior_count'] = resumed
        return result

    def counters(self):
        # Addresses come only from the exact locally spawned --fixture image.
        # This is not an observer input and cannot select a game address.
        result = {}
        for name, value in self.ready['fixture_diagnostic_addresses'].items():
            size = 8 if name.startswith('last_dr') else 4
            buffer = ctypes.create_string_buffer(size)
            got = ctypes.c_size_t()
            assert K.ReadProcessMemory(int(self.process._handle), int(value, 16), buffer,
                                       size, ctypes.byref(got)) and got.value == size
            result[name] = int.from_bytes(buffer.raw, 'little')
        return result

    def contained(self, observer):
        target_handle = int(self.process._handle)
        state = K.WaitForSingleObject(target_handle, 0)
        assert state in (0, 258), ('target_liveness_unknown', state)
        accepted, request_error = False, None
        if state != 0:
            accepted = bool(K.TerminateProcess(target_handle, 73))
            if not accepted:
                request_error = ctypes.get_last_error()
                # Natural exit can win between the first wait and the API.
                # An error alone never authorizes observer termination.
                assert K.WaitForSingleObject(target_handle, 0) == 0, ('termination_unverified', request_error)
        before = K.WaitForSingleObject(int(self.process._handle), 30)
        if observer.poll() is None:
            observer.kill()
        out, error = observer.communicate(timeout=3)
        self.process.wait(timeout=3)
        assert K.WaitForSingleObject(int(self.process._handle), 0) == 0
        return {'target_termination_accepted': accepted, 'target_signaled_before_helper': before == 0,
                'target_termination_error': request_error, 'target_already_signaled_at_entry': state == 0,
                'helper_exit_code': observer.returncode, 'target_signaled_after_helper': True,
                'target_exit_code': self.process.returncode, 'completed_success_output': False if not out else None,
                'helper_stdout': out, 'helper_stderr': error,
                'method': 'original_target_handle_request_then_original_helper_handle_cleanup'}

    def close(self):
        self.cancel_probe()
        try:
            for child in reversed(self.children):
                if child.poll() is None:
                    try:
                        child.communicate(timeout=3)
                    except subprocess.TimeoutExpired:
                        if K.WaitForSingleObject(int(self.process._handle), 0) == 0:
                            # The original target is already signaled: no new
                            # target termination request or path/PID reopen.
                            child.kill()
                            child.communicate(timeout=3)
                        else:
                            self.contained(child)
            super().close()
        finally:
            if self.worker:
                K.CloseHandle(self.worker)
            self.worker = None


def preflight_proof(rows):
    records = select(rows, 'ui_probe_thread_preflight')
    assert records
    identities = set()
    for row in records:
        identity = row['thread_id'], row['creation_filetime']
        assert identity not in identities
        identities.add(identity)
        assert row['context_available'] and row['suspend_count_restored']
        assert row['resume_prior_count'] == row['suspend_count_before'] + 1
        assert row['remaining_suspend_count'] == row['suspend_count_before']
        assert row['exception_delivery_verified'] is False
    for row in select(rows, 'ui_probe_thread_armed'):
        matched = [r for r in records if (r['thread_id'], r['creation_filetime']) ==
                   (row['thread_id'], row['creation_filetime'])]
        assert row['preflight_suspend_count'] == (matched[0]['suspend_count_before'] if matched else None)
        assert row['verified'] and row['exception_delivery_verified'] is False
    return records


def run(binary, output):
    began = time.monotonic()
    source = Path(__file__).with_name('ui_event_probe.cpp')
    digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    inputs = [source, Path(__file__), binary]
    report = {'schema': 1, 'scope': 'own_fixture_only', 'game_connected': False,
              'actual_game_failure_cause_verified': False, 'complete': False, 'tests': [],
              'safe_game_attach_supported': False, 'whole_restoration_problem_resolved': False,
              'sources_before': {str(p): digest(p) for p in inputs}}
    output.parent.mkdir(parents=True, exist_ok=True)
    def save():
        report['elapsed_seconds'] = time.monotonic() - began
        output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    def record(name, **details):
        report['tests'].append({'name': name, 'passed': True, **details})
        save()
    save()
    try:
        for fault in ('CreateEventW', 'OpenThread', 'GetThreadTimes'):
            created = []
            original_init = Fixture.__init__
            original_api = getattr(K, fault)
            calls = 0
            def captured_init(fixture, path):
                original_init(fixture, path)
                created.append(fixture)
            def failed_api(*args):
                nonlocal calls
                calls += 1
                # Preserve the two original events and one new event, then
                # fail during the added acquisition phase.
                return 0 if fault != 'CreateEventW' or calls == 4 else original_api(*args)
            with patch.object(Fixture, '__init__', captured_init), patch.object(K, fault, failed_api):
                try:
                    DeliveryFixture(binary)
                except AssertionError:
                    pass
                else:
                    raise AssertionError('constructor failure not injected')
            assert len(created) == 1
            f = created[0]
            assert f.process.poll() == 0 and K.WaitForSingleObject(int(f.process._handle), 0) == 0
            assert f.worker is None
            flags = W.DWORD()
            assert all(not K.GetHandleInformation(handle, ctypes.byref(flags)) for handle in f.events)
            record('harness_constructor_failure_cleans_owned_child_and_handles_' + fault,
                   original_target_exit_code=f.process.returncode, event_handles_closed=len(f.events),
                   observer_never_started=True)

        f = DeliveryFixture(binary)
        surrogate = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True,
                                     creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        f.children.append(surrogate)
        try:
            f.process.stdin.write('quit\n'); f.process.stdin.flush()
            f.process.wait(timeout=3)
            assert K.WaitForSingleObject(int(f.process._handle), 0) == 0 and surrogate.poll() is None
            f.close()
            assert surrogate.poll() is not None and f.worker is None
            record('harness_already_exited_original_target_allows_owned_surrogate_cleanup',
                   target_exit_code=f.process.returncode, surrogate_exit_code=surrogate.returncode,
                   surrogate_attached=False, original_target_signaled_before_surrogate_cleanup=True)
        finally:
            if surrogate.poll() is None:
                # This surrogate never attaches. It is our direct child.
                surrogate.kill(); surrogate.communicate(timeout=3)

        for race in ('after_close_liveness_gate', 'before_termination_api_returns'):
            f = DeliveryFixture(binary)
            surrogate = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'],
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         text=True,
                                         creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            f.children.append(surrogate)
            target_handle = int(f.process._handle)
            try:
                if race == 'after_close_liveness_gate':
                    f.process.stdin.write('quit\n'); f.process.stdin.flush(); f.process.wait(timeout=3)
                    native_wait = K.WaitForSingleObject
                    first_target_wait = True
                    def stale_gate(handle, timeout):
                        nonlocal first_target_wait
                        if int(handle) == target_handle and first_target_wait:
                            first_target_wait = False
                            return 258
                        return native_wait(handle, timeout)
                    with patch.object(K, 'WaitForSingleObject', stale_gate):
                        f.close()
                    assert not first_target_wait
                    details = {'target_termination_requested': False}
                else:
                    def natural_exit(*_):
                        f.process.stdin.write('quit\n'); f.process.stdin.flush(); f.process.wait(timeout=3)
                        ctypes.set_last_error(5)
                        return 0
                    with patch.object(K, 'TerminateProcess', natural_exit):
                        details = f.contained(surrogate)
                    assert details['target_termination_accepted'] is False
                    assert details['target_termination_error'] == 5
                    assert details['target_signaled_before_helper'] and details['target_exit_code'] == 0
                    f.close()
                assert surrogate.poll() is not None and f.worker is None
                details.update(surrogate_attached=False, target_exit_code=f.process.returncode,
                               surrogate_exit_code=surrogate.returncode)
                record('harness_natural_target_exit_race_' + race, **details)
            finally:
                if surrogate.poll() is None:
                    surrogate.kill(); surrogate.communicate(timeout=3)
                if f.worker is not None:
                    f.close()

        with DeliveryFixture(binary) as f:
            f.send('conflict')
            before = f.send('snapshot')
            rows = f.finish(f.start(), 2)
            after = f.send('snapshot')
            assert before['threads'] == after['threads']
            preflights = preflight_proof(rows)
            worker = next(r for r in preflights if r['thread_id'] == f.ready['worker_tid'])
            assert worker['suspend_count_before'] == 1 and worker['debug_state_conflict']
            final = select(rows, 'ui_probe_finished')[-1]
            assert final['no_attach_verified'] and not final['attached_once']
            record('preflight_logs_original_external_suspend_and_conflict_without_attach', rows=rows, before=before, after=after)

        for mode in ('quiet', 'hot_before_attach'):
            with DeliveryFixture(binary) as f:
                before = f.send('snapshot')
                if mode == 'hot_before_attach':
                    f.send('run-hot')
                    for _ in range(100):
                        running = f.send('snapshot')
                        if running['calls']:
                            break
                        time.sleep(.002)
                    assert running['calls'] > 0
                else:
                    running = before
                observer = f.start(**{'--max-ms': '200', '--max-hits': '3'})
                f.wait_armed(observer)
                rows = f.finish(observer)
                after = f.send('snapshot')
                final = verify_cleanup(rows, before, after)
                preflight_proof(rows)
                assert final['disarm_registers_verified'] and not final['exception_delivery_uncertain']
                assert final['all_threads_exception_delivery_verified'] is False
                assert after['own_site_exceptions'] == 0
                assert final['hits'] == (3 if mode == 'hot_before_attach' else 0)
                record(mode + '_visible_debug_queue_control', rows=rows, before=before, before_attach=running, after=after)

        for mode in ('external_before_attach', 'external_after_arm', 'synthetic_exact_site_b0_clear',
                     'external_discovery_first_failure', 'external_discovery_second_failure'):
            with DeliveryFixture(binary) as f:
                original = f.context()
                if mode.startswith('external_') and mode != 'external_after_arm':
                    f.send('hold-thread')
                options = {'--max-ms': '2000'}
                if mode == 'synthetic_exact_site_b0_clear':
                    options['--fixture-cleanup-fault'] = 'ambiguous-site'
                elif mode.startswith('external_discovery_'):
                    options['--fixture-cleanup-fault'] = mode.replace('external_', '').replace('_failure', '').replace('_', '-')
                observer = f.start(**options)
                f.wait_armed(observer)
                if mode == 'external_after_arm':
                    f.send('hold-thread')
                f.cancel_probe()
                assert K.WaitForSingleObject(f.diagnostics['recovery'], 2500) == 0
                reason = 'uncertain_site' if mode == 'synthetic_exact_site_b0_clear' else 'uncertain_suspend'
                assert K.WaitForSingleObject(f.diagnostics[reason], 0) == 0
                assert K.WaitForSingleObject(f.diagnostics['uncertain_dr_restored'], 0) == 0
                held = f.context()
                assert held['registers'] == original['registers']
                assert held['suspend_count_before'] == (1 if mode == 'synthetic_exact_site_b0_clear' else 2)
                counters = f.counters()
                assert counters['escaped'] == 0
                containment = f.contained(observer)
                assert containment['target_termination_accepted'] and containment['target_exit_code'] == 73
                assert containment['completed_success_output'] is False
                record(mode + '_registers_restored_but_delivery_unverified', original=original,
                       hold_context=held, counters=counters, recovery_hold=True,
                       synthetic_context_injection=mode == 'synthetic_exact_site_b0_clear', **containment)

        # The fixture alone requests non-delivery for its own worker. The
        # observer neither queries nor disables that setting. A caught #DB
        # inside the target is a concrete counterexample to queue-timeout proof.
        for mode in ('hidden_before_arm_run', 'hidden_hot_before_attach_1',
                     'hidden_hot_before_attach_2', 'hidden_hot_before_attach_3'):
            with DeliveryFixture(binary) as f:
                configured = f.send('hide-worker')
                assert configured['native_status'] == '0x0', configured
                before = f.send('snapshot')
                if mode.startswith('hidden_hot_before_attach'):
                    f.send('run-hot')
                    deadline = time.monotonic() + 1
                    while True:
                        started = f.send('snapshot')
                        if started['calls']:
                            break
                        assert time.monotonic() < deadline
                observer = f.start(**{'--max-ms': '150'})
                f.wait_armed(observer)
                if mode == 'hidden_before_arm_run':
                    f.send('run')
                # Drain stdout while waiting: this observer deliberately buffers
                # raw records until detach, and a Windows pipe may otherwise
                # block its final flush even after successful cleanup.
                try:
                    stdout, stderr = observer.communicate(timeout=2)
                except subprocess.TimeoutExpired:
                    stdout = stderr = None
                counters = f.counters()
                if stdout is None:
                    held = f.context()
                    recovery_signaled = K.WaitForSingleObject(f.diagnostics['recovery'], 0) == 0
                    containment = f.contained(observer)
                    record(mode + '_incompatible_delivery_contained', configured=configured, before=before,
                           counters=counters, hold_context=held, recovery_event_signaled=recovery_signaled,
                           native_completion_deadline_exceeded=not recovery_signaled,
                           independently_caught_target_db=counters['escaped'] > 0,
                           verification_class='unsupported_condition_observation', safe_cleanup_verified=False,
                           pass_scope='containment_of_unsupported_condition_not_cleanup_acceptance',
                           expected_game_failure_cause=False, **containment)
                else:
                    assert observer.returncode == 0 and not stderr, (observer.returncode, stdout, stderr)
                    rows = [json.loads(line) for line in stdout.splitlines()]
                    after = f.send('snapshot')
                    preflight_proof(rows)
                    final = select(rows, 'ui_probe_finished')[-1]
                    # This is an explicitly unsupported condition: record and
                    # compare the independent target context before asserting.
                    # A queued target VEH can reapply old DR after the helper's
                    # last frozen readback. Never convert that into a safe pass.
                    expected = {r['thread_id']: r['registers'] for r in before['threads']}
                    actual_restored = all(dr_effective_equal(r['registers'], expected[r['thread_id']])
                                          for r in after['threads'] if r['thread_id'] in expected)
                    report['tests'].append({'name': mode + '_unsupported_observation', 'passed': False,
                        'verification_class': 'unsupported_condition_observation',
                        'configured': configured, 'before': before, 'after': after,
                        'rows': rows, 'counters': counters, 'post_detach_registers_match': actual_restored,
                        'recorded_restoration_claim_refuted_after_detach': not actual_restored,
                        'safe_cleanup_verified': False, 'unsupported_delivery_condition_reproduced': True})
                    save()
                    assert final['cleanup_verified'] and final['restoration_verified'] and final['detached']
                    assert final['hits'] == 0 and final['forwarded_exceptions'] == 0
                    assert final['all_threads_exception_delivery_verified'] is False
                    assert final['post_detach_thread_context_verified'] is False
                    assert final['exception_context_reapplication_excluded'] is False
                    assert counters['escaped'] > 0 and counters['last_tid'] == f.ready['worker_tid'], counters
                    report['tests'][-1]['passed'] = True
                    report['tests'][-1]['pass_scope'] = 'incompatibility_counterexample_observed_not_cleanup_acceptance'
                    save()
        report['sources_after'] = {str(p): digest(p) for p in inputs}
        assert report['sources_before'] == report['sources_after']
        report['regression_pass_count'] = sum(t.get('verification_class') != 'unsupported_condition_observation'
                                              for t in report['tests'])
        report['unsupported_condition_observations'] = sum(t.get('verification_class') == 'unsupported_condition_observation'
                                                          for t in report['tests'])
        report['outcome'] = 'diagnostics_complete_unsupported_delivery_conditions_remain'
        report['complete'] = True
        save()
    except BaseException as error:
        report['failure'] = {'type': type(error).__name__, 'message': str(error)}
        report['sources_after'] = {str(p): digest(p) for p in inputs}
        save()
        raise
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--probe', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError('output_exists')
    report = run(args.probe.resolve(strict=True), args.output)
    print(json.dumps({k: v for k, v in report.items() if k != 'tests'}))


if __name__ == '__main__':
    main()
