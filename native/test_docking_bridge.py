"""Unit and owned-fixture protocol tests for native.docking_bridge and BatchWatchSession.scan_vtable."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from elite_access.native_client import NativeReadError
from native.docking_bridge import (
    COMP_AUX_OFFSET,
    COMP_ORIENT_OFFSET,
    COMP_PAD_XYZ4_OFFSET,
    COMP_PHASE_OFFSET,
    CTRL_COMP_PTR_OFFSET,
    CTRL_MODE_OFFSET,
    DockingBridgeCache,
    DockingPadSnapshot,
    read_docking_pad_state,
)
from native.menu_watch_probe import BatchWatchSession, PacketAnchorChanged
from native.singleton_recipes import KNOWN_SINGLETON_VTABLES_BY_BUILD

VERIFIED_BUILD = 'ed5a8f8cd10f9a80d3bda5badd7ba1d4fcfc15996c8c7e018852cb170e264b63'
CTRL_VT = KNOWN_SINGLETON_VTABLES_BY_BUILD[VERIFIED_BUILD]['DockingHudCtrl']
COMP_VT = KNOWN_SINGLETON_VTABLES_BY_BUILD[VERIFIED_BUILD]['ShipDockingComponent']
_NATIVE_DIR = Path(__file__).resolve().parent
COLLECTOR_V7 = (
    _NATIVE_DIR / 'build-fast-v7' / 'elite-native-collector.exe'
    if (_NATIVE_DIR / 'build-fast-v7' / 'elite-native-collector.exe').is_file()
    else _NATIVE_DIR / 'build' / 'elite-native-collector.exe'
)


def _pack_ctrl(comp_addr: int, mode: int) -> dict[tuple[int, int], bytes]:
    return {
        (CTRL_COMP_PTR_OFFSET, 8): struct.pack('<Q', comp_addr),
        (CTRL_MODE_OFFSET, 4): struct.pack('<i', mode),
    }


def _pack_comp(
    *,
    phase: int = 2,
    orient: float = 0.05,
    aux: float = 1.25,
    pad_xyz4: tuple[float, float, float, float] = (1.5, 12.0, -3.25, 1.0),
) -> dict[tuple[int, int], bytes]:
    return {
        (COMP_PHASE_OFFSET, 4): struct.pack('<i', phase),
        (COMP_ORIENT_OFFSET, 4): struct.pack('<f', orient),
        (COMP_AUX_OFFSET, 4): struct.pack('<f', aux),
        (COMP_PAD_XYZ4_OFFSET, 16): struct.pack('<4f', *pad_xyz4),
    }


class _FakeSession:
    def __init__(
        self,
        *,
        pid: int = 4242,
        creation: int = 133700000000000000,
        build_id: str = VERIFIED_BUILD,
        module_base: int = 0x7FF600000000,
        supports_vtable_scan: bool = True,
    ) -> None:
        self.game = {'pid': pid, 'creation': creation, 'build_id': build_id}
        self.build_id = build_id
        self.identity = {'module_base': hex(module_base)}
        self.supports_vtable_scan = supports_vtable_scan
        self.closed = False
        self.connection_failed = False
        self.packet_id: int | None = None
        self._next_packet_id = 1
        self.scan_hits: tuple[int, ...] = (0x20000000100,)
        self.objects: dict[tuple[int, int], dict[tuple[int, int], bytes]] = {}
        self.scan_calls: list[tuple[int, int, int]] = []
        self.begin_calls: list[tuple[int, int, bool]] = []
        self.object_calls: list[tuple[int, int, tuple[tuple[int, int], ...]]] = []
        self.end_calls = 0
        self.discard_calls = 0
        self.raise_on_object: Exception | None = None
        self.raise_on_end: Exception | None = None
        self.raise_on_scan: Exception | None = None

    def scan_vtable(self, vtable_rva: int, *, max_hits: int = 8, max_ms: int = 3000) -> tuple[int, ...]:
        if self.packet_id is not None:
            raise ValueError('scan_vtable_forbidden_in_packet')
        self.scan_calls.append((vtable_rva, max_hits, max_ms))
        if self.raise_on_scan is not None:
            raise self.raise_on_scan
        return self.scan_hits

    def begin(self, max_commands: int, max_elapsed_ms: int, *, fast: bool = False) -> dict:
        self.begin_calls.append((max_commands, max_elapsed_ms, fast))
        self.packet_id = self._next_packet_id
        self._next_packet_id += 1
        return {'packet_id': self.packet_id}

    def object_fields(self, address: int, vtable_rva: int, fields) -> dict[tuple[int, int], bytes]:
        f_tuple = tuple(fields)
        self.object_calls.append((address, vtable_rva, f_tuple))
        if self.raise_on_object is not None:
            exc = self.raise_on_object
            if isinstance(exc, PacketAnchorChanged):
                self.packet_id = None
            raise exc
        data = self.objects.get((address, vtable_rva))
        if data is None:
            raise NativeReadError('object_vtable_mismatch')
        return {k: data[k] for k in f_tuple}

    def end_retry(self) -> dict:
        self.end_calls += 1
        if self.raise_on_end is not None:
            exc = self.raise_on_end
            if isinstance(exc, PacketAnchorChanged):
                self.packet_id = None
            raise exc
        self.packet_id = None
        return {'validated': True}

    def discard(self) -> dict:
        self.discard_calls += 1
        self.packet_id = None
        return {'packet_invalidated': True}


class _NativeShapeFakeSession(_FakeSession):
    """Fake matching real NativeReadSession.__enter__ attribute layout.

    ``module_base`` lives as an ``int`` on the session object itself, while
    ``identity`` holds the collector child process identity (``pid``, ``path``,
    ``creation``) with no ``module_base`` key.
    """

    def __init__(
        self,
        *,
        pid: int = 4242,
        creation: int = 133700000000000000,
        build_id: str = VERIFIED_BUILD,
        module_base: int = 0x7FF600000000,
        supports_vtable_scan: bool = True,
    ) -> None:
        super().__init__(
            pid=pid,
            creation=creation,
            build_id=build_id,
            module_base=module_base,
            supports_vtable_scan=supports_vtable_scan,
        )
        self.game = {
            'pid': pid,
            'creation': creation,
            'path': r'C:\Games\EliteDangerous64.exe',
        }
        self.module_base = module_base
        self.identity = {
            'pid': 9191,
            'path': r'C:\tools\elite-native-collector.exe',
            'creation': 133700000000000999,
        }


class TestDockingBridge(unittest.TestCase):
    def setUp(self) -> None:
        self.ctrl_addr = 0x20000000100
        self.comp_addr = 0x20000008000
        self.game = {'pid': 4242, 'creation': 133700000000000000, 'build_id': VERIFIED_BUILD}

    def test_active_pad_read_and_cache_reuse(self) -> None:
        sess = _FakeSession()
        sess.objects[(self.ctrl_addr, CTRL_VT)] = _pack_ctrl(self.comp_addr, 2)
        sess.objects[(self.comp_addr, COMP_VT)] = _pack_comp(
            phase=4, orient=-0.125, aux=0.5, pad_xyz4=(-2.5, 14.0, 6.25, 1.0),
        )
        cache = DockingBridgeCache()
        snap = read_docking_pad_state(sess, game=self.game, cache=cache, now_mono=10.0)
        self.assertIsInstance(snap, DockingPadSnapshot)
        assert snap is not None
        self.assertEqual(snap.mode, 2)
        self.assertTrue(snap.active)
        self.assertFalse(snap.docked_native)
        self.assertEqual(snap.phase, 4)
        self.assertTrue(snap.is_aligned)
        self.assertAlmostEqual(snap.orient_error or 0.0, -0.125, places=5)
        self.assertAlmostEqual(snap.aux_metric or 0.0, 0.5, places=5)
        self.assertAlmostEqual(snap.pad_x or 0.0, -2.5, places=5)
        self.assertAlmostEqual(snap.pad_y or 0.0, 14.0, places=5)
        self.assertAlmostEqual(snap.pad_z or 0.0, 6.25, places=5)
        self.assertAlmostEqual(snap.pad_w or 0.0, 1.0, places=5)
        self.assertEqual(snap.ctrl_addr, self.ctrl_addr)
        self.assertEqual(snap.comp_addr, self.comp_addr)
        self.assertEqual(len(sess.scan_calls), 1)
        self.assertEqual(sess.begin_calls, [(16, 500, True)])
        self.assertEqual(len(sess.object_calls), 2)
        self.assertEqual(sess.end_calls, 1)
        rec = snap.to_record()
        self.assertEqual(rec['ctrl_addr'], hex(self.ctrl_addr))
        self.assertEqual(rec['comp_addr'], hex(self.comp_addr))
        self.assertTrue(rec['is_aligned'])

        # Second poll reuses cached ctrl_addr (zero additional scans) and dynamically follows respawned comp_addr.
        new_comp = 0x20000019000
        sess.objects[(self.ctrl_addr, CTRL_VT)] = _pack_ctrl(new_comp, 2)
        sess.objects[(new_comp, COMP_VT)] = _pack_comp(phase=2, pad_xyz4=(0.0, 5.0, 0.0, 1.0))
        snap2 = read_docking_pad_state(sess, game=self.game, cache=cache, now_mono=10.2)
        assert snap2 is not None
        self.assertEqual(len(sess.scan_calls), 1)
        self.assertEqual(snap2.comp_addr, new_comp)
        self.assertEqual(snap2.phase, 2)
        self.assertFalse(snap2.is_aligned)

    def test_phase_alignment_boundaries(self) -> None:
        cache = DockingBridgeCache()
        for phase, expected in ((-1, False), (0, False), (3, False), (4, True), (5, True), (7, True), (8, True), (9, False)):
            sess = _FakeSession()
            sess.objects[(self.ctrl_addr, CTRL_VT)] = _pack_ctrl(self.comp_addr, 2)
            sess.objects[(self.comp_addr, COMP_VT)] = _pack_comp(phase=phase)
            snap = read_docking_pad_state(sess, game=self.game, cache=cache, now_mono=100.0)
            assert snap is not None
            self.assertEqual(snap.is_aligned, expected, f'phase={phase}')

    def test_mode_1_skips_component_unless_requested_and_mode_3_marks_docked(self) -> None:
        sess = _FakeSession()
        sess.objects[(self.ctrl_addr, CTRL_VT)] = _pack_ctrl(self.comp_addr, 1)
        sess.objects[(self.comp_addr, COMP_VT)] = _pack_comp(phase=5)
        cache = DockingBridgeCache()
        snap = read_docking_pad_state(sess, game=self.game, cache=cache, now_mono=10.0)
        assert snap is not None
        self.assertEqual(snap.mode, 1)
        self.assertFalse(snap.active)
        self.assertFalse(snap.docked_native)
        self.assertIsNone(snap.phase)
        self.assertEqual(len(sess.object_calls), 1)

        snap_forced = read_docking_pad_state(
            sess, game=self.game, cache=cache, read_component_when_inactive=True, now_mono=10.5,
        )
        assert snap_forced is not None
        self.assertEqual(snap_forced.phase, 5)
        self.assertTrue(snap_forced.is_aligned)

        sess.objects[(self.ctrl_addr, CTRL_VT)] = _pack_ctrl(self.comp_addr, 3)
        snap_docked = read_docking_pad_state(sess, game=self.game, cache=cache, now_mono=11.0)
        assert snap_docked is not None
        self.assertTrue(snap_docked.docked_native)
        self.assertFalse(snap_docked.active)
        self.assertEqual(snap_docked.phase, 5)

    def test_fail_closed_guards(self) -> None:
        # Unknown build
        sess = _FakeSession(build_id='0' * 64)
        self.assertIsNone(read_docking_pad_state(sess, game={**self.game, 'build_id': '0' * 64}, now_mono=10.0))
        self.assertEqual(sess.scan_calls, [])
        # Missing vtable scan capability
        sess2 = _FakeSession(supports_vtable_scan=False)
        self.assertIsNone(read_docking_pad_state(sess2, game=self.game, now_mono=10.0))
        # PID mismatch
        sess3 = _FakeSession(pid=9999)
        self.assertIsNone(read_docking_pad_state(sess3, game=self.game, now_mono=10.0))
        # Active packet already open
        sess4 = _FakeSession()
        sess4.packet_id = 7
        self.assertIsNone(read_docking_pad_state(sess4, game=self.game, now_mono=10.0))

    def test_zero_or_multiple_hits_fail_closed_and_respect_scan_cooldown(self) -> None:
        cache = DockingBridgeCache(scan_cooldown_s=3.0)
        sess = _FakeSession()
        sess.scan_hits = ()
        self.assertIsNone(read_docking_pad_state(sess, game=self.game, cache=cache, now_mono=10.0))
        self.assertEqual(len(sess.scan_calls), 1)
        # Within cooldown -> no rescan
        self.assertIsNone(read_docking_pad_state(sess, game=self.game, cache=cache, now_mono=11.5))
        self.assertEqual(len(sess.scan_calls), 1)
        # After cooldown with ambiguous 2 hits -> still fail-closed
        sess.scan_hits = (0x20000000100, 0x20000000200)
        self.assertIsNone(read_docking_pad_state(sess, game=self.game, cache=cache, now_mono=13.5))
        self.assertEqual(len(sess.scan_calls), 2)
        self.assertIsNone(cache.ctrl_addr)

    def test_packet_anchor_changed_and_vtable_mismatch_invalidation(self) -> None:
        cache = DockingBridgeCache(scan_cooldown_s=3.0)
        sess = _FakeSession()
        sess.objects[(self.ctrl_addr, CTRL_VT)] = _pack_ctrl(self.comp_addr, 2)
        sess.objects[(self.comp_addr, COMP_VT)] = _pack_comp(phase=2)
        self.assertIsNotNone(read_docking_pad_state(sess, game=self.game, cache=cache, now_mono=10.0))
        self.assertEqual(cache.ctrl_addr, self.ctrl_addr)

        # Transient end_retry PacketAnchorChanged keeps cached ctrl_addr
        sess.raise_on_end = PacketAnchorChanged(2)
        self.assertIsNone(read_docking_pad_state(sess, game=self.game, cache=cache, now_mono=10.5))
        self.assertEqual(cache.ctrl_addr, self.ctrl_addr)
        sess.raise_on_end = None

        # Fast-packet object_vtable_mismatch clears ctrl_addr so next poll rescans cleanly
        sess.raise_on_object = PacketAnchorChanged(3, 'object_vtable_mismatch')
        self.assertIsNone(read_docking_pad_state(sess, game=self.game, cache=cache, now_mono=11.0))
        self.assertIsNone(cache.ctrl_addr)
        sess.raise_on_object = None

        # Non-fast NativeReadError('object_vtable_mismatch') also clears ctrl_addr and discards open packet
        cache.ctrl_addr = self.ctrl_addr
        sess.raise_on_object = NativeReadError('object_vtable_mismatch')
        self.assertIsNone(read_docking_pad_state(sess, game=self.game, cache=cache, now_mono=11.2))
        self.assertIsNone(cache.ctrl_addr)
        self.assertEqual(sess.discard_calls, 1)

    def test_nonfinite_floats_and_null_comp_ptr(self) -> None:
        sess = _FakeSession()
        sess.objects[(self.ctrl_addr, CTRL_VT)] = _pack_ctrl(self.comp_addr, 2)
        sess.objects[(self.comp_addr, COMP_VT)] = _pack_comp(
            phase=2,
            orient=math.nan,
            aux=math.inf,
            pad_xyz4=(math.nan, -math.inf, 4.0, 1.0),
        )
        cache = DockingBridgeCache()
        snap = read_docking_pad_state(sess, game=self.game, cache=cache, now_mono=10.0)
        assert snap is not None
        self.assertIsNone(snap.orient_error)
        self.assertIsNone(snap.aux_metric)
        self.assertIsNone(snap.pad_x)
        self.assertIsNone(snap.pad_y)
        self.assertAlmostEqual(snap.pad_z or 0.0, 4.0, places=5)
        self.assertAlmostEqual(snap.pad_w or 0.0, 1.0, places=5)

        # Null comp pointer skips component read safely
        sess.objects[(self.ctrl_addr, CTRL_VT)] = _pack_ctrl(0, 2)
        snap_null = read_docking_pad_state(sess, game=self.game, cache=cache, now_mono=10.5)
        assert snap_null is not None
        self.assertTrue(snap_null.active)
        self.assertEqual(snap_null.comp_addr, 0)
        self.assertIsNone(snap_null.phase)

    def test_native_session_module_base_avoids_rescan_across_polls(self) -> None:
        sess = _NativeShapeFakeSession(module_base=0x7FF600000000)
        self.assertNotIn('module_base', sess.identity)
        sess.objects[(self.ctrl_addr, CTRL_VT)] = _pack_ctrl(self.comp_addr, 2)
        sess.objects[(self.comp_addr, COMP_VT)] = _pack_comp(phase=4, pad_xyz4=(0.0, 5.0, 0.0, 1.0))
        game = dict(sess.game)
        cache = DockingBridgeCache(sess.module_base)

        snap1 = read_docking_pad_state(sess, game=game, cache=cache, now_mono=10.0)
        assert snap1 is not None
        self.assertEqual(len(sess.scan_calls), 1)
        self.assertEqual(cache.module_base, sess.module_base)
        self.assertEqual(cache.ctrl_addr, self.ctrl_addr)

        # Repeated polls preserve state.module_base and reuse cached ctrl_addr without rescanning
        for ts in (10.25, 10.50, 15.0):
            self.assertEqual(cache.module_base, sess.module_base)
            snap = read_docking_pad_state(sess, game=game, cache=cache, now_mono=ts)
            assert snap is not None
            self.assertEqual(snap.ctrl_addr, self.ctrl_addr)
            self.assertEqual(cache.module_base, sess.module_base)
        self.assertEqual(len(sess.scan_calls), 1)

    def test_native_session_zero_hit_enforces_scan_cooldown(self) -> None:
        sess = _NativeShapeFakeSession(module_base=0x7FF600000000)
        self.assertNotIn('module_base', sess.identity)
        sess.scan_hits = ()
        game = dict(sess.game)
        cache = DockingBridgeCache(sess.module_base, scan_cooldown_s=3.0)

        self.assertIsNone(read_docking_pad_state(sess, game=game, cache=cache, now_mono=10.0))
        self.assertEqual(len(sess.scan_calls), 1)
        self.assertEqual(cache.module_base, sess.module_base)
        self.assertEqual(cache.last_scan_mono, 10.0)

        # Repeated polls within cooldown do not reset cache or re-run scan_vtable
        for ts in (10.5, 11.5, 12.9):
            self.assertIsNone(read_docking_pad_state(sess, game=game, cache=cache, now_mono=ts))
            self.assertEqual(len(sess.scan_calls), 1)
            self.assertEqual(cache.module_base, sess.module_base)

        # Once cooldown elapses, a single fresh scan is allowed
        self.assertIsNone(read_docking_pad_state(sess, game=game, cache=cache, now_mono=13.1))
        self.assertEqual(len(sess.scan_calls), 2)
        self.assertEqual(cache.last_scan_mono, 13.1)

    def test_native_session_module_base_change_invalidates_cache(self) -> None:
        sess = _NativeShapeFakeSession(module_base=0x7FF600000000)
        self.assertNotIn('module_base', sess.identity)
        sess.objects[(self.ctrl_addr, CTRL_VT)] = _pack_ctrl(self.comp_addr, 2)
        sess.objects[(self.comp_addr, COMP_VT)] = _pack_comp(phase=2)
        game = dict(sess.game)
        cache = DockingBridgeCache(sess.module_base, scan_cooldown_s=3.0)

        snap1 = read_docking_pad_state(sess, game=game, cache=cache, now_mono=10.0)
        assert snap1 is not None
        self.assertEqual(snap1.ctrl_addr, self.ctrl_addr)
        self.assertEqual(len(sess.scan_calls), 1)
        self.assertEqual(cache.module_base, 0x7FF600000000)

        # Module base change invalidates ctrl_addr & cooldown and triggers a clean rescan
        new_base = 0x7FF700000000
        new_ctrl = 0x20000000900
        sess.module_base = new_base
        sess.scan_hits = (new_ctrl,)
        sess.objects[(new_ctrl, CTRL_VT)] = _pack_ctrl(self.comp_addr, 2)

        snap2 = read_docking_pad_state(sess, game=game, cache=cache, now_mono=10.2)
        assert snap2 is not None
        self.assertEqual(snap2.ctrl_addr, new_ctrl)
        self.assertEqual(len(sess.scan_calls), 2)
        self.assertEqual(cache.module_base, new_base)
        self.assertEqual(cache.ctrl_addr, new_ctrl)

        # Subsequent poll under the new module_base reuses the updated cache
        snap3 = read_docking_pad_state(sess, game=game, cache=cache, now_mono=10.5)
        assert snap3 is not None
        self.assertEqual(snap3.ctrl_addr, new_ctrl)
        self.assertEqual(len(sess.scan_calls), 2)


@unittest.skipUnless(COLLECTOR_V7.is_file(), 'build-fast-v7 collector binary not present')
class TestBatchWatchSessionScanVtableLiveFixture(unittest.TestCase):
    def test_batch_watch_session_scan_vtable_against_owned_fixture(self) -> None:
        digest = hashlib.sha256(COLLECTOR_V7.read_bytes()).hexdigest()
        fixture = subprocess.Popen(
            [str(COLLECTOR_V7), '--fixture'],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        try:
            ready = json.loads(fixture.stdout.readline())['payload']
            game = {
                'pid': ready['pid'],
                'creation': int(ready['creation_filetime']),
                'path': str(COLLECTOR_V7),
            }
            vtable_rva = int(ready['vtable_rva'], 16)
            expected = (int(ready['address'], 16) + 256, int(ready['address'], 16) + 512)
            with tempfile.TemporaryDirectory() as tmpdir:
                out_log = Path(tmpdir) / 'scan.jsonl'
                with BatchWatchSession(COLLECTOR_V7, game, digest, output=out_log, metrics=False) as session:
                    self.assertTrue(session.supports_vtable_scan)
                    hits = session.scan_vtable(vtable_rva, max_hits=8, max_ms=3000)
                    self.assertEqual(hits, expected)
                    # Rejects invalid arguments and in-packet scan_vtable cleanly
                    with self.assertRaises(ValueError):
                        session.scan_vtable(vtable_rva, max_hits=0)
                    session.begin(8, 5000, fast=True)
                    with self.assertRaises(ValueError):
                        session.scan_vtable(vtable_rva)
                    fields = session.object_fields(expected[0], vtable_rva, ((0, 8),))
                    self.assertEqual(len(fields[(0, 8)]), 8)
                    self.assertTrue(session.end_retry()['validated'])
        finally:
            if fixture.poll() is None:
                fixture.stdin.write('exit\n')
                fixture.stdin.flush()
                fixture.wait(timeout=5)
            for stream in (fixture.stdin, fixture.stdout, fixture.stderr):
                if stream and not stream.closed:
                    stream.close()


if __name__ == '__main__':
    unittest.main()
