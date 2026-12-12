"""Unit tests for ManualDockingMonitor and DockingAudioBeacon (KO/EN bilingual + fake audio backend)."""
from __future__ import annotations

from dataclasses import dataclass
import io
import math
import time
import unittest
import wave

from elite_access.docking_monitor import (
    DOCKING_BASE_HZ,
    FOCUS,
    INFO,
    WARNING,
    DockingAudioBeacon,
    DockingCueResult,
    ManualDockingMonitor,
    compute_pad_lateral_pan,
    compute_pad_longitudinal_pitch,
    format_pad_directional_cue,
    synth_docking_sine_tone,
    synth_pad_aligned_chime,
)
from elite_access.i18n import use_language


@dataclass(frozen=True)
class _FakePadSnap:
    mode: int = 2
    active: bool = True
    docked_native: bool = False
    phase: int | None = 2
    is_aligned: bool = False
    orient_error: float | None = 0.0
    aux_metric: float | None = 0.0
    pad_x: float | None = 0.0
    pad_y: float | None = 0.0
    pad_z: float | None = 0.0
    pad_w: float | None = 1.0


class _FakeAudioBackend:
    def __init__(self, *, sine_wav: bytes, chime_wav: bytes) -> None:
        self.sine_wav = sine_wav
        self.chime_wav = chime_wav
        self.tones: list[tuple[float, float, float]] = []
        self.chimes = 0
        self.closed = False
        self.fail_next = False
        self.attempts = 0

    def set_tone(self, pan: float, gain: float, pitch_bend: float) -> None:
        self.attempts += 1
        if self.fail_next:
            raise RuntimeError('audio_device_lost')
        self.tones.append((pan, gain, pitch_bend))

    def play_aligned_chime(self) -> None:
        self.chimes += 1

    def close(self) -> None:
        self.closed = True


class TestManualDockingMonitor(unittest.TestCase):
    def test_entry_and_gear_reminder_ko_and_en(self) -> None:
        for lang, expect_pad, expect_gear in (
            ('ko', '착륙 패드 31 정렬 활성', '랜딩 기어'),
            ('en', 'Landing pad 31 alignment active', 'landing gear'),
        ):
            with self.subTest(lang=lang), use_language(lang):
                mon = ManualDockingMonitor()
                snap = _FakePadSnap(pad_x=3.0, pad_y=10.0, pad_z=2.0)
                res = mon.update(snap, landing_gear=False, pad_number=31, now_mono=10.0)
                self.assertIsInstance(res, DockingCueResult)
                self.assertTrue(res.pad_active)
                self.assertFalse(res.aligned_chime)
                self.assertEqual(len(res.alerts), 1)
                msg, prio, key = res.alerts[0]
                self.assertIn(expect_pad, msg)
                self.assertIn(expect_gear.lower(), msg.lower())
                self.assertEqual(prio, WARNING)
                self.assertEqual(key, 'docking:pad_active')

                # Inside 6s cooldown: no duplicate gear reminder
                res2 = mon.update(snap, landing_gear=False, pad_number=31, now_mono=14.0)
                self.assertFalse(any(k == 'docking:gear' for _, _, k in res2.alerts))

                # After 6s cooldown: gear reminder fires again (even in quiet verbosity)
                res3 = mon.update(snap, landing_gear=False, pad_number=31, verbosity='quiet', now_mono=16.5)
                self.assertTrue(any(k == 'docking:gear' and p == WARNING for _, p, k in res3.alerts))

                # Once gear deployed: no gear reminder
                res4 = mon.update(snap, landing_gear=True, pad_number=31, now_mono=23.0)
                self.assertFalse(any(k == 'docking:gear' for _, _, k in res4.alerts))

    def test_speed_warning_debounced_ko_and_en(self) -> None:
        for lang, expected in (('ko', '감속'), ('en', 'slow down')):
            with self.subTest(lang=lang), use_language(lang):
                mon = ManualDockingMonitor()
                snap = _FakePadSnap(pad_x=2.0, pad_y=8.0, pad_z=0.0)
                mon.update(snap, landing_gear=True, now_mono=10.0)
                res1 = mon.update(snap, landing_gear=True, docking_speed_too_fast=True, now_mono=10.5)
                self.assertEqual(len(res1.alerts), 1)
                self.assertEqual(res1.alerts[0][1], WARNING)
                self.assertEqual(res1.alerts[0][2], 'docking:speed')
                self.assertIn(expected, res1.alerts[0][0].lower())

                # Debounced within 4s
                res2 = mon.update(snap, landing_gear=True, docking_speed_too_fast=True, now_mono=12.0)
                self.assertFalse(any(k == 'docking:speed' for _, _, k in res2.alerts))

                # Fires again after 4s
                res3 = mon.update(snap, landing_gear=True, docking_speed_too_fast=True, verbosity='quiet', now_mono=14.6)
                self.assertTrue(any(k == 'docking:speed' for _, _, k in res3.alerts))

    def test_directional_cues_sign_convention_and_deadband(self) -> None:
        with use_language('ko'):
            self.assertEqual(format_pad_directional_cue(3.5, 12.0, 2.0, 0.3), '오른쪽 3.5, 앞 2, 오른쪽으로 기수 회전, 하강 12')
            self.assertEqual(format_pad_directional_cue(-1.2, 4.0, -0.5, -0.4), '왼쪽 1.2, 뒤 0.5, 왼쪽으로 기수 회전, 하강 4')
            self.assertEqual(format_pad_directional_cue(0.05, 5.0, -0.1, 0.02), '중앙 정렬, 하강 5')
            self.assertEqual(format_pad_directional_cue(0.05, 0.1, -0.1, 0.02), '')

        with use_language('en'):
            self.assertEqual(format_pad_directional_cue(3.5, 12.0, 2.0, 0.3), 'Right 3.5, Forward 2, Yaw right, Descend 12')
            self.assertEqual(format_pad_directional_cue(-1.2, 4.0, -0.5, -0.4), 'Left 1.2, Back 0.5, Yaw left, Descend 4')
            self.assertEqual(format_pad_directional_cue(0.05, 5.0, -0.1, 0.02), 'Centered, Descend 5')
            self.assertEqual(format_pad_directional_cue(0.05, 0.1, -0.1, 0.02), '')

        # Monitor debounces directional cues at ~2.2s and respects quiet verbosity
        with use_language('en'):
            mon = ManualDockingMonitor()
            snap = _FakePadSnap(pad_x=4.0, pad_y=9.0, pad_z=-3.0, orient_error=0.0)
            mon.update(snap, landing_gear=True, now_mono=10.0)
            # Too early (1.0s < 2.2s)
            self.assertEqual(mon.update(snap, landing_gear=True, now_mono=11.0).alerts, ())
            # At 2.3s -> emits guidance
            res = mon.update(snap, landing_gear=True, now_mono=12.3)
            self.assertEqual(len(res.alerts), 1)
            self.assertEqual(res.alerts[0][1], INFO)
            self.assertEqual(res.alerts[0][2], 'docking:guidance')
            self.assertIn('Right 4', res.alerts[0][0])
            self.assertIn('Back 3', res.alerts[0][0])
            self.assertIn('Descend 9', res.alerts[0][0])
            # Quiet verbosity suppresses routine guidance
            self.assertEqual(mon.update(snap, landing_gear=True, verbosity='quiet', now_mono=16.0).alerts, ())

    def test_aligned_rising_edge_chime_and_docked_reset(self) -> None:
        with use_language('ko'):
            mon = ManualDockingMonitor()
            unaligned = _FakePadSnap(is_aligned=False, pad_x=2.0, pad_y=6.0, pad_z=1.0)
            aligned = _FakePadSnap(phase=4, is_aligned=True, pad_x=0.0, pad_y=3.0, pad_z=0.0)

            res_enter = mon.update(unaligned, landing_gear=True, now_mono=10.0)
            self.assertFalse(res_enter.aligned_chime)

            res_align = mon.update(aligned, landing_gear=True, now_mono=11.0)
            self.assertTrue(res_align.aligned_chime)
            self.assertTrue(res_align.pad_active)
            self.assertEqual(len(res_align.alerts), 1)
            self.assertEqual(res_align.alerts[0][1], FOCUS)
            self.assertEqual(res_align.alerts[0][2], 'docking:aligned')
            self.assertIn('정렬 완료', res_align.alerts[0][0])

            # Staying aligned does not re-trigger chime or speech
            res_stay = mon.update(aligned, landing_gear=True, now_mono=14.0)
            self.assertFalse(res_stay.aligned_chime)
            self.assertEqual(res_stay.alerts, ())

            # Mode 3 (docked_native) resets cleanly with zero duplicate alerts
            docked_snap = _FakePadSnap(mode=3, active=False, docked_native=True, phase=5, is_aligned=True)
            res_dock = mon.update(docked_snap, landing_gear=True, now_mono=15.0)
            self.assertFalse(res_dock.pad_active)
            self.assertFalse(res_dock.aligned_chime)
            self.assertEqual(res_dock.alerts, ())

            # Subsequent pad entry announces fresh activation
            res_reenter = mon.update(unaligned, landing_gear=True, now_mono=20.0)
            self.assertTrue(res_reenter.pad_active)
            self.assertEqual(res_reenter.alerts[0][2], 'docking:pad_active')

            # Official Status.json docked=True also resets silently
            res_dock2 = mon.update(unaligned, landing_gear=True, docked=True, now_mono=21.0)
            self.assertFalse(res_dock2.pad_active)
            self.assertEqual(res_dock2.alerts, ())

    def test_format_status_summary_left_alt_l_ko_and_en(self) -> None:
        active_snap = _FakePadSnap(pad_x=2.5, pad_y=7.0, pad_z=-1.5, is_aligned=False)
        aligned_snap = _FakePadSnap(phase=4, is_aligned=True)
        docked_snap = _FakePadSnap(mode=3, active=False, docked_native=True, phase=5, is_aligned=True)

        with use_language('ko'):
            s1 = ManualDockingMonitor.format_status_summary(
                active_snap, docking_speed_text='12 m/s', landing_gear=False, pad_number=16,
            )
            self.assertIn('착륙 패드 16', s1)
            self.assertIn('오른쪽 2.5', s1)
            self.assertIn('랜딩 기어 미전개', s1)
            self.assertIn('12 m/s', s1)

            s2 = ManualDockingMonitor.format_status_summary(aligned_snap, landing_gear=True, pad_number=16)
            self.assertIn('정렬 완료', s2)
            self.assertIn('랜딩 기어 전개', s2)

            s3 = ManualDockingMonitor.format_status_summary(None, docking_info_text='Pad 16', landing_gear=True, pad_number=16)
            self.assertIn('배정 패드 16', s3)

            s4 = ManualDockingMonitor.format_status_summary(docked_snap, landing_gear=True, pad_number=16)
            self.assertIn('패드 16 착륙 완료', s4)

        with use_language('en'):
            s1 = ManualDockingMonitor.format_status_summary(
                active_snap, docking_speed_text='12 m/s', landing_gear=False, pad_number=16,
            )
            self.assertIn('Landing pad 16', s1)
            self.assertIn('Right 2.5', s1)
            self.assertIn('Landing gear retracted', s1)

            s2 = ManualDockingMonitor.format_status_summary(aligned_snap, landing_gear=True, pad_number=16)
            self.assertIn('Aligned, descend gently', s2)

            s3 = ManualDockingMonitor.format_status_summary(None, landing_gear=False)
            self.assertIn('Landing pad alignment inactive', s3)

            s4 = ManualDockingMonitor.format_status_summary(docked_snap, landing_gear=True, pad_number=16)
            self.assertIn('Docked on pad 16', s4)


class TestDockingAudioBeacon(unittest.TestCase):
    def test_wav_synthesis_and_pan_pitch_math(self) -> None:
        tone = synth_docking_sine_tone(DOCKING_BASE_HZ)
        chime = synth_pad_aligned_chime()
        for raw in (tone, chime):
            with wave.open(io.BytesIO(raw), 'rb') as wf:
                self.assertEqual(wf.getnchannels(), 1)
                self.assertEqual(wf.getsampwidth(), 2)
                self.assertGreater(wf.getnframes(), 1000)

        self.assertEqual(compute_pad_lateral_pan(None), 0.0)
        self.assertEqual(compute_pad_lateral_pan(math.nan), 0.0)
        self.assertEqual(compute_pad_lateral_pan(0.1), 0.0)
        self.assertGreater(compute_pad_lateral_pan(5.0), 0.2)
        self.assertLess(compute_pad_lateral_pan(-5.0), -0.2)
        self.assertAlmostEqual(compute_pad_lateral_pan(100.0), 1.0, places=5)
        self.assertAlmostEqual(compute_pad_lateral_pan(-100.0), -1.0, places=5)

        self.assertEqual(compute_pad_longitudinal_pitch(None), 1.0)
        self.assertEqual(compute_pad_longitudinal_pitch(0.1), 1.0)
        self.assertGreater(compute_pad_longitudinal_pitch(6.0), 1.1)
        self.assertLess(compute_pad_longitudinal_pitch(-6.0), 0.9)
        self.assertLessEqual(compute_pad_longitudinal_pitch(100.0), 1.48)
        self.assertGreaterEqual(compute_pad_longitudinal_pitch(-100.0), 0.68)

    def test_beacon_pan_pitch_chime_context_and_lifecycle(self) -> None:
        created: list[_FakeAudioBackend] = []

        def factory(*, sine_wav: bytes, chime_wav: bytes) -> _FakeAudioBackend:
            b = _FakeAudioBackend(sine_wav=sine_wav, chime_wav=chime_wav)
            created.append(b)
            return b

        beacon = DockingAudioBeacon(backend_factory=factory, lazy_init=True)
        try:
            self.assertFalse(beacon.enabled)
            self.assertTrue(beacon.toggle())
            self.assertTrue(beacon.enabled)
            # Lazy init does not construct backend until pad is active
            self.assertEqual(len(created), 0)

            now_ns = time.monotonic_ns()
            beacon.update_pad(_FakePadSnap(pad_x=6.0, pad_y=10.0, pad_z=5.0, is_aligned=False), now_ns=now_ns)
            for _ in range(12):
                beacon.step_once(now_ns=now_ns)
            self.assertEqual(len(created), 1)
            backend = created[0]
            last_pan, last_gain, last_pitch = backend.tones[-1]
            self.assertGreater(last_pan, 0.4)
            self.assertGreater(last_gain, 0.2)
            self.assertGreater(last_pitch, 1.1)
            self.assertEqual(backend.chimes, 0)

            # Move left & back -> pan < 0, pitch < 1
            beacon.update_pad(_FakePadSnap(pad_x=-8.0, pad_y=8.0, pad_z=-7.0, is_aligned=False), now_ns=now_ns)
            for _ in range(25):
                beacon.step_once(now_ns=now_ns)
            last_pan, last_gain, last_pitch = backend.tones[-1]
            self.assertLess(last_pan, -0.4)
            self.assertLess(last_pitch, 0.9)

            # Aligned rising edge -> plays confirmation chime once and fades guidance tone out
            beacon.update_pad(_FakePadSnap(phase=4, pad_x=0.0, pad_y=2.0, pad_z=0.0, is_aligned=True), now_ns=now_ns)
            for _ in range(30):
                beacon.step_once(now_ns=now_ns)
            self.assertEqual(backend.chimes, 1)
            self.assertEqual(backend.tones[-1][1], 0.0)
            st = beacon.status()
            self.assertTrue(st['is_aligned'])
            self.assertEqual(st['chime_count'], 1)
            self.assertEqual(st['gain'], 0.0)

            # Context gating (dashboard open silences active unaligned pad)
            beacon.update_pad(_FakePadSnap(pad_x=6.0, pad_y=8.0, pad_z=4.0, is_aligned=False), now_ns=now_ns)
            beacon.step_once(now_ns=now_ns)
            self.assertGreater(backend.tones[-1][1], 0.0)
            beacon.update_context(dashboard_open=True)
            for _ in range(30):
                beacon.step_once(now_ns=now_ns)
            self.assertEqual(backend.tones[-1][1], 0.0)

            # Re-open context and verify backend failure fails closed cleanly
            beacon.update_context(dashboard_open=False)
            backend.fail_next = True
            beacon.step_once(now_ns=now_ns)
            self.assertFalse(beacon.enabled)
            self.assertEqual(beacon.status()['backend_error'], 'RuntimeError')
        finally:
            beacon.close()
        self.assertTrue(created[0].closed)

    def test_docking_beacon_backend_error_halts_ticking_and_skips_unchanged_context_notify(self) -> None:
        from unittest.mock import patch

        created: list[_FakeAudioBackend] = []

        def factory(*, sine_wav: bytes, chime_wav: bytes) -> _FakeAudioBackend:
            b = _FakeAudioBackend(sine_wav=sine_wav, chime_wav=chime_wav)
            created.append(b)
            return b

        beacon = DockingAudioBeacon(backend_factory=factory, lazy_init=False)
        try:
            # 1. update_context skips notify_all when values are unchanged.
            with patch.object(beacon._cond, 'notify_all', wraps=beacon._cond.notify_all) as mock_notify:
                beacon.update_context(docked=False, gui_focus=0, dashboard_open=False, foreground=True)
                self.assertEqual(mock_notify.call_count, 0)
                beacon.update_context(dashboard_open=True)
                self.assertEqual(mock_notify.call_count, 1)
                beacon.update_context(docked=False, gui_focus=0, dashboard_open=True, foreground=True)
                self.assertEqual(mock_notify.call_count, 1)
                beacon.update_context(dashboard_open=False)
                self.assertEqual(mock_notify.call_count, 2)

            # 2. Runtime backend failure zeroes gain, clears pending chimes, and halts 60 Hz retries.
            self.assertTrue(beacon.set_enabled(True))
            backend = created[0]
            now_ns = time.monotonic_ns()
            beacon.update_pad(_FakePadSnap(pad_x=6.0, pad_y=10.0, pad_z=4.0, is_aligned=False), now_ns=now_ns)
            for _ in range(8):
                beacon.step_once(now_ns=now_ns)
            self.assertGreater(beacon.status()['gain'], 0.2)

            with beacon._lock:
                beacon._pending_chime = True
            backend.fail_next = True
            beacon.step_once(now_ns=now_ns)

            st = beacon.status()
            self.assertFalse(beacon.enabled)
            self.assertEqual(st['backend_error'], 'RuntimeError')
            self.assertEqual(st['gain'], 0.0)
            with beacon._lock:
                self.assertFalse(beacon._pending_chime)
                self.assertFalse(beacon._should_tick_locked())

            attempts_after_error = backend.attempts
            for _ in range(5):
                beacon.step_once(now_ns=now_ns)
            time.sleep(0.08)
            self.assertEqual(backend.attempts, attempts_after_error)
            self.assertFalse(beacon.set_enabled(True))
        finally:
            beacon.close()

    def test_product_runtime_announces_docking_and_proximity_backend_errors_once_ko_and_en(self) -> None:
        import queue as _q
        from unittest.mock import Mock, patch
        from elite_access import runtime as product
        from elite_access.dashboard_input import DashboardKeyGate
        from elite_access.accessibility import AccessibilityEngine
        from elite_access.ui import UIProvider

        class _FailedDockBeacon:
            def __init__(self) -> None:
                self.enabled = False

            def set_enabled(self, _v: bool) -> bool:
                return False

            def update_context(self, **_kw) -> None:
                pass

            def status(self) -> dict[str, object]:
                return {'enabled': False, 'backend_error': 'RuntimeError'}

        class _FailedProxBeacon:
            def __init__(self) -> None:
                self.enabled = True

            def update_proximity(self, *_a, **_kw) -> None:
                pass

            def update_obstacle_evasion(self, *_a, **_kw) -> None:
                pass

            def update_star_evasion(self, *_a, **_kw) -> None:
                pass

            def status(self) -> dict[str, object]:
                return {'enabled': True, 'backend_error': 'SynthizerError'}

        for lang, expect_dock, expect_prox in (
            ('ko', '도킹 유도음 오디오를 시작할 수 없습니다.', '근접 경고 오디오를 시작할 수 없습니다.'),
            ('en', 'Could not start docking audio beacon.', 'Could not start proximity warning audio.'),
        ):
            with self.subTest(lang=lang), use_language(lang):
                worker = product.ProductWorker.__new__(product.ProductWorker)
                worker.dashboard_gate = DashboardKeyGate()
                worker.engine = AccessibilityEngine(expected_build_id='a' * 64, expected_session_id='s1')
                worker.state = {'game': {'pid': 101}}
                worker.input_observer = None
                worker.spatial_beacon = None
                worker.horizon_beacon = None
                worker.compass_align = None
                worker.post_jump_avoidance = None
                worker.bindings = {}
                worker._toggle_binding_cache = {}
                worker._beacon_error_announced = False
                worker._horizon_error_announced = False
                worker._docking_error_announced = False
                # Simulate sample drain flipping _proximity_error_announced before _sync_dashboard_context runs.
                worker._proximity_error_announced = True
                worker._escape_align_active = False
                worker._escape_probe_active = False
                worker._scoop_auto_beacon_active = False
                worker._interdiction_auto_beacon_active = False
                worker._near_body_for_escape = False
                worker._fsd_charge_started_mono = None
                worker._prev_fsd_jump_flag = False
                worker._pending_fsd_jump_arrival = None
                worker._horizon_beacon_enabled = False
                worker._orbital_monitor_active = False
                worker._orbital_hud_live = False
                worker._last_orbital_pitch_deg = None
                worker._orbital_hold_level = False
                worker._last_valid_near_planet_mono = 0.0
                worker._last_orbital_body_name = None
                worker._last_generic_hud_message = None
                worker._last_dashboard_sync_key = None
                worker._sc_monitor_active = False
                worker._sc_monitor_interval_s = 1.0
                worker._hud_monitor_active = False
                worker._hud_monitor_interval_s = 1.25
                worker._manual_beacon_enabled = False
                worker._scoop_auto_suppressed = False
                worker._interdiction_auto_suppressed = False
                worker._docking_granted_active = True
                worker._docking_pad_live = True
                worker._docking_monitor_active = True
                worker._docking_monitor_interval_s = 0.14
                worker._cs_monitor_active = False
                worker._collision_monitor_active = False
                worker._radar_monitor_active = False
                worker._proximity_audio_enabled = True
                worker._flight_hud_samples = _q.SimpleQueue()
                worker._ship_computer_samples = _q.SimpleQueue()
                worker._orbital_samples = _q.SimpleQueue()
                worker.docking_beacon = _FailedDockBeacon()
                worker.proximity_beacon = _FailedProxBeacon()

                worker.provider = Mock(spec=UIProvider)
                worker.provider.in_text_input.return_value = False
                worker.provider._compass_streaming = False
                worker.provider.latest_compass_snapshot.return_value = None

                delivered: list = []
                recorded: list = []
                worker.deliver = lambda msgs: delivered.extend(msgs)
                worker.record = lambda src, kind, payload: recorded.append((src, kind, payload))

                with patch('elite_access.runtime.dashboard_sync.foreground_pid', return_value=101):
                    worker._sync_dashboard_context()
                    self.assertEqual([m.text for m in delivered], [expect_dock, expect_prox])
                    self.assertEqual(
                        [(src, kind, p['backend_error']) for src, kind, p in recorded],
                        [
                            ('system', 'docking_beacon_error', 'RuntimeError'),
                            ('system', 'proximity_beacon_error', 'SynthizerError'),
                        ],
                    )
                    self.assertTrue(worker._docking_error_announced)
                    self.assertTrue(worker._proximity_error_announced)

                    # Second sync with same failed beacons must NOT repeat announcements.
                    worker._last_dashboard_sync_key = None
                    worker._sync_dashboard_context()
                    self.assertEqual(len(delivered), 2)
                    self.assertEqual(len(recorded), 2)

    def test_sync_dashboard_context_memoized_early_return_bypassed_for_async_docking_and_proximity_errors(self) -> None:
        import queue as _q
        from unittest.mock import Mock, patch
        from elite_access import runtime as product
        from elite_access.dashboard_input import DashboardKeyGate
        from elite_access.accessibility import AccessibilityEngine
        from elite_access.ui import UIProvider

        class _AlwaysMatchSyncKey:
            def __init__(self) -> None:
                self.comparisons = 0

            def __eq__(self, _other: object) -> bool:
                self.comparisons += 1
                return True

        class _AsyncDockBeacon:
            def __init__(self) -> None:
                self.enabled = False
                self.backend_error: str | None = None

            def set_enabled(self, _v: bool) -> bool:
                return self.backend_error is None

            def update_context(self, **_kw) -> None:
                pass

            def status(self) -> dict[str, object]:
                return {'enabled': self.enabled, 'backend_error': self.backend_error}

        class _AsyncProxBeacon:
            def __init__(self) -> None:
                self.enabled = True
                self.backend_error: str | None = None

            def update_proximity(self, *_a, **_kw) -> None:
                pass

            def update_obstacle_evasion(self, *_a, **_kw) -> None:
                pass

            def update_star_evasion(self, *_a, **_kw) -> None:
                pass

            def status(self) -> dict[str, object]:
                return {'enabled': self.enabled, 'backend_error': self.backend_error}

        for lang, expect_dock, expect_prox in (
            ('ko', '도킹 유도음 오디오를 시작할 수 없습니다.', '근접 경고 오디오를 시작할 수 없습니다.'),
            ('en', 'Could not start docking audio beacon.', 'Could not start proximity warning audio.'),
        ):
            with self.subTest(lang=lang), use_language(lang):
                worker = product.ProductWorker.__new__(product.ProductWorker)
                worker.dashboard_gate = DashboardKeyGate()
                worker.engine = AccessibilityEngine(expected_build_id='a' * 64, expected_session_id='s1')
                worker.state = {'game': {'pid': 101}}
                worker.input_observer = None
                worker.spatial_beacon = None
                worker.horizon_beacon = None
                worker.compass_align = None
                worker.post_jump_avoidance = None
                worker.bindings = {}
                worker._toggle_binding_cache = {}
                worker._beacon_error_announced = False
                worker._horizon_error_announced = False
                worker._docking_error_announced = False
                worker._proximity_error_announced = False
                worker._proximity_error_spoken_beacon = None
                worker._escape_align_active = False
                worker._escape_probe_active = False
                worker._scoop_auto_beacon_active = False
                worker._interdiction_auto_beacon_active = False
                worker._near_body_for_escape = False
                worker._fsd_charge_started_mono = None
                worker._prev_fsd_jump_flag = False
                worker._pending_fsd_jump_arrival = None
                worker._horizon_beacon_enabled = False
                worker._orbital_monitor_active = False
                worker._orbital_hud_live = False
                worker._last_orbital_pitch_deg = None
                worker._orbital_hold_level = False
                worker._last_valid_near_planet_mono = 0.0
                worker._last_orbital_body_name = None
                worker._last_generic_hud_message = None
                worker._sc_monitor_active = False
                worker._sc_monitor_interval_s = 1.0
                worker._hud_monitor_active = False
                worker._hud_monitor_interval_s = 1.25
                worker._manual_beacon_enabled = False
                worker._scoop_auto_suppressed = False
                worker._interdiction_auto_suppressed = False
                worker._docking_granted_active = True
                worker._docking_pad_live = True
                worker._docking_monitor_active = True
                worker._docking_monitor_interval_s = 0.14
                worker._cs_monitor_active = False
                worker._collision_monitor_active = False
                worker._radar_monitor_active = False
                worker._proximity_audio_enabled = True
                worker._flight_hud_samples = _q.SimpleQueue()
                worker._ship_computer_samples = _q.SimpleQueue()
                worker._orbital_samples = _q.SimpleQueue()

                dock_beacon = _AsyncDockBeacon()
                prox_beacon = _AsyncProxBeacon()
                worker.docking_beacon = dock_beacon
                worker.proximity_beacon = prox_beacon

                worker.provider = Mock(spec=UIProvider)
                worker.provider.in_text_input.return_value = False
                worker.provider._compass_streaming = False
                worker.provider.latest_compass_snapshot.return_value = None

                delivered: list = []
                recorded: list = []
                worker.deliver = lambda msgs: delivered.extend(msgs)
                worker.record = lambda src, kind, payload: recorded.append((src, kind, payload))

                read_count = {'n': 0}
                orig_read = worker.engine.read_state

                def counted_read(*args, **kwargs):
                    read_count['n'] += 1
                    return orig_read(*args, **kwargs)

                matcher = _AlwaysMatchSyncKey()
                with patch.object(worker.engine, 'read_state', side_effect=counted_read), \
                        patch('elite_access.runtime.dashboard_sync.foreground_pid', return_value=101):
                    # 1. Steady-state sync_key match with no pending errors -> fast early return.
                    worker._last_dashboard_sync_key = matcher
                    worker._sync_dashboard_context()
                    self.assertEqual(matcher.comparisons, 1)
                    self.assertEqual(read_count['n'], 0)
                    self.assertEqual(delivered, [])

                    # 2. Async docking backend error must bypass memoized early return and announce once.
                    dock_beacon.backend_error = 'RuntimeError'
                    worker._last_dashboard_sync_key = matcher
                    worker._sync_dashboard_context()
                    self.assertGreater(read_count['n'], 0)
                    self.assertEqual([m.text for m in delivered], [expect_dock])
                    self.assertTrue(worker._docking_error_announced)

                    reads_after_dock = read_count['n']
                    worker._last_dashboard_sync_key = matcher
                    worker._sync_dashboard_context()
                    self.assertEqual(read_count['n'], reads_after_dock)
                    self.assertEqual(len(delivered), 1)

                    # 3. Async proximity backend error (even with _proximity_error_announced flipped by drain)
                    #    must bypass memoized early return and announce once.
                    prox_beacon.backend_error = 'SynthizerError'
                    worker._proximity_error_announced = True
                    worker._last_dashboard_sync_key = matcher
                    worker._sync_dashboard_context()
                    self.assertGreater(read_count['n'], reads_after_dock)
                    self.assertEqual([m.text for m in delivered], [expect_dock, expect_prox])
                    self.assertIs(worker._proximity_error_spoken_beacon, prox_beacon)

                    reads_after_prox = read_count['n']
                    worker._last_dashboard_sync_key = matcher
                    worker._sync_dashboard_context()
                    self.assertEqual(read_count['n'], reads_after_prox)
                    self.assertEqual(len(delivered), 2)
                    self.assertEqual(
                        [(src, kind, p['backend_error']) for src, kind, p in recorded],
                        [
                            ('system', 'docking_beacon_error', 'RuntimeError'),
                            ('system', 'proximity_beacon_error', 'SynthizerError'),
                        ],
                    )


if __name__ == '__main__':
    unittest.main()
