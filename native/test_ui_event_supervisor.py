"""Only locally created fixture/helper/owner children; no game or external PID."""
from __future__ import annotations

import argparse
import contextlib
import copy
import ctypes
from ctypes import wintypes as W
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import threading
import tempfile
import time
from unittest.mock import patch

from native.ui_event_supervisor import (FIXTURE_PATH, FIXTURE_SHA256, FALLBACK_EXIT,
    FixtureSupervisor, HeldProcess, K, NO_WINDOW, SupervisorError, api, verified_cleanup, main as supervisor_main)


class ThreadEntry(ctypes.Structure):
    _fields_ = [('dwSize', W.DWORD), ('cntUsage', W.DWORD), ('th32ThreadID', W.DWORD),
        ('th32OwnerProcessID', W.DWORD), ('tpBasePri', W.LONG), ('tpDeltaPri', W.LONG), ('dwFlags', W.DWORD)]


api('CreateToolhelp32Snapshot', [W.DWORD, W.DWORD], W.HANDLE)
api('Thread32First', [W.HANDLE, ctypes.POINTER(ThreadEntry)], W.BOOL)
api('Thread32Next', [W.HANDLE, ctypes.POINTER(ThreadEntry)], W.BOOL)
api('OpenThread', [W.DWORD, W.BOOL, W.DWORD], W.HANDLE)
api('GetProcessIdOfThread', [W.HANDLE], W.DWORD)
api('SuspendThread', [W.HANDLE], W.DWORD)


def freeze_exact_owned_helper(supervisor):
    """Test-only hang injection; never open a thread outside this held child."""
    helper = supervisor.helper
    assert helper.matches() and helper.status() == 'running'
    snapshot = K.CreateToolhelp32Snapshot(4, 0)
    assert snapshot not in (None, ctypes.c_void_p(-1).value)
    handles = []
    try:
        entry = ThreadEntry()
        entry.dwSize = ctypes.sizeof(entry)
        present = K.Thread32First(snapshot, ctypes.byref(entry))
        while present:
            if entry.th32OwnerProcessID == helper.expected.pid:
                handle = K.OpenThread(0x100000 | 0x800 | 2, False, entry.th32ThreadID)
                assert handle and K.GetProcessIdOfThread(handle) == helper.expected.pid
                handles.append(handle)
            present = K.Thread32Next(snapshot, ctypes.byref(entry))
        assert 1 <= len(handles) <= 4 and helper.matches()
        for handle in handles:
            assert K.SuspendThread(handle) != 0xffffffff
        return len(handles)
    finally:
        for handle in handles:
            K.CloseHandle(handle)
        K.CloseHandle(snapshot)


def baseline(snapshot):
    return {t['thread_id']: (t['registers'], t['suspend_count_before']) for t in snapshot['threads']}


def containment(report):
    assert report['outcome'] == 'contained_by_fixture_termination', report
    assert report['restoration_verified'] is False
    assert report['target_exit']['signaled'] is True and report['target_exit']['exit_code'] == FALLBACK_EXIT
    names = [e['event'] for e in report['events']]
    assert names.index('target_termination_request_verified') < names.index('helper_cleanup_verified') < names.index('target_exit_verified'), names
    assert report['game_connected'] is False and report['product_eligible'] is False


def run(checkpoint=lambda results: None, artifact_dir=None):
    results = []
    def passed(name, **details):
        results.append({'name': name, 'passed': True, **details})
        checkpoint(results)

    for foreign in (Path(sys.executable), FIXTURE_PATH.parent / 'EliteDangerous64.exe'):
        with patch('native.ui_event_supervisor.subprocess.Popen') as spawn:
            try:
                FixtureSupervisor(foreign)
            except SupervisorError as error:
                assert str(error) == 'only_pinned_fixture_path_permitted'
            else:
                raise AssertionError('foreign executable accepted')
            spawn.assert_not_called()
    passed('foreign_and_game_named_paths_refused_before_process_creation')

    with patch('native.ui_event_supervisor.FIXTURE_SHA256', '0' * 64), patch('native.ui_event_supervisor.subprocess.Popen') as spawn:
        try:
            FixtureSupervisor()
        except SupervisorError as error:
            assert str(error) == 'fixture_sha256_not_pinned'
        else:
            raise AssertionError('wrong fixture hash accepted')
        spawn.assert_not_called()
    passed('unknown_binary_hash_refused_before_process_creation')

    with FixtureSupervisor() as s:
        before = s.fixture_command('snapshot')
        stop = threading.Event()
        report = s.supervise(stop=stop, on_armed=lambda _: stop.set())
        assert report['outcome'] == 'restored_target_alive' and report['reason'] == 'stop_requested', report
        assert report['restoration_verified'] and report['target_alive_verified']
        after = s.fixture_command('snapshot')
        assert not after['debugger_present'] and baseline(before) == baseline(after)
        normal = copy.deepcopy(report)
    passed('normal_stop_verifies_cleanup_detach_and_target_liveness', report=report, before=before, after=after)

    # Read-only owner capabilities monitor both worker and higher-level owner.
    for selected in (0, 1):
        children = [subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], creationflags=NO_WINDOW) for _ in range(2)]
        owners = []
        try:
            owners = [HeldProcess(child) for child in children]
            with FixtureSupervisor() as s:
                def end_owner(_):
                    children[selected].kill()
                    children[selected].wait(timeout=2)
                report = s.supervise(owners=(owner for owner in owners), on_armed=end_owner)
                assert report['outcome'] == 'restored_target_alive' and report['reason'] == 'owner_ended_or_unverified', report
                assert report['restoration_verified'] and s.target.status() == 'running'
            passed(('worker' if selected == 0 else 'upper_owner') + '_exit_requests_normal_cancel', report=report)
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=2)
            for owner in owners:
                owner.close()

    with FixtureSupervisor() as s:
        report = s.supervise(timeout=0.7)
        assert report['outcome'] == 'restored_target_alive' and report['reason'] == 'observation_timeout', report
    passed('observation_timeout_uses_normal_cancel', report=report)

    with FixtureSupervisor() as s:
        def kill_helper(item):
            item.helper_child.kill()
            item.helper_child.wait(timeout=2)
        report = s.supervise(on_armed=kill_helper)
        containment(report)
    passed('abrupt_armed_helper_death_terminates_exact_fixture', report=report)

    with FixtureSupervisor() as s:
        start = s._start_helper
        def kill_before_arm():
            start()
            s.helper_child.kill()
            s.helper_child.wait(timeout=2)
        with patch.object(s, '_start_helper', side_effect=kill_before_arm):
            report = s.supervise()
        containment(report)
    passed('helper_early_death_before_armed_is_not_restoration', report=report)

    with FixtureSupervisor() as s:
        stop, frozen = threading.Event(), []
        def hang_helper(item):
            frozen.append(freeze_exact_owned_helper(item))
            stop.set()
        report = s.supervise(stop=stop, cancel_grace=0.15, on_armed=hang_helper)
        containment(report)
        assert report['reason'] == 'helper_cancel_timeout'
        assert report['target_state_before_helper_cleanup'] == 'running', report
    passed('unresponsive_helper_request_then_helper_cleanup_then_target_signal', report=report, suspended_helper_threads=frozen[0])

    # Refuse forced helper cleanup when the target termination request fails.
    # The patch only injects a FALSE API return; it does not kill any process.
    with FixtureSupervisor() as s:
        stop = threading.Event()
        def hang_for_request_failure(item):
            freeze_exact_owned_helper(item)
            stop.set()
        native_terminate = K.TerminateProcess
        try:
            with patch('native.ui_event_supervisor.K.TerminateProcess', return_value=0) as terminate:
                report = s.supervise(stop=stop, cancel_grace=0.1, on_armed=hang_for_request_failure)
                assert report['outcome'] == 'uncontained_failure' and report['helper_cleanup_deferred'], report
                assert not report['restoration_verified']
                assert terminate.call_count == 1 and terminate.call_args.args[0] == s.target.handle
                assert s.helper.status() == s.target.status() == 'running'
                failed_request = copy.deepcopy(report)
        finally:
            # Remove only the injected failure and explicitly recover both
            # owned handles. Preserve the failed observation separately.
            assert K.TerminateProcess is native_terminate
            recovered = s._fallback('test_request_failure_removed_explicit_recovery')
        containment(recovered)
    passed('failed_target_request_cannot_authorize_helper_kill', failed_attempt=failed_request, recovery=recovered)

    with FixtureSupervisor() as s:
        stop = threading.Event()
        def hang_for_identity_failure(item):
            freeze_exact_owned_helper(item)
            stop.set()
        original_matches = s.target.matches
        # First arm using the real identity gate, then inject the unknown only
        # in the subsequent target termination identity check.
        def arm_then_unknown(item):
            hang_for_identity_failure(item)
            item.target.matches = lambda expected=None: False
        try:
            with patch('native.ui_event_supervisor.K.TerminateProcess', wraps=K.TerminateProcess) as terminate:
                report = s.supervise(stop=stop, cancel_grace=0.1, on_armed=arm_then_unknown)
                assert report['outcome'] == 'uncontained_failure' and report['helper_cleanup_deferred']
                terminate.assert_not_called()
                unknown_identity = copy.deepcopy(report)
        finally:
            s.target.matches = original_matches
            recovered = s._fallback('test_identity_failure_removed_explicit_recovery')
        containment(recovered)
    passed('unknown_target_identity_never_kills_helper_or_target', failed_attempt=unknown_identity, recovery=recovered)

    with FixtureSupervisor() as s:
        def callback_error(_):
            raise ValueError('owned_test_callback_failure')
        report = s.supervise(on_armed=callback_error)
        assert report['outcome'] == 'restored_target_alive' and report['restoration_verified'], report
        assert report['supervisor_error'] == 'owned_test_callback_failure'
    passed('python_callback_error_requests_verified_normal_cleanup', report=report)

    with FixtureSupervisor() as s:
        with patch('native.ui_event_supervisor.K.TerminateProcess', wraps=K.TerminateProcess) as terminate:
            report = s.supervise(on_armed=lambda item: item.fixture_command('quit'))
            assert report['outcome'] == 'contained_by_fixture_termination', report
            assert report['target_termination_request'] == {'request_accepted': False, 'already_signaled': True}
            assert report['target_exit']['signaled'] and report['target_exit']['exit_code'] == 0
            assert report['restoration_verified'] is False
            terminate.assert_not_called()
    passed('naturally_exited_target_uses_held_signal_without_image_requery_or_kill', report=report)

    with FixtureSupervisor() as s:
        # The real fixture exits between the liveness check and the API return.
        # Only TerminateProcess's return is injected, not a successful request.
        def natural_exit_wins(handle, code):
            assert handle == s.target.handle
            s.fixture_command('quit')
            s.target.wait_exit()
            ctypes.set_last_error(5)
            return 0
        with patch('native.ui_event_supervisor.K.TerminateProcess', side_effect=natural_exit_wins) as terminate:
            proof = s.target.request_termination(s.target.expected)
            assert proof == {'request_accepted': False, 'already_signaled': True}
            terminate.assert_called_once()
        with patch.object(s.target, 'matches', side_effect=AssertionError('dead_image_must_not_be_queried')):
            assert s.target.request_termination(s.target.expected) == proof
    passed('natural_exit_race_api_failure_resolves_only_from_original_handle_signal', request=proof)

    s = FixtureSupervisor()
    s.__enter__()
    try:
        stop = threading.Event()
        report = s.supervise(stop=stop, on_armed=lambda _: stop.set())
        assert report['restoration_verified'] is True
        with patch.object(s, 'fixture_command', side_effect=OSError('injected_fixture_quit_failure')):
            s.__exit__(None, None, None)
        assert report['outcome'] == 'restored_target_alive'
        assert report['completion_verified'] is False and s.resources_retained
        assert s.target.status() == 'running'
        failed_teardown = copy.deepcopy(report)
        temporary_parent = Path(artifact_dir or FIXTURE_PATH.parents[2] / 'runtime/plans/ui-event-supervisor').resolve()
        with tempfile.TemporaryDirectory(dir=temporary_parent) as directory:
            assert Path(directory).resolve().parent == temporary_parent
            output = Path(directory) / 'cli-teardown-failure.json'
            # CLI result routing only; no additional child is created here.
            with patch('native.ui_event_supervisor.FixtureSupervisor') as factory, contextlib.redirect_stdout(io.StringIO()):
                fake = factory.return_value
                fake.__enter__.return_value = fake
                fake.supervise.return_value = copy.deepcopy(failed_teardown)
                assert supervisor_main(['--output', str(output)]) == 2
            cli_failure = json.loads(output.read_text())
            assert cli_failure['completion_verified'] is False
            assert cli_failure['recovery_handles_survive_cli_exit'] is False
    finally:
        # This test retains its live supervisor object and explicitly retries
        # after removing the artificial quit failure; standalone CLI cannot.
        s.__exit__(None, None, None)
    assert s.report['completion_verified'] is True and not s.resources_retained
    passed('teardown_failure_preserves_restoration_but_cli_returns_nonzero',
        failed_attempt=failed_teardown, cli_result=cli_failure, recovery=copy.deepcopy(s.report))

    with FixtureSupervisor() as first, FixtureSupervisor() as second:
        with patch('native.ui_event_supervisor.K.TerminateProcess', wraps=K.TerminateProcess) as terminate:
            for wrong in (replace(first.target.expected, creation=1), second.target.expected):
                try:
                    first.target.terminate_verified(wrong)
                except SupervisorError as error:
                    assert str(error) == 'termination_identity_mismatch_or_unverified'
                else:
                    raise AssertionError('mismatched termination accepted')
            terminate.assert_not_called()
        assert first.target.status() == second.target.status() == 'running'
    passed('wrong_creation_and_substituted_pid_cannot_redirect_held_handle_termination', actual_pid_reuse_not_simulated=True)

    with FixtureSupervisor() as s:
        with patch.object(s.target, 'matches', return_value=False), patch('native.ui_event_supervisor.K.TerminateProcess', wraps=K.TerminateProcess) as terminate:
            try:
                s.target.terminate_verified(s.target.expected)
            except SupervisorError:
                pass
            else:
                raise AssertionError('unknown identity accepted')
            terminate.assert_not_called()
        assert s.target.status() == 'running'
    passed('unverifiable_current_identity_forbids_termination')

    with FixtureSupervisor() as s:
        stop = threading.Event()
        stop.set()
        report = s.supervise(stop=stop)
        assert report['outcome'] == 'not_started' and s.helper is None
    passed('pre_stop_does_not_start_helper', report=report)

    rows = normal['helper_records']
    expected = normal['target']
    from native.ui_event_supervisor import Identity
    expected = Identity(expected['pid'], int(expected['creation']), expected['path'])
    variants = []
    variants.append(rows[:-1])
    variants.append([None])
    v = copy.deepcopy(rows);v[-1]['payload'] = None;variants.append(v)
    v = copy.deepcopy(rows);v[0]['schema'] = True;variants.append(v)
    v = copy.deepcopy(rows);v[-1]['payload']['cleanup_verified'] = False;variants.append(v)
    v = copy.deepcopy(rows);v[-1]['payload']['detached'] = None;variants.append(v)
    v = copy.deepcopy(rows);v[0]['payload']['creation_filetime'] = '1';variants.append(v)
    v = copy.deepcopy(rows);v.append(copy.deepcopy(v[-1]));variants.append(v)
    v = copy.deepcopy(rows)
    next(r for r in v if r['kind'] == 'ui_probe_thread_restored')['payload']['registers']['dr0'] = '0x1'
    variants.append(v)
    v = copy.deepcopy(rows)
    next(r for r in v if r['kind'] == 'ui_probe_thread_restored')['payload']['thread_id'] = []
    variants.append(v)
    v = copy.deepcopy(rows)
    for r in v:
        if r['kind'] in ('ui_probe_thread_saved', 'ui_probe_thread_restored'):
            r['payload']['registers'] = {}
    variants.append(v)
    for variant in variants:
        assert not verified_cleanup(variant, expected, FIXTURE_SHA256, 0)
    assert not verified_cleanup(rows, expected, FIXTURE_SHA256, 2)
    passed('incomplete_mismatched_or_failed_helper_results_do_not_certify_restoration', variants=len(variants) + 1)
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise SupervisorError('output_exists')
    started = time.monotonic()
    report = {'schema': 1, 'scope': 'locally_created_pinned_fixtures_and_owners_only', 'game_connected': False,
        'fixture_sha256': hashlib.sha256(FIXTURE_PATH.read_bytes()).hexdigest(),
        'complete': False, 'passed': 0, 'elapsed_seconds': 0, 'tests': [],
        'instantaneous_failure_containment_proven': False, 'supervisor_abrupt_exit_recovery': 'unimplemented'}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    def checkpoint(tests):
        report.update(passed=len(tests), elapsed_seconds=time.monotonic() - started, tests=tests)
        args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    try:
        tests = run(checkpoint, args.output.parent)
        report['complete'] = True
        checkpoint(tests)
    except BaseException as error:
        report['failure'] = {'type': type(error).__name__, 'message': str(error)}
        checkpoint(report['tests'])
        raise
    print(json.dumps({k: v for k, v in report.items() if k != 'tests'}))


if __name__ == '__main__':
    main()
