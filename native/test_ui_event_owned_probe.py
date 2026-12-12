"""New native start/owner gates on Popen-owned fixtures only; never game attach."""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes as W
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

from native.test_ui_event_probe import Fixture, K, NO_WINDOW, select, verify_cleanup

K.GetCurrentProcess.argtypes, K.GetCurrentProcess.restype = [], W.HANDLE
K.DuplicateHandle.argtypes = [W.HANDLE, W.HANDLE, W.HANDLE, ctypes.POINTER(W.HANDLE), W.DWORD, W.BOOL, W.DWORD]
K.DuplicateHandle.restype = W.BOOL
K.GetProcessTimes.argtypes = [W.HANDLE] + [ctypes.POINTER(W.FILETIME)] * 4
K.GetProcessTimes.restype = W.BOOL


def creation(child):
    values = [W.FILETIME() for _ in range(4)]
    assert K.GetProcessTimes(int(child._handle), *(ctypes.byref(value) for value in values))
    return str((values[0].dwHighDateTime << 32) | values[0].dwLowDateTime)


def inherit(child, rights):
    output = W.HANDLE()
    assert K.DuplicateHandle(K.GetCurrentProcess(), int(child._handle), K.GetCurrentProcess(), ctypes.byref(output), rights, True, 0)
    return output.value


class Handshake:
    def __init__(self, binary):
        self.f = Fixture(binary)
        self.runner = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], creationflags=NO_WINDOW)
        self.runner_creation = creation(self.runner)
        self.handles = [inherit(self.f.process, 0x100410), inherit(self.runner, 0x101000)]
        self.prefix = 'Local\\EliteUiProbe_' + self.f.ready['nonce'][:32]
        self.go, self.ready = [K.CreateEventW(None, True, False, self.prefix + '_' + suffix) for suffix in ('go', 'ready')]
        assert self.go and self.ready
        self.f.events.extend((self.go, self.ready))

    def start(self, **overrides):
        values = {'--session-id': 'owned-fixture-handshake', '--target-handle': str(self.handles[0]),
            '--owner-handle': str(self.handles[1]), '--owner-pid': str(self.runner.pid),
            '--owner-creation': self.runner_creation, '--owner-path': sys.executable,
            '--start-event': self.prefix + '_go', '--start-timeout-ms': '1500'}
        values.update(overrides)
        startup = subprocess.STARTUPINFO()
        startup.lpAttributeList = {'handle_list': self.handles}
        child = subprocess.Popen(self.f.arguments(**values), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, close_fds=True, startupinfo=startup, creationflags=NO_WINDOW)
        self.f.children.append(child)
        return child

    def wait_ready(self, child):
        if K.WaitForSingleObject(self.ready, 2000) != 0:
            output, error = child.communicate(timeout=5)
            raise AssertionError(('ready missing', child.returncode, output, error))
        assert child.poll() is None

    def end_runner(self):
        if self.runner.poll() is None:
            self.runner.kill()
        self.runner.wait(timeout=2)

    def close(self):
        self.f.close()
        self.end_runner()
        for handle in self.handles:
            K.CloseHandle(handle)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def terminal(rows, fixture, kind='ui_probe_finished'):
    assert rows and rows[-1]['kind'] == kind
    assert len(select(rows, kind)) == 1
    for row in rows:
        assert row['source'] == 'fixture' and row['payload']['mode'] == 'fixture'
        assert row['payload']['session_id'] == 'owned-fixture-handshake'
        assert row['payload']['nonce'] == fixture.ready['nonce']
    return rows[-1]['payload']


def never_attached(rows, fixture):
    result = terminal(rows, fixture)
    assert result['no_attach_verified'] is True and result['attached_once'] is False
    assert result['dr_modification_attempted'] is False and result['dr_modified_once'] is False
    assert result['cleanup_verified'] is True and result['detached'] is False
    assert result['restoration_verified'] is False and result['observation_success'] is False
    assert not any(row['kind'] in ('ui_probe_attached', 'ui_probe_armed', 'ui_probe_hit', 'ui_probe_thread_saved') for row in rows)
    return result


def run(binary, checkpoint):
    results = []
    def record(name, **details):
        results.append({'name': name, 'passed': True, **details})
        checkpoint(results)

    for condition in ('cancel', 'timeout', 'owner_exit', 'cancel_with_go'):
        with Handshake(binary) as h:
            before = h.f.send('snapshot')
            p = h.start(**({'--start-timeout-ms': '120'} if condition == 'timeout' else {}))
            h.wait_ready(p)
            if condition.startswith('cancel'):
                h.f.cancel_probe()
            if condition == 'owner_exit':
                h.end_runner()
            if condition == 'cancel_with_go':
                assert K.SetEvent(h.go)
            rows = h.f.finish(p)
            result = never_attached(rows, h.f)
            assert result['attach_attempted'] is False
            after = h.f.send('snapshot')
            assert before['threads'] == after['threads'] and not after['debugger_present']
        record('before_go_' + condition, rows=rows)

    for condition in ('normal_hits', 'cancel', 'owner_exit', 'other_holder_then_owner'):
        with Handshake(binary) as h:
            before = h.f.send('snapshot')
            p = h.start(**{'--max-hits': '2'})
            h.wait_ready(p)
            assert K.SetEvent(h.go)
            h.f.wait_armed(p)
            if condition == 'normal_hits':
                h.f.send('run')
            elif condition == 'cancel':
                h.f.cancel_probe()
            elif condition == 'owner_exit':
                h.end_runner()
            else:
                h.f.send('wrong-owner')
                time.sleep(0.1)
                # The existing fixture's run command restores the real holder;
                # wrong-owner already starts its worker.
                h.f.send('run')
            rows = h.f.finish(p)
            result = terminal(rows, h.f)
            assert result['attach_attempted'] and result['attached_once'] and result['dr_modified_once']
            assert not result['no_attach_verified'] and result['restoration_verified']
            after = h.f.send('snapshot')
            verify_cleanup(rows, before, after)
            if condition == 'other_holder_then_owner':
                assert result['rejected_hits'] > 0 and result['hits'] == 2
                assert select(rows, 'ui_probe_hit_rejected')
                assert not select(rows, 'ui_probe_error')
            if condition in ('cancel', 'owner_exit'):
                assert not result['observation_success']
        record('after_go_' + condition, rows=rows)

    for override, value in (('--owner-creation', '1'), ('--start-event', 'Local\\wrong_go'),
                            ('--target-handle', '1')):
        with Handshake(binary) as h:
            before = h.f.send('snapshot')
            p = h.start(**{override: value})
            rows = h.f.finish(p, code=2)
            result = terminal(rows, h.f, 'ui_probe_rejected')
            assert result['no_attach_verified'] and not result['attach_attempted']
            assert not result['thread_preflight_attempted'] and result['cleanup_verified']
            assert not result['dr_modification_attempted']
            after = h.f.send('snapshot')
            assert before['threads'] == after['threads'] and not after['debugger_present']
        record('rejected_' + override.removeprefix('--'), rows=rows)

    for fault in ('returned-false', 'returned-false-query-failed'):
        with Handshake(binary) as h:
            before = h.f.send('snapshot')
            p = h.start(**{'--fixture-attach-failure': fault})
            h.wait_ready(p)
            assert K.SetEvent(h.go)
            rows = h.f.finish(p, code=2)
            result = terminal(rows, h.f)
            assert result['attach_attempted'] and result['attach_returned_false']
            assert not result['attached_once'] and not result['dr_modification_attempted']
            assert result['no_attach_verified'] == (fault == 'returned-false')
            assert result['failed_attach_no_debugger_verified'] == (fault == 'returned-false')
            assert select(rows, 'ui_probe_fixture_fault')[0]['api_called'] is False
            after = h.f.send('snapshot')
            assert before['threads'] == after['threads'] and not after['debugger_present']
        record('fixture_api_result_injection_' + fault, rows=rows, actual_os_attach_failure_induced=False)
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--probe', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    binary = args.probe.resolve(strict=True)
    if args.output.exists():
        raise ValueError('output_exists')
    started = time.monotonic()
    report = {'schema': 1, 'scope': 'locally_created_fixture_and_runner_only', 'game_connected': False,
        'complete': False, 'binary': str(binary), 'sha256': hashlib.sha256(binary.read_bytes()).hexdigest(), 'tests': []}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    def checkpoint(tests):
        report.update(tests=tests, passed=len(tests), elapsed_seconds=time.monotonic() - started)
        args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    try:
        run(binary, checkpoint)
        report['complete'] = True
        checkpoint(report['tests'])
    except BaseException as error:
        report['failure'] = {'type': type(error).__name__, 'message': str(error)}
        checkpoint(report['tests'])
        raise
    print(json.dumps({key: value for key, value in report.items() if key != 'tests'}))


if __name__ == '__main__':
    main()
