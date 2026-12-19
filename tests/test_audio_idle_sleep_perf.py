"""Offline regression & performance tests for M8 audio idle-sleep and selective wakeups."""
from __future__ import annotations

import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from elite_access.combat_audio import (
    CombatAudioEngine,
    HostileEmitterSpec,
    compute_crosshair_state,
)
from elite_access.enhanced_beacon.models import ColliderPoint
from elite_access.enhanced_beacon.soundscape import ColliderSoundscapeEngine
from elite_access.spatial_beacon import SpatialCompassBeacon
from native.scaleform.models import CompassSnapshot


class _CountingSpatialBackend:
    def __init__(self, *, solid_wav: bytes, chime_wav: bytes) -> None:
        self.calls: list[tuple[tuple[float, float, float], float, float]] = []
        self.chimes = 0
        self.closed = False

    def set_solid(self, position: tuple[float, float, float], gain: float, pitch_bend: float) -> None:
        self.calls.append((position, gain, pitch_bend))

    def play_lock_chime(self) -> None:
        self.chimes += 1

    def close(self) -> None:
        self.closed = True


class _CountingCombatBackend:
    def __init__(self, *, wavs: dict[str, bytes]) -> None:
        self.crosshair_calls: list[tuple[float, float, float]] = []
        self.pulse_calls: list[tuple[str, float, float, float]] = []
        self.hostile_calls: list[list] = []
        self.oneshots: list[tuple[str, float]] = []
        self.closed = False

    def set_crosshair(self, *, pan: float, gain: float, pitch_bend: float) -> None:
        self.crosshair_calls.append((pan, gain, pitch_bend))

    def play_crosshair_pulse(self, key: str, *, pan: float, gain: float, pitch_bend: float = 1.0) -> None:
        self.pulse_calls.append((key, pan, gain, pitch_bend))

    def set_hostile_emitters(self, emitters) -> None:
        self.hostile_calls.append(list(emitters))

    def play_oneshot(self, key: str, *, gain: float = 0.5) -> None:
        self.oneshots.append((key, gain))

    def close(self) -> None:
        self.closed = True


class _CountingSoundscapeBackend:
    def __init__(self, *, wav_assets: dict[str, bytes], max_emitters: int) -> None:
        self.emitters: dict[int, tuple[str | None, tuple[float, float, float], float, float]] = {}
        self.oneshots: list[tuple[str, tuple[float, float, float], float]] = []
        self.set_calls = 0
        self.closed = False

    def set_emitter(
        self,
        slot_idx: int,
        kind: str | None,
        position: tuple[float, float, float],
        gain: float,
        pitch_bend: float,
    ) -> None:
        self.set_calls += 1
        self.emitters[slot_idx] = (kind, position, gain, pitch_bend)

    def play_oneshot(self, kind: str, position: tuple[float, float, float], gain: float) -> None:
        self.oneshots.append((kind, position, gain))

    def close(self) -> None:
        self.closed = True


def _wait_until(pred, timeout_s: float = 1.5) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.005)
    return bool(pred())


class SpatialBeaconIdleSleepPerfTests(unittest.TestCase):
    def test_lazy_init_runs_once_then_parks_without_target_or_when_disallowed_or_stale(self):
        created: list[_CountingSpatialBackend] = []
        ready = threading.Event()

        def factory(*, solid_wav: bytes, chime_wav: bytes) -> _CountingSpatialBackend:
            b = _CountingSpatialBackend(solid_wav=solid_wav, chime_wav=chime_wav)
            created.append(b)
            ready.set()
            return b

        beacon = SpatialCompassBeacon(backend_factory=factory, lazy_init=True)
        try:
            self.assertTrue(beacon.set_enabled(True))
            self.assertTrue(ready.wait(2.0), 'lazy_init=True must still initialize backend before update_compass')
            self.assertEqual(len(created), 1)
            bk = created[0]

            # Without any target, worker must park after init with zero 60 Hz ticks.
            self.assertTrue(_wait_until(lambda: len(bk.calls) >= 1))
            time.sleep(0.02)
            calls_idle = len(bk.calls)
            time.sleep(0.14)
            self.assertEqual(len(bk.calls), calls_idle)

            # Active compass wakes worker and ramps gain up.
            snap = CompassSnapshot(
                active=True, in_front=True, prev_dir=1,
                vector=(0.6, 0.8, 0.0), azimuth_deg=36.9, elevation_deg=0.0,
                off_axis_deg=36.9, aligned=False, validated=True,
            )
            beacon.update_compass(snap)
            self.assertTrue(_wait_until(lambda: beacon.status()['gain'] > 0.25))

            # Disallow context (docked=True) -> finishes fade-out to 0.0, then parks!
            beacon.update_context(docked=True)
            self.assertTrue(_wait_until(lambda: beacon.status()['gain'] == 0.0 and bk.calls[-1][1] == 0.0))
            time.sleep(0.02)
            calls_docked = len(bk.calls)
            time.sleep(0.14)
            self.assertEqual(len(bk.calls), calls_docked)

            # Re-allow context (docked=False) while target is still fresh -> wakes immediately!
            beacon.update_context(docked=False)
            self.assertTrue(_wait_until(lambda: beacon.status()['gain'] > 0.15))

            # Yield to combat crosshair -> fades to 0.0 and parks, then wakes on pursuit=True!
            beacon.set_combat_state(pursuit=False, yield_to_crosshair=True)
            self.assertTrue(_wait_until(lambda: beacon.status()['gain'] == 0.0 and bk.calls[-1][1] == 0.0))
            time.sleep(0.02)
            calls_yield = len(bk.calls)
            time.sleep(0.14)
            self.assertEqual(len(bk.calls), calls_yield)

            beacon.set_combat_state(pursuit=True, yield_to_crosshair=False)
            self.assertTrue(_wait_until(lambda: beacon.status()['gain'] > 0.15))
            beacon.set_combat_state(pursuit=False, yield_to_crosshair=False)

            # Aligned chime plays before parking; target cleared -> fades/parks cleanly.
            aligned = CompassSnapshot(
                active=True, in_front=True, prev_dir=1,
                vector=(0.0, 1.0, 0.0), azimuth_deg=0.0, elevation_deg=0.0,
                off_axis_deg=0.0, aligned=True, validated=True,
            )
            beacon.update_compass(aligned)
            self.assertTrue(_wait_until(lambda: bk.chimes == 1 and beacon.status()['gain'] == 0.0))

            # Stale compass (> STALE_TIMEOUT_NS) parks worker cleanly.
            beacon.update_compass(snap)
            self.assertTrue(_wait_until(lambda: beacon.status()['gain'] > 0.2))
            with beacon._lock:
                beacon._last_compass_ns = time.monotonic_ns() - 5_000_000_000
            self.assertTrue(_wait_until(lambda: beacon.status()['gain'] == 0.0 and bk.calls[-1][1] == 0.0))
            time.sleep(0.02)
            calls_stale = len(bk.calls)
            time.sleep(0.14)
            self.assertEqual(len(bk.calls), calls_stale)

            thread = beacon._thread
        finally:
            beacon.close()
        self.assertTrue(created[0].closed)
        if thread is not None:
            self.assertFalse(thread.is_alive())

    def test_suppresses_unchanged_noop_notifies(self):
        beacon = SpatialCompassBeacon(backend_factory=_CountingSpatialBackend, lazy_init=True)
        try:
            snap = CompassSnapshot(
                active=True, in_front=True, prev_dir=1,
                vector=(0.6, 0.8, 0.0), azimuth_deg=36.9, elevation_deg=0.0,
                off_axis_deg=36.9, aligned=False, validated=True,
            )
            with patch.object(beacon._cond, 'notify_all', wraps=beacon._cond.notify_all) as mock_notify:
                # While disabled, repeated state/context/compass updates do not call notify_all().
                beacon.set_enabled(False)
                beacon.update_context(docked=False, gui_focus=0, dashboard_open=False, foreground=True)
                beacon.update_context(gui_focus=2)
                beacon.update_context(gui_focus=0)
                beacon.set_duck_scale(0.5)
                beacon.set_duck_scale(0.5)
                beacon.set_combat_state(pursuit=False, yield_to_crosshair=False)
                beacon.update_compass(None)
                beacon.update_compass(snap)
                self.assertEqual(mock_notify.call_count, 0)

                # Enabling once wakes worker; repeating no-ops stays silent.
                beacon.set_enabled(True)
                after_enable = mock_notify.call_count
                self.assertGreaterEqual(after_enable, 1)

                beacon.update_context(docked=False, gui_focus=0, dashboard_open=False, foreground=True)
                beacon.set_duck_scale(0.5)
                beacon.set_combat_state(pursuit=False, yield_to_crosshair=False)
                self.assertEqual(mock_notify.call_count, after_enable)

                # Changing duck scale while active wakes once; repeating same value does not.
                beacon.set_duck_scale(0.35)
                self.assertEqual(mock_notify.call_count, after_enable + 1)
                beacon.set_duck_scale(0.35)
                self.assertEqual(mock_notify.call_count, after_enable + 1)
        finally:
            beacon.close()


class CombatAudioIdleSleepPerfTests(unittest.TestCase):
    def test_defers_backend_init_until_active_cue_and_wakes_on_context(self):
        created: list[_CountingCombatBackend] = []

        def factory(*, wavs: dict[str, bytes]) -> _CountingCombatBackend:
            b = _CountingCombatBackend(wavs=wavs)
            created.append(b)
            return b

        eng = CombatAudioEngine(backend_factory=factory, lazy_init=True)
        try:
            # Enabling with no cues must NOT initialize backend or spin.
            self.assertTrue(eng.set_enabled(True))
            eng.step_once(dt_s=0.016)
            time.sleep(0.10)
            self.assertEqual(len(created), 0)
            self.assertFalse(eng.status()['backend_ready'])

            # Cue arriving while context disallows audio (dashboard_open=True) still defers backend init.
            eng.update_context(dashboard_open=True)
            lock_st = compute_crosshair_state(
                azimuth_deg=0.0, elevation_deg=0.0, off_axis_deg=1.0,
                in_front=True, in_range=True,
            )
            eng.update_crosshair(lock_st)
            eng.step_once(dt_s=0.016)
            time.sleep(0.08)
            self.assertEqual(len(created), 0)

            # Context becoming allowed wakes worker, initializes backend once, and plays audio!
            eng.update_context(dashboard_open=False)
            self.assertTrue(_wait_until(lambda: len(created) == 1 and eng.status()['gain'] > 0.1))
            bk = created[0]

            # Clearing crosshair + hostiles silences backend and parks worker cleanly.
            eng.update_hostiles([HostileEmitterSpec(vector=(-1.0, 0.0, 0.0), gain=0.25, pitch_bend=1.0)])
            self.assertTrue(_wait_until(lambda: any(len(c) == 1 for c in bk.hostile_calls)))
            eng.update_crosshair(None)
            eng.update_hostiles(())
            self.assertTrue(_wait_until(lambda: eng.status()['gain'] == 0.0 and bk.hostile_calls[-1] == []))
            time.sleep(0.02)
            cross_idle = len(bk.crosshair_calls)
            host_idle = len(bk.hostile_calls)
            time.sleep(0.14)
            self.assertEqual(len(bk.crosshair_calls), cross_idle)
            self.assertEqual(len(bk.hostile_calls), host_idle)

            # Stale hostiles get silenced on backend before worker parks.
            eng.update_hostiles([HostileEmitterSpec(vector=(1.0, 0.0, 0.0), gain=0.25, pitch_bend=1.0)])
            self.assertTrue(_wait_until(lambda: len(bk.hostile_calls[-1]) == 1))
            with eng._lock:
                eng._last_hostiles_ns = time.monotonic_ns() - 5_000_000_000
            self.assertTrue(_wait_until(lambda: bk.hostile_calls[-1] == []))
            time.sleep(0.02)
            host_stale = len(bk.hostile_calls)
            time.sleep(0.14)
            self.assertEqual(len(bk.hostile_calls), host_stale)

            thread = eng._thread
        finally:
            eng.close()
        self.assertTrue(created[0].closed)
        if thread is not None:
            self.assertFalse(thread.is_alive())

    def test_suppresses_unchanged_noop_notifies(self):
        eng = CombatAudioEngine(backend_factory=_CountingCombatBackend, lazy_init=True)
        try:
            with patch.object(eng._cond, 'notify_all', wraps=eng._cond.notify_all) as mock_notify:
                eng.set_enabled(False)
                eng.update_context(docked=False, gui_focus=0, dashboard_open=False, foreground=True)
                eng.update_context(gui_focus=2)
                eng.update_context(gui_focus=0)
                eng.update_crosshair(None)
                eng.update_hostiles(())
                self.assertEqual(mock_notify.call_count, 0)

                # Enable with no cues -> still idle, 0 notifies.
                eng.set_enabled(True)
                self.assertEqual(mock_notify.call_count, 0)

                # Valid crosshair wakes once; repeated identical crosshair does not spam notify_all.
                up_st = compute_crosshair_state(
                    azimuth_deg=-25.0, elevation_deg=20.0, off_axis_deg=32.0,
                    in_front=True, in_range=True,
                )
                eng.update_crosshair(up_st)
                self.assertEqual(mock_notify.call_count, 1)
                eng.update_crosshair(up_st)
                self.assertEqual(mock_notify.call_count, 1)
                eng.update_context(docked=False, gui_focus=0, dashboard_open=False, foreground=True)
                self.assertEqual(mock_notify.call_count, 1)
        finally:
            eng.close()


class SoundscapeIdleSleepPerfTests(unittest.TestCase):
    def test_stale_colliders_fade_and_park_and_selective_notify_skips_noops(self):
        created: list[_CountingSoundscapeBackend] = []

        def factory(*, wav_assets: dict[str, bytes], max_emitters: int) -> _CountingSoundscapeBackend:
            b = _CountingSoundscapeBackend(wav_assets=wav_assets, max_emitters=max_emitters)
            created.append(b)
            return b

        snd = ColliderSoundscapeEngine(enabled=True, backend_factory=factory)
        try:
            c_star = ColliderPoint(
                collider_id='sc:0', kind='hazard_star', position_unit=(-0.8, 0.6, 0.0),
                gain=0.9, pitch_bend=1.04, threat=0.9, angular_radius_deg=25.0,
                off_axis_deg=53.0, distance_metric=0.6,
            )
            with patch.object(snd._cond, 'notify_all', wraps=snd._cond.notify_all) as mock_notify:
                # Repeated empty/unchanged updates while idle never notify.
                snd.update_colliders(())
                snd.update_context(docked=False, gui_focus=0, dashboard_open=False, foreground=True)
                snd.update_context(docked=True)
                snd.update_colliders((c_star,))
                self.assertEqual(mock_notify.call_count, 0)

                # Becoming allowed with fresh collider wakes once.
                snd.update_context(docked=False)
                self.assertEqual(mock_notify.call_count, 1)
                # Repeating identical collider and unchanged context does not notify.
                snd.update_colliders((c_star,))
                snd.update_context(docked=False, gui_focus=0, dashboard_open=False, foreground=True)
                self.assertEqual(mock_notify.call_count, 1)

            self.assertTrue(_wait_until(lambda: len(created) == 1 and created[0].emitters.get(0, (None, None, 0.0))[2] > 0.1))
            bk = created[0]

            # Mark update stale -> gain decays to 0.0, then worker parks with 0 further calls!
            with snd._lock:
                snd._last_update_ns = time.monotonic_ns() - 5_000_000_000
            self.assertTrue(_wait_until(lambda: bk.emitters.get(0, (None, None, 1.0))[2] == 0.0))
            time.sleep(0.02)
            calls_stale = bk.set_calls
            time.sleep(0.14)
            self.assertEqual(bk.set_calls, calls_stale)

            with snd._lock:
                self.assertFalse(snd._has_active_audio_locked())
                self.assertFalse(snd._should_tick_locked())

            thread = snd._thread
        finally:
            snd.close()
        self.assertTrue(created[0].closed)
        if thread is not None:
            self.assertFalse(thread.is_alive())

    def test_update_context_starts_worker_when_colliders_arrived_while_disallowed(self):
        created: list[_CountingSoundscapeBackend] = []

        def factory(*, wav_assets: dict[str, bytes], max_emitters: int) -> _CountingSoundscapeBackend:
            b = _CountingSoundscapeBackend(wav_assets=wav_assets, max_emitters=max_emitters)
            created.append(b)
            return b

        snd = ColliderSoundscapeEngine(enabled=True, backend_factory=factory)
        try:
            c_star = ColliderPoint(
                collider_id='sc:0', kind='hazard_star', position_unit=(-0.8, 0.6, 0.0),
                gain=0.9, pitch_bend=1.04, threat=0.9, angular_radius_deg=25.0,
                off_axis_deg=53.0, distance_metric=0.6,
            )
            snd.update_context(foreground=False)
            snd.update_colliders((c_star,))
            snd.update_context(foreground=True)
            self.assertTrue(
                _wait_until(lambda: len(created) == 1 and created[0].emitters.get(0, (None, None, 0.0))[2] > 0.05),
                'update_context(foreground=True) must start worker thread when fresh colliders arrived while disallowed',
            )
        finally:
            snd.close()


if __name__ == '__main__':
    unittest.main()
