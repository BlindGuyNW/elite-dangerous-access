"""Session, visit-cache, timing, and initial-focus helpers for CurrentMenuReader."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from time import monotonic_ns, perf_counter_ns

from elite_access.menu_acquisition import AcquisitionCancelled
from elite_access.native_client import NativeReadError
from elite_access.observation_context import FenceRejected
from native.current_ui_snapshot import CurrentUiSnapshot
from native.menu_watch_probe import PacketAnchorChanged
from native.registered_ui import COCKPIT_ONLY_REGISTRATION, cockpit_registration_only
from native.registered_ui_acquisition import _GuardedSession


def _default_diagnostic_monotonic_ns():
    try:
        value = monotonic_ns()
        return value if type(value) is int and 0 <= value < 1 << 63 else None
    except Exception:
        return None


class _BaseCurrentMenuSession(_GuardedSession):
    """Record the first guarded end return for this cold capture."""

    def __init__(self, session, control):
        super().__init__(session, control)
        self.cold_end_return_ns = None
        self._cold_end_pending = True
        self._read_guard = None
        self._draining_reads = False

    def _now(self):
        return _default_diagnostic_monotonic_ns()

    @contextmanager
    def interruptible_reads(self, guard):
        self._read_guard = guard
        try:
            yield
        finally:
            self._read_guard = None

    def _call(self, name, *args):
        if self._read_guard is not None and not self._draining_reads and name in (
                'read', 'module_read', 'object_fields'):
            self._read_guard()
        return super()._call(name, *args)

    @contextmanager
    def pipeline_reads(self, requests):
        if self._read_guard is not None:
            self._read_guard()
        with super().pipeline_reads(requests) as dispatched:
            # A dispatched window already has replies in flight. Read all of
            # them before asking the input gate about the next window.
            self._draining_reads = dispatched
            try:
                yield dispatched
            finally:
                self._draining_reads = False

    def end(self):
        result = super().end()
        if self._cold_end_pending:
            self._cold_end_pending = False
            self.cold_end_return_ns = self._now()
        return result

    def end_retry(self):
        return self._call('end_retry')

    def finish_rejected_capture(self, result):
        # A semantic rejection can leave a synchronized packet open.
        # Closing that packet never grants authority to its rejected bytes.
        start = result.get('packet_start')
        packet = self.packet_id
        if (result.get('complete') is not False or type(start) is not dict
                or type(packet) is not int or start.get('packet_id') != packet
                or start.get('pending') is not True or start.get('validated') is not False
                or self.connection_failed or self.closed
                or (getattr(self, 'module_greeting', None) or {}).get('packet_end_retry') is not True):
            return
        try:
            end = self.end_retry()
        except PacketAnchorChanged as error:
            outcome = {'state': 'discarded', 'packet_id': error.packet_id}
        except (AcquisitionCancelled, NativeReadError) as error:
            outcome = {'state': 'unverified', 'packet_id': packet, 'error': str(error)}
        else:
            outcome = {'state': 'ended', 'packet_id': packet, 'end': end}
        result['rejected_packet_cleanup'] = outcome


@dataclass(frozen=True)
class _HomeVisit:
    plan: object
    prepared: object
    guarded: _BaseCurrentMenuSession
    stages: dict


@dataclass(frozen=True)
class _SnapshotVisit:
    snapshot: CurrentUiSnapshot
    fence: object
    stages: dict


class _BaseFenceTiming:
    """Bounded elapsed-time diagnostics. These clocks never decide authority."""
    _GATES = ('before', 'after', 'take')
    _STAGES = frozenset(('reader_host_before', 'reader_source_before',
        'source_before', 'source_after', 'source_take', 'host_before', 'host_after', 'host_take',
        'projection_with_request_artifacts', 'projection_call', 'result_save',
        'ticket_take', 'readback_to_pair_write', 'pair_save'))

    def __init__(self):
        self.incomplete = False
        self._elapsed = {}
        self._seen = set()

    def _now(self):
        return perf_counter_ns()

    def sample(self):
        try:
            value = self._now()
            if type(value) is int and 0 <= value < 1 << 63:
                return value
        except Exception:
            pass
        self.incomplete = True
        return None

    def finish(self, stage, start):
        if type(stage) is not str or stage not in self._STAGES or stage in self._elapsed:
            self.incomplete = True
            return
        end = self.sample()
        if type(start) is not int or end is None or not 0 <= start <= end:
            self.incomplete = True
        else:
            self._elapsed[stage] = end - start

    @contextmanager
    def span(self, stage):
        if type(stage) is not str or stage not in self._STAGES or stage in self._seen:
            self.incomplete = True
            yield
            return
        self._seen.add(stage)
        start = self.sample()
        try:
            yield
        except BaseException:
            try:
                self.finish(stage, start)
            except BaseException:
                # A secondary diagnostic interruption cannot mask the real error.
                self.incomplete = True
            raise
        else:
            self.finish(stage, start)

    def gate(self, prefix, stage):
        if type(stage) is str and stage in self._GATES:
            return self.span(prefix + '_' + stage)
        self.incomplete = True
        return nullcontext()

    def to_record(self):
        return {'schema': 1, 'incomplete': self.incomplete, 'elapsed_ns': dict(self._elapsed)}


class _InitialFocusCheck:
    """One prepare's bookkeeping, never a freshness/semantic authority."""
    def __init__(self, plan, prepared, program, context, guarded):
        self._self = self
        self.refs = (plan, prepared, program, context, guarded)
        self.used = False
        self.request = self.readback = self.accepted = None
        self._accepted_pair = None

    def require(self, plan, prepared, program, context, guarded, *, original_prepared=True):
        current = (plan, prepared, program, context, guarded)
        if (self._self is not self or type(self.refs) is not tuple or len(self.refs) != 5
                or type(self.used) is not bool or any(
                    old is not new for i, (old, new) in enumerate(zip(self.refs, current))
                    if original_prepared or i != 1)):
            raise FenceRejected('initial_focus_preparation_changed')

    def choose(self, observations, plan, prepared, program, context, guarded, *, before_packet):
        self.require(plan, prepared, program, context, guarded,
                     original_prepared=self.accepted is None)
        if not self.used:
            if self.request is not None or self.readback is not None or self.accepted is not None:
                raise FenceRejected('initial_focus_already_dispatched')
            before_packet()
            self.used = True  # Consume before any native dispatch or callback.
            return True
        if self.request is None or self.readback is None:
            raise FenceRejected('initial_focus_incomplete')
        if self.accepted is not None and (type(self._accepted_pair) is not tuple
                or len(self._accepted_pair) != 2 or self._accepted_pair[0] is not self.accepted
                or self._accepted_pair[1] is not self.accepted.certificate):
            raise FenceRejected('initial_focus_acceptance_changed')
        if self.accepted is None:
            if self._accepted_pair is not None:
                raise FenceRejected('initial_focus_acceptance_changed')
            # verify() cannot see validate()'s later acceptance. On the next
            # attempt require the actual issuer's exact accepted certificate,
            # not an equal label, public record or an uncommitted readback.
            current = observations.current()
            cert = current.certificate if current is not None else None
            if (current is None or cert is None or current.content is not self.readback.content
                    or current.content is not self.refs[1].content
                    or cert.context is not observations.context or cert.source is not observations.source
                    or any(type(value) is not int for value in
                           (cert.observation_seq, cert.started_ns, cert.completed_ns))
                    or cert.observation_seq != self.request.ticket.observation_seq
                    or cert.started_ns != self.request.started_ns
                    or cert.completed_ns != self.readback.completed_ns
                    or cert.context_fingerprint != self.readback.context_fingerprint
                    or cert.binding_fingerprint != self.readback.binding_fingerprint
                    or cert.content_digest != self.readback.content_digest):
                raise FenceRejected('initial_focus_not_accepted')
            self.accepted = current
            self._accepted_pair = (current, cert)
        before_packet()
        return False

    def finish(self, request, readback, plan, prepared, program, context, guarded):
        self.require(plan, prepared, program, context, guarded)
        if not self.used or self.request is not None or readback is not request._readback:
            raise FenceRejected('initial_focus_readback_changed')
        self.request, self.readback = request, readback


def empty_capture_reason(result, *, home_no_named_focus='home_no_named_focus'):
    if result.get('state') == 'no_registered_target_root':
        if (type(result.get('candidate_count')) is int and result['candidate_count'] == 0
                and result.get('candidates') == []):
            return 'registered_target_root_absent'
    if result.get('state') == COCKPIT_ONLY_REGISTRATION:
        return COCKPIT_ONLY_REGISTRATION if cockpit_registration_only(result) else None
    if result.get('state') != 'registered_home_no_named_focus':
        return None
    candidates = result.get('candidates')
    if (type(result.get('candidate_count')) is not int or result['candidate_count'] != 1
            or type(candidates) is not list or len(candidates) != 1 or type(candidates[0]) is not dict):
        return None
    candidate = candidates[0]
    details = candidate.get('details')
    if (candidate.get('root_class') != 'MainMenuApp' or candidate.get('target_mask_and_gate_pass') is not True
            or type(details) is not dict or details.get('menu_state') != home_no_named_focus
            or details.get('named_and_content_focus_agree') is not False):
        return None
    focus = details.get('named_focus')
    if (type(focus) is not dict or focus.get('state') != 'current_focus_null'
            or 'current_focus' not in focus or focus['current_focus'] is not None
            or focus.get('all_dependencies_rechecked') is not True or type(focus.get('reference')) is not dict
            or focus['reference'].get('raw_hex') != '0000000000000000'):
        return None
    menu = details.get('menu')
    if (type(menu) is not dict or menu.get('status') != home_no_named_focus
            or menu.get('view_class') != 'components.panels::Home' or menu.get('native_end_verified') is not True
            or 'focused_candidate' not in menu or menu['focused_candidate'] is not None):
        return None
    navigation = menu.get('navigation_focus')
    flags = navigation.get('values') if type(navigation) is dict else None
    if (type(flags) is not dict or flags.get('_isFocused') is not False
            or flags.get('_isChildFocused') is not False or len(flags) != 2):
        return None
    return home_no_named_focus
