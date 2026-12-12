"""Real Windows debugger tests against only Popen-owned fixture children.

No game discovery, game attach, game input, or NVDA. Abrupt debugger death is
reported separately from normal cleanup; this is not a game-safety certificate.
"""
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
from contextlib import contextmanager

K = ctypes.WinDLL("kernel32", use_last_error=True)
K.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
K.CreateEventW.restype = wintypes.HANDLE
K.SetEvent.argtypes = [wintypes.HANDLE]
K.SetEvent.restype = wintypes.BOOL
K.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
K.WaitForSingleObject.restype = wintypes.DWORD
K.CloseHandle.argtypes = [wintypes.HANDLE]
K.CloseHandle.restype = wintypes.BOOL
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Fixture:
    def __init__(self, binary):
        self.binary = binary
        self.process = subprocess.Popen([str(binary), "--fixture"], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        text=True, creationflags=NO_WINDOW)
        self.lines = queue.Queue()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.ready = self.next()["payload"]
        prefix = "Local\\EliteUiProbe_" + self.ready["nonce"][:32]
        self.events = []
        for ending in ("cancel", "armed"):
            handle = K.CreateEventW(None, True, False, prefix + "_" + ending)
            if not handle:
                raise ctypes.WinError(ctypes.get_last_error())
            self.events.append(handle)
        self.cancel, self.armed = self.events
        self.children = []

    def _read(self):
        try:
            for line in self.process.stdout:
                self.lines.put(json.loads(line))
        except BaseException as error:
            self.lines.put(error)
        finally:
            self.lines.put(None)

    def next(self, timeout=5):
        row = self.lines.get(timeout=timeout)
        if isinstance(row, BaseException):
            raise row
        assert row is not None, "owned fixture exited before response"
        return row

    def send(self, command):
        self.process.stdin.write(command + "\n")
        self.process.stdin.flush()
        return self.next()["payload"]

    def arguments(self, **overrides):
        r = self.ready
        args = {
            "--pid": str(r["pid"]), "--expected-creation": r["creation_filetime"],
            "--expected-path": str(self.binary), "--expected-sha256": hashlib.sha256(self.binary.read_bytes()).hexdigest(),
            "--nonce": r["nonce"], "--expected-holder": r["holder"], "--expected-movie": r["movie"],
            "--target-rva": r["target_rva"], "--expected-code": r["code_hex"],
        }
        args.update(overrides)
        return [str(self.binary), "--probe-fixture"] + [v for pair in args.items() for v in pair]

    def start(self, **overrides):
        p = subprocess.Popen(self.arguments(**overrides), stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, creationflags=NO_WINDOW)
        self.children.append(p)
        return p

    def wait_armed(self, p):
        if K.WaitForSingleObject(self.armed, 1500) != 0:
            out, err = p.communicate(timeout=4)
            raise AssertionError(f"Probe did not arm: {p.returncode}\n{out}\n{err}")

    def cancel_probe(self):
        assert K.SetEvent(self.cancel)

    def finish(self, p, code=0):
        out, err = p.communicate(timeout=5)
        rows = [json.loads(line) for line in out.splitlines()]
        assert p.returncode == code, (p.returncode, rows, err)
        assert not err, err
        return rows

    def close(self):
        if getattr(self, "cancel", None):
            self.cancel_probe()
        for child in reversed(getattr(self, "children", [])):
            try:
                child.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                # The exact Popen child handle is owned by this test.
                child.kill()
                child.communicate(timeout=5)
        if self.process.poll() is None:
            try:
                self.process.stdin.write("quit\n")
                self.process.stdin.flush()
                self.process.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                if self.process.poll() is None:
                    self.process.kill()
                self.process.wait(timeout=5)
        self.reader.join(timeout=2)
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            if stream and not stream.closed:
                try:
                    stream.close()
                except OSError:
                    pass
        for event in getattr(self, "events", []):
            K.CloseHandle(event)


@contextmanager
def own_fixture(binary):
    fixture = Fixture(binary)
    try:
        yield fixture
    finally:
        fixture.close()


def select(rows, kind):
    return [row["payload"] for row in rows if row["kind"] == kind]


def dr_effective_equal(a, b):
    """Ignore only CPU reserved read-as-one bits, not breakpoint state."""
    return (all(a[k] == b[k] for k in ("dr0", "dr1", "dr2", "dr3"))
            and int(a["dr7"], 16) & ~0x400 == int(b["dr7"], 16) & ~0x400
            and int(a["dr6"], 16) & 0xe00f == int(b["dr6"], 16) & 0xe00f)


def verify_cleanup(rows, before, after, *, cleanup_verified=True):
    result = select(rows, "ui_probe_finished")[-1]
    assert result["cleanup_verified"] is cleanup_verified and result["detached"] and not result["target_exited"], result
    assert not after["debugger_present"], after
    expected = {t["thread_id"]: t["registers"] for t in before["threads"]}
    expected_suspend = {t["thread_id"]: t["suspend_count_before"] for t in before["threads"]}
    for t in after["threads"]:
        if t["thread_id"] in expected:
            assert dr_effective_equal(t["registers"], expected[t["thread_id"]]), (expected, t)
        assert t["suspend_count_before"] == expected_suspend.get(t["thread_id"], 0), t
        assert int(t["eflags"], 16) & 0x100 == 0, t
    saved = {r["thread_id"]: r["registers"] for r in select(rows, "ui_probe_thread_saved")}
    restored = select(rows, "ui_probe_thread_restored")
    assert all(r["registers"] == saved[r["thread_id"]] and r["verified"] for r in restored)
    assert all(not h["product_eligible"] and not h["atomic_frame"] and not h["lifetime_proven"] for h in select(rows, "ui_probe_hit"))
    return result


def run(binary):
    results = []
    def passed(name, **details):
        results.append({"name": name, "passed": True, **details})

    with own_fixture(binary) as f:
        before = f.send("snapshot")
        p = f.start()
        f.wait_armed(p)
        f.send("run")
        rows = f.finish(p)
        after = f.send("snapshot")
        result = verify_cleanup(rows, before, after)
        hits = select(rows, "ui_probe_hit")
        assert result["reason"] == "hit_limit" and len(hits) == 8
        assert {h["thread_id"] for h in hits} == {f.ready["worker_tid"]}
        assert all(h["holder"] == f.ready["holder"] and h["movie"] == f.ready["movie"] and h["owner_validated"] for h in hits)
        assert all(h["observed_interval_ns"] > 0 for h in hits[1:])
        assert after["handled_exceptions"] == 0 and after["calls"] >= 8
        passed("eight_real_hardware_hits_owner_thread_timing_and_exact_dr_restore", result=result,
               intervals_ns=[h["observed_interval_ns"] for h in hits], trace=rows)

    with own_fixture(binary) as f:
        before = f.send("snapshot")
        p = f.start(**{"--max-ms": "200"})
        f.wait_armed(p)
        rows = f.finish(p)
        result = verify_cleanup(rows, before, f.send("snapshot"))
        assert result["reason"] == "timeout" and result["hits"] == 0
        assert 150 <= result["elapsed_ms"] < 1500
        passed("quiet_timeout_restores_and_detaches_without_own_hit", result=result)

    with own_fixture(binary) as f:
        before = f.send("snapshot")
        p = f.start()
        f.wait_armed(p)
        started = time.monotonic()
        f.cancel_probe()
        rows = f.finish(p)
        result = verify_cleanup(rows, before, f.send("snapshot"))
        assert result["reason"] == "cancelled" and time.monotonic() - started < 1.5
        passed("active_cancel_restores_every_live_thread", result=result)

    for failure in ("discovery-first", "discovery-second"):
        with own_fixture(binary) as f:
            # Existing suspend ownership must survive the failed discovery too.
            f.send("hold-thread")
            before = f.send("snapshot")
            p = f.start(**{"--fixture-cleanup-fault": failure})
            f.wait_armed(p)
            f.cancel_probe()
            rows = f.finish(p, 2)
            after = f.send("snapshot")
            result = verify_cleanup(rows, before, after, cleanup_verified=False)
            errors = select(rows, "ui_probe_cleanup_error")
            assert [e["reason"] for e in errors] == ["fixture_cleanup_discovery_failed"], errors
            assert result["reason"] == "cancelled" and result["restored_threads"] > 0, result
            assert after["threads"][0]["suspend_count_before"] == 1
            assert after["handled_exceptions"] == 0
            passed(failure + "_failure_still_restores_known_threads", result=result,
                   cleanup_errors=errors, original_threads=before["threads"], observed_threads=after["threads"])

    with own_fixture(binary) as f:
        before = f.send("snapshot")
        rows = f.finish(f.start(**{"--fixture-cancel-at-initial": "1"}))
        after = f.send("snapshot")
        result = verify_cleanup(rows, before, after)
        initial = select(rows, "ui_probe_initial_breakpoint_cancelled")
        assert result["reason"] == "cancelled" and result["hits"] == 0 and result["restored_threads"] == 0
        assert len(initial) == 1 and initial[0]["continue_status"] == "DBG_CONTINUE"
        assert initial[0]["hardware_breakpoint_armed"] is False
        assert not select(rows, "ui_probe_armed") and not select(rows, "ui_probe_cleanup_error")
        assert after["handled_exceptions"] == 0 and after["calls"] == before["calls"]
        passed("cancel_at_pending_initial_breakpoint_consumes_only_verified_attach_exception",
               result=result, initial_exception=initial[0], original_threads=before["threads"], observed_threads=after["threads"])

    with own_fixture(binary) as f:
        f.cancel_probe()
        rows = f.finish(f.start())
        assert not select(rows, "ui_probe_attached")
        assert select(rows, "ui_probe_finished")[-1]["reason"] == "cancelled_before_attach"
        assert not f.send("snapshot")["debugger_present"]
        passed("pre_cancel_prevents_attach")

    with own_fixture(binary) as f:
        before = f.send("snapshot")
        p = f.start()
        f.wait_armed(p)
        new_tid = f.send("run-new")["new_tid"]
        rows = f.finish(p)
        result = verify_cleanup(rows, before, f.send("snapshot"))
        assert new_tid in {h["thread_id"] for h in select(rows, "ui_probe_hit")}
        assert new_tid in {h["thread_id"] for h in select(rows, "ui_probe_thread_restored")}
        passed("new_thread_is_armed_observed_and_restored", result=result, new_thread_id=new_tid)

    for command, code in (("exception", "0xe0424242"), ("foreign-break", "0x80000003"), ("foreign-single", "0x80000004")):
        with own_fixture(binary) as f:
            before = f.send("snapshot")
            p = f.start()
            f.wait_armed(p)
            f.send(command)
            rows = f.finish(p)
            after = f.send("snapshot")
            result = verify_cleanup(rows, before, after)
            exceptions = select(rows, "ui_probe_exception_forwarded")
            assert any(e["code"] == code and e["first_chance"] and e["continue_status"] == "DBG_EXCEPTION_NOT_HANDLED" for e in exceptions)
            assert after["handled_exceptions"] == 1 and result["hits"] == 8
            passed(command + "_reaches_fixture_exception_handler", result=result)

    with own_fixture(binary) as f:
        before = f.send("snapshot")
        p = f.start()
        f.wait_armed(p)
        f.send("wrong-owner")
        rows = f.finish(p, 2)
        after = f.send("snapshot")
        result = verify_cleanup(rows, before, after)
        assert result["reason"] == "hit_owner_register_mismatch" and result["hits"] == 0
        assert after["handled_exceptions"] == 0
        passed("wrong_owner_invalidates_observation_but_consumes_only_own_breakpoint", result=result)

    for command in ("conflict",):
        with own_fixture(binary) as f:
            f.send(command)
            before = f.send("snapshot")
            assert int(before["threads"][0]["registers"]["dr7"], 16) & 0x10
            assert before["threads"][0]["suspend_count_before"] == 1
            rows = f.finish(f.start(), 2)
            after = f.send("snapshot")
            result = select(rows, "ui_probe_finished")[-1]
            assert not select(rows, "ui_probe_attached") and not after["debugger_present"]
            assert before["threads"] == after["threads"]
            assert result["reason"] == "existing_debug_register_or_trap_flag" and result["hits"] == 0
            assert result["restored_threads"] == 0
            passed(command + "_rejects_without_overwriting_original_registers", result=result,
                   original_registers=before["threads"], observed_registers=after["threads"])

    with own_fixture(binary) as f:
        f.send("hold-thread")
        before = f.send("snapshot")
        assert before["threads"][0]["suspend_count_before"] == 1
        p = f.start(**{"--max-ms": "150"})
        f.wait_armed(p)
        rows = f.finish(p)
        after = f.send("snapshot")
        result = verify_cleanup(rows, before, after)
        assert after["threads"][0]["suspend_count_before"] == 1
        passed("preexisting_suspend_count_is_preserved", result=result)

    with own_fixture(binary) as f:
        first = f.start()
        f.wait_armed(first)
        rows = f.finish(f.start(), 2)
        assert select(rows, "ui_probe_rejected")[0]["reason"] == "existing_debugger"
        f.cancel_probe()
        f.finish(first)
        assert not f.send("snapshot")["debugger_present"]
        passed("existing_debugger_is_not_replaced")

    for command in ("exit", "fatal"):
        with own_fixture(binary) as f:
            p = f.start()
            f.wait_armed(p)
            f.send(command)
            rows = f.finish(p)
            f.process.wait(timeout=3)
            result = select(rows, "ui_probe_finished")[-1]
            assert result["target_exited"] and result["cleanup_verified"]
            assert select(rows, "ui_probe_cleanup")[-1]["restoration"] == "not_applicable_exited_process"
            if command == "fatal":
                exceptions = select(rows, "ui_probe_exception_forwarded")
                assert [e["first_chance"] for e in exceptions if e["code"] == "0xe0424243"] == [True, False]
                assert f.process.returncode != 0
            else:
                assert f.process.returncode == 0
            passed(command + "_does_not_reopen_pid_or_claim_dead_registers_restored", result=result)

    rejected = [
        ({"--expected-creation": "1"}, "process_identity_changed"),
        ({"--expected-sha256": "0"*64}, "file_sha256_mismatch"),
        ({"--nonce": "0"*64}, "fixture_anchor_mismatch"),
        ({"--expected-holder": "0x1"}, "fixture_anchor_mismatch"),
        ({"--target-rva": "0x761915"}, "fixture_target_must_be_fixed_return_site"),
        ({"--expected-code": "00"*11}, "requested_code_mismatch"),
        ({"--expected-path": "relative.exe"}, "path_must_be_absolute_canonical_drive_path"),
        ({"--max-ms": "2001"}, "bounds_exceeded"),
        ({"--max-hits": "9"}, "bounds_exceeded"),
        ({"--unknown": "1"}, "unknown_option"),
    ]
    with own_fixture(binary) as f:
        before = f.send("snapshot")
        for overrides, reason in rejected:
            rows = f.finish(f.start(**overrides), 2)
            rejection = select(rows, "ui_probe_rejected")[0]
            assert rejection["reason"] == reason and not rejection["attach_attempted"]
            passed("preflight_" + next(iter(overrides))[2:], reason=reason)
        after = f.send("snapshot")
        assert before["threads"][0]["registers"] == after["threads"][0]["registers"]
        assert not after["debugger_present"] and after["handled_exceptions"] == 0

    out = subprocess.run([str(binary), "--probe-game", "--pid", "1"], capture_output=True,
                         text=True, timeout=5, creationflags=NO_WINDOW)
    rejection = json.loads(out.stdout)["payload"]
    assert out.returncode == 2 and not rejection["attach_attempted"] and not rejection["game_attach_enabled"]
    assert rejection["reason"].startswith("live_game_attach_blocked")
    passed("game_attach_remains_blocked_before_process_access")

    # A forced termination is a measurement, not a simulated graceful cleanup.
    # No success final record is possible. The fixture's handler contains a
    # leaked #DB while recording it, unlike the unmodified game.
    for active in (False, True):
        with own_fixture(binary) as f:
            before = f.send("snapshot")
            p = f.start()
            f.wait_armed(p)
            if active:
                f.send("run")
                time.sleep(0.035)
            p.kill()  # Exact locally created helper handle; never the game.
            out, err = p.communicate(timeout=5)
            assert p.returncode != 0 and not err
            assert not out.strip(), "probe must not claim a completed cleanup before detach"
            assert f.process.poll() is None
            after_kill = f.send("snapshot")
            if not active:
                f.send("run")
            time.sleep(0.1)
            after_execution = f.send("snapshot")
            assert not after_kill["debugger_present"] and after_execution["calls"] > before["calls"]
            original = before["threads"][0]["registers"]
            observed = after_kill["threads"][0]["registers"]
            passed("abrupt_helper_death_" + ("during_hits" if active else "while_quiet"),
                   observation_only=True, graceful_cleanup_proven=False,
                   fixture_survived=True, helper_returncode=p.returncode,
                   original_dr=original, observed_dr=observed,
                   dr_matches_original=original == observed,
                   exception_count_after_kill=after_kill["handled_exceptions"],
                   exception_count_after_execution=after_execution["handled_exceptions"],
                   fixture_has_special_exception_containment=True)
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    binary = args.probe.resolve(strict=True)
    start = time.monotonic()
    tests = run(binary)
    report = {"schema": 1, "scope": "owned_fixture_debugger_only", "game_connected": False,
              "product_instrumentation_complete": False, "binary": str(binary),
              "sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
              "windows_version": {k: getattr(sys.getwindowsversion(), k) for k in ("major", "minor", "build", "platform", "service_pack")},
              "passed": len(tests), "elapsed_seconds": time.monotonic()-start, "tests": tests}
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k != "tests"}))
    print(json.dumps({"abrupt_exit_observations": [r for r in tests if r.get("observation_only")]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
