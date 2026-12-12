"""Product-owned speech queue. No game, process, input or NVDA discovery.

The injected validity callback must include the current product generation,
game identity/liveness and the message lease. Call refresh after every source
batch, including batches that invalidate focus without producing a message.

Only one synchronous SSML request is submitted at a time. Its leading mark is
required before cancelling, and a cancellation task must return before the
next request is allowed. NVDA's cancellation is global: this preserves this
queue's high-priority messages, not speech from unrelated NVDA clients.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import threading
import time
from typing import Callable, Iterable
import uuid

from .nvda import has_nvda_queue_settlement
from .protocol import SpeechMessage


def _event_time() -> tuple[str, int]:
    """Host observations only, never audio onset or a freshness authority."""
    monotonic_ns = time.monotonic_ns()
    return datetime.now(timezone.utc).isoformat(), monotonic_ns


@dataclass
class _Active:
    message: SpeechMessage
    token: str
    started: bool = False
    cancel_requested: bool = False
    cancel_reason: str | None = None
    cancel_thread: threading.Thread | None = None
    cancel_result: int | None = None
    cancel_error: str | None = None
    call_finished: bool = False
    result: dict | None = None


class ProductSpeechQueue:
    """A retained worker with bounded pending messages and explicit stop proof.

    stop(timeout) is repeatable. On incomplete cleanup, retain this object and
    its transport; do not report a stopped output or create another queue.
    No worker is forcibly killed. A process crash/forced exit is not covered.
    Result records are drained by the host, so its trace store is never called
    from an output thread. Braille remains a separate host operation.
    """

    def __init__(self, transport, *, is_current: Callable[[SpeechMessage], bool], max_pending: int = 32,
                 on_message_started: Callable[[SpeechMessage], None] | None = None,
                 on_message_finished: Callable[[SpeechMessage, dict, bool], None] | None = None):
        if not callable(is_current) or type(max_pending) is not int or not 1 <= max_pending <= 128:
            raise ValueError('Invalid speech queue configuration')
        self.transport, self.is_current, self.max_pending = transport, is_current, max_pending
        if (on_message_started is not None and not callable(on_message_started)
                or on_message_finished is not None and not callable(on_message_finished)):
            raise ValueError('Invalid speech start callback')
        self.on_message_started = on_message_started
        self.on_message_finished = on_message_finished
        self._condition = threading.Condition()
        self._pending: dict[tuple[str, str], tuple[int, SpeechMessage]] = {}
        self._sequence = 0
        self._active: _Active | None = None
        self._closing = self._blocked = False
        self._last_error: str | None = None
        self._results: deque[dict] = deque(maxlen=512)
        self._lost_results = 0
        self._worker = threading.Thread(target=self._run, name='elite-product-speech', daemon=True)
        self._worker.start()

    @staticmethod
    def _native(message: SpeechMessage) -> bool:
        return message.lease is not None and message.lease.scope in {'native', 'current_menu', 'dashboard'}

    @classmethod
    def _key(cls, message: SpeechMessage) -> tuple[str, str]:
        # All current-menu and repeat-menu requests share one pending slot.
        return ('native', '') if cls._native(message) else ('message', message.key)

    def _record(self, kind: str, **payload) -> None:
        if len(self._results) == self._results.maxlen:
            self._lost_results += 1
        observed_at, observed_ns = _event_time()
        self._results.append({'kind': kind, **payload,
            'event_observed_at': observed_at, 'event_observed_monotonic_ns': observed_ns})

    def _valid(self, message: SpeechMessage) -> bool:
        if not isinstance(message, SpeechMessage) or not message.live_eligible:
            return False
        try:
            return self.is_current(message) is True
        except Exception as error:
            self._last_error = 'validity_callback:' + type(error).__name__
            self._record('speech_validity_error', error_type=type(error).__name__)
            return False

    def _drop(self, message: SpeechMessage, reason: str) -> None:
        self._record('speech_discarded', key=message.key, reason=reason)

    def _refresh_locked(self) -> None:
        for key, (_, message) in list(self._pending.items()):
            if self._closing or not self._valid(message):
                self._pending.pop(key)
                self._drop(message, 'stopped' if self._closing else 'expired')
        active = self._active
        if active is None or active.call_finished:
            return
        if self._closing:
            self._request_cancel_locked(active, 'stop')
        elif self._native(active.message):
            if not self._valid(active.message):
                self._request_cancel_locked(active, 'expired_native')
            elif any(message.priority > active.message.priority for _, message in self._pending.values()):
                if self._key(active.message) not in self._pending and not active.cancel_requested:
                    # Preserve the still-current menu after the warning, while
                    # allowing any newer menu to replace this pending copy.
                    self._sequence += 1
                    self._pending[self._key(active.message)] = self._sequence, active.message
                    self._bound_pending_locked()
                self._request_cancel_locked(active, 'higher_priority')
        self._condition.notify_all()

    def _bound_pending_locked(self) -> None:
        while len(self._pending) > self.max_pending:
            key, (_, message) = min(self._pending.items(), key=lambda item: (item[1][1].priority, item[1][0]))
            del self._pending[key]
            self._drop(message, 'queue_capacity')

    def enqueue(self, messages: Iterable[SpeechMessage]) -> dict:
        messages = list(messages)
        if any(not isinstance(message, SpeechMessage) for message in messages):
            raise ValueError('Only SpeechMessage instances can enter the product speech queue')
        accepted = 0
        with self._condition:
            for message in messages:
                if self._closing or self._blocked:
                    self._drop(message, 'output_stopped_or_unverified')
                    continue
                if not self._valid(message):
                    self._drop(message, 'expired')
                    continue
                key = self._key(message)
                previous = self._pending.get(key)
                if previous is not None:
                    self._drop(previous[1], 'replaced_by_newer')
                self._sequence += 1
                self._pending[key] = self._sequence, message
                accepted += 1
            self._bound_pending_locked()
            self._refresh_locked()
            self._condition.notify_all()
            return {'accepted': accepted, 'pending': len(self._pending), 'accepting': not (self._closing or self._blocked)}

    def refresh(self) -> dict:
        """Invalidate pending/active menu speech even when no new text exists."""
        with self._condition:
            self._refresh_locked()
            return self._status_locked()

    def _request_cancel_locked(self, active: _Active, reason: str) -> None:
        first_request = not active.cancel_requested
        active.cancel_requested = True
        active.cancel_reason = active.cancel_reason or reason
        lease = active.message.lease
        if first_request and lease is not None and lease.scope == 'current_menu':
            self._record('speech_cancel_requested', key=active.message.key, token=active.token,
                         reason=active.cancel_reason, lease_issued_at=lease.issued_at,
                         start_mark_received=active.started, authority=False)
        # Cancelling before the leading mark can run before NVDA enqueues the
        # SSML and leave an orphaned old utterance after a successful cancel.
        if not active.started or active.call_finished or active.cancel_thread is not None:
            return
        active.cancel_thread = threading.Thread(target=self._cancel, args=(active,),
                                               name='elite-product-speech-cancel', daemon=True)
        active.cancel_thread.start()

    def _started(self, active: _Active) -> None:
        # Preserve callback entry even if the queue lock or later host drain
        # waits. This measures delivery of the mark to this process, not the
        # user's hearing or NVDA's internal audio start. It grants no lease.
        entered_perf_ns = time.perf_counter_ns()
        entered_at, entered_ns = _event_time()
        with self._condition:
            if self._active is not active or active.started or active.call_finished:
                raise RuntimeError('Speech start mark is not for the current request')
            active.started = True
            self._record('speech_started', key=active.message.key, token=active.token, user_heard=None,
                start_callback_entered_at=entered_at, start_callback_entered_monotonic_ns=entered_ns,
                start_callback_entered_perf_counter_ns=entered_perf_ns)
            if self.on_message_started is not None:
                self.on_message_started(active.message)
            self._refresh_locked()
            if active.cancel_requested:
                self._request_cancel_locked(active, active.cancel_reason or 'cancel')
            self._condition.notify_all()

    def _cancel(self, active: _Active) -> None:
        try:
            # Holding the lock through a blocking DLL call would prevent stop
            # and status. The active token cannot advance until this task ends.
            with self._condition:
                if self._active is not active or active.call_finished:
                    return
            status = self.transport.cancel_speech()
            with self._condition:
                if type(status) is not int or status != 0:
                    active.cancel_error = 'invalid_cancel_result'
                else:
                    active.cancel_result = status
        except Exception as error:
            with self._condition:
                active.cancel_error = type(error).__name__
        finally:
            with self._condition:
                self._record('speech_cancel_returned', key=active.message.key, token=active.token,
                             status=active.cancel_result, error=active.cancel_error,
                             request_queued_only=True)
                self._condition.notify_all()

    @staticmethod
    def _verified(active: _Active) -> bool:
        result = active.result
        if (not isinstance(result, dict) or result.get('callback_released') is not True
                or result.get('callback_error') is not None or active.cancel_error is not None):
            return False
        if result.get('outcome') == 'not_submitted':
            return (result.get('submitted') is False and result.get('sync_returned') is False
                    and result.get('start_mark_received') is False and result.get('end_mark_received') is False
                    and result.get('status_code') is None and not active.started)
        if (result.get('submitted') is not True or result.get('sync_returned') is not True
                or result.get('error_type') is not None):
            return False
        started, ended = result.get('start_mark_received'), result.get('end_mark_received')
        if (type(started) is not bool or started is not active.started
                or type(ended) is not bool or (ended and not started)):
            return False
        code = result.get('status_code')
        if type(code) is not int:
            return False
        # A pre-start cancellation needs a separate ordering proof before
        # the next message can advance. It remains a cancelled utterance.
        return ((result.get('outcome') == 'completed' and code == 0)
                or (result.get('outcome') == 'cancelled' and code == 1223
                    and (started or has_nvda_queue_settlement(result, active.token))))

    def _run(self) -> None:
        try:
            while True:
                with self._condition:
                    self._refresh_locked()
                    while not self._pending and not self._closing and not self._blocked:
                        self._condition.wait()
                        self._refresh_locked()
                    if self._closing or self._blocked:
                        return
                    key, (_, message) = min(self._pending.items(), key=lambda item: (-item[1][1].priority, item[1][0]))
                    del self._pending[key]
                    # This callback also checks the retained game immediately
                    # before invoking the transport, not just at enqueue time.
                    if not self._valid(message):
                        self._drop(message, 'expired_before_send')
                        continue
                    active = self._active = _Active(message, uuid.uuid4().hex)
                    self._record('speech_submitting', key=message.key, token=active.token,
                                 priority=message.priority, user_heard=None)
                try:
                    result = self.transport.speak_ssml(message.text, token=active.token,
                        on_started=lambda: self._started(active),
                        priority=2 if message.priority >= 100 else 1 if message.priority >= 80 else 0)
                except Exception as error:
                    result = {'outcome': 'unverified', 'error_type': type(error).__name__}
                with self._condition:
                    active.call_finished, active.result = True, result
                    while active.cancel_thread is not None and active.cancel_thread.is_alive():
                        self._condition.wait(.02)
                    verified = self._verified(active)
                    self._record('speech_finished', key=message.key, token=active.token,
                                 result=result, cleanup_verified=verified, user_heard=None)
                    if self.on_message_finished is not None:
                        self.on_message_finished(message, result, verified)
                    if not verified:
                        self._blocked = True
                        self._last_error = 'speech_completion_unverified'
                        for _, pending in self._pending.values():
                            self._drop(pending, 'output_unverified')
                        self._pending.clear()
                        return
                    self._active = None
                    self._condition.notify_all()
        except Exception as error:
            with self._condition:
                self._blocked = True
                self._last_error = 'speech_worker:' + type(error).__name__
                self._record('speech_worker_failed', error_type=type(error).__name__)
        finally:
            with self._condition:
                self._condition.notify_all()

    def _status_locked(self) -> dict:
        active = self._active
        worker_alive = self._worker.is_alive()
        cancel_alive = bool(active and active.cancel_thread and active.cancel_thread.is_alive())
        complete = self._closing and not worker_alive and not cancel_alive and active is None and not self._pending and not self._blocked
        return {'complete': complete, 'accepting': not (self._closing or self._blocked),
                'closing': self._closing, 'pending': len(self._pending), 'worker_alive': worker_alive,
                'cancel_alive': cancel_alive, 'recovery_required': self._blocked or (self._closing and not complete),
                'active_key': active.message.key if active else None,
                'active_token': active.token if active else None,
                'start_mark_received': active.started if active else None,
                'cancel_requested': active.cancel_requested if active else False,
                'cancel_reason': active.cancel_reason if active else None,
                'sync_returned': active.call_finished if active else None,
                'last_error': self._last_error, 'lost_result_records': self._lost_results,
                'user_heard': None, 'nvda_global_cancel_scope': True}

    def status(self) -> dict:
        with self._condition:
            return self._status_locked()

    def drain_results(self) -> list[dict]:
        with self._condition:
            records = list(self._results)
            self._results.clear()
            return records

    def stop(self, timeout: float = 2.0) -> dict:
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 <= timeout <= 10:
            raise ValueError('Speech stop timeout must be between zero and ten seconds')
        with self._condition:
            self._closing = True
            self._refresh_locked()
            self._condition.notify_all()
        if threading.current_thread() is not self._worker:
            self._worker.join(timeout)
        return self.status()
