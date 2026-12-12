"""Partial live menu text from one host-owned, read-only observation worker.

This is not NativeSourceContract enrollment. Serialized diagnostics cannot enter
this output path. Each message retains the exact in-process freshness lease
issued after the fixed reader's current dependency reads. Unknown availability,
global modal state and physical lifetime remain unknown. Ordinary game input is
untouched; unsupported or changed observations immediately revoke old output.
"""
from __future__ import annotations

from collections import deque
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import threading
import time
from time import perf_counter_ns
import uuid

from .current_menu_formatting import (
    _FRONTIER_CONNECTION_STATUS, _STAGE_KEYS, _STAGE_SEQUENCE_KEYS, _STAGE_TIME_KEYS,
    _batch_chunks, _focus_batch_parts, _focus_text_parts, _publication_stage_timing,
    _speech_chunks, _xml_text_supported, focus_text,
)
from .menu_acquisition import AcquisitionCancelled, CaptureControl, HostContextProof
from .native_client import NativeReadError
from .observation_context import ContextIdentity, FenceRejected, ObservationContext, ReviewedSource
from .product_provider import ProviderStopProof
from .protocol import SpeechLease, SpeechMessage

_OBSERVATION_CONTEXT_CLASS = ObservationContext


class _ColdInputSuperseded(AcquisitionCancelled):
    pass


def load_current_menu_pins(project):
    from native.registered_ui_acquisition import ReadOnlyPins
    project = Path(project).resolve(strict=True)
    path = (project / 'config/current-menu-observation-pins.json').resolve(strict=True)
    if not path.is_relative_to(project) or path.stat().st_size > 131072:
        raise ValueError('current_menu_manifest_path_or_size_invalid')
    data = json.loads(path.read_text(encoding='utf-8'))
    if (type(data) is not dict or set(data) != {
            'schema', 'scope', 'build_id', 'collector_sha256', 'sources'}
            or type(data['schema']) is not int or data['schema'] != 1
            or data['scope'] != 'read_only_current_menu_observation'):
        raise ValueError('current_menu_manifest_contract_invalid')
    return ReadOnlyPins(data['build_id'], data['collector_sha256'], data['sources'])


def _new_reader(project, pins):
    from native.current_menu_reader import CurrentMenuReader
    return CurrentMenuReader(project, pins, menu_local_enabled=True, menu_group_expansion=True,
                             menu_options_focus_refresh=True,
                             ui_snapshot=os.environ.get('ELITE_ACCESS_UI_SNAPSHOT', '1') != '0',
                             fast_artifacts=os.environ.get('ELITE_ACCESS_FULL_REQUEST_LOG') != '1')


def _diagnostic_monotonic_ns():
    try:
        value = time.monotonic_ns()
        return value if type(value) is int and 0 <= value < 1 << 63 else None
    except Exception:
        return None


class CurrentMenuProvider:
    """Fixed host wiring; the worker alone constructs/uses/closes the collector.

    Ten seconds bounds an individual utterance, without renewing its original
    lease. Output additionally requires a current identical fence at most 1.5 s
    old. Global modal arbitration and complete menu semantics
    are not provided by this partial text feature.
    """
    owns_acquisition = True
    MAX_CURRENT_AGE_NS = 1_500_000_000
    HOME_IDLE_POLL_SECONDS = .9
    FOCUS_CUE_POLL_SECONDS = .010
    INPUT_AWARE_SCOPES = frozenset(('supported_home', 'supported_help', 'supported_options',
                                    'supported_horizontal_back'))
    NO_REGISTERED_MENU_RETRY = .5
    HOME_NO_NAMED_FOCUS = 'home_no_named_focus'
    NO_FOCUSED_CONTROL_REASONS = frozenset({
        'registered_target_root_absent', 'registered_cockpit_roots_without_menu', HOME_NO_NAMED_FOCUS,
    })
    NO_FOCUS_NOTICE_DELAY_NS = 1_500_000_000
    NO_FOCUS_OBSERVATION_MAX_NS = 2_000_000_000

    def __init__(self, project, *, host_check, _reader_factory=_new_reader,
                 _pins_loader=load_current_menu_pins, _focus_cue=None):
        self.project, self._host_check = Path(project), host_check
        self._reader_factory, self._pins_loader = _reader_factory, _pins_loader
        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self.publication_ready = threading.Event()
        self._thread = self._context = self._owned_handle = self._host_stop = None
        self._observations = self._channel = self._prepared = None
        self._pending = None
        self._batch = None
        self._issued = []
        self._records = deque(maxlen=128)
        self._lost_records = 0
        self._last_speech_age_rejection = None
        self._run_id = uuid.uuid4().hex
        self._started_revision = self._started_message = None
        self._started_signature = None
        self._last_published_signature = None
        self._foreground_completed = None
        self._owner_token = None
        self._reason = 'not_started'
        self._error_type = None
        self._proof = ProviderStopProof(no_attach_verified=True, recovery_required=False,
                                       detail='current_reader_not_started')
        self._input_gate = None
        self._input_epoch_seen = None
        self._focus_cue_enabled = (os.environ.get('ELITE_ACCESS_FOCUS_CUE', '1') != '0'
                                   if _focus_cue is None else _focus_cue is True)
        self._publication_timing = None
        self._no_focus_since_ns = self._no_focus_observed_ns = None
        self._no_focus_stamp = self._no_focus_message = None
        self._no_focus_message_deadline_ns = None
        self._no_focus_announced = False

    def bind_input_gate(self, gate):
        from .input_observation import InputEpochGate
        with self._lock:
            if type(gate) is not InputEpochGate or self._thread is not None or self._input_gate is not None:
                raise RuntimeError('current_menu_input_gate_binding_invalid')
            self._input_gate = gate

    def _sync_input(self):
        # Called with provider lock. Callback takes only the gate lock, never
        # this lock, ObservationContext or speech/transport locks.
        gate = self._input_gate
        if gate is None:
            return
        state = gate.status()
        previous_epoch = self._input_epoch_seen
        if state['epoch'] != previous_epoch:
            self._input_epoch_seen = state['epoch']
            pending_revoked = self._pending is not None
            self._pending = self._prepared = None
            self._batch = None
            self._issued.clear()
            self._started_revision = self._started_message = self._started_signature = None
            self._last_published_signature = None
            self._no_focus_stamp = None
            self._drop_no_focus_message()
            foreground_changed = state['foreground_epoch'] > (previous_epoch or 0)
            if state['foreground'] is not True:
                self._clear_no_focus()
            self._reason = 'observed_input_pending'
            self._record('current_menu_input_epoch', epoch=state['epoch'], cutoff_ns=state['cutoff_ns'],
                         cutoff_perf_counter_ns=state['cutoff_perf_counter_ns'],
                         epoch_reason=state['epoch_reason'], foreground=state['foreground'],
                         foreground_changed=foreground_changed, ready=state['ready'], keys_held=state['keys_held'],
                         pending_revoked=pending_revoked)
        # Do not invalidate the reader/issuer's internal current: a completed
        # pre-input initial plain fence may finish its one-shot handoff. It is
        # still forbidden at every output boundary by this independent gate.

    def _input_stamp(self, current):
        if self._input_gate is None:
            return None
        return self._input_gate.stamp(self._context, self._owned_handle,
                                      current.certificate.started_ns)

    def _input_allows(self, stamp):
        return self._input_gate is None or self._input_gate.current(stamp)

    def _clock_ns(self) -> int:
        gate = self._input_gate
        if gate is not None:
            return gate.clock_ns()
        return time.monotonic_ns()

    def start(self, context, *, owned_handle, stop):
        with self._lock:
            if self._thread is not None:
                raise RuntimeError('current_menu_provider_is_single_use')
            if self._input_gate is not None and (self._input_gate.context is not context
                    or self._input_gate.owned_handle is not owned_handle):
                raise RuntimeError('current_menu_input_gate_owner_changed')
            self._context, self._owned_handle, self._host_stop = context, owned_handle, stop
            self._reason = 'discovering_current_focus'
            self._proof = ProviderStopProof(pending_jobs=1, detail='worker_still_running')
            self._thread = threading.Thread(target=self._run, name='elite-current-menu', daemon=True)
            self._thread.start()

    def _host(self):
        if self._cancel.is_set() or self._host_stop.is_set():
            raise RuntimeError('current_menu_stopped')
        proof = self._host_check(self._context, self._owned_handle)
        if type(proof) is not HostContextProof or proof.context is not self._context:
            raise RuntimeError('current_menu_host_proof_invalid')
        proof.validate(self._context)
        if self._owner_token is None:
            self._owner_token = proof.owner_token
        if self._owner_token != proof.owner_token:
            raise RuntimeError('current_menu_host_owner_changed')

    def _record(self, kind, **payload):
        with self._lock:
            if len(self._records) == self._records.maxlen:
                self._lost_records += 1
            self._records.append({'kind': kind, 'partial_text_output': True,
                'full_menu_semantics_verified': False, **payload})

    def _control(self, seconds, *, before_packet=None, input_epoch=None):
        return CaptureControl(self._cancel, self._host_stop, time.monotonic() + seconds,
                              before_packet=before_packet, input_epoch=input_epoch)

    def _cold_control(self, stamp):
        def require_current_input():
            if not self._input_allows(stamp):
                raise _ColdInputSuperseded('current_menu_cold_input_superseded')

        return self._control(12, before_packet=require_current_input)

    def _verify_fence(self, reader, request):
        gate = self._input_gate
        if gate is None or (getattr(reader.prepared, 'scope', None) not in self.INPUT_AWARE_SCOPES
                            and getattr(reader, 'input_aware_snapshot', False) is not True
                            and getattr(reader, 'final_recheck_ticket', None) is not request.ticket):
            return reader.verify(request, self._control(1.5), host_check=self._host)
        stamp = gate.stamp(self._context, self._owned_handle, request.started_ns)

        def require_current_input():
            if not gate.current(stamp):
                raise FenceRejected('input_changed_before_packet')

        epoch = None if stamp is None else stamp.epoch
        return reader.verify(request, self._control(1.5, before_packet=require_current_input, input_epoch=epoch),
                             host_check=self._host)

    def _gap(self, reason, error=None, *, prepare_started_ns=None):
        observations = self._observations
        if observations is not None:
            observations.invalidate('observation_gap', channel=self._channel)
        with self._lock:
            self._sync_input()
            stamp = None
            no_focus_read = reason == self.HOME_NO_NAMED_FOCUS
            if no_focus_read and self._input_gate is not None:
                stamp = self._input_gate.stamp(self._context, self._owned_handle, prepare_started_ns)
                if not self._input_allows(stamp):
                    reason = 'observed_input_pending'
                    self._no_focus_stamp = None
                    self._drop_no_focus_message()
            if not no_focus_read:
                self._clear_no_focus()
            changed = self._reason != reason or self._prepared is not None
            self._prepared = None
            if self._pending is not self._no_focus_message:
                self._pending = None
            if self._batch is not None:
                self._batch["message"] = None
                self._batch["started"] = False
            self._issued.clear()
            self._reason = reason
            self._error_type = type(error).__name__ if error else None
            if changed:
                self._record('current_menu_gap', reason=reason, error_type=self._error_type)
            if reason == self.HOME_NO_NAMED_FOCUS and stamp is not None:
                self._foreground_completed = None
                self._record_no_focus(stamp)

    def _drop_no_focus_message(self):
        if self._pending is self._no_focus_message:
            self._pending = None
        self._no_focus_message = self._no_focus_message_deadline_ns = None

    def _clear_no_focus(self):
        self._drop_no_focus_message()
        self._no_focus_since_ns = self._no_focus_observed_ns = None
        self._no_focus_stamp = None
        self._no_focus_announced = False

    def _record_no_focus(self, stamp):
        # The completed packet supplies a short-lived absence notice. No
        # control content or freshness certificate is issued for this result.
        if self._cancel.is_set() or self._host_stop.is_set():
            return
        now = self._clock_ns()
        if (self._no_focus_observed_ns is None or
                not 0 <= now - self._no_focus_observed_ns <= self.NO_FOCUS_OBSERVATION_MAX_NS):
            self._clear_no_focus()
            self._no_focus_since_ns = now
        self._no_focus_stamp, self._no_focus_observed_ns = stamp, now
        if self._no_focus_message_deadline_ns is not None and now >= self._no_focus_message_deadline_ns:
            self._drop_no_focus_message()
        if (now - self._no_focus_since_ns < self.NO_FOCUS_NOTICE_DELAY_NS or self._no_focus_announced
                or self._no_focus_message is not None):
            return
        issued_at = datetime.now(timezone.utc)
        lease = SpeechLease(self._context.build_id, self._context.session_id, self._context.generation,
            'current_menu', self._input_epoch_seen, issued_at.isoformat(),
            (issued_at + timedelta(seconds=5)).isoformat())
        self._no_focus_message = SpeechMessage('현재 메뉴 항목을 확인할 수 없습니다.', 40,
            f'menu_focus_unavailable:{self._run_id}:{uuid.uuid4().hex}', lease=lease)
        self._no_focus_message_deadline_ns = now + 5_000_000_000
        self._pending = self._no_focus_message

    @staticmethod
    def _matches_prepared(current, prepared):
        return (current is not None and prepared is not None
            and current.content == prepared.content
            and current.certificate.context_fingerprint == prepared.context_fingerprint
            and current.certificate.binding_fingerprint == prepared.binding_fingerprint)

    def _make_message(self, current, prepared, *, repeat=False, text=None):
        if not self._matches_prepared(current, prepared):
            raise RuntimeError('current_menu_certificate_content_disagrees')
        stamp = self._input_stamp(current)
        if not self._input_allows(stamp):
            return None
        # Retain submitted/active objects until their immutable lease is no
        # longer valid. A slow first NVDA mark must not evict an otherwise
        # current message merely because more fences have completed.
        self._issued[:] = [item for item in self._issued
                           if self._observations.lease_is_current(item[1])]
        if len(self._issued) >= 4096:
            raise RuntimeError('current_menu_delivery_capacity_exceeded')
        cert = current.certificate
        remaining_ns = max(0, cert.expires_ns - self._clock_ns())
        now = datetime.now(timezone.utc)
        lease = SpeechLease(self._context.build_id, self._context.session_id,
            self._context.generation, 'current_menu', cert.speech_revision,
            now.isoformat(), (now + timedelta(microseconds=remaining_ns // 1000)).isoformat())
        revision = (cert.context_epoch, cert.speech_revision)
        suffix = ':' + uuid.uuid4().hex if repeat else ''
        message = SpeechMessage(focus_text(prepared) if text is None else text, 50,
            f'current_menu:{self._run_id}:{cert.context_epoch}:{cert.speech_revision}' + suffix, lease=lease)
        signature = (cert.context_fingerprint, cert.binding_fingerprint, cert.content_digest)
        self._issued.append((message, current.lease, revision, repeat, signature, stamp))
        return message

    def _discard_batch(self):
        batch = self._batch
        if batch is not None:
            message = batch['message']
            if self._pending is message:
                self._pending = None
            self._issued[:] = [item for item in self._issued if item[0] is not message]
        self._batch = None

    def _batch_issue(self, current, prepared):
        batch = self._batch
        if batch is None or batch['cursor'] >= len(batch['chunks']):
            return None
        if current.certificate.observation_seq <= batch['completed_observation']:
            return None
        message = self._make_message(current, prepared, repeat=True, text=batch['chunks'][batch['cursor']])
        if message is not None:
            batch['message'] = message
            batch['started'] = False
            batch['observation'] = current.certificate.observation_seq
        return message

    def _record_verified(self, current, prepared):
        timing = {}
        if self._publication_timing is not None:
            stage_timing, validation_return_ns = self._publication_timing
            timing['stage_timing'] = {**stage_timing, 'validation_return_ns': validation_return_ns,
                                     'pending_publication_ns': _diagnostic_monotonic_ns()}
            timing['pending_publication_perf_counter_ns'] = perf_counter_ns()
        self._record('current_menu_verified', observation=current.to_record(),
                     context_texts=[[name, text] for name, text in prepared.context_texts], **timing)
        self.publication_ready.set()

    def _publish_current(self, current, prepared):
        if not self._matches_prepared(current, prepared):
            raise RuntimeError('current_menu_certificate_content_disagrees')
        with self._lock:
            self._sync_input()
            if self._cancel.is_set() or self._host_stop.is_set():
                return
            stamp = self._input_stamp(current)
            if not self._input_allows(stamp):
                return
            self._clear_no_focus()
            self._prepared = prepared
            self._reason, self._error_type = 'partial_current_focus', None
            revision = (current.certificate.context_epoch, current.certificate.speech_revision)
            signature = (current.certificate.context_fingerprint,
                         current.certificate.binding_fingerprint, current.certificate.content_digest)
            if self._last_published_signature is not None and signature != self._last_published_signature:
                # Reentry is a new visit even if an earlier visit finished.
                self._discard_batch()
                self._pending = None
                self._issued.clear()
                self._started_revision = self._started_message = self._started_signature = None
            self._last_published_signature = signature
            completed = self._foreground_completed
            if completed is not None:
                previous_signature, epoch = completed
                if previous_signature != signature:
                    self._foreground_completed = None
                elif self._input_gate.foreground_only_since(epoch, stamp):
                    # Retain only the completion identity. Current content and
                    # explicit repeat still require the newly verified lease.
                    return
            parts = _focus_batch_parts(prepared)
            if parts is not None:
                batch = self._batch
                if batch is None or batch['signature'] != signature or batch['epoch'] != self._input_epoch_seen:
                    if signature == self._started_signature:
                        return
                    self._discard_batch()
                    self._batch = batch = {'signature': signature, 'epoch': self._input_epoch_seen,
                        'chunks': _batch_chunks(parts), 'cursor': 0, 'message': None, 'started': False,
                        'observation': -1, 'completed_observation': -1, 'repeat': False}
                message = batch['message']
                if message is not None:
                    if batch['started'] or self.message_is_current(message):
                        return
                    batch['message'] = None
                self._pending = self._batch_issue(current, prepared)
                if self._pending is not None:
                    self._record_verified(current, prepared)
                return
            self._discard_batch()
            # A newly verified identical result after a read gap does not need
            # another automatic utterance. This never revives the old lease.
            if revision == self._started_revision or signature == self._started_signature:
                return
            previous = self._pending
            self._pending = self._make_message(current, prepared)
            if self._pending is None or not self.message_is_current(self._pending):
                self._pending = None
                return
            if previous is None or previous.key != self._pending.key:
                self._record_verified(current, prepared)

    def _run(self):
        reader = None
        try:
            pins = self._pins_loader(self.project)
            self._host()
            source = ReviewedSource('fixed_current_menu_reader',
                pins.sources['native/current_menu_reader.py'],
                pins.sources['native/current_menu_content.py'], 'same_reader_current_dependencies')
            channel = object()
            reader = self._reader_factory(self.project, pins)
            obs_kwargs = dict(
                channel=channel,
                verify_fence=lambda request: self._verify_fence(reader, request),
                ttl_ns=10_000_000_000,
                max_fence_span_ns=1_500_000_000,
            )
            if self._input_gate is not None and ObservationContext is _OBSERVATION_CONTEXT_CLASS:
                obs_kwargs['clock_ns'] = self._input_gate.clock_ns
            observations = ObservationContext(
                ContextIdentity(self._context.build_id, self._context.session_id, uuid.uuid4().hex),
                source, **obs_kwargs)
            reader.bind_observation_context(observations)
            bind_final_recheck = getattr(reader, 'bind_final_recheck', None)
            if callable(bind_final_recheck):
                bind_final_recheck(lambda: observations.begin_observation(channel=channel, start_verification=True))
            with self._lock:
                self._observations, self._channel = observations, channel
            rediscover = True
            previous_cue = None
            while not self._cancel.is_set() and not self._host_stop.is_set():
                attempted_discovery = rediscover
                try:
                    with self._lock:
                        self._sync_input()
                        input_epoch = self._input_epoch_seen
                    if self._input_gate is not None and not self._input_gate.can_observe():
                        state = self._input_gate.status()
                        delay = .25
                        if state['foreground'] and state['keys_held'] and self._can_sample_focus_cue(reader):
                            previous_cue, _ = self._sample_focus_cue(reader, state, previous_cue)
                            if previous_cue is not None:
                                delay = self.FOCUS_CUE_POLL_SECONDS
                        else:
                            previous_cue = None
                        self._wait_for_input_epoch(input_epoch, delay)
                        continue
                    if rediscover or reader.prepared is None:
                        attempted_discovery = True
                        with self._lock:
                            focus_missing = (self._reason in self.NO_FOCUSED_CONTROL_REASONS
                                             or self._no_focus_observed_ns is not None)
                        if not focus_missing:
                            self._gap('discovering_current_focus')
                        prepare_started_ns = self._clock_ns()
                        gate = self._input_gate
                        stamp = None if gate is None else gate.stamp(
                            self._context, self._owned_handle, prepare_started_ns)
                        if gate is not None and not gate.current(stamp):
                            # A coarse same-tick clock can make an otherwise
                            # ready start ineligible for a short time.
                            self._wait_for_input_epoch(input_epoch, .002)
                            continue
                        control = self._cold_control(stamp)
                        if reader.prepare(self._context, control, host_check=self._host) is None:
                            reason = getattr(reader, 'empty_reason', None) or 'registered_target_root_absent'
                            self._gap(reason, prepare_started_ns=prepare_started_ns)
                            rediscover = True
                            self._wait_for_menu_root(input_epoch)
                            continue
                    # Successful work counts toward the minimum start interval.
                    scope = getattr(reader.prepared, 'scope', None)
                    idle_home = self._input_gate is not None and scope == 'supported_home'
                    delay = self.HOME_IDLE_POLL_SECONDS if idle_home else .1
                    next_start = time.monotonic() + delay
                    ticket = getattr(reader, 'final_recheck_ticket', None)
                    if ticket is None or self._clock_ns() - ticket.verification_started_ns >= 1_400_000_000:
                        ticket = observations.begin_observation(channel=channel)
                    result = observations.validate(ticket, channel=channel)
                    if result.current is None:
                        if result.reason in ('input_changed_before_packet', 'home_input_superseded',
                                              'hmenu_input_superseded'):
                            self._gap('observed_input_pending')
                            self._wait_for_input_epoch(input_epoch, .002)
                            continue
                        self._gap('current_focus_unverified')
                        rediscover = True
                    else:
                        validation_return_ns = _diagnostic_monotonic_ns()
                        stages = _publication_stage_timing(reader, result.current.certificate)
                        # Only this worker publishes, and only this call can use these marks.
                        self._publication_timing = None if stages is None else (stages, validation_return_ns)
                        try:
                            self._publish_current(result.current, reader.prepared)
                        finally:
                            self._publication_timing = None
                        rediscover = False
                except _ColdInputSuperseded:
                    with self._lock:
                        self._sync_input()
                        self._record('current_menu_cold_preempted', epoch=input_epoch)
                    rediscover = True
                    continue
                except Exception as error:
                    self._gap('current_focus_unverified', error)
                    rediscover = True
                if rediscover:
                    previous_cue = None
                    # A formerly current plan can become obsolete on one key.
                    # Try a fresh discovery once before backing off on misses.
                    self._wait_for_input_epoch(input_epoch, .25 if attempted_discovery else 0.0)
                else:
                    previous_cue = self._wait_for_next_check(reader, input_epoch, next_start)
        except Exception as error:
            self._gap('current_reader_unavailable', error)
        finally:
            if self._observations is not None:
                self._observations.stop(channel=self._channel)
            try:
                proof = reader.close() if reader is not None else ProviderStopProof(
                    no_attach_verified=True, recovery_required=False, detail='current_reader_not_opened')
                proof = self._read_only_stop_proof(proof)
            except Exception as error:
                proof = ProviderStopProof(detail='current_reader_close_' + type(error).__name__)
            # Retain a failed reader and its original worker for recovery. Only
            # this owner may retry close; no new reader or PID-based kill.
            while not proof.complete and reader is not None:
                with self._lock:
                    self._proof = proof
                self._record('current_menu_cleanup_pending', cleanup=asdict(proof))
                time.sleep(.2)
                try:
                    proof = self._read_only_stop_proof(reader.close())
                except Exception as error:
                    proof = ProviderStopProof(detail='current_reader_close_' + type(error).__name__)
            with self._lock:
                self._prepared = self._pending = None
                self._batch = None
                self._issued.clear()
                self._clear_no_focus()
                self._proof = proof
                if self._cancel.is_set() or self._host_stop.is_set():
                    self._reason = 'stopped'

    def _wait_for_input_epoch(self, input_epoch, delay):
        gate = self._input_gate
        if gate is None:
            self._cancel.wait(delay)
        elif delay > 0 and not self._host_stop.is_set():
            gate.wait_for_epoch_change(input_epoch, delay, cancelled=self._cancel)

    def _can_sample_focus_cue(self, reader):
        return (self._focus_cue_enabled and self._input_gate is not None
                and getattr(reader, 'focus_cue_ready', False) is True)

    def _sample_focus_cue(self, reader, state, previous):
        try:
            sample = reader.sample_focus_cue(self._control(.30), host_check=self._host)
        except (AcquisitionCancelled, NativeReadError, ValueError):
            return None, False
        if sample is None:
            return None, False
        current_state = self._input_gate.status()
        if current_state['epoch'] != state['epoch'] or not current_state['foreground']:
            return previous, False
        current, artifact, capture = sample
        result = (current, state['foreground_epoch'])
        if (previous is None or previous[0].program is not current.program
                or previous[1] != state['foreground_epoch']):
            return result, False
        old = previous[0]
        if old.sample == current.previous_sample == current.sample:
            return result, False
        lower = (old.first_started_perf_counter_ns if old.sample != current.previous_sample
                 else current.first_started_perf_counter_ns)
        if state['ready'] and old.sample != current.sample and current.previous_sample == current.sample:
            # A stable change can withdraw old output, but only the upcoming
            # ordinary verification can provide the replacement.
            self._gap('observed_focus_change')
        with self._lock:
            self._record('current_menu_focus_change_observed',
                scope=current.scope, input_epoch=state['epoch'], keys_held=state['keys_held'],
                previous_packet_id=old.packet_id, native_packet_id=current.packet_id,
                native_end_command=current.native_end_command, reader_artifact_id=artifact,
                capture_sequence=capture, earliest_perf_counter_ns=lower,
                observed_by_perf_counter_ns=current.last_returned_perf_counter_ns)
        return result, True

    def _wait_for_next_check(self, reader, input_epoch, next_start):
        if not self._can_sample_focus_cue(reader):
            self._wait_for_input_epoch(input_epoch, max(0.0, next_start - time.monotonic()))
            return None
        previous = None
        while not self._cancel.is_set() and not self._host_stop.is_set():
            state = self._input_gate.status()
            if state['epoch'] != input_epoch or not state['ready']:
                return previous
            remaining = next_start - time.monotonic()
            if remaining < self.FOCUS_CUE_POLL_SECONDS:
                self._wait_for_input_epoch(input_epoch, max(0.0, remaining))
                return previous
            previous, changed = self._sample_focus_cue(reader, state, previous)
            if changed:
                return previous
            if previous is None:
                if reader.prepared is not None:
                    self._wait_for_input_epoch(input_epoch, max(0.0, next_start - time.monotonic()))
                return None
            remaining = next_start - time.monotonic()
            if remaining <= 0:
                break
            self._wait_for_input_epoch(input_epoch, min(remaining, self.FOCUS_CUE_POLL_SECONDS))
        return previous

    def _wait_for_menu_root(self, input_epoch):
        self._wait_for_input_epoch(input_epoch, self.NO_REGISTERED_MENU_RETRY)

    @staticmethod
    def _read_only_stop_proof(proof):
        if (type(proof) is not ProviderStopProof or proof.instrumentation_used is not False
                or proof.restoration_verified is not False):
            return ProviderStopProof(detail='current_reader_invalid_stop_proof')
        return proof

    def poll(self):
        return []  # Raw diagnostic JSON never enters the native semantic engine.

    def poll_messages(self, *, verified_only=False):
        with self._lock:
            if verified_only and (self._pending is None or self._prepared is None):
                return []
            self._sync_input()
            message = self._pending
            current = message is not None and self.message_is_current(message)
            self._pending = None
            if current:
                return [message]
            if message is not None and message is self._no_focus_message:
                self._drop_no_focus_message()
            return []

    def repeat_messages(self):
        with self._lock:
            self._sync_input()
            current = self._observations.current() if self._observations is not None else None
            # validate() commits outside this lock; a repeat may arrive before
            # the worker publishes its matching prepared text. Never give old
            # text the newly committed observation's authority.
            if not self._matches_prepared(current, self._prepared):
                return []
            parts = _focus_batch_parts(self._prepared)
            if parts is not None:
                signature = (current.certificate.context_fingerprint, current.certificate.binding_fingerprint,
                             current.certificate.content_digest)
                self._discard_batch()
                self._batch = {'signature': signature, 'epoch': self._input_epoch_seen,
                    'chunks': _batch_chunks(parts), 'cursor': 0, 'message': None, 'started': False,
                    'observation': -1, 'completed_observation': -1, 'repeat': True}
                message = self._batch_issue(current, self._prepared)
            else:
                message = self._make_message(current, self._prepared, repeat=True)
            return [message] if message is not None and self.message_is_current(message) else []

    def message_started(self, message):
        """Output queue's actual leading mark, never a serialized receipt.

        Before this mark an expired/lost pending item is replaceable by a fresh
        message from the next identical fence. After it, identical content is
        quiet. The active message's original lease is never renewed.
        """
        with self._lock:
            if message is not None and message is self._no_focus_message:
                if self.message_is_current(message):
                    self._no_focus_announced = True
                return
            item = next((item for item in self._issued if item[0] is message), None)
            if self._batch is not None and self._batch['message'] is message:
                if item is not None and self.message_is_current(message):
                    self._batch['started'] = True
                return
            if item is None or item[3] or not self.message_is_current(message):
                return
            self._started_message, self._started_revision = message, item[2]
            self._started_signature = item[4]
            if self._pending is not None and self._pending.key == message.key:
                self._pending = None

    def message_finished(self, message, result, cleanup_verified):
        """A cancelled partial utterance may retry after NEW current evidence.

        Completion confirms transport return, never user hearing. The callback
        belongs to the output queue and carries its exact submitted object.
        """
        with self._lock:
            completed = (cleanup_verified is True and result.get('outcome') == 'completed'
                and type(result.get('status_code')) is int and result['status_code'] == 0)
            if message is not None and message is self._no_focus_message:
                if completed and self.message_is_current(message):
                    self._no_focus_announced = True
                self._drop_no_focus_message()
                return
            item = next((item for item in self._issued if item[0] is message), None)
            batch = self._batch
            if batch is not None and batch['message'] is message:
                current = self._observations.current() if self._observations is not None else None
                same = (item is not None and current is not None and self._matches_prepared(current, self._prepared)
                        and batch['signature'] == (current.certificate.context_fingerprint,
                            current.certificate.binding_fingerprint, current.certificate.content_digest)
                        and batch['epoch'] == self._input_epoch_seen and self._input_allows(item[5])
                        and not self._cancel.is_set() and not self._host_stop.is_set())
                if completed and same and self.message_is_current(message):
                    batch['cursor'] += 1
                    batch['completed_observation'] = current.certificate.observation_seq
                    if batch['cursor'] == len(batch['chunks']):
                        if not batch['repeat']:
                            self._started_revision = (current.certificate.context_epoch, current.certificate.speech_revision)
                            self._started_signature = batch['signature']
                            if item[5] is not None:
                                self._foreground_completed = (item[4], item[5].epoch)
                        self._batch = None
                batch['message'] = None
                batch['started'] = False
                self._issued[:] = [old for old in self._issued if old[0] is not message]
                return
            # Synchronous success can precede/miss the leading callback. Only
            # this exact, still-current normal message may suppress its next
            # identical fresh observation; an old/clone/repeat cannot do so.
            if (item is not None and not item[3] and completed
                    and self.message_is_current(message)):
                self._started_revision, self._started_signature = item[2], item[4]
                if item[5] is not None:
                    self._foreground_completed = (item[4], item[5].epoch)
                self._started_message = None
                if self._pending is not None and self._pending.key == message.key:
                    self._pending = None
            self._issued[:] = [item for item in self._issued if item[0] is not message]
            if message is not self._started_message:
                return
            if completed:
                self._started_message = None
                return
            revision = self._started_revision
            self._issued[:] = [item for item in self._issued if item[3] or item[2] != revision]
            if self._pending is not None and self._pending.key == message.key:
                self._pending = None
            self._started_message = self._started_revision = self._started_signature = None

    def message_is_current(self, message):
        with self._lock:
            self._sync_input()
            if message is not None and message is self._no_focus_message:
                now = self._clock_ns()
                return (not self._cancel.is_set() and self._host_stop is not None and not self._host_stop.is_set()
                        and self._reason == self.HOME_NO_NAMED_FOCUS and self._input_allows(self._no_focus_stamp)
                        and self._no_focus_observed_ns is not None
                        and 0 <= now - self._no_focus_observed_ns <= self.NO_FOCUS_OBSERVATION_MAX_NS
                        and now < self._no_focus_message_deadline_ns)
            if (self._cancel.is_set() or self._host_stop is None or self._host_stop.is_set()
                    or self._observations is None or self._prepared is None):
                return False
            item = next((item for item in self._issued if item[0] is message), None)
            if (item is None or not self._input_allows(item[5])
                    or not self._observations.lease_is_current(item[1])):
                return False
            if not item[3] and item[2] == self._started_revision and message is not self._started_message:
                return False
            current = self._observations.current()
            if current is None or not self._input_allows(item[5]):
                return False
            certificate = current.certificate
            checked_ns = self._clock_ns()
            age_ns = checked_ns - certificate.completed_ns
            if 0 <= age_ns <= self.MAX_CURRENT_AGE_NS:
                return True
            previous = self._last_speech_age_rejection
            if previous is None or previous[0] is not message or previous[1] != certificate.observation_seq:
                self._last_speech_age_rejection = (message, certificate.observation_seq)
                self._record('current_menu_speech_age_rejected', key=message.key,
                             lease_issued_at=message.lease.issued_at,
                             observation_seq=certificate.observation_seq,
                             certificate_completed_ns=certificate.completed_ns,
                             checked_monotonic_ns=checked_ns, age_ns=age_ns,
                             age_limit_ns=self.MAX_CURRENT_AGE_NS, authority=False)
            return False

    def drain_records(self):
        with self._lock:
            records = list(self._records)
            self._records.clear()
            return records

    def status(self):
        with self._lock:
            self._sync_input()
            current = self._observations.current() if self._observations is not None else None
            available = (self._matches_prepared(current, self._prepared)
                and self._input_allows(self._input_stamp(current))
                and 0 <= self._clock_ns() - current.certificate.completed_ns <= self.MAX_CURRENT_AGE_NS
                and not self._cancel.is_set() and not self._host_stop.is_set())
            return {'ready': False, 'full_menu_semantics_verified': False,
                'partial_text_output': True, 'current_focus_available': available,
                'product_eligible': False, 'reason': self._reason, 'error_type': self._error_type,
                'text': '확인된 메뉴 문구를 부분적으로 안내합니다. 전체 메뉴 지원은 개발 중입니다.',
                'worker_alive': bool(self._thread and self._thread.is_alive()),
                'cleanup': asdict(self._proof), 'lost_records': self._lost_records,
                'unknown_fields': ['global_modal_state', 'physical_lifetime', 'enabled', 'visible'],
                'long_description_output': True}

    def stop(self):
        self._cancel.set()
        if self._input_gate is not None:
            self._input_gate.wake_waiters()
        with self._lock:
            self._reason = 'stop_requested'
            self._clear_no_focus()
            self._pending = self._prepared = None
            self._batch = None
            self._issued.clear()
            if self._observations is not None:
                self._observations.stop(channel=self._channel)
            thread = self._thread
        if thread is not None:
            thread.join(.1)
        with self._lock:
            if thread is not None and thread.is_alive():
                return ProviderStopProof(pending_jobs=1, detail='worker_still_running')
            return self._proof
