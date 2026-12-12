"""Own fixture concurrency regression for exceptions queued before DR restore."""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes as W
import hashlib
import json
from pathlib import Path
import time

from native.test_ui_event_probe import own_fixture, select, verify_cleanup, K

K.TerminateProcess.argtypes, K.TerminateProcess.restype = [W.HANDLE, W.UINT], W.BOOL
K.CheckRemoteDebuggerPresent.argtypes, K.CheckRemoteDebuggerPresent.restype = [W.HANDLE, ctypes.POINTER(W.BOOL)], W.BOOL


def run(binary, output, *, attempts, expect_escaped):
    report = {'schema': 1, 'scope': 'own_fixture_only', 'game_connected': False,
        'binary': str(binary), 'sha256': hashlib.sha256(binary.read_bytes()).hexdigest(),
        'expected_legacy_escape': expect_escaped, 'complete': False, 'tests': []}
    output.parent.mkdir(parents=True, exist_ok=True)
    def save():
        output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    save()
    try:
        for index in range(attempts):
            with own_fixture(binary) as f:
                f.send('prepare-burst')
                before = f.send('snapshot')
                assert len(before['threads']) == 17
                probe = f.start(**{'--fixture-cancel-at-own-hit': '1'})
                f.wait_armed(probe)
                f.send('run-burst')
                stdout, stderr = probe.communicate(timeout=5)
                rows = [json.loads(line) for line in stdout.splitlines()]
                # Observe exceptions delivered after cleanup and detach; the
                # fixture handler contains them instead of masking the counter.
                time.sleep(0.04)
                after = f.send('snapshot')
                finished = select(rows, 'ui_probe_finished')[-1]
                assert finished['reason'] == 'cancelled'
                report['tests'].append({'index': index, 'before': before, 'after': after,
                    'raw': rows, 'escaped': after['own_site_exceptions'],
                    'zero_dr_escaped': after['zero_dr_own_site_exceptions'], 'helper_exit_code': probe.returncode})
                save()
                if not expect_escaped:
                    assert probe.returncode == 0 and not stderr, (probe.returncode, select(rows, 'ui_probe_cleanup_error'))
                    verify_cleanup(rows, before, after)
                    assert after['own_site_exceptions'] == 0, ('escaped', after['own_site_exceptions'])
                    assert finished['cleanup_debug_events_drained'] is True
                    assert finished['cleanup_queue_quiescent'] is True
                    assert not select(rows, 'ui_probe_cleanup_error')
        report['escaped_total'] = sum(t['escaped'] for t in report['tests'])
        report['zero_dr_escaped_total'] = sum(t['zero_dr_escaped'] for t in report['tests'])
        if expect_escaped:
            assert report['escaped_total'] > 0, 'legacy queued exception not reproduced'
        else:
            for command in ('exception', 'foreign-break', 'foreign-single'):
                with own_fixture(binary) as f:
                    before = f.send('snapshot')
                    probe = f.start(**{'--fixture-cancel-at-foreign-exception': '1'})
                    f.wait_armed(probe)
                    f.send(command)
                    rows = f.finish(probe)
                    time.sleep(.02)
                    after = f.send('snapshot')
                    finished = verify_cleanup(rows, before, after)
                    assert finished['reason'] == 'cancelled' and after['handled_exceptions'] == 1
                    assert after['own_site_exceptions'] == 0
                    forwarded = [r for r in select(rows, 'ui_probe_cleanup_event') if r['classification'] == 'foreign_exception_forwarded']
                    assert len(forwarded) == 1 and forwarded[0]['continue_status'] == 'DBG_EXCEPTION_NOT_HANDLED'
                    assert forwarded[0]['continue_verified'] is True
                    report['tests'].append({'name': 'cleanup_forwards_' + command, 'raw': rows, 'before': before, 'after': after})
                    save()
            for fault in ('drain-event', 'drain-timeout', 'final-restore'):
                with own_fixture(binary) as f:
                    f.send('prepare-burst')
                    recovery = K.CreateEventW(None, True, False,
                        'Local\\EliteUiProbe_' + f.ready['nonce'][:32] + '_recovery')
                    assert recovery
                    f.events.append(recovery)
                    probe = f.start(**{'--fixture-cancel-at-own-hit': '1', '--fixture-cleanup-fault': fault})
                    f.wait_armed(probe)
                    # A successful fault hold freezes the command thread too;
                    # do not wait for that thread's acknowledgement.
                    f.process.stdin.write('run-burst\n')
                    f.process.stdin.flush()
                    assert K.WaitForSingleObject(recovery, 3000) == 0
                    assert probe.poll() is None and f.process.poll() is None
                    present = W.BOOL(False)
                    assert K.CheckRemoteDebuggerPresent(int(f.process._handle), ctypes.byref(present)) and present.value
                    # Use only the original Popen handles, in the guardian's
                    # authorized fallback order. Termination request acceptance
                    # does not itself mean the debuggee has signaled.
                    accepted = bool(K.TerminateProcess(int(f.process._handle), 71))
                    assert accepted, ctypes.get_last_error()
                    before_helper = K.WaitForSingleObject(int(f.process._handle), 30)
                    probe.kill()
                    stdout, stderr = probe.communicate(timeout=3)
                    f.process.wait(timeout=3)
                    assert not stdout and not stderr
                    assert K.WaitForSingleObject(int(f.process._handle), 0) == 0
                    assert probe.returncode != 0 and f.process.returncode == 71
                    report['tests'].append({'name': 'drain_failure_requires_external_target_termination_' + fault,
                        'target_termination_accepted': accepted, 'target_signal_before_helper_kill': before_helper == 0,
                        'target_signal_after_helper_kill': True, 'target_exit_code': f.process.returncode,
                        'helper_exit_code': probe.returncode, 'completed_success_output': False,
                        'native_recovery_hold_event_observed': True,
                        'debugger_present_during_hold': True,
                        'containment_method': 'original_fixture_handle_termination_then_original_helper_handle_termination'})
                    save()
        report['complete'] = True
        save()
    except BaseException as error:
        report['failure'] = {'type': type(error).__name__, 'message': str(error)}
        save()
        raise
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--probe', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--attempts', type=int, default=5)
    parser.add_argument('--expect-escaped', action='store_true')
    args = parser.parse_args()
    if args.output.exists() or not 1 <= args.attempts <= 100:
        raise ValueError('output_exists_or_invalid_attempt_count')
    report = run(args.probe.resolve(strict=True), args.output, attempts=args.attempts,
                 expect_escaped=args.expect_escaped)
    print(json.dumps({k: v for k, v in report.items() if k != 'tests'}))


if __name__ == '__main__':
    main()
