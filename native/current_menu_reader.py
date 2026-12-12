"""Worker-owned current-menu preparation and same-reader fresh validation.

The host supplies reviewed source pins and its original retained game proof.
There is no CLI, saved observation loader, address argument, input or debugger.
Raw diagnostic eligibility remains false. Only a host-bound FenceRequest may
receive newly validated content, without inventing object lifetime or enabled
state. Closing the owned read-only collector never closes the game.
"""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from dataclasses import replace
import json
import os
import re
from time import monotonic_ns, perf_counter_ns
import uuid

from elite_access.menu_acquisition import AcquisitionCancelled, AcquisitionError
from elite_access.native_client import NativeReadError
from elite_access.observation_context import FenceRejected, ObservationContext
from native import current_home_read
from native.current_menu_content import SUPPORTED
from native.current_menu_session import (
    _BaseCurrentMenuSession,
    _BaseFenceTiming,
    _HomeVisit,
    _InitialFocusCheck,
    _SnapshotVisit,
    empty_capture_reason,
)
from native.current_ui_snapshot import CurrentUiSnapshot
from native.menu_watch_probe import PacketAnchorChanged
from native.registered_ui import COCKPIT_ONLY_REGISTRATION
from native.registered_ui_acquisition import (
    RegisteredUiAcquisitionBackend, required_source_paths,
)


ENTRYPOINTS = ('native.current_menu_reader', 'native.current_menu_content',
               'elite_access.observation_context', 'elite_access.current_menu_provider',
               'elite_access.runtime', 'elite_access.speech_output',
               'native.current_focus_projection_cold', 'native.current_literal_projection')


def current_source_paths(project, *, check=lambda: None):
    return required_source_paths(project, check=check, entrypoints=ENTRYPOINTS)


def _diagnostic_monotonic_ns():
    try:
        value = monotonic_ns()
        return value if type(value) is int and 0 <= value < 1 << 63 else None
    except Exception:
        return None


class _CurrentMenuSession(_BaseCurrentMenuSession):
    def _now(self):
        return _diagnostic_monotonic_ns()


class _FenceTiming(_BaseFenceTiming):
    def _now(self):
        return perf_counter_ns()


class CurrentMenuReader(RegisteredUiAcquisitionBackend):
    # This read result carries no focused control or reusable read plan.
    HOME_NO_NAMED_FOCUS = 'home_no_named_focus'
    """Every method that touches a collector runs on one retained worker."""

    def __init__(self, project, pins, *, read_timeout=1, menu_local_enabled=False, menu_group_expansion=False,
                 menu_options_focus_refresh=False, receiver_home_generation_fence=False, ui_snapshot=False,
                 fast_artifacts=False):
        if type(fast_artifacts) is not bool:
            raise ValueError('current_menu_fast_artifacts_option_invalid')
        if type(ui_snapshot) is not bool:
            raise ValueError('current_menu_snapshot_option_invalid')
        if type(receiver_home_generation_fence) is not bool:
            raise ValueError('current_menu_receiver_generation_option_invalid')
        if type(menu_options_focus_refresh) is not bool or menu_options_focus_refresh and menu_local_enabled is not True:
            raise ValueError('current_menu_options_focus_refresh_option_invalid')
        if type(menu_group_expansion) is not bool:
            raise ValueError('current_menu_group_expansion_option_invalid')
        if type(menu_local_enabled) is not bool:
            raise ValueError('current_menu_local_enabled_option_invalid')
        super().__init__(project, pins, read_timeout=read_timeout)
        self._fast_artifacts = fast_artifacts
        self._menu_local_enabled = menu_local_enabled
        self._menu_group_expansion = menu_group_expansion
        self._menu_options_focus_refresh = menu_options_focus_refresh
        self._receiver_home_generation_fence = receiver_home_generation_fence
        self._ui_snapshot_enabled = ui_snapshot
        self._ui_snapshot = None
        self._ui_snapshot_reentry = False
        self._snapshot_visits = {}
        self._last_snapshot_scope = None
        self._settings_snapshot_misses = set()
        self._local_enabled_pair = self._group_expansion_pair = None
        self.context = None
        self.prepared = self.plan = self.guarded = None
        self._projection_program = None
        self._initial_focus = None
        self.output = None
        self.capture_sequence = self.fence_sequence = 0
        self.observations = None
        self._reviewed_source_paths = None
        self.last_failure = None
        self.empty_reason = None
        self._cold_stage_timing = {}
        self._home_visits = {}
        self._home_read_program = None
        self._short_home_shadow = os.environ.get('ELITE_ACCESS_SHORT_HOME_SHADOW') == '1'
        self._short_home_epoch = None
        self._hmenu_read_program = None
        self._focus_cue_reader = None
        self._enroll_home_rows = True
        self._begin_final_recheck = None
        self._final_recheck = None
        self.last_verify_stage_timing = None

    def bind_observation_context(self, observations):
        """One fixed issuer for this worker/reader; resume creates both anew."""
        self._owner()
        if type(observations) is not ObservationContext or self.observations is not None:
            raise AcquisitionError('current_menu_observation_issuer_already_bound_or_invalid')
        self.observations = observations

    def bind_final_recheck(self, begin):
        self._owner()
        if self.observations is None or self._begin_final_recheck is not None or not callable(begin):
            raise AcquisitionError('current_menu_final_recheck_binding_invalid')
        if self._menu_local_enabled and not self._receiver_home_generation_fence:
            self._begin_final_recheck = begin

    @property
    def final_recheck_ticket(self):
        return self._final_recheck[0] if self._final_recheck is not None else None

    @property
    def input_aware_snapshot(self):
        return self._ui_snapshot is not None

    @property
    def focus_cue_ready(self):
        return (self.prepared is not None and self.plan is not None and not self.plan.retired
                and self._focus_cue_reader is not None
                and (self._home_read_program is not None or self._hmenu_read_program is not None)
                and self.session is not None and self.session.packet_id is None
                and not self.session.connection_failed and not self.session.closed)

    def sample_focus_cue(self, control, *, host_check):
        """Check the current named focus word without producing a fence or message."""
        self._owner()
        if not self.focus_cue_ready:
            return None
        host_check()
        control.check()
        self.guarded._control = control
        program = self._home_read_program or self._hmenu_read_program
        try:
            cue = self._focus_cue_reader(program, self.guarded)
        except (AcquisitionCancelled, NativeReadError, ValueError):
            if self.session.packet_id is not None or self.session.connection_failed or self.session.closed:
                # prepare() closes the original collector before opening any
                # new one. A failed cue cannot keep its plan in circulation.
                self._clear_prepared()
            raise
        host_check()
        control.check()
        return cue, self.output.name, self._cold_stage_timing['capture_sequence']

    def _source_paths(self, control):
        control.check()
        if self._reviewed_source_paths is None:
            self._reviewed_source_paths = current_source_paths(self.project, check=control.check)
        # The import closure is fixed for this reader. The inherited pin gate
        # still freshly hashes EVERY file on EVERY check. Changed source bytes
        # cannot use this cache to authorize a different import graph.
        return self._reviewed_source_paths

    def _new_session(self, context, path, control):
        session = super()._new_session(context, path, control)
        session.max_pipeline_reads = 128
        session.max_pipeline_bytes = 12288
        return session

    def _clear_prepared(self):
        initial = self._initial_focus
        self._initial_focus = None
        retired = [self._projection_program, self.plan]
        if type(initial) is _InitialFocusCheck and type(initial.refs) is tuple and len(initial.refs) == 5:
            retired.extend((initial.refs[2], initial.refs[0]))
        self._projection_program = None
        self._home_read_program = None
        self._hmenu_read_program = None
        self._final_recheck = None
        if self._ui_snapshot is not None:
            self._last_snapshot_scope = self._ui_snapshot.scope
        self._ui_snapshot = None
        self._ui_snapshot_reentry = False
        self.prepared = self.plan = None
        self.empty_reason = None
        self._cold_stage_timing = {}
        self.last_verify_stage_timing = None
        self._local_enabled_pair = self._group_expansion_pair = None
        seen, first_error = set(), None
        for value in retired:
            if (value is not None and id(value) not in seen
                    and not any(visit.fence is value for visit in self._snapshot_visits.values())):
                seen.add(id(value))
                try:
                    value.retire()
                except BaseException as error:
                    if first_error is None:
                        first_error = error
        if first_error is not None:
            raise first_error

    def _take_snapshot_visit(self):
        # The saved scope is a candidate only. verify() must independently
        # prove the current registry, root, focus and new native packet end.
        for scope in reversed(tuple(self._snapshot_visits)):
            if scope == self._last_snapshot_scope:
                continue
            visit = self._snapshot_visits.pop(scope)
            if visit.fence.retired or visit.snapshot.session._session is not self.session:
                visit.fence.retire()
                continue
            self.guarded = visit.snapshot.session
            self.prepared, self.plan = visit.snapshot.baseline, visit.fence
            self._ui_snapshot, self._ui_snapshot_reentry = visit.snapshot, True
            self._cold_stage_timing = visit.stages.copy()
            if scope == 'supported_home':
                self._home_read_program = visit.snapshot.program
                self._local_enabled_pair = (self.plan, self.prepared, self.guarded)
            elif scope == 'supported_help':
                self._hmenu_read_program = visit.snapshot.program
            return self.prepared
        return None

    def _remember_snapshot_visit(self):
        snapshot = self._ui_snapshot
        if snapshot is None or snapshot.scope not in ('supported_home', 'supported_help'):
            return
        previous = self._snapshot_visits.pop(snapshot.scope, None)
        if previous is not None and previous.fence is not self.plan:
            previous.fence.retire()
        self._snapshot_visits[snapshot.scope] = _SnapshotVisit(
            snapshot, self.plan, self._cold_stage_timing.copy())

    def _clear_snapshot_visits(self):
        visits, self._snapshot_visits = self._snapshot_visits, {}
        for visit in visits.values():
            if visit.fence is not self.plan:
                visit.fence.retire()
        self._last_snapshot_scope = None

    def _clear_home_visits(self):
        for visit in self._home_visits.values():
            visit.plan.retire()
        self._home_visits.clear()

    def _switch_home_visit(self, result):
        # The one-read rejection is only an index. The selected plan must
        # subsequently pass its complete readback with the original owners.
        if 'rejected_focus_packet_end' not in result:
            return False
        address_key, old = self.plan._home_focus_read
        target = (address_key, bytes.fromhex(result['home_focus_value']))
        next_visit = self._home_visits.pop(target, None)
        replaced = self._home_visits.pop((address_key, old), None)
        if replaced is not None:
            replaced.plan.retire()
        if len(self._home_visits) >= 6:
            oldest = next(iter(self._home_visits))
            self._home_visits.pop(oldest).plan.retire()
        self._home_visits[(address_key, old)] = _HomeVisit(
            self.plan, self.prepared, self.guarded, self._cold_stage_timing)
        self.plan = self.prepared = self._local_enabled_pair = None
        if next_visit is None:
            return False
        if next_visit.guarded._session is not self.session:
            next_visit.plan.retire()
            return False
        self.plan, self.prepared, self.guarded = next_visit.plan, next_visit.prepared, next_visit.guarded
        self._cold_stage_timing = next_visit.stages
        if self.prepared.content.local_enabled is not None:
            self._local_enabled_pair = (self.plan, self.prepared, self.guarded)
        return True

    def _check_plain(self, prefix, control, prepared):
        from native.current_read_fence import CurrentReadFence
        with self._events(prefix + '-requests.jsonl', control) as emit:
            if prepared.scope == 'supported_home' and type(self.plan) is CurrentReadFence:
                def input_superseded():
                    try:
                        control.check_before_packet()
                    except FenceRejected as error:
                        if error.code == 'input_changed_before_packet':
                            return True
                        raise
                    return False

                with self.guarded._buffer_pending_raw_log():
                    return self.plan.check(self.guarded, max_seconds=.75, emit=emit, _early_home_focus=True,
                                           _home_input_superseded=input_superseded)
            return self.plan.check(self.guarded, max_seconds=.75, emit=emit)

    @contextmanager
    def _events(self, name, control):
        if getattr(self, '_fast_artifacts', False):
            yield lambda _item: control.check()
            return
        encode = json.JSONEncoder(ensure_ascii=False, allow_nan=False).encode
        with (self.output / name).open('x', encoding='utf-8') as stream:
            def emit(item):
                control.check()
                stream.write(encode(item) + '\n')
                # Bounded text buffering; close flushes before accepting any result.
                # Abrupt process exit can lose recent diagnostic rows.
                control.check()
            yield emit

    def _new_output(self, context):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', context.session_id):
            raise AcquisitionError('current_menu_session_id_invalid')
        self.output = (self.project / 'runtime/current-menu' / context.session_id /
                       str(context.generation) / uuid.uuid4().hex)
        self.output.mkdir(parents=True, exist_ok=False)

    def _options_projection_active(self, prepared):
        if not self._menu_options_focus_refresh or prepared.scope != 'supported_options':
            return False
        from native.current_literal_projection import _LiteralSelectedProjectionProgram
        from native.current_options_local_enabled import _OptionsLocalSource
        program = self._projection_program
        return (type(program) is _LiteralSelectedProjectionProgram and
                type(program._options_local) is _OptionsLocalSource and
                program._options_local.descriptor is program._descriptor and
                program._recipe._fence is self.plan and program._recipe._io.session is self.guarded and
                program._context is self.context)

    def _require_local_enabled_pair(self, prepared):
        pair = self._local_enabled_pair
        if pair is not None or prepared.content.local_enabled is not None:
            if (not self._menu_local_enabled or type(prepared.content.local_enabled) is not bool or
                    pair is None or pair[0] is not self.plan or
                    pair[1] is not prepared or pair[1] is not self.prepared or
                    pair[2] is not self.guarded or self.plan.retired or
                    self._projection_program is not None and not self._options_projection_active(prepared)):
                raise FenceRejected('current_menu_local_enabled_pair_disagrees')

    def _require_group_expansion_pair(self, prepared):
        pair = self._group_expansion_pair
        group = prepared.scope == 'local_settings_focus' and prepared.content.role == 'group'
        if pair is not None or group and prepared.expanded is not None:
            if (not self._menu_group_expansion or not group or type(prepared.expanded) is not bool or
                    pair is None or pair[0] is not self.plan or pair[1] is not prepared or
                    pair[1] is not self.prepared or pair[2] is not self.guarded or self.plan.retired or
                    self._projection_program is not None):
                raise FenceRejected('current_state_unverified')

    def _save(self, name, value):
        with (self.output / name).open('x', encoding='utf-8') as stream:
            stream.write(json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n')

    @classmethod
    def _empty_capture_reason(cls, result):
        return empty_capture_reason(result, home_no_named_focus=cls.HOME_NO_NAMED_FOCUS)

    def prepare(self, context, control, *, host_check):
        """Discover anew. No certificate is issued by expensive preparation."""
        self._owner()
        self._clear_prepared()
        if (self.observations is None or self.observations.context.build_id != context.build_id or
                self.observations.context.session_id != context.session_id):
            raise AcquisitionError('current_menu_observation_context_unbound_or_different')
        if self.context is not None and self.context is not context:
            raise AcquisitionError('current_menu_context_changed_requires_new_reader')
        self.context = context
        host_check()
        before = self._verify_pins(control)
        if context.build_id != self.pins.build_id:
            raise AcquisitionError('current_menu_build_mismatch')
        # A failed packet can only be disposed by its original worker. The
        # subsequent collector starts with no old address or cached bytes.
        if self.session is not None and (self.session.packet_id is not None or
                self.session.connection_failed or self.session.closed):
            proof = self.close()
            if not proof.complete:
                raise AcquisitionError('current_menu_previous_reader_cleanup_pending')
        if self.session is None:
            self._new_output(context)
            self.session = self._new_session(context, self.output, control)
            self.session.__enter__()
            if self.session.digest != before['collector_sha256']:
                raise AcquisitionError('current_menu_opened_collector_pin_mismatch')
        elif self._ui_snapshot_enabled:
            candidate = self._take_snapshot_visit()
            if candidate is not None:
                control.check_before_packet()
                return candidate
        self.guarded = _CurrentMenuSession(self.session, control)
        module = self._load_module('native.registered_ui_probe')
        content = self._load_module('native.current_menu_content')
        if module.BUILD_ID != context.build_id:
            raise AcquisitionError('current_menu_probe_build_mismatch')
        self.capture_sequence += 1
        prefix = f'capture-{self.capture_sequence:06d}'
        plans = []
        staged = []
        recheck_ticket = recheck_scope = None
        home_program = hmenu_program = settings_program = None
        cold_stages = {'clock': 'worker_monotonic_ns', 'reader_artifact_id': self.output.name,
                       'capture_sequence': self.capture_sequence}
        try:
            remaining = min(20.0, control.deadline - control.clock())
            control.check()
            if remaining < 1:
                raise AcquisitionError('current_menu_prepare_budget_exhausted')
            def cold_sink(io, result, fence):
                nonlocal home_program, hmenu_program, settings_program
                control.check_before_packet()
                if io.session is not self.guarded:
                    raise AcquisitionError('current_menu_cold_session_changed')
                options = {'_local_fence': fence} if self._menu_local_enabled or self._menu_group_expansion else {}
                def prepare_current():
                    return content.prepare_current_menu(result, context=context,
                        expected_module_base=self.session.module_base, **options)
                candidates = result.get('candidates', ())
                options_candidate = (self._menu_options_focus_refresh and len(candidates) == 1 and
                    candidates[0].get('details', {}).get('menu_state') == 'supported_options')
                if options_candidate and self._begin_final_recheck is not None:
                    from native.current_hmenu_read import compile_hmenu_options
                    hmenu_program = compile_hmenu_options(io, result, fence, context)
                    if hmenu_program is not None:
                        candidate = prepare_current()
                        if candidate != hmenu_program.baseline:
                            raise AcquisitionError('current_menu_options_retained_proof_disagrees')
                        hmenu_program = replace(hmenu_program, baseline=candidate)
                        staged.append((candidate, None))
                        return
                candidate = None if options_candidate else prepare_current()
                if candidate is not None:
                    if candidate.scope == 'supported_home' and self._begin_final_recheck is not None:
                        home_program = current_home_read.compile_home_read(io, result, fence, candidate, context)
                        if home_program is not None:
                            candidate = home_program.baseline
                    if candidate.scope == 'supported_help' and self._begin_final_recheck is not None:
                        from native import current_hmenu_read
                        hmenu_program = current_hmenu_read.compile_hmenu_read(io, result, fence, candidate, context)
                    if (self._ui_snapshot_enabled
                            and candidate.scope in ('local_settings_focus', 'local_settings_choice_list')
                            and candidate.scope not in self._settings_snapshot_misses):
                        from native.current_settings_snapshot import compile_settings_snapshot
                        settings_program = compile_settings_snapshot(io, result, fence, candidate, context)
                    if candidate.scope != 'supported_help' or hmenu_program is not None:
                        staged.append((candidate, None))
                        return
                integrated_module = self._load_module('native.current_focus_children_recipe')
                runtime_module = self._load_module('native.current_focus_runtime_dependencies')
                literal_module = self._load_module('native.current_focus_literal_metadata')
                cold_module = self._load_module('native.current_focus_projection_cold')
                projection_module = self._load_module('native.current_literal_projection')
                if options_candidate:
                    local_module = self._load_module('native.current_options_local_enabled')
                    unsupported = (integrated_module.FocusChildrenUnsupported, runtime_module.RuntimeDependenciesUnsupported,
                        literal_module.LiteralMetadataUnsupported, cold_module.ProjectionColdUnsupported,
                        local_module.OptionsLocalUnsupported)
                else:
                    unsupported = ()
                try:
                    integrated = integrated_module._compile_focus_children(io, result, fence=fence, context=context)
                    runtime = runtime_module.compile_runtime_dependencies(integrated, result, context)
                    literal = literal_module.compile_literal_metadata(runtime, result, context)
                    descriptor = cold_module.compile_projection_cold(integrated, result, context=context)
                    program = projection_module.compile_literal_selected_projection(descriptor, literal, result, context=context)
                except unsupported:
                    # This is a cold compile decision. No fresh request has
                    # been attempted and the original fence is still required.
                    program = None
                if options_candidate:
                    candidate = prepare_current()
                staged.append((candidate, program))
                control.check()
            def timed_cold_sink(io, result, fence):
                cold_sink(io, result, fence)
                cold_stages['cold_compile_return_ns'] = _diagnostic_monotonic_ns()

            def start_final_recheck(scope):
                nonlocal recheck_ticket, recheck_scope
                if scope in SUPPORTED:
                    if recheck_ticket is not None:
                        raise AcquisitionError('current_menu_final_recheck_repeated')
                    recheck_scope = scope
                    recheck_ticket = self._begin_final_recheck()

            options = {'_current_home_no_named_focus': True,
                       '_current_checkpoint': control.check_before_packet}
            if self._ui_snapshot_enabled:
                options['_current_ui_snapshot'] = True
            if self._menu_local_enabled:
                options['_current_local_enabled'] = True
            if self._menu_group_expansion:
                options['_current_group_expansion'] = True
            if self._receiver_home_generation_fence:
                options['_receiver_home_generation'] = True
            else:
                options['_current_receiver_type_fields_only'] = True
                options['_current_focus_type_fields_only'] = True
            if self._begin_final_recheck is not None:
                options['_start_current_menu_final_recheck'] = start_final_recheck
                if self._enroll_home_rows:
                    options['_current_home_row_enrollment'] = True
            with self._events(prefix + '-requests.jsonl', control) as emit, \
                    self.guarded._buffer_pending_raw_log():
                control.check_before_packet()
                result = module.probe_registered_ui(self.guarded,
                    game={'pid': context.pid, 'creation': context.creation, 'path': context.executable},
                    session_id=context.session_id, details=True, focus_input_scope=True,
                    _current_home_focused_text=True, _current_session_focused_text=True,
                    limits=module.Limits(max_requests=12000, max_seconds=remaining),
                    read_fence_sink=plans.append, _current_projection_cold_sink=timed_cold_sink, emit=emit, **options)
                self.guarded.finish_rejected_capture(result)
            cold_stages['cold_native_end_return_ns'] = self.guarded.cold_end_return_ns
            raw_stages = cold_stages
            if recheck_ticket is not None:
                start_key = ('home_final_recheck_started_ns' if recheck_scope == 'supported_home'
                             else 'menu_final_recheck_started_ns')
                raw_stages = {**cold_stages, start_key: recheck_ticket.verification_started_ns}
            self._save(prefix + '-raw.json', {**result, 'stage_timing': raw_stages})
            control.check_before_packet()
            empty_reason = self._empty_capture_reason(result)
            if result.get('complete') is True and empty_reason is not None and not plans and not staged:
                start, end = result.get('packet_start'), result.get('packet_end')
                if type(start) is not dict or type(end) is not dict:
                    raise AcquisitionError('current_menu_empty_capture_end_unverified')
                packet = start.get('packet_id')
                if (type(packet) is not int or packet <= 0 or type(end.get('packet_id')) is not int or
                        end['packet_id'] != packet or start.get('pending') is not True or
                        start.get('validated') is not False or end.get('validated') is not True or
                        end.get('pending') is not False or end.get('identity_and_file_verified_at_end') is not True or
                        end.get('mapping_validation') != 'packet_observed_pages_initial_ranges_and_end_v3' or
                        self.session.packet_id is not None or self.session.connection_failed or self.session.closed):
                    raise AcquisitionError('current_menu_empty_capture_end_unverified')
                if empty_reason in (self.HOME_NO_NAMED_FOCUS, COCKPIT_ONLY_REGISTRATION):
                    count = result.get('request_count')
                    if (type(count) is not int or count < 1 or type(end.get('commands')) is not int
                            or end['commands'] != count or type(start.get('command_id')) is not int
                            or start['command_id'] != packet or type(end.get('command_id')) is not int
                            or end['command_id'] != packet + count + 1
                            or type(end.get('first_command_id')) is not int or end['first_command_id'] != packet + 1
                            or type(end.get('last_command_id')) is not int or end['last_command_id'] != packet + count):
                        if empty_reason == self.HOME_NO_NAMED_FOCUS:
                            raise AcquisitionError('current_menu_no_focus_capture_end_unverified')
                        raise AcquisitionError('current_menu_empty_capture_end_unverified')
                if self._verify_pins(control) != before:
                    raise AcquisitionError('current_menu_source_changed')
                host_check()
                control.check()
                self._clear_home_visits()
                self.empty_reason = empty_reason
                return None
            if result.get('complete') is not True or len(plans) != 1 or len(staged) != 1:
                if result.get('home_row_enrollment_attempted') is True and result.get('complete') is not True:
                    # Make the next discovery admissible even if an optional
                    # renderer's class or label was not available at load.
                    self._enroll_home_rows = False
                raise AcquisitionError('current_menu_complete_unique_capture_required')
            prepared, program = staged[0]
            self._enroll_home_rows = True
            after = self._verify_pins(control)
            if before != after:
                raise AcquisitionError('current_menu_source_changed')
            host_check()
            control.check()
            if prepared.scope == 'supported_help' and program is None and hmenu_program is None:
                raise AcquisitionError('current_menu_help_projection_required')
            if prepared.scope != 'supported_home':
                self._clear_home_visits()
            self.plan, self.prepared, self._projection_program = plans[0], prepared, program
            self._home_read_program = home_program
            self._hmenu_read_program = hmenu_program
            if self._focus_cue_reader is None and (home_program is not None or hmenu_program is not None):
                from native.current_focus_cue import read_focus_cue
                self._focus_cue_reader = read_focus_cue
            if self._ui_snapshot_enabled:
                if home_program is not None:
                    self._ui_snapshot = CurrentUiSnapshot(
                        self.guarded, prepared.scope, home_program, current_home_read.read_current_home)
                elif hmenu_program is not None and prepared.scope == 'supported_help':
                    from native import current_hmenu_read
                    self._ui_snapshot = CurrentUiSnapshot(
                        self.guarded, prepared.scope, hmenu_program, current_hmenu_read.read_current_hmenu)
                elif settings_program is not None:
                    from native.current_settings_snapshot import read_current_settings_snapshot
                    self._ui_snapshot = CurrentUiSnapshot(
                        self.guarded, prepared.scope, settings_program, read_current_settings_snapshot)
            if prepared.content.local_enabled is not None:
                self._local_enabled_pair = (self.plan, prepared, self.guarded)
                self._require_local_enabled_pair(prepared)
            if (prepared.scope == 'local_settings_focus' and prepared.content.role == 'group' and
                    prepared.expanded is not None):
                self._group_expansion_pair = (self.plan, prepared, self.guarded)
                self._require_group_expansion_pair(prepared)
            self._initial_focus = (_InitialFocusCheck(self.plan, prepared, program, context, self.guarded)
                                   if program is not None else None)
            self._cold_stage_timing = {**cold_stages, 'prepare_return_ns': _diagnostic_monotonic_ns()}
            self._remember_snapshot_visit()
            if recheck_ticket is not None and prepared.scope == recheck_scope:
                self._final_recheck = (recheck_ticket, self.plan, prepared, self.guarded, result['packet_end'])
            return prepared
        except BaseException:
            for _, program in staged:
                if program is not None:
                    program.retire()
            for plan in plans:
                plan.retire()
            self._clear_prepared()
            raise

    def _verify_final_recheck(self, request, control, prepared, final_recheck, verify_entry_ns, stages, state):
        # The cold packet already repeated the structural reads and verified fresh text and owners.
        _, plan, content, guarded, packet_end = final_recheck
        start, end = request.started_ns, stages['cold_native_end_return_ns']
        if (plan is not self.plan or plan.retired or content is not prepared or guarded is not self.guarded
                or prepared.scope not in SUPPORTED or self.session.packet_id is not None
                or self.session.connection_failed or self.session.closed
                or type(end) is not int or type(verify_entry_ns) is not int
                or not start <= end <= verify_entry_ns
                or packet_end['packet_id'] != plan.baseline_packet_id or packet_end['pending'] is not False
                or packet_end['validated'] is not True or packet_end['identity_and_file_verified_at_end'] is not True):
            raise FenceRejected('dependency_changed')
        state['phase'] = 'before_packet'
        control.check_before_packet()
        if self._initial_focus is not None and not self._initial_focus.choose(
                self.observations, self.plan, prepared, self._projection_program, self.context,
                self.guarded, before_packet=control.check_before_packet):
            raise FenceRejected('initial_focus_already_dispatched')
        state['phase'] = 'artifact_write'
        self.fence_sequence += 1
        state['prefix'] = prefix = f'fence-{self.fence_sequence:06d}'
        readback = request.complete(prepared.content, context_fingerprint=prepared.context_fingerprint,
                                    binding_fingerprint=prepared.binding_fingerprint)
        route = ('home_cold_final_recheck' if prepared.scope == 'supported_home' else 'menu_cold_final_recheck')
        stages.update(verify_entry_ns=start, verification_route=route,
                      fence_sequence=self.fence_sequence, observation_seq=request.ticket.observation_seq,
                      readback_completed_ns=readback.completed_ns)
        self._save(prefix + '-result.json', {'kind': 'current_' + route, 'complete': True,
            'baseline_packet_id': plan.baseline_packet_id, 'packet_end': packet_end, 'stage_timing': stages})
        control.check()
        if self._initial_focus is not None:
            self._initial_focus.finish(request, readback, self.plan, prepared,
                self._projection_program, self.context, self.guarded)
        self.last_failure = None
        self.last_verify_stage_timing = stages
        return readback

    def _verify_pins_hot(self, control):
        # Hot-path verify uses stat-backed verification within the TTL window
        # when the default backend implementation is in use; mocked _verify_pins
        # in tests stays compatible via single-argument fallback.
        try:
            return self._verify_pins(control, allow_stat_fast=True)
        except TypeError:
            return self._verify_pins(control)

    def _verify_snapshot_or_program(self, request, control, host_check, prepared, before, stages, state):
        snapshot = self._ui_snapshot
        program = self._home_read_program or self._hmenu_read_program
        prefix = state['prefix']
        if program is None:
            from native.current_settings_snapshot import RESULT_KIND
            result_kind = RESULT_KIND
        elif self._home_read_program is not None:
            read_current = current_home_read.read_current_home
            result_kind = 'verified_current_home_roster'
        else:
            from native import current_hmenu_read
            read_current = current_hmenu_read.read_current_hmenu
            result_kind = 'verified_current_hmenu_roster'

        def guard():
            control.check_before_packet()
            request.check()

        def refresh(emit):
            if snapshot is not None:
                return snapshot.read(self.guarded, guard=guard, emit=emit)
            options = {'context': self.context} if program is self._hmenu_read_program else {}
            with self.guarded.interruptible_reads(guard):
                return read_current(program, self.guarded, guard=guard, emit=emit, **options)

        shadow = None
        input_epoch = getattr(control, 'input_epoch', None)
        if (self._short_home_shadow and type(input_epoch) is int and input_epoch != self._short_home_epoch
                and program is self._home_read_program and program is not None and snapshot is None):
            self._short_home_epoch = input_epoch
            started = perf_counter_ns()
            try:
                with self._events(prefix + '-short-requests.jsonl', control) as emit:
                    with self.guarded._buffer_pending_raw_log():
                        shadow = current_home_read.read_short_home_candidate(
                            program, self.guarded, guard=guard, emit=emit)
                        shadow.update(input_epoch=input_epoch, started_perf_ns=started,
                                      ready_perf_ns=perf_counter_ns())
            except FenceRejected as error:
                if error.code == 'input_changed_before_packet':
                    state['phase'] = 'before_packet'
                raise
            except (ValueError, NativeReadError) as error:
                self._save(prefix + '-short-result.json', {'input_epoch': input_epoch,
                           'error': str(error), 'product_eligible': False})

        try:
            with self._events(prefix + '-requests.jsonl', control) as emit, self.guarded._buffer_pending_raw_log():
                try:
                    current, result = refresh(emit)
                except PacketAnchorChanged as error:
                    # A discarded packet never contributes a result.
                    # The next attempt gets fresh owners and a new End.
                    emit({'event': 'packet_discarded', 'packet_id': error.packet_id,
                          'reason': str(error)})
                    guard()
                    current, result = refresh(emit)
                    result['retried_after_anchor_change'] = True
        except FenceRejected as error:
            if error.code in ('home_input_superseded', 'hmenu_input_superseded'):
                state['phase'] = error.code
            elif error.code == 'input_changed_before_packet':
                state['phase'] = 'before_packet'
            raise
        except ValueError as error:
            self._save(prefix + '-result.json', {'kind': result_kind, 'complete': False,
                'baseline_packet_id': self.plan.baseline_packet_id, 'error': str(error), 'stage_timing': stages})
            if program is None:
                # A changed settings fence falls back for this scope
                # for the rest of the reader's game session.
                self._settings_snapshot_misses.add(snapshot.scope)
                raise FenceRejected('dependency_changed') from error
            if self._ui_snapshot_reentry:
                raise FenceRejected('dependency_changed') from error
            if self.session.packet_id is not None or self.session.connection_failed or self.session.closed:
                raise
            # Fall back to the existing fully checked path. Its
            # original binding is valid only for its original row.
            self._home_read_program = None
            self._hmenu_read_program = None
            if snapshot is not None:
                self._last_snapshot_scope = snapshot.scope
            self._ui_snapshot = None
            self.prepared = prepared = program.baseline
            self._local_enabled_pair = ((self.plan, prepared, self.guarded)
                                        if prepared.content.local_enabled is not None else None)
            self._require_local_enabled_pair(prepared)
            self.fence_sequence += 1
            state['prefix'] = f'fence-{self.fence_sequence:06d}'
            stages['fence_sequence'] = self.fence_sequence
            return None, prepared

        retained_options = program is not None and program.baseline.scope == 'supported_options'
        if (retained_options and (current.scope != 'supported_options'
                or type(current.content.local_enabled) is not bool)):
            raise FenceRejected('current_menu_local_enabled_pair_disagrees')
        if snapshot is not None:
            result.update(ui_snapshot=True, ui_snapshot_reentry=self._ui_snapshot_reentry)
        readback = request.complete(current.content,
            context_fingerprint=current.context_fingerprint,
            binding_fingerprint=current.binding_fingerprint)
        stages['readback_completed_ns'] = readback.completed_ns
        state['phase'] = 'pins_after'
        if self._verify_pins_hot(control) != before:
            raise FenceRejected('source_changed')
        state['phase'] = 'host_after'
        host_check()
        state['phase'] = 'before_packet'
        control.check_before_packet()
        state['phase'] = 'artifact_write'
        if shadow is not None:
            self._save(prefix + '-short-result.json', {**shadow, 'product_eligible': False,
                'matched': shadow['label'] == current.content.label and
                shadow['binding_fingerprint'] == current.binding_fingerprint,
                'full_request_count': result['request_count'], 'full_label': current.content.label,
                'full_packet_end': result['packet_end']})
        self._save(prefix + '-result.json', {**result, 'stage_timing': stages,
            'context_fingerprint': readback.context_fingerprint,
            'binding_fingerprint': readback.binding_fingerprint,
            'content_digest': readback.content_digest, 'observation_seq': request.ticket.observation_seq})
        control.check()
        self._ui_snapshot_reentry = False
        self.prepared = current
        self._local_enabled_pair = (self.plan, current, self.guarded) if retained_options else None
        self.last_failure = None
        self.last_verify_stage_timing = stages
        return readback, current

    def _verify_projection(self, request, control, host_check, prepared, before, stages, timing, state):
        state['fast_timing'] = timing
        prefix = state['prefix']
        projection = self._load_module('native.current_literal_projection')
        def source_gate(stage):
            with timing.gate('source', stage):
                return self._verify_pins(control) == before
        def host_gate(stage):
            with timing.gate('host', stage):
                host_check()
                return True
        def stop():
            control.check()
            return False
        callback_pairs = []
        readback_mark = None
        def on_prepared(value, binding):
            nonlocal readback_mark
            if callback_pairs:
                raise FenceRejected('projection_callback_repeated')
            readback = request.complete(value.content,
                context_fingerprint=value.context_fingerprint,
                binding_fingerprint=value.binding_fingerprint)
            stages['readback_completed_ns'] = readback.completed_ns
            callback_pairs.append((value, binding, readback))
            readback_mark = timing.sample()
            return readback
        with timing.span('projection_with_request_artifacts'):
            with self._events(prefix + '-requests.jsonl', control) as emit, \
                    self.guarded._buffer_pending_raw_log():
                with timing.span('projection_call'):
                    ticket = projection.refresh_literal_selected_projection(
                        self._projection_program, self.guarded, self.context,
                        source_gate=source_gate, host_gate=host_gate, stop=stop,
                        on_prepared=on_prepared, request=request, emit=emit, clock=control.clock)
        state['phase'] = 'artifact_write'
        with timing.span('result_save'):
            self._save(prefix + '-result.json', ticket.to_record())
        control.check()
        state['phase'] = 'take'
        with timing.span('ticket_take'):
            pair = ticket.take()
        if (len(callback_pairs) != 1 or pair.prepared is not callback_pairs[0][0]
                or pair.binding is not callback_pairs[0][1] or pair.readback is not callback_pairs[0][2]
                or pair.readback is not request._readback or pair.readback.content is not pair.prepared.content):
            raise FenceRejected('projection_pair_disagrees')
        packet = pair.binding.named.current.packet_id
        if type(packet) is not int or packet < 1:
            raise FenceRejected('projection_pair_disagrees')
        state['phase'] = 'pair_artifact'
        timing.finish('readback_to_pair_write', readback_mark)
        pair_record = {
            'kind': 'current_menu_projection_pair_diagnostic',
            'native_packet_id': packet,
            'context_epoch': request.ticket.context_epoch,
            'observation_seq': request.ticket.observation_seq,
            'context_fingerprint': pair.readback.context_fingerprint,
            'binding_fingerprint': pair.readback.binding_fingerprint,
            'content_digest': pair.readback.content_digest,
            'completed_ns': pair.readback.completed_ns,
            'authority': False,
            'timing': timing.to_record(),
            'stage_timing': stages,
        }
        with timing.span('pair_save'):
            self._save(prefix + '-pair.json', pair_record)
        control.check()
        if prepared.scope == 'supported_options':
            if (not self._options_projection_active(prepared) or pair.prepared.scope != prepared.scope or
                    type(pair.prepared.content.local_enabled) is not bool or
                    pair.binding._local_enabled is not pair.prepared.content.local_enabled):
                raise FenceRejected('current_menu_local_enabled_pair_disagrees')
            self._local_enabled_pair = (self.plan, pair.prepared, self.guarded)
        self.prepared = pair.prepared
        self._require_local_enabled_pair(pair.prepared)
        self.last_failure = None
        self.last_verify_stage_timing = stages
        return pair.readback

    def _record_verify_failure(self, error, state, stages):
        self.last_failure = {'phase': state['phase'], 'type': type(error).__name__, 'message': str(error)}
        try:
            self._clear_prepared()
        except BaseException as cleanup_error:
            self.last_failure['cleanup_error'] = {
                'type': type(cleanup_error).__name__, 'message': str(cleanup_error)}
        try:
            record = getattr(error, 'record', None)
        except BaseException as artifact_error:
            record = None
            self.last_failure['artifact_error'] = {
                'type': type(artifact_error).__name__, 'message': str(artifact_error)}
        prefix, fast_timing = state['prefix'], state['fast_timing']
        if prefix is not None and type(record) is dict:
            try:
                self._save(prefix + '-failure.json', record)
            except BaseException as artifact_error:
                self.last_failure['artifact_error'] = {
                    'type': type(artifact_error).__name__, 'message': str(artifact_error)}
        if prefix is not None:
            try:
                self._save(prefix + '-rejection.json', {
                    'kind': 'current_menu_rejection_diagnostic',
                    'authority': False, 'failure': self.last_failure,
                    'stage_timing': stages,
                    **({'timing': fast_timing.to_record()} if fast_timing is not None else {}),
                })
            except BaseException as artifact_error:
                self.last_failure['rejection_artifact_error'] = {
                    'type': type(artifact_error).__name__, 'message': str(artifact_error)}

    def verify(self, request, control, *, host_check):
        """Fresh critical reads then host/source gates; completes this request."""
        verify_entry_ns = _diagnostic_monotonic_ns()
        self._owner()
        self.last_verify_stage_timing = None
        stages = {**self._cold_stage_timing, 'verify_entry_ns': verify_entry_ns}
        state = {'phase': 'request_identity', 'prefix': None, 'fast_timing': None}
        timing = _FenceTiming() if self._projection_program is not None else None
        span = timing.span if timing is not None else lambda _stage: nullcontext()
        try:
            if self.observations is None or not self.observations.request_is_current(request):
                raise FenceRejected('context_changed')
            request.check()
            if self.plan is None or self.prepared is None or self.guarded is None:
                raise FenceRejected('current_state_unverified')
            prepared = self.prepared
            if self._home_read_program is None or prepared is self._home_read_program.baseline:
                self._require_local_enabled_pair(prepared)
            self._require_group_expansion_pair(prepared)
            state['phase'] = 'host_before'
            with span('reader_host_before'):
                host_check()
            final_recheck, self._final_recheck = self._final_recheck, None
            if final_recheck is not None and final_recheck[0] is request.ticket:
                return self._verify_final_recheck(
                    request, control, prepared, final_recheck, verify_entry_ns, stages, state)
            if control.before_packet is not None and self._projection_program is None:
                # A request stamped in the same clock tick as the last key
                # has to retry. Check this before hashing the source files.
                state['phase'] = 'before_packet'
                control.check_before_packet()
            state['phase'] = 'pins_before'
            with span('reader_source_before'):
                before = self._verify_pins_hot(control)
            request.check()
            self.guarded._control = control
            self.fence_sequence += 1
            state['prefix'] = f'fence-{self.fence_sequence:06d}'
            stages.update(fence_sequence=self.fence_sequence, observation_seq=request.ticket.observation_seq)
            state['phase'] = 'fresh_dependency_reads'
            if self._ui_snapshot is not None or self._home_read_program is not None or self._hmenu_read_program is not None:
                readback, prepared = self._verify_snapshot_or_program(
                    request, control, host_check, prepared, before, stages, state)
                if readback is not None:
                    return readback
            initial_plain = False
            if self._projection_program is not None:
                if type(self._initial_focus) is not _InitialFocusCheck:
                    raise FenceRejected('initial_focus_state_missing')
                # Record any accepted first check before input revokes its
                # lease. Cancel an obsolete request before consuming a check
                # or sending a projection packet.
                state['phase'] = 'before_packet'
                initial_plain = self._initial_focus.choose(self.observations, self.plan, self.prepared,
                    self._projection_program, self.context, self.guarded, before_packet=control.check_before_packet)
                state['phase'] = 'fresh_dependency_reads'
            elif self._initial_focus is not None:
                raise FenceRejected('initial_focus_program_missing')
            if self._projection_program is not None and not initial_plain:
                return self._verify_projection(
                    request, control, host_check, prepared, before, stages, timing, state)
            if not initial_plain:
                state['phase'] = 'before_packet'
                control.check_before_packet()
            state['phase'] = 'fresh_dependency_reads'
            prefix = state['prefix']
            result = self._check_plain(prefix, control, prepared)
            if 'rejected_focus_packet_end' in result and self._switch_home_visit(result):
                self._save(prefix + '-result.json', {**result, 'stage_timing': stages})
                prepared = self.prepared
                self.guarded._control = control
                self._require_local_enabled_pair(prepared)
                self.fence_sequence += 1
                state['prefix'] = prefix = f'fence-{self.fence_sequence:06d}'
                stages = {**self._cold_stage_timing, 'verify_entry_ns': verify_entry_ns,
                          'fence_sequence': self.fence_sequence, 'observation_seq': request.ticket.observation_seq}
                request.check()
                state['phase'] = 'before_packet'
                control.check_before_packet()
                state['phase'] = 'fresh_dependency_reads'
                result = self._check_plain(prefix, control, prepared)
                result['home_plan_reused'] = result.get('complete') is True
            if 'superseded_home_packet_end' in result:
                end = result['superseded_home_packet_end']
                if (result.get('complete') is not False or result.get('plan_retired') is not False
                        or end.get('validated') is not True or end.get('pending') is not False
                        or end.get('identity_and_file_verified_at_end') is not True
                        or self.plan.retired or self.session.packet_id is not None
                        or self.session.connection_failed or self.session.closed):
                    raise FenceRejected('native_end_failed')
                self._save(prefix + '-result.json', {**result, 'stage_timing': stages})
                state['phase'] = 'home_input_superseded'
                raise FenceRejected('home_input_superseded')
            if result.get('complete') is not True:
                self._save(prefix + '-result.json', {**result, 'stage_timing': stages})
                raise FenceRejected('dependency_changed')
            # Freeze freshness immediately after the actual critical reads.
            # Later host/source checks and disk writes consume this TTL. Any
            # later failure prevents this readback from being committed.
            self._require_local_enabled_pair(prepared)
            self._require_group_expansion_pair(prepared)
            readback = request.complete(prepared.content,
                context_fingerprint=prepared.context_fingerprint,
                binding_fingerprint=prepared.binding_fingerprint)
            stages['readback_completed_ns'] = readback.completed_ns
            state['phase'] = 'pins_after'
            after = self._verify_pins_hot(control)
            if before != after:
                raise FenceRejected('source_changed')
            state['phase'] = 'host_after'
            host_check()
            control.check()
            state['phase'] = 'artifact_write'
            self._save(prefix + '-result.json', {**result, 'stage_timing': stages})
            control.check()
            self._require_local_enabled_pair(prepared)
            self._require_group_expansion_pair(prepared)
            if initial_plain:
                self._initial_focus.finish(request, readback, self.plan, self.prepared,
                    self._projection_program, self.context, self.guarded)
            self.last_failure = None
            self.last_verify_stage_timing = stages
            return readback
        except BaseException as error:
            if isinstance(error, FenceRejected) and (state['phase'], error.code) in (
                    ('before_packet', 'input_changed_before_packet'),
                    ('home_input_superseded', 'home_input_superseded'),
                    ('hmenu_input_superseded', 'hmenu_input_superseded')):
                raise
            self._record_verify_failure(error, state, stages)
            raise

    def close(self):
        self._owner()
        try:
            self._clear_snapshot_visits()
            self._clear_prepared()
            self._clear_home_visits()
        finally:
            # Local retirement must not skip the original worker's collector
            # cleanup. An incomplete proof retains that session for retry.
            proof = super().close()
            if proof.complete:
                self.guarded = None
        return proof
