"""3D HRTF spatial audio compass beacon using Synthizer.

Implements the user-approved A-option audio design:
- Seamless 155 Hz thick, rounded harmonic solid tone positioned in 3D HRTF space
  (Synthizer PannerStrategy.HRTF, right-handed Z-up: +X right, +Y forward, +Z up).
- Low-frequency fundamental diffracts naturally around the head so opposite-side
  targets remain audible even when listening with a single earphone, while subtle
  upper partials engage head-shadow and pinna spectral cues.
- When the ship enters the aligned cone (in front & off_axis <= 5.5 deg), the
  solid tone smoothly fades out and plays a warm, low-fatigue ascending two-tone
  chime (G4 -> D5) dead center once, with hysteresis exit at > 8.0 deg.
- Immediately silences on toggle off, no active target, docking, open panels,
  open '/' dashboard, foreground loss, or shutdown.
"""
from __future__ import annotations

import atexit
import io
import math
import struct
import threading
import time
import wave
from typing import Any, Callable


SAMPLE_RATE = 44100
DEFAULT_BASE_HZ = 155
DEFAULT_UPPER_AIR = 0.012
DEFAULT_RADIUS = 2.0
ALIGN_ENTER_DEG = 6.5
ALIGN_EXIT_DEG = 9.5
STALE_TIMEOUT_NS = 2_500_000_000
SOLID_MAX_GAIN = 0.68
CHIME_GAIN = 0.68
REAR_PULSE_PERIOD_S = 0.42
REAR_PULSE_ON_S = 0.14
REAR_PITCH_SCALE = 0.84


def _enhance_near_center_vector(vec: tuple[float, float, float], in_front: bool) -> tuple[float, float, float]:
    """Gently magnify small front-hemisphere angles so 8-15 deg off-center is unmistakable."""
    vx, vy, vz = vec
    if not in_front:
        return (vx, vy, vz)
    lat = math.hypot(vx, vz)
    if lat < 1e-4:
        return (0.0, 1.0, 0.0)
    ang = math.acos(max(-1.0, min(1.0, vy)))  # 0 .. pi/2
    norm = min(1.0, ang / (math.pi * 0.5))
    boosted_ang = (norm ** 0.72) * (math.pi * 0.5)
    scale = math.sin(boosted_ang) / lat
    return (vx * scale, math.cos(boosted_ang), vz * scale)


def _elevation_pitch_bend(el_deg: float) -> float:
    """Non-linear pitch curve (+-38%) so slight up/down angles are immediately distinguishable."""
    clamped = max(-90.0, min(90.0, float(el_deg)))
    if abs(clamped) < 0.5:
        return 1.0
    sign = 1.0 if clamped > 0.0 else -1.0
    mag = (abs(clamped) / 90.0) ** 0.72
    return max(0.68, min(1.42, 1.0 + sign * mag * 0.38))


def _encode_wav_mono(samples: list[float], *, sample_rate: int = SAMPLE_RATE, peak_target: float = 0.78) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        peak = max((abs(s) for s in samples), default=1.0) or 1.0
        scale = peak_target / peak
        pcm = bytearray(len(samples) * 2)
        pack_into = struct.pack_into
        for idx, s in enumerate(samples):
            v = max(-1.0, min(1.0, s * scale))
            pack_into('<h', pcm, idx * 2, int(v * 32767))
        wf.writeframes(bytes(pcm))
    return bytes(buf.getvalue())


def synth_thick_solid_tone(
    base_hz: int = DEFAULT_BASE_HZ,
    *,
    upper_air: float = DEFAULT_UPPER_AIR,
    sample_rate: int = SAMPLE_RATE,
) -> bytes:
    """Synthesize a seamless 1.0s exact-period thick, rounded harmonic solid tone (A-option)."""
    n = sample_rate  # 1.0s exact -> every integer frequency completes whole cycles (zero loop seam).
    two_pi = 2.0 * math.pi
    harmonics = (
        (1, 0.70),
        (2, 0.42),
        (3, 0.22),
        (4, 0.11),
        (5, 0.055),
        (6, 0.032),
        (8, upper_air * 1.4),
        (11, upper_air * 1.0),
        (15, upper_air * 0.65),
        (20, upper_air * 0.40),
    )
    samples = [0.0] * n
    f_det1 = base_hz + 1
    f_det2 = base_hz * 2 - 1
    for i in range(n):
        t = i / sample_rate
        v = 0.22 * math.sin(two_pi * f_det1 * t) + 0.14 * math.sin(two_pi * f_det2 * t)
        for mult, amp in harmonics:
            v += amp * math.sin(two_pi * (base_hz * mult) * t)
        samples[i] = v
    return _encode_wav_mono(samples, sample_rate=sample_rate, peak_target=0.72)


def synth_ascending_two_tone(*, sample_rate: int = SAMPLE_RATE) -> bytes:
    """Synthesize a gentle, low-fatigue warm harmonic alignment chime (G4 -> D5).

    Distinct from the 262 Hz docking triad and 330 Hz horizon beacon, using
    raised-cosine soft attack/release and rapidly damped upper partials so
    repeated target locks never cause listening fatigue.
    """
    dur = 0.42
    n = int(sample_rate * dur)
    samples = [0.0] * n
    two_pi = 2.0 * math.pi
    notes = ((0.0, 392.00, 0.19), (0.115, 587.33, 0.29))
    for start_t, f0, ndur in notes:
        s0 = int(start_t * sample_rate)
        sn = int(ndur * sample_rate)
        att = max(1, int(0.022 * sample_rate))
        rel = max(1, int(0.095 * sample_rate))
        for j in range(sn):
            idx = s0 + j
            if idx >= n:
                break
            t = j / sample_rate
            env = math.exp(-4.2 * t)
            if j < att:
                env *= 0.5 * (1.0 - math.cos(math.pi * j / att))
            elif j > sn - rel:
                env *= 0.5 * (1.0 - math.cos(math.pi * (sn - j) / rel))
            v = (
                0.86 * math.sin(two_pi * f0 * t)
                + 0.11 * math.exp(-8.0 * t) * math.sin(two_pi * f0 * 2.0 * t)
                + 0.025 * math.exp(-14.0 * t) * math.sin(two_pi * f0 * 3.0 * t)
            )
            samples[idx] += v * env
    return _encode_wav_mono(samples, sample_rate=sample_rate, peak_target=0.62)


_SYNTHIZER_LOCK = threading.Lock()
_SYNTHIZER_REFS = 0
_SYNTHIZER_MOD: Any = None
_SYNTHIZER_ATEXIT_REGISTERED = False
_SYNTHIZER_CTX_REFS = 0
_SYNTHIZER_CTX: Any = None


def _shutdown_synthizer_at_exit() -> None:
    """Shut down Synthizer once at OS process exit (never mid-process)."""
    global _SYNTHIZER_MOD, _SYNTHIZER_CTX, _SYNTHIZER_CTX_REFS, _SYNTHIZER_REFS
    with _SYNTHIZER_LOCK:
        ctx = _SYNTHIZER_CTX
        _SYNTHIZER_CTX = None
        _SYNTHIZER_CTX_REFS = 0
        mod = _SYNTHIZER_MOD
        _SYNTHIZER_MOD = None
        _SYNTHIZER_REFS = 0
    if ctx is not None:
        try:
            ctx.dec_ref()
        except Exception:
            pass
    if mod is not None:
        try:
            mod.shutdown()
        except Exception:
            pass


def acquire_synthizer() -> Any:
    """Thread-safe process-global synthizer.initialize() (once per OS process).

    Synthizer C++ only permits a single ``initialize()`` / ``shutdown()`` cycle
    per process; calling ``shutdown()`` mid-process and later ``initialize()``
    again raises ``SynthizerError: Library has already been initialized in this
    process [1]`` (breaking reconnects/restarts in the persistent GUI launcher).
    """
    global _SYNTHIZER_REFS, _SYNTHIZER_MOD, _SYNTHIZER_ATEXIT_REGISTERED
    import synthizer as sy

    with _SYNTHIZER_LOCK:
        if _SYNTHIZER_MOD is None:
            try:
                sy.initialize()
            except Exception as exc:
                if 'already been initialized' not in str(exc).lower():
                    raise
            _SYNTHIZER_MOD = sy
            if not _SYNTHIZER_ATEXIT_REGISTERED:
                atexit.register(_shutdown_synthizer_at_exit)
                _SYNTHIZER_ATEXIT_REGISTERED = True
        _SYNTHIZER_REFS += 1
        return _SYNTHIZER_MOD


def release_synthizer() -> None:
    """Decrement active Synthizer reference count without mid-process shutdown."""
    global _SYNTHIZER_REFS
    with _SYNTHIZER_LOCK:
        if _SYNTHIZER_REFS <= 0:
            _SYNTHIZER_REFS = 0
            return
        _SYNTHIZER_REFS -= 1


def acquire_synthizer_context() -> tuple[Any, Any]:
    """Thread-safe ref-counted process-global single synthizer.Context().

    On Windows WASAPI, creating a second synthizer.Context() in the same process
    silences the first Context's output stream. Sharing one Context lets both
    Source3D (HRTF 3D compass) and ScalarPannedSource (stereo horizon beacon)
    mix cleanly onto a single OS audio stream without mutual interference.
    """
    global _SYNTHIZER_CTX_REFS, _SYNTHIZER_CTX
    sy = acquire_synthizer()
    init_err: BaseException | None = None
    with _SYNTHIZER_LOCK:
        if _SYNTHIZER_CTX is None:
            ctx = None
            try:
                ctx = sy.Context()
                ctx.default_panner_strategy.value = sy.PannerStrategy.HRTF
                ctx.position.value = (0.0, 0.0, 0.0)
                ctx.orientation.value = (0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
                _SYNTHIZER_CTX = ctx
            except BaseException as exc:
                if ctx is not None:
                    try:
                        ctx.dec_ref()
                    except Exception:
                        pass
                init_err = exc
        if init_err is None:
            _SYNTHIZER_CTX_REFS += 1
            return sy, _SYNTHIZER_CTX
    release_synthizer()
    raise init_err


def release_synthizer_context() -> None:
    """Release one reference to the shared synthizer.Context(), freeing when 0."""
    global _SYNTHIZER_CTX_REFS, _SYNTHIZER_CTX
    should_release_sy = False
    try:
        with _SYNTHIZER_LOCK:
            if _SYNTHIZER_CTX_REFS <= 0:
                _SYNTHIZER_CTX_REFS = 0
                return
            _SYNTHIZER_CTX_REFS -= 1
            should_release_sy = True
            if _SYNTHIZER_CTX_REFS == 0 and _SYNTHIZER_CTX is not None:
                ctx_to_free = _SYNTHIZER_CTX
                try:
                    ctx_to_free.dec_ref()
                except Exception:
                    pass
                finally:
                    _SYNTHIZER_CTX = None
    finally:
        if should_release_sy:
            release_synthizer()


class SynthizerHrtfBackend:
    """Real-time Synthizer HRTF audio backend for the 3D compass beacon."""

    def __init__(self, *, solid_wav: bytes, chime_wav: bytes) -> None:
        sy, ctx = acquire_synthizer_context()
        self._sy = sy
        self._ctx = ctx
        self._closed = False
        self._chime_sources: list[tuple[float, Any, Any]] = []
        self._solid_buf = None
        self._chime_buf = None
        self._src = None
        self._gen = None
        try:
            self._solid_buf = sy.Buffer.from_encoded_data(solid_wav)
            self._chime_buf = sy.Buffer.from_encoded_data(chime_wav)

            self._src = sy.Source3D(self._ctx, sy.PannerStrategy.HRTF)
            self._src.position.value = (0.0, DEFAULT_RADIUS, 0.0)
            self._src.gain.value = 0.0
            self._gen = sy.BufferGenerator(self._ctx)
            self._gen.buffer.value = self._solid_buf
            self._gen.looping.value = True
            self._src.add_generator(self._gen)
        except Exception:
            for obj in (self._gen, self._src, self._solid_buf, self._chime_buf):
                if obj is not None:
                    try:
                        obj.dec_ref()
                    except Exception:
                        pass
            release_synthizer_context()
            raise

    def _reap_chimes(self) -> None:
        now = time.monotonic()
        keep = []
        for expire_at, src, gen in self._chime_sources:
            if now >= expire_at:
                try:
                    src.remove_generator(gen)
                except Exception:
                    pass
                for obj in (gen, src):
                    try:
                        obj.dec_ref()
                    except Exception:
                        pass
            else:
                keep.append((expire_at, src, gen))
        self._chime_sources = keep

    def set_solid(self, position: tuple[float, float, float], gain: float, pitch_bend: float) -> None:
        if self._closed:
            return
        self._reap_chimes()
        self._src.position.value = position
        self._src.gain.value = max(0.0, min(1.0, float(gain)))
        self._gen.pitch_bend.value = max(0.65, min(1.5, float(pitch_bend)))

    def play_lock_chime(self) -> None:
        if self._closed:
            return
        self._reap_chimes()
        src = self._sy.Source3D(self._ctx, self._sy.PannerStrategy.HRTF)
        src.position.value = (0.0, DEFAULT_RADIUS, 0.0)
        src.gain.value = CHIME_GAIN
        gen = self._sy.BufferGenerator(self._ctx)
        gen.buffer.value = self._chime_buf
        src.add_generator(gen)
        self._chime_sources.append((time.monotonic() + 0.65, src, gen))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for _exp, src, gen in self._chime_sources:
            try:
                src.remove_generator(gen)
            except Exception:
                pass
            for obj in (gen, src):
                try:
                    obj.dec_ref()
                except Exception:
                    pass
        self._chime_sources.clear()
        try:
            self._src.gain.value = 0.0
            self._src.remove_generator(self._gen)
        except Exception:
            pass
        for obj in (self._gen, self._src, self._solid_buf, self._chime_buf):
            if obj is not None:
                try:
                    obj.dec_ref()
                except Exception:
                    pass
        release_synthizer_context()


class SpatialCompassBeacon:
    """Thread-safe 3D HRTF compass beacon controller with hysteresis & 60 Hz smoothing."""

    def __init__(
        self,
        *,
        backend_factory: Callable[..., Any] | None = None,
        radius: float = DEFAULT_RADIUS,
        align_enter_deg: float = ALIGN_ENTER_DEG,
        align_exit_deg: float = ALIGN_EXIT_DEG,
        lazy_init: bool | None = None,
    ) -> None:
        self._backend_factory = backend_factory
        self._lazy_init = (backend_factory is None) if lazy_init is None else bool(lazy_init)
        self._radius = float(radius)
        self._align_enter_deg = float(align_enter_deg)
        self._align_exit_deg = float(align_exit_deg)
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        # Lock order invariant: acquire _backend_lock BEFORE _lock, never _lock -> _backend_lock.
        self._backend_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._backend: Any = None
        self._backend_error: str | None = None
        self._closed = False
        self._solid_wav: bytes | None = None
        self._chime_wav: bytes | None = None

        self._enabled = False
        self._docked = False
        self._gui_focus: int | None = 0
        self._dashboard_open = False
        self._foreground = True

        self._target_active = False
        self._target_in_front = True
        self._target_vec: tuple[float, float, float] = (0.0, 1.0, 0.0)
        self._target_el_deg = 0.0
        self._last_compass_ns: int | None = None
        self._locked_aligned = False
        self._pending_chime = False
        self._suppress_lock_chime = False
        self._target_duck_scale = 1.0
        self._combat_pursuit = False
        self._yield_to_crosshair = False
        self._phase_t0 = time.monotonic()

        # Smoothed audio state
        self._cur_vec: tuple[float, float, float] = (0.0, 1.0, 0.0)
        self._cur_gain = 0.0
        self._cur_pitch = 1.0
        self._cur_duck_scale = 1.0
        self._chime_count = 0

    def _ensure_backend(self) -> bool:
        """Initialize WAV buffers and audio backend under _backend_lock (never while holding _lock)."""
        with self._lock:
            if self._closed or self._backend_error is not None:
                return False
            if self._backend is not None:
                return True
            solid_wav = self._solid_wav
            chime_wav = self._chime_wav
            factory = self._backend_factory
        try:
            if solid_wav is None:
                solid_wav = synth_thick_solid_tone()
            if chime_wav is None:
                chime_wav = synth_ascending_two_tone()
            if factory is not None:
                backend = factory(solid_wav=solid_wav, chime_wav=chime_wav)
            else:
                backend = SynthizerHrtfBackend(solid_wav=solid_wav, chime_wav=chime_wav)
        except Exception as exc:
            with self._cond:
                self._backend_error = type(exc).__name__
                self._enabled = False
                self._cur_gain = 0.0
                self._locked_aligned = False
                self._pending_chime = False
                self._cond.notify_all()
            return False
        discard = False
        with self._lock:
            self._solid_wav = solid_wav
            self._chime_wav = chime_wav
            if self._closed:
                discard = True
            else:
                self._backend = backend
        if discard:
            try:
                backend.close()
            except Exception:
                pass
            return False
        return True

    def _ensure_thread_locked(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._audio_loop, name='elite-spatial-beacon', daemon=True)
        self._thread.start()

    def _should_tick_locked(self) -> bool:
        if self._closed or self._stop.is_set() or self._backend_error is not None:
            return False
        return self._enabled or self._cur_gain > 0.0

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def set_enabled(self, enabled: bool) -> bool:
        """Enable or disable the 3D beacon.

        Returns True when enabled (with synchronous backend init when ``lazy_init=False``,
        or scheduled for background worker init when ``lazy_init=True`` where any init
        failure later clears ``enabled`` and populates ``status()['backend_error']``).
        """
        want = bool(enabled)
        if not want:
            with self._cond:
                self._enabled = False
                self._locked_aligned = False
                self._pending_chime = False
                self._suppress_lock_chime = False
                self._target_duck_scale = 1.0
                self._cur_duck_scale = 1.0
                self._cur_gain = 0.0
                self._cond.notify_all()
            with self._backend_lock:
                with self._lock:
                    backend = self._backend if (not self._enabled and not self._closed and self._backend_error is None) else None
                if backend is not None:
                    try:
                        backend.set_solid((0.0, self._radius, 0.0), 0.0, 1.0)
                    except Exception:
                        pass
            return False

        with self._lock:
            if self._closed or self._backend_error is not None:
                self._enabled = False
                return False
            need_sync_init = (not self._lazy_init) and (self._backend is None)

        if need_sync_init:
            with self._backend_lock:
                if not self._ensure_backend():
                    with self._lock:
                        self._enabled = False
                    return False

        with self._cond:
            if self._closed or self._backend_error is not None:
                self._enabled = False
                return False
            self._enabled = True
            self._locked_aligned = False
            self._pending_chime = False
            self._ensure_thread_locked()
            self._cond.notify_all()
            return True

    def toggle(self) -> bool:
        with self._lock:
            want = not self._enabled
        return self.set_enabled(want)

    def update_context(
        self,
        *,
        docked: bool | None = None,
        gui_focus: int | None = None,
        dashboard_open: bool | None = None,
        foreground: bool | None = None,
    ) -> None:
        with self._lock:
            if docked is not None:
                self._docked = bool(docked)
            if gui_focus is not None or docked is not None:
                self._gui_focus = gui_focus
            if dashboard_open is not None:
                self._dashboard_open = bool(dashboard_open)
            if foreground is not None:
                self._foreground = bool(foreground)
            if not self._context_allows_audio_locked():
                self._locked_aligned = False
                self._pending_chime = False

    def _context_allows_audio_locked(self) -> bool:
        if not self._enabled or self._docked or self._dashboard_open or not self._foreground:
            return False
        if self._gui_focus not in (None, 0):
            return False
        return True

    def set_duck_scale(self, scale: float) -> None:
        """Smoothly duck the 3D guide beacon during collider soundscapes without ever cutting it off."""
        if not isinstance(scale, bool) and isinstance(scale, (int, float)) and math.isfinite(scale):
            clamped = max(0.25, min(1.0, float(scale)))
        else:
            clamped = 1.0
        with self._lock:
            self._target_duck_scale = clamped

    def set_combat_state(self, *, pursuit: bool = False, yield_to_crosshair: bool = False) -> None:
        """Switch between navigation (silence-on-align) and combat pursuit / crosshair yield."""
        with self._lock:
            self._combat_pursuit = bool(pursuit)
            self._yield_to_crosshair = bool(yield_to_crosshair)
            if self._combat_pursuit or self._yield_to_crosshair:
                self._locked_aligned = False
                self._pending_chime = False

    def update_compass(self, snapshot, *, suppress_lock_chime: bool = False) -> None:
        """Feed a fresh CompassSnapshot from UIProvider (or None when unavailable)."""
        with self._lock:
            now_ns = time.monotonic_ns()
            if snapshot is None or not getattr(snapshot, 'active', False):
                self._target_active = False
                self._locked_aligned = False
                self._pending_chime = False
                self._suppress_lock_chime = False
                return
            was_active = self._target_active
            self._target_active = True
            self._last_compass_ns = now_ns
            in_front = bool(getattr(snapshot, 'in_front', False))
            self._target_in_front = in_front
            vec = tuple(float(c) for c in snapshot.vector)
            self._target_vec = _enhance_near_center_vector((vec[0], vec[1], vec[2]), in_front)
            if not was_active:
                self._cur_vec = self._target_vec
            self._target_el_deg = float(getattr(snapshot, 'elevation_deg', 0.0))
            self._suppress_lock_chime = bool(suppress_lock_chime)

            if self._combat_pursuit or self._yield_to_crosshair:
                # Combat never silences on alignment or plays the navigation chime.
                self._locked_aligned = False
                self._pending_chime = False
                return

            off_deg = float(getattr(snapshot, 'off_axis_deg', 180.0))
            if self._suppress_lock_chime:
                # While curving around a collider detour, keep guiding smoothly without
                # firing the final-destination lock chime prematurely.
                self._locked_aligned = False
                self._pending_chime = False
            elif self._locked_aligned:
                if not in_front or off_deg > self._align_exit_deg:
                    self._locked_aligned = False
            else:
                if in_front and off_deg <= self._align_enter_deg:
                    self._locked_aligned = True
                    if self._context_allows_audio_locked():
                        self._pending_chime = True

    def step_once(self) -> None:
        """Advance smoothing & backend audio by one tick (also callable directly in tests)."""
        with self._backend_lock:
            with self._lock:
                need_init = (
                    self._backend is None
                    and self._enabled
                    and not self._closed
                    and self._backend_error is None
                )
            if need_init and not self._ensure_backend():
                return

            play_chime = False
            with self._lock:
                backend = self._backend
                if backend is None or self._closed or self._backend_error is not None:
                    return
                stale = (
                    self._last_compass_ns is None
                    or (time.monotonic_ns() - self._last_compass_ns) > STALE_TIMEOUT_NS
                )
                can_play = (
                    self._context_allows_audio_locked()
                    and self._target_active
                    and not stale
                    and not self._yield_to_crosshair
                )
                duck_alpha = 0.25 if self._target_duck_scale < self._cur_duck_scale else 0.14
                self._cur_duck_scale += (self._target_duck_scale - self._cur_duck_scale) * duck_alpha
                if abs(self._target_duck_scale - self._cur_duck_scale) < 0.005:
                    self._cur_duck_scale = self._target_duck_scale

                if not can_play:
                    target_gain = 0.0
                    self._pending_chime = False
                elif self._locked_aligned:
                    target_gain = 0.0
                    if self._pending_chime:
                        play_chime = True
                        self._pending_chime = False
                        self._chime_count += 1
                else:
                    if self._target_in_front:
                        target_gain = SOLID_MAX_GAIN * self._cur_duck_scale
                    else:
                        # Unmistakable steady single-pulse with full silence gaps when target is behind.
                        phase = (time.monotonic() - self._phase_t0) % REAR_PULSE_PERIOD_S
                        target_gain = (SOLID_MAX_GAIN * 0.92 * self._cur_duck_scale) if phase < REAR_PULSE_ON_S else 0.0

                # Smooth 3D position interpolation (snappier in combat pursuit to cut overshoot lag)
                alpha_pos = 0.72 if self._combat_pursuit else 0.42
                vx = self._cur_vec[0] + (self._target_vec[0] - self._cur_vec[0]) * alpha_pos
                vy = self._cur_vec[1] + (self._target_vec[1] - self._cur_vec[1]) * alpha_pos
                vz = self._cur_vec[2] + (self._target_vec[2] - self._cur_vec[2]) * alpha_pos
                mag = math.sqrt(vx * vx + vy * vy + vz * vz)
                if mag > 1e-4:
                    vx, vy, vz = vx / mag, vy / mag, vz / mag
                self._cur_vec = (vx, vy, vz)

                if not self._target_in_front and can_play and not self._locked_aligned:
                    alpha_gain = 0.68 if target_gain == 0.0 else 0.55
                else:
                    alpha_gain = 0.45 if target_gain == 0.0 else 0.30
                self._cur_gain += (target_gain - self._cur_gain) * alpha_gain
                if target_gain == 0.0 and self._cur_gain < 0.008:
                    self._cur_gain = 0.0

                target_pitch = _elevation_pitch_bend(self._target_el_deg)
                if not self._target_in_front:
                    if self._combat_pursuit:
                        # Preserve clear up/down pitch contrast behind the ship so the pilot knows
                        # immediately whether Pitch Up (I) or Pitch Down (K) flips faster.
                        target_pitch = max(0.65, min(1.42, target_pitch * 0.92))
                    else:
                        target_pitch = max(0.65, target_pitch * REAR_PITCH_SCALE)
                alpha_pitch = 0.55 if self._combat_pursuit else 0.30
                self._cur_pitch += (target_pitch - self._cur_pitch) * alpha_pitch

                pos = (vx * self._radius, vy * self._radius, vz * self._radius)
                gain = self._cur_gain
                pitch = self._cur_pitch

            try:
                backend.set_solid(pos, gain, pitch)
                if play_chime:
                    backend.play_lock_chime()
            except Exception as exc:
                with self._cond:
                    self._backend_error = type(exc).__name__
                    self._enabled = False
                    self._cur_gain = 0.0
                    self._locked_aligned = False
                    self._pending_chime = False
                    self._cond.notify_all()

    def _audio_loop(self) -> None:
        while True:
            with self._cond:
                while not self._stop.is_set() and not self._should_tick_locked():
                    self._cond.wait()
                if self._stop.is_set():
                    return
            self.step_once()
            with self._cond:
                if self._stop.is_set():
                    return
                if self._should_tick_locked():
                    self._cond.wait(1.0 / 60.0)

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                'enabled': self._enabled,
                'backend_ready': self._backend is not None,
                'backend_error': self._backend_error,
                'target_active': self._target_active,
                'locked_aligned': self._locked_aligned,
                'combat_pursuit': self._combat_pursuit,
                'yield_to_crosshair': self._yield_to_crosshair,
                'chime_count': self._chime_count,
                'gain': round(self._cur_gain, 3),
                'duck_scale': round(self._cur_duck_scale, 3),
                'detour_active': self._suppress_lock_chime,
                'vector': [round(c, 3) for c in self._cur_vec],
            }

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._enabled = False
            self._locked_aligned = False
            self._pending_chime = False
            self._cur_gain = 0.0
            self._stop.set()
            self._cond.notify_all()
            thread = self._thread
            self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(1.0)
        with self._backend_lock:
            with self._lock:
                backend = self._backend
                self._backend = None
            if backend is not None:
                try:
                    backend.close()
                except Exception:
                    pass
