"""Freshness accounting for a future, separately reviewed current-state reader.

This module performs no reads, process operations, enrollment or speech. A host
must bind an opaque channel and a reviewed ``verify_fence`` callback in code.
That callback must authenticate the retained host/producer, source pins and live
channel, then freshly validate the current owner, focus, text/value dependencies
and native end. A cached file, diagnostic event, hash or JSON assertion is not
such validation. The callback is a trusted code boundary, not a sandbox: Python
types and hashes cannot prove that it actually read the game.

The host prepares expensive discovery before ``validate``. The callback receives
a one-use FenceRequest and calls ``complete`` immediately after its final current
state validation, or ``clear`` after verifying absence/unknown focus. Only that
request's exact returned object can be committed. The module measures start and
completion with its own monotonic clock. Request preparation is outside this
span; bookkeeping, cleanup and delivery after completion consume the remaining
TTL. A slow callback cannot be forcibly interrupted here: ``check`` is cooperative
and an over-budget return is rejected. The host still owns cancellation/cleanup.

``context_epoch`` records observed context changes/gaps, NEVER object birth/death.
``observation_seq`` counts attempts; ``speech_revision`` changes on invalidation
or changed content/binding. Identical fresh fences renew current evidence without
renewing an already-issued lease. Unknown availability remains None. Full ABA,
atomicity, actual input delivery, topmost modal state and product eligibility are
not established. Existing AccessibilityEngine contracts remain unchanged.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import json
import math
import re
import threading
import time
from typing import Callable


_HASH = re.compile(r"[0-9a-f]{64}\Z")
_INVALIDATIONS = frozenset({
    'context_changed', 'observation_gap', 'host_unavailable',
    'producer_unavailable', 'source_changed', 'focus_cleared', 'focus_unknown',
})
_FENCE_FAILURES = frozenset({
    'host_unavailable', 'producer_unavailable', 'source_changed',
    'context_changed', 'observation_gap', 'dependency_changed',
    'native_end_failed', 'current_state_unverified', 'input_changed_before_packet', 'home_input_superseded',
    'hmenu_input_superseded',
})


def _text(value: object, name: str, *, maximum: int = 512) -> None:
    if type(value) is not str or not value or len(value) > maximum:
        raise ValueError(f'{name}_invalid')


def _hash(value: object, name: str) -> None:
    if type(value) is not str or _HASH.fullmatch(value) is None:
        raise ValueError(f'{name}_invalid')


@dataclass(frozen=True)
class ContextIdentity:
    """Host identifiers for this run, not independent process-identity proof."""

    build_id: str
    session_id: str
    run_id: str

    def __post_init__(self) -> None:
        _hash(self.build_id, 'build_id')
        _text(self.session_id, 'session_id')
        _text(self.run_id, 'run_id')


@dataclass(frozen=True)
class ReviewedSource:
    """Consistency identifiers; only the host can authenticate this code/recipe."""

    producer_id: str
    producer_sha256: str
    recipe_sha256: str
    binding_id: str

    def __post_init__(self) -> None:
        _text(self.producer_id, 'producer_id')
        _hash(self.producer_sha256, 'producer_sha256')
        _hash(self.recipe_sha256, 'recipe_sha256')
        _text(self.binding_id, 'binding_id')


@dataclass(frozen=True)
class CurrentContent:
    """Exact bounded fields; position_scope prevents visible count becoming total."""

    screen_id: str
    control_id: str
    role: str | None = None
    label: str | None = None
    value: str | int | float | bool | None = None
    focused: bool | None = None
    selected: bool | None = None
    enabled: bool | None = None
    visible: bool | None = None
    position: int | None = None
    count: int | None = None
    position_scope: str | None = None
    local_enabled: bool | None = None

    def __post_init__(self) -> None:
        _text(self.screen_id, 'screen_id')
        _text(self.control_id, 'control_id')
        for name in ('role', 'position_scope'):
            if getattr(self, name) is not None:
                _text(getattr(self, name), name)
        for name in ('label', 'value'):
            value = getattr(self, name)
            if type(value) is str and len(value) > 4096:
                raise ValueError(f'{name}_too_long')
        if self.label is not None and type(self.label) is not str:
            raise ValueError('label_invalid')
        if type(self.value) not in (str, int, float, bool, type(None)):
            raise ValueError('value_invalid')
        if type(self.value) is float and not math.isfinite(self.value):
            raise ValueError('value_not_finite')
        if type(self.value) is int and not -(1 << 63) <= self.value < (1 << 63):
            raise ValueError('value_integer_out_of_range')
        for name in ('focused', 'selected', 'enabled', 'visible', 'local_enabled'):
            if getattr(self, name) is not None and type(getattr(self, name)) is not bool:
                raise ValueError(f'{name}_invalid')
        if self.position is not None and (type(self.position) is not int or self.position < 1):
            raise ValueError('position_invalid')
        if self.count is not None and (type(self.count) is not int or self.count < 0):
            raise ValueError('count_invalid')
        if self.position is not None and self.count is not None and self.position > self.count:
            raise ValueError('position_exceeds_count')
        if (self.position is not None or self.count is not None) and self.position_scope is None:
            raise ValueError('position_scope_required')

    def to_record(self) -> dict:
        record = asdict(self)
        if self.local_enabled is None:
            del record['local_enabled']
        return record


def _digest(content: CurrentContent) -> str:
    return hashlib.sha256(json.dumps(content.to_record(), sort_keys=True,
        ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')).hexdigest()


class FenceRejected(Exception):
    """Reviewed callback reports a fixed validation failure, without raw text."""

    def __init__(self, code: str = 'current_state_unverified') -> None:
        if code not in _FENCE_FAILURES:
            raise ValueError('fence_failure_code_invalid')
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, eq=False)
class ObservationTicket:
    context_epoch: int
    observation_seq: int
    _authority: object = field(repr=False)
    verification_started_ns: int | None = None


@dataclass(frozen=True, eq=False)
class FenceReadback:
    """Only the exact object minted by the active request is accepted.

    Constructing/copying/deserializing this dataclass grants no authority.
    """

    content: CurrentContent | None
    context_fingerprint: str | None
    binding_fingerprint: str | None
    content_digest: str | None
    clear_reason: str | None
    completed_ns: int
    _request: FenceRequest = field(repr=False)


@dataclass(frozen=True, eq=False)
class FreshnessLease:
    """Immutable, issuer-local permit; it does not authorize semantic speech."""

    _certificate: FenceCertificate = field(repr=False)

    @property
    def expires_ns(self) -> int:
        return self._certificate.expires_ns

    @property
    def context_epoch(self) -> int:
        return self._certificate.context_epoch

    @property
    def speech_revision(self) -> int:
        return self._certificate.speech_revision


@dataclass(frozen=True, eq=False)
class FenceCertificate:
    context: ContextIdentity
    source: ReviewedSource
    context_epoch: int
    observation_seq: int
    speech_revision: int
    context_fingerprint: str
    binding_fingerprint: str
    content_digest: str
    started_ns: int
    completed_ns: int
    expires_ns: int
    max_fence_span_ns: int
    _authority: object = field(repr=False)
    _lease: FreshnessLease | None = field(default=None, init=False, repr=False)

    @property
    def span_ns(self) -> int:
        return self.completed_ns - self.started_ns

    def to_record(self) -> dict:
        """Trace metadata only. This serialized form cannot re-create a lease."""
        return {'context': asdict(self.context), 'source': asdict(self.source),
            'context_epoch': self.context_epoch, 'observation_seq': self.observation_seq,
            'speech_revision': self.speech_revision,
            'context_fingerprint': self.context_fingerprint,
            'binding_fingerprint': self.binding_fingerprint,
            'content_digest': self.content_digest,
            'clock': 'issuer_local_monotonic_ns', 'started_ns': self.started_ns,
            'completed_ns': self.completed_ns, 'expires_ns': self.expires_ns,
            'fence_span_ns': self.span_ns, 'max_fence_span_ns': self.max_fence_span_ns,
            'context_epoch_scope': 'host_observation_context',
            'object_lifetime_generation': None, 'atomic_snapshot': False,
            'product_eligible': False}


@dataclass(frozen=True)
class CurrentObservation:
    content: CurrentContent
    certificate: FenceCertificate

    @property
    def lease(self) -> FreshnessLease:
        assert self.certificate._lease is not None
        return self.certificate._lease

    def to_record(self) -> dict:
        return {'content': self.content.to_record(), 'certificate': self.certificate.to_record()}


@dataclass(frozen=True)
class ValidationResult:
    outcome: str
    reason: str | None
    current: CurrentObservation | None = None
    invalidated: bool = False

    @property
    def accepted(self) -> bool:
        return self.outcome in ('current', 'cleared')


@dataclass(frozen=True, eq=False)
class FenceRequest:
    """One invocation of the fixed verifier. Do not retain or expose to raw input.

    ``complete``/``clear`` mark the real validation end using the owner's clock.
    They must follow fresh critical reads and native-end/host checks, not merely
    the completion of a cached parse. ``check`` supports a cooperative deadline.
    """

    _owner: ObservationContext = field(repr=False)
    ticket: ObservationTicket
    started_ns: int
    _open: bool = field(default=True, init=False, repr=False)
    _readback: FenceReadback | None = field(default=None, init=False, repr=False)

    @property
    def context(self) -> ContextIdentity:
        return self._owner.context

    @property
    def source(self) -> ReviewedSource:
        return self._owner.source

    @property
    def deadline_ns(self) -> int:
        return self.started_ns + self._owner.max_fence_span_ns

    def check(self) -> None:
        self._owner._check_request(self)

    def complete(self, content: CurrentContent, *, context_fingerprint: str,
                 binding_fingerprint: str) -> FenceReadback:
        return self._owner._complete_request(self, content, context_fingerprint,
                                             binding_fingerprint, None)

    def clear(self, reason: str) -> FenceReadback:
        if reason not in ('focus_cleared', 'focus_unknown'):
            raise ValueError('clear_reason_invalid')
        return self._owner._complete_request(self, None, None, None, reason)


class _InvalidFence(Exception):
    pass


class ObservationContext:
    """Host-owned current evidence; restart by constructing a new instance.

    Time policy is explicit: 0 < max_fence_span_ns <= ttl_ns. These configured
    bounds are policy, not measured game stability. A channel must be a fresh
    ``object()`` held by the trusted host. Only that object can begin, validate,
    invalidate or stop. This prevents serialized records from acting as control
    messages, but is not protection against hostile code in the same interpreter.
    """

    def __init__(self, context: ContextIdentity, source: ReviewedSource, *,
                 channel: object, verify_fence: Callable[[FenceRequest], FenceReadback],
                 ttl_ns: int, max_fence_span_ns: int,
                 clock_ns: Callable[[], int] = time.monotonic_ns) -> None:
        if type(context) is not ContextIdentity or type(source) is not ReviewedSource:
            raise ValueError('typed_context_and_source_required')
        if type(channel) is not object or not callable(verify_fence) or not callable(clock_ns):
            raise ValueError('host_channel_and_verifier_required')
        if (type(ttl_ns) is not int or type(max_fence_span_ns) is not int
                or not 0 < max_fence_span_ns <= ttl_ns):
            raise ValueError('time_policy_invalid')
        self._context, self._source = context, source
        self._ttl_ns, self._max_fence_span_ns = ttl_ns, max_fence_span_ns
        self._channel, self._verify, self._clock = channel, verify_fence, clock_ns
        self._authority, self._lock = object(), threading.RLock()
        self._active = True
        self._epoch, self._seq, self._revision = 1, 0, 0
        self._accepted_seq = 0
        self._last_clock: int | None = None
        self._ticket: ObservationTicket | None = None
        self._claimed = False
        self._request: FenceRequest | None = None
        self._current: CurrentObservation | None = None
        self._context_fingerprint: str | None = None
        self._reason: str | None = 'not_observed'

    @property
    def context(self) -> ContextIdentity:
        return self._context

    @property
    def source(self) -> ReviewedSource:
        return self._source

    @property
    def ttl_ns(self) -> int:
        return self._ttl_ns

    @property
    def max_fence_span_ns(self) -> int:
        return self._max_fence_span_ns

    def _channel_ok(self, channel: object) -> bool:
        return channel is self._channel

    def _invalidate(self, reason: str) -> None:
        self._current, self._context_fingerprint = None, None
        self._ticket, self._request = None, None
        self._epoch += 1
        self._revision += 1
        self._reason = reason

    def _now(self) -> int:
        try:
            now = self._clock()
            if type(now) is not int or now < 0 or (self._last_clock is not None and now < self._last_clock):
                raise ValueError('invalid_monotonic_clock')
        except Exception:
            self._invalidate('clock_invalid')
            self._active = False
            raise _InvalidFence('clock_invalid') from None
        self._last_clock = now
        return now

    def _expire(self, now: int) -> None:
        if self._current is not None and now >= self._current.certificate.expires_ns:
            self._current = None
            self._revision += 1
            self._reason = 'expired'
            # Expiry is not a context change. An actual fence already in flight
            # can still establish fresh evidence in this observed context.

    def _ticket_ok(self, ticket: object) -> bool:
        return (self._active and type(ticket) is ObservationTicket
                and ticket is self._ticket and ticket._authority is self._authority
                and ticket.context_epoch == self._epoch)

    def begin_observation(self, *, channel: object, start_verification: bool = False) -> ObservationTicket:
        """Optionally start the fence budget at the enclosing final reads."""
        with self._lock:
            if not self._channel_ok(channel):
                raise PermissionError('observation_channel_mismatch')
            if type(start_verification) is not bool:
                raise ValueError('observation_start_verification_invalid')
            if not self._active:
                raise RuntimeError(self._reason)
            try:
                now = self._now()
            except _InvalidFence:
                raise RuntimeError('clock_invalid') from None
            self._expire(now)
            self._seq += 1
            self._ticket = ObservationTicket(self._epoch, self._seq, self._authority,
                                             now if start_verification else None)
            self._claimed, self._request = False, None
            return self._ticket

    def _request_ok(self, request: FenceRequest) -> bool:
        return (request is self._request and request._open
                and self._ticket_ok(request.ticket) and self._claimed)

    def _failure_is_relevant(self, request: FenceRequest) -> bool:
        # A newer *attempt* has not replaced the earlier evidence. Do not keep
        # that evidence current after an authenticated failed fence. A newer
        # accepted fence, explicit epoch change or stop does supersede it.
        return (self._active and request.ticket._authority is self._authority
                and request.ticket.context_epoch == self._epoch
                and request.ticket.observation_seq > self._accepted_seq)

    def _check_request(self, request: FenceRequest) -> None:
        with self._lock:
            if not self._request_ok(request):
                raise _InvalidFence('ticket_retired')
            if request._readback is not None:
                raise _InvalidFence('fence_already_completed')
            if self._now() > request.deadline_ns:
                raise _InvalidFence('fence_span_exceeded')

    def _complete_request(self, request: FenceRequest, content: CurrentContent | None,
                          context_fingerprint: str | None, binding_fingerprint: str | None,
                          clear_reason: str | None) -> FenceReadback:
        with self._lock:
            self._check_request(request)
            completed = self._last_clock
            assert completed is not None
            if clear_reason is None:
                if type(content) is not CurrentContent:
                    raise _InvalidFence('content_invalid')
                _hash(context_fingerprint, 'context_fingerprint')
                _hash(binding_fingerprint, 'binding_fingerprint')
                digest = _digest(content)
            else:
                digest = None
            readback = FenceReadback(content, context_fingerprint, binding_fingerprint,
                                     digest, clear_reason, completed, request)
            object.__setattr__(request, '_readback', readback)
            return readback

    def validate(self, ticket: object, *, channel: object) -> ValidationResult:
        with self._lock:
            if not self._channel_ok(channel):
                return ValidationResult('rejected', 'channel_mismatch')
            if not self._ticket_ok(ticket) or self._claimed:
                return ValidationResult('rejected', 'ticket_retired')
            try:
                now = self._now()
            except _InvalidFence:
                return ValidationResult('rejected', 'clock_invalid', invalidated=True)
            self._expire(now)
            started = ticket.verification_started_ns if ticket.verification_started_ns is not None else now
            if now - started > self.max_fence_span_ns:
                self._invalidate('fence_span_exceeded')
                return ValidationResult('rejected', 'fence_span_exceeded', invalidated=True)
            self._claimed = True
            request = FenceRequest(self, ticket, started)
            self._request = request
        try:
            readback = self._verify(request)
        except BaseException as exc:
            with self._lock:
                owns = self._request_ok(request)
                object.__setattr__(request, '_open', False)
                code = (exc.code if isinstance(exc, FenceRejected)
                        else str(exc) if isinstance(exc, _InvalidFence) else 'verifier_failed')
                relevant = owns or ((not isinstance(exc, _InvalidFence) or str(exc) != 'ticket_retired')
                                   and self._failure_is_relevant(request))
                if relevant:
                    self._invalidate(code)
                result = ValidationResult('rejected', code if relevant else
                    ('clock_invalid' if self._reason == 'clock_invalid' else 'ticket_retired'),
                    invalidated=relevant or self._reason == 'clock_invalid')
            if not isinstance(exc, Exception):
                raise
            return result
        with self._lock:
            owns = self._request_ok(request)
            object.__setattr__(request, '_open', False)
            verified_readback = type(readback) is FenceReadback and readback is request._readback
            if not owns:
                if self._failure_is_relevant(request):
                    if not verified_readback:
                        self._invalidate('readback_unverified')
                        return ValidationResult('rejected', 'readback_unverified', invalidated=True)
                    old = self._current.certificate if self._current is not None else None
                    contradicted = (readback.clear_reason is not None or old is not None and
                        (old.context_fingerprint != readback.context_fingerprint or
                         old.binding_fingerprint != readback.binding_fingerprint or
                         old.content_digest != readback.content_digest))
                    if contradicted:
                        # A newer attempt is not newer accepted evidence. An
                        # authentic late clear/change must retire the previous
                        # state, while never publishing this retired ticket.
                        reason = readback.clear_reason or 'observation_gap'
                        self._invalidate(reason)
                        return ValidationResult('rejected', reason, invalidated=True)
                return ValidationResult('rejected', 'ticket_retired')
            if not verified_readback:
                self._invalidate('readback_unverified')
                return ValidationResult('rejected', 'readback_unverified', invalidated=True)
            try:
                now = self._now()
            except _InvalidFence:
                return ValidationResult('rejected', 'clock_invalid', invalidated=True)
            expires = readback.completed_ns + self.ttl_ns
            if now >= expires:
                self._invalidate('fence_expired_before_accept')
                return ValidationResult('rejected', 'fence_expired_before_accept', invalidated=True)
            self._expire(now)
            if readback.clear_reason is not None:
                self._accepted_seq = ticket.observation_seq
                self._invalidate(readback.clear_reason)
                return ValidationResult('cleared', readback.clear_reason, invalidated=True)
            if (self._context_fingerprint is not None
                    and self._context_fingerprint != readback.context_fingerprint):
                self._invalidate('context_changed')
            old = self._current.certificate if self._current is not None else None
            if (old is None or old.content_digest != readback.content_digest
                    or old.binding_fingerprint != readback.binding_fingerprint):
                self._revision += 1
            self._context_fingerprint = readback.context_fingerprint
            cert = FenceCertificate(self.context, self.source, self._epoch,
                ticket.observation_seq, self._revision, readback.context_fingerprint,
                readback.binding_fingerprint, readback.content_digest,
                request.started_ns, readback.completed_ns, expires,
                self.max_fence_span_ns, self._authority)
            object.__setattr__(cert, '_lease', FreshnessLease(cert))
            self._current = CurrentObservation(readback.content, cert)
            self._accepted_seq = ticket.observation_seq
            self._ticket, self._request = None, None
            self._reason = None
            return ValidationResult('current', None, self._current)

    def invalidate(self, reason: str, *, channel: object) -> None:
        with self._lock:
            if not self._channel_ok(channel):
                raise PermissionError('observation_channel_mismatch')
            if type(reason) is not str or reason not in _INVALIDATIONS:
                raise ValueError('invalidation_code_invalid')
            if self._active:
                self._invalidate(reason)

    def stop(self, *, channel: object) -> None:
        with self._lock:
            if not self._channel_ok(channel):
                raise PermissionError('observation_channel_mismatch')
            if self._active:
                self._invalidate('stopped')
                self._active = False

    def current(self) -> CurrentObservation | None:
        with self._lock:
            if self._active:
                try:
                    self._expire(self._now())
                except _InvalidFence:
                    pass
            return self._current

    def request_is_current(self, request: object) -> bool:
        """Allow a fixed reader to reject requests from another issuer/run."""
        with self._lock:
            return type(request) is FenceRequest and self._request_ok(request)

    def lease_is_current(self, lease: object) -> bool:
        with self._lock:
            if type(lease) is not FreshnessLease:
                return False
            cert = lease._certificate
            if (type(cert) is not FenceCertificate or cert._authority is not self._authority
                    or cert._lease is not lease):
                return False
            current = self.current()
            if current is None:
                return False
            active = current.certificate
            return (self._last_clock < cert.expires_ns
                    and cert.context_epoch == active.context_epoch
                    and cert.speech_revision == active.speech_revision
                    and cert.content_digest == active.content_digest
                    and cert.binding_fingerprint == active.binding_fingerprint)

    def status(self) -> dict:
        with self._lock:
            current = self.current()
            return {'active': self._active, 'context_epoch': self._epoch,
                'observation_seq': self._seq, 'speech_revision': self._revision,
                'has_current': current is not None, 'reason': self._reason,
                'fence_in_progress': self._request is not None and self._request._open,
                'ttl_ns': self.ttl_ns, 'max_fence_span_ns': self.max_fence_span_ns,
                'context_epoch_scope': 'host_observation_context',
                'object_lifetime_generation': None, 'atomic_snapshot': False,
                'product_eligible': False}
