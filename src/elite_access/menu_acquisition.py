"""Single-worker read-only menu diagnostics; never a semantic producer.

The host owns the game capability and authenticates the backend/pins. A worker
alone constructs, reads and closes its backend. poll/status/stop never close a
NativeReadSession concurrently. A blocked callback remains an unfinished cleanup
obligation; a timeout cannot make that callback or its child disappear.
"""
from __future__ import annotations

import copy
import json
import math
import threading
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Callable, Protocol

from .product_provider import ProductContext, ProviderStopProof


_CAPTURE_REASON_CODES = {
    'captured': frozenset(),
    'unsupported': frozenset({'capture_unsupported', 'registered_target_root_absent',
                              'registered_root_class_unsupported'}),
    'invalidated': frozenset({'capture_invalidated', 'registry_group_count_unverified',
                              'focus_binding_unverified', 'native_mapping_changed'}),
}
_PHASES = ('host_check_before', 'backend_factory', 'backend_capture_combined',
           'backend_close', 'host_check_after')


def _new_timings(capture_id=None):
    return {'clock': 'perf_counter_ns', 'scope': 'public_worker_calls_only',
            'capture_id': capture_id, 'active_phase': None, 'all_finished_calls_timed': True,
            'backend_subphases_measured': False,
            'unmeasured_backend_subphases': ['source_closure_and_pins', 'collector_open',
                'probe_and_native_end', 'post_capture_pins_and_artifact_write'],
            'phases': {name: {'calls': 0, 'returned': 0, 'raised': 0,
                             'measured_elapsed_ns': 0, 'measurement_errors': 0}
                       for name in _PHASES}}


class AcquisitionError(RuntimeError):
    pass


class AcquisitionCancelled(AcquisitionError):
    pass


class AcquisitionNotReady(AcquisitionError):
    """Backend rejected its configuration before opening a child/target."""


@dataclass(frozen=True)
class HostContextProof:
    """Host-created checkpoint of its original retained game capability."""
    context: ProductContext
    owner_token: str
    running: bool
    owned_handle_retained: bool

    def validate(self, context: ProductContext) -> None:
        if (self.context != context or type(self.running) is not bool or not self.running
                or type(self.owned_handle_retained) is not bool or not self.owned_handle_retained
                or not isinstance(self.owner_token, str) or not 1 <= len(self.owner_token) <= 256):
            raise AcquisitionError('host_context_unverified')


@dataclass(frozen=True)
class CaptureControl:
    cancel: threading.Event
    host_cancel: threading.Event
    deadline: float
    clock: Callable[[], float] = time.monotonic
    before_packet: Callable[[], None] | None = None
    input_epoch: int | None = None

    def check(self) -> None:
        if self.cancel.is_set() or self.host_cancel.is_set():
            raise AcquisitionCancelled('acquisition_cancelled')
        if self.clock() >= self.deadline:
            raise AcquisitionCancelled('acquisition_deadline_exceeded')

    def check_before_packet(self) -> None:
        self.check()
        if self.before_packet is not None:
            self.before_packet()


@dataclass(frozen=True)
class BackendCapture:
    outcome: str
    diagnostics: dict
    source: str = 'native_research'
    local_fields: tuple[str, ...] = ()
    pins_verified: bool = False
    # A diagnostic code only. Arbitrary exception/menu text is never a code.
    reason_code: str | None = None

    def checked_copy(self) -> BackendCapture:
        if (self.outcome not in {'captured', 'unsupported', 'invalidated'}
                or self.source not in {'native_research', 'fixture'}
                or type(self.pins_verified) is not bool or not self.pins_verified
                or not isinstance(self.diagnostics, dict)
                or not isinstance(self.local_fields, tuple)
                or any(not isinstance(x, str) or not x or len(x) > 256 for x in self.local_fields)
                or len(set(self.local_fields)) != len(self.local_fields)
                or self.outcome != 'captured' and self.local_fields
                or self.reason_code is not None and (not isinstance(self.reason_code, str)
                    or self.reason_code not in _CAPTURE_REASON_CODES[self.outcome])):
            raise AcquisitionError('backend_capture_contract_invalid')
        serialized = json.dumps(self.diagnostics, ensure_ascii=False, allow_nan=False)
        if len(serialized.encode('utf-8')) > 8 * 1024 * 1024:
            raise AcquisitionError('backend_diagnostics_too_large')
        return BackendCapture(self.outcome, json.loads(serialized), self.source,
                              self.local_fields, self.pins_verified, self.reason_code)


class ReadOnlyBackend(Protocol):
    # Construction must not create a child or open a target. capture/close are
    # worker-thread-only. close must retain unfinished resources for its retry.
    def capture(self, context: ProductContext, control: CaptureControl) -> BackendCapture: ...
    def close(self) -> ProviderStopProof: ...


@dataclass(frozen=True)
class AcquisitionEvent:
    context: ProductContext
    run_id: str
    observation_revision: int
    capture_id: str | None
    kind: str
    received_at: str
    capture_started_at: str | None = None
    capture_completed_at: str | None = None
    reason: str | None = None
    diagnostics: dict = field(default_factory=dict)
    channel: str = field(default='menu_acquisition_diagnostic', init=False)
    product_eligible: bool = field(default=False, init=False)
    lifetime_generation: None = field(default=None, init=False)

    def to_dict(self):
        return asdict(self)


@dataclass
class _Run:
    context: ProductContext
    owned_handle: object
    host_check: Callable
    host_cancel: threading.Event
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    cancel: threading.Event = field(default_factory=threading.Event)
    retry: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None
    cleanup: ProviderStopProof = field(default_factory=ProviderStopProof)
    capture_id: str | None = None
    deadline: float | None = None
    started_at: str | None = None
    busy: bool = False
    stopping_reason: str | None = None
    last_outcome: str | None = None
    local_fields: tuple[str, ...] = ()
    pins_verified: bool = False
    cleanup_error: str | None = None
    last_observation: dict | None = None
    phase_timings: dict = field(default_factory=_new_timings)


class MenuAcquisition:
    """Nonblocking diagnostic poll/status/stop with one owned worker.

    No factory is the safe default. A factory is a trusted host code injection,
    never a CLI selector. Returned events are NOT MenuObservation and cannot be
    fed to AccessibilityEngine as semantic_state. Context.generation is the
    product host epoch, not a game object generation.
    """
    def __init__(self, backend_factory: Callable[[], ReadOnlyBackend] | None = None, *,
                 interval_seconds: float = .25, capture_timeout: float = 8,
                 max_events: int = 16, clock=time.monotonic, utc_now=None,
                 timing_clock_ns=time.perf_counter_ns):
        if (type(interval_seconds) not in (int, float) or not math.isfinite(interval_seconds)
                or not .01 <= interval_seconds <= 5
                or type(capture_timeout) not in (int, float) or not math.isfinite(capture_timeout)
                or not .01 <= capture_timeout <= 20
                or type(max_events) is not int or not 2 <= max_events <= 64
                or backend_factory is not None and not callable(backend_factory)
                or not callable(timing_clock_ns)):
            raise ValueError('acquisition_configuration_invalid')
        self.factory, self.interval, self.capture_timeout = backend_factory, interval_seconds, capture_timeout
        self.max_events, self.clock = max_events, clock
        self.utc_now = utc_now or (lambda: datetime.now(timezone.utc).isoformat())
        self.timing_clock_ns = timing_clock_ns
        self.lock = threading.RLock()
        self.events: deque[AcquisitionEvent] = deque()
        self.run: _Run | None = None
        self.revision = 0

    @staticmethod
    def _readonly_cleanup(proof) -> bool:
        return (isinstance(proof, ProviderStopProof) and proof.complete
                and proof.instrumentation_used is False and proof.no_attach_verified is True
                and proof.restoration_verified is False)

    def _proof_locked(self) -> ProviderStopProof:
        run = self.run
        if run is None:
            return ProviderStopProof(no_attach_verified=True, recovery_required=False,
                                     detail='acquisition_not_started')
        alive = run.thread is not None and run.thread.is_alive()
        if not alive and self._readonly_cleanup(run.cleanup):
            return run.cleanup
        return ProviderStopProof(no_attach_verified=False, recovery_required=True,
            pending_jobs=1, detail=run.cleanup_error or ('worker_still_running' if alive else 'cleanup_unverified'))

    def _event_locked(self, kind, reason=None, diagnostics=None, *, completed=None):
        run = self.run
        assert run is not None
        if len(self.events) >= self.max_events:
            self.events.clear()
            self.revision += 1
            self.events.append(AcquisitionEvent(run.context, run.run_id, self.revision, run.capture_id,
                'gap', self.utc_now(), run.started_at, reason='diagnostic_queue_overflow'))
            # Keep the newest completed event after the explicit discontinuity.
            # In particular, an overflowing queue must not erase `stopped`.
        self.revision += 1
        received = self.utc_now()
        self.events.append(AcquisitionEvent(run.context, run.run_id, self.revision, run.capture_id,
            kind, received, run.started_at, completed, reason, copy.deepcopy(diagnostics or {})))
        if kind in {'captured', 'unsupported', 'invalidated'}:
            run.last_observation = {
                'scope': 'diagnostic_capture_history', 'context': asdict(run.context),
                'run_id': run.run_id, 'capture_id': run.capture_id,
                'observation_revision': self.revision, 'kind': kind, 'reason_code': reason,
                'received_at': received, 'capture_started_at': run.started_at,
                'capture_completed_at': completed, 'product_eligible': False,
                'lifetime_generation': None}

    def _abort_locked(self, reason):
        run = self.run
        if run is None or run.cancel.is_set():
            return
        run.cancel.set()
        run.stopping_reason = reason
        run.last_outcome, run.local_fields = 'gap', ()
        # Undelivered captures are no longer current even if their reads ended.
        self.events.clear()
        self._event_locked('gap', reason)
        run.retry.set()

    def _observe_cancel_locked(self):
        run = self.run
        if run is not None:
            if run.host_cancel.is_set():
                self._abort_locked('host_cancelled')
            elif run.busy and run.deadline is not None and self.clock() >= run.deadline:
                self._abort_locked('acquisition_deadline_exceeded')

    def start(self, context: ProductContext, *, owned_handle, host_check: Callable,
              stop: threading.Event | None = None) -> None:
        if not isinstance(context, ProductContext):
            raise ValueError('acquisition_context_required')
        checked = ProductContext.current(context.build_id, context.session_id, context.generation,
            {'pid': context.pid, 'creation': context.creation, 'path': context.executable})
        if context != checked or owned_handle is None or not callable(host_check):
            raise ValueError('acquisition_host_capability_required')
        host_cancel = stop if stop is not None else threading.Event()
        if not isinstance(host_cancel, threading.Event):
            raise ValueError('acquisition_host_cancel_required')
        with self.lock:
            if self.run is not None:
                if not self._proof_locked().complete:
                    raise AcquisitionError('previous_acquisition_cleanup_unverified')
                old = self.run.context
                if context == old or (context.session_id == old.session_id and context.generation <= old.generation):
                    raise AcquisitionError('new_host_context_required')
            self.events.clear()
            run = self.run = _Run(context, owned_handle, host_check, host_cancel)
            if self.factory is None:
                run.cancel.set()
                run.last_outcome = 'gap'
                run.stopping_reason = 'read_only_backend_not_configured'
                run.cleanup = ProviderStopProof(no_attach_verified=True, recovery_required=False,
                    detail='no_backend_or_child_created')
                self._event_locked('gap', run.stopping_reason)
                return
            if host_cancel.is_set():
                run.cancel.set()
                run.cleanup = ProviderStopProof(no_attach_verified=True, recovery_required=False,
                    detail='cancelled_before_backend_creation')
                self._event_locked('stopped', 'host_cancelled_before_start')
                return
            run.thread = threading.Thread(target=self._worker, args=(run,),
                                          name='elite-menu-readonly-acquisition', daemon=True)
            run.thread.start()

    def poll(self) -> list[AcquisitionEvent]:
        with self.lock:
            self._observe_cancel_locked()
            if self.run is not None:
                self.run.retry.set()
            result = list(self.events)
            self.events.clear()
            return result

    def status(self) -> dict:
        with self.lock:
            self._observe_cancel_locked()
            run = self.run
            reason = 'read_only_backend_not_started'
            if run is not None:
                reason = run.cleanup_error or run.stopping_reason
                if not reason and not run.busy and not run.cancel.is_set() and run.last_observation:
                    reason = run.last_observation['reason_code']
            return {'ready': False, 'product_eligible': False, 'menu_speech_ready': False,
                'acquisition_ready': bool(run and not run.cancel.is_set() and not run.busy
                    and run.pins_verified and run.last_outcome in {'captured', 'unsupported'}),
                'local_fields_ready': list(run.local_fields) if run and not run.cancel.is_set() and not run.busy else [],
                'state': 'not_started' if run is None else ('stopping' if run.cancel.is_set() and
                    run.thread is not None and run.thread.is_alive() else
                    'stopped' if run.cancel.is_set() else 'collecting' if run.busy else run.last_outcome or 'starting'),
                'reason': reason,
                'text': '메뉴 정보 수집 상태입니다. 제품 메뉴 안내는 아직 준비되지 않았습니다.',
                'context': asdict(run.context) if run else None, 'run_id': run.run_id if run else None,
                'observation_revision': self.revision, 'capture_id': run.capture_id if run else None,
                'capture_deadline_monotonic': run.deadline if run else None,
                'last_observation': copy.deepcopy(run.last_observation) if run else None,
                'phase_timings': copy.deepcopy(run.phase_timings) if run else None,
                'worker_alive': bool(run and run.thread and run.thread.is_alive()),
                'cleanup': asdict(self._proof_locked()), 'lifetime_generation': None,
                'input_scope_ready': False, 'lifetime_ready': False, 'atomic_snapshot': False,
                'aba_excluded': False}

    def stop(self) -> ProviderStopProof:
        with self.lock:
            self._abort_locked('stop_requested')
            if self.run is not None:
                self.run.retry.set()
            return self._proof_locked()

    def _checkpoint(self, run, control):
        control.check()
        proof = run.host_check(run.context, run.owned_handle)
        control.check()
        if not isinstance(proof, HostContextProof):
            raise AcquisitionError('host_checkpoint_type_invalid')
        proof.validate(run.context)
        return proof

    def _timing_now(self):
        # Diagnostics must not bypass the original callback/cleanup if timing
        # fails. This clock is independent of the existing capture deadline.
        try:
            value = self.timing_clock_ns()
            return value if type(value) is int and value >= 0 else None
        except Exception:
            return None

    def _timed(self, run, phase, action, *args):
        started = self._timing_now()
        with self.lock:
            row = run.phase_timings['phases'][phase]
            row['calls'] += 1
            run.phase_timings['active_phase'] = phase
        outcome = 'raised'
        try:
            value = action(*args)
            outcome = 'returned'
            return value
        finally:
            finished = self._timing_now()
            with self.lock:
                row[outcome] += 1
                run.phase_timings['active_phase'] = None
                if started is None or finished is None or finished < started:
                    row['measurement_errors'] += 1
                    run.phase_timings['all_finished_calls_timed'] = False
                else:
                    row['measured_elapsed_ns'] += finished - started

    def _cleanup(self, run, backend) -> None:
        # Never called by API threads. A failed/blocked close retains this
        # exact backend and its original child handle; no target kill fallback.
        while True:
            try:
                proof = self._timed(run, 'backend_close', backend.close)
                if not self._readonly_cleanup(proof):
                    raise AcquisitionError('read_only_backend_cleanup_unverified')
                with self.lock:
                    run.cleanup, run.cleanup_error = proof, None
                return
            except Exception as error:
                with self.lock:
                    run.cleanup_error = type(error).__name__ + ':' + str(error)[:256]
                    run.cleanup = ProviderStopProof(detail=run.cleanup_error, pending_jobs=1)
                    self._abort_locked('read_only_backend_cleanup_unverified')
                run.retry.wait(.1)
                run.retry.clear()

    def _worker(self, run):
        try:
            while not run.cancel.is_set() and not run.host_cancel.is_set():
                with self.lock:
                    run.capture_id, run.started_at = uuid.uuid4().hex, self.utc_now()
                    run.deadline, run.busy = self.clock() + self.capture_timeout, True
                    run.last_outcome, run.local_fields = 'gap', ()
                    run.phase_timings = _new_timings(run.capture_id)
                    run.cleanup = ProviderStopProof(detail='capture_in_progress', pending_jobs=1)
                    self._event_locked('gap', 'new_capture_pending')
                control = CaptureControl(run.cancel, run.host_cancel, run.deadline, self.clock)
                backend, result, error, completed = None, None, None, None
                factory_attempted = False
                before = after = None
                try:
                    before = self._timed(run, 'host_check_before', self._checkpoint, run, control)
                    factory_attempted = True
                    backend = self._timed(run, 'backend_factory', self.factory)
                    control.check()
                    result = self._timed(run, 'backend_capture_combined', backend.capture, run.context, control)
                    control.check()
                    if not isinstance(result, BackendCapture):
                        raise AcquisitionError('backend_capture_type_invalid')
                    result = result.checked_copy()
                except Exception as caught:
                    error = caught
                finally:
                    if backend is not None:
                        self._cleanup(run, backend)
                    elif not factory_attempted or isinstance(error, AcquisitionNotReady):
                        with self.lock:
                            run.cleanup = ProviderStopProof(no_attach_verified=True, recovery_required=False,
                                detail='no_backend_capture_started')
                    else:
                        # An arbitrary failing factory might have allocated a
                        # child without returning its owner. Do not invent a
                        # no-attach/cleanup proof for an unknown implementation.
                        with self.lock:
                            run.cleanup_error = 'backend_constructor_cleanup_unknown'
                            run.cleanup = ProviderStopProof(detail=run.cleanup_error, pending_jobs=1)
                            self._abort_locked(run.cleanup_error)
                # Cleanup may itself wait. The final host proof therefore
                # follows the worker-owned close, immediately before delivery.
                if error is None:
                    try:
                        after = self._timed(run, 'host_check_after', self._checkpoint, run, control)
                        if before != after:
                            raise AcquisitionError('host_context_changed_during_capture')
                        completed = self.utc_now()
                    except Exception as caught:
                        error = caught
                with self.lock:
                    self._observe_cancel_locked()
                    run.busy = False
                    if run.cancel.is_set() or run.host_cancel.is_set():
                        self._abort_locked('host_cancelled')
                        break
                    if error is not None:
                        run.last_outcome, run.local_fields = 'invalidated', ()
                        code = 'acquisition_not_ready' if isinstance(error, AcquisitionNotReady) else 'capture_exception'
                        self._event_locked('invalidated', code, diagnostics={
                            'phase_timings': run.phase_timings,
                            'exception': {'type': type(error).__name__, 'message': str(error)[:256]}})
                        if isinstance(error, AcquisitionNotReady):
                            run.stopping_reason = str(error)
                            run.cancel.set()
                            break
                    else:
                        run.last_outcome, run.local_fields = result.outcome, result.local_fields
                        run.pins_verified = result.pins_verified
                        reason = result.reason_code or (None if result.outcome == 'captured' else
                            'capture_unsupported' if result.outcome == 'unsupported' else 'capture_invalidated')
                        self._event_locked(result.outcome, reason, diagnostics={
                            'source': result.source, 'pins_verified': result.pins_verified,
                            'local_fields': list(result.local_fields), 'raw_result': result.diagnostics,
                            'host_before': asdict(before), 'host_after': asdict(after),
                            'host_checkpoints_verified': True, 'backend_cleanup_verified': True,
                            'acquisition_complete': result.outcome in {'captured', 'unsupported'},
                            'product_eligible': False, 'lifetime_generation': None,
                            'phase_timings': run.phase_timings}, completed=completed)
                if run.cancel.wait(self.interval):
                    break
        except Exception as error:
            with self.lock:
                run.cleanup_error = 'worker_failure:' + type(error).__name__
                run.cleanup = ProviderStopProof(detail=run.cleanup_error, pending_jobs=1)
                self._abort_locked(run.cleanup_error)
        finally:
            with self.lock:
                run.busy = False
                run.local_fields = ()
                if run.host_cancel.is_set() and run.stopping_reason is None:
                    run.stopping_reason = 'host_cancelled'
                run.cancel.set()
                # Late captures queued before an external stop are discarded.
                self.events = deque(e for e in self.events if e.kind not in {'captured', 'unsupported'})
                self._event_locked('stopped', run.stopping_reason or 'worker_stopped',
                                   {'cleanup_verified': self._readonly_cleanup(run.cleanup),
                                    'phase_timings': run.phase_timings})
