"""Bounded fresh equality fence for a completed, same-reader capture.

Only the interpretation is reused. Structural dependency bytes and original
ownership anchors are read again. A same-cold typed TextField recipe may follow
current paragraph and buffer pointers, but the ordered text and raw paragraph
multiset must match the cold values and survive immediate rereads.
Adjacent/overlapping structural ranges merge
only within one owner slot, expected owner and span. No unobserved gap is read.
For verified root method names and the selected HMenu notification slot on
the first check, reference counts must agree across fresh aliases and late
rereads. Verified Home root method names may have different positive counts
between passes, with alias agreement in each pass. The exact Home scheduler
dispatch and registry fast locks may have live readers at both samples.
The pending and slow locks and writer bits stay clear.
The plan is an in-memory capability tied to the original collector session;
there is deliberately no JSON loader or product enrollment here.

An unchanged fence proves recent endpoints within its measured interval, not
atomicity, actual object birth/death, absence of ABA, or actual input delivery.
Failed or late fences retire the plan. A verified one-read Home focus change
reports a rejection and leaves the untested plan available for full revalidation.
"""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
import math
import struct
import time

from native.as3_catalog import BUILD_ID
from native.current_menu_probe import identity_key, utc
from native.current_registered_dispatch import compile_dispatch_record, same_dispatch_record
from native.current_text_fence import CurrentTextFence, current_text_exact_ranges


def _fail(reason):
    raise ValueError('current_read_fence_' + reason)


class _SupersededHomeText(Exception):
    """Stop dependent serial text reads after a superseding input."""


def _home_focus_read(io, result):
    """An extra early comparison, never a source of focus or text authority."""
    try:
        candidate, = result['candidates']
        details = candidate['details']
        if (candidate['root_class'] != 'MainMenuApp' or candidate['target_mask_and_gate_pass'] is not True
                or details['menu_state'] != 'supported_home' or details['named_and_content_focus_agree'] is not True):
            return None
        named = details['named_focus']
        fields = details['focus_input_scope']['current_fields']
        reference, field = named['reference'], fields['_currentFocus']
        if (named['state'] != 'current_named_reference_with_display_root_membership'
                or named['all_dependencies_rechecked'] is not True
                or field['current_qname_pointer_identity_verified'] is not True
                or field['binding']['name'] != '_currentFocus' or field['binding']['storage_kind'] != 3
                or reference['binding'] != field['binding']
                or any(reference[name] != field[name] for name in ('address', 'owner_slot', 'owner', 'raw_hex'))):
            return None
        address, slot, owner = (int(field[name], 16) for name in ('address', 'owner_slot', 'owner'))
        span, offset = field['span'], field['binding']['offset_or_index']
        expected = bytes.fromhex(field['raw_hex'])
        focused = int(named['current_focus']['as3'], 16)
        if (min(address, slot, owner, focused) <= 0 or any(value & 7 for value in (address, slot, owner, focused))
                or type(span) is not int or type(offset) is not int or not 8 <= span <= 1048576
                or address != owner + offset or not 0 <= offset <= span - 8
                or len(expected) != 8 or int.from_bytes(expected, 'little') != focused):
            return None
        request = (address, 8, slot, owner, span)
        if io.saved.get(request) == expected:
            return request, expected
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    return None


def _compile_home_registry_fast_lock(io, result, requests):
    from native.ui_scheduler_registry import REGISTRY_LOCKS_REQUEST, _lock, _same_unlocked_registry_locks

    key = REGISTRY_LOCKS_REQUEST
    raw = io.modules.get(key)
    if not _same_unlocked_registry_locks(raw, raw):
        return None
    fast, slow = struct.unpack('<2I', raw)
    if result['registry'].get('locks') != {'registry_fast': _lock(fast, 'registry_fast', readers_allowed=True),
                                           'registry_slow': _lock(slow, 'registry_slow', readers_allowed=False)}:
        return None
    address = io.session.module_base + key[0]
    end = address + key[1]
    if any((start < end and address < start + size) or (slot < end and address < slot + 8)
           for start, size, slot, _, _ in io.saved):
        return None
    overlaps = tuple((start, stop) for start, stop in current_text_exact_ranges(io)
                     if start < end and address < stop)
    row = ('module', key, raw, key[1])
    if overlaps == ((address, end),) and requests.count(row) == 1:
        return row
    return None


def _merge(blocks, maximum=4096):
    """Preserve all observed bytes without widening across an unobserved gap."""
    spans = []
    for start, raw in sorted(blocks, key=lambda value: value[0]):
        if type(start) is not int or start <= 0 or type(raw) is not bytes or not raw or len(raw) > 4096:
            _fail('source_block_invalid')
        if spans and start <= spans[-1][0] + len(spans[-1][1]):
            previous, body = spans[-1]
            overlap = min(previous + len(body) - start, len(raw))
            if body[start - previous:start - previous + overlap] != raw[:overlap]:
                _fail('overlapping_source_bytes_disagree')
            spans[-1] = (previous, body + raw[overlap:])
        else:
            spans.append((start, raw))
    return tuple((start + off, body[off:off + maximum])
                 for start, body in spans for off in range(0, len(body), maximum))


@dataclass(frozen=True)
class _Heap:
    address: int
    expected: bytes
    slot: int
    owner: int
    span: int

    @property
    def request(self):
        return self.address, len(self.expected), self.slot, self.owner, self.span


@dataclass(frozen=True)
class _Object:
    address: int
    vtable_rva: int
    fields: tuple
    expected: tuple


class CurrentReadFence:
    """Internal same-session read plan; not an authentication/semantic boundary."""

    def __init__(self, io, result, *, text_refresh=None, clock=time.monotonic, utc_now=utc,
                 _local_proof=None, _group_proof=None, _receiver_generation=False,
                 _home_label_membership=False):
        session = io.session
        end = result.get('packet_end', {})
        if (result.get('kind') != 'addressless_registered_ui_research' or
                result.get('complete') is not True or result.get('build_id') != BUILD_ID or
                result.get('product_eligible') is not False or
                type(result.get('candidate_count')) is not int or result['candidate_count'] != 1 or
                end.get('validated') is not True or end.get('pending') is not False or
                session.packet_id is not None or getattr(session, 'connection_failed', False) or
                result.get('request_count') != io.count or
                identity_key(result['game']) != identity_key(session.game) or session.build_id != BUILD_ID or
                int(result.get('module_base', '0'), 0) != session.module_base):
            _fail('completed_current_capture_required')
        self.session, self.identity = session, identity_key(session.game)
        self.base, self.build = session.module_base, session.build_id
        self.clock, self.utc_now = clock, utc_now
        self.baseline_packet_id = end.get('packet_id')
        self.baseline_finished_at = result.get('finished_at')
        self.retired, self.sequence = False, 0
        self._home_focus_read = _home_focus_read(io, result)
        if text_refresh is not None and (
                type(text_refresh) is not CurrentTextFence or
                not text_refresh.matches_source(io.saved, self.baseline_packet_id,
                                                other_exact_ranges=current_text_exact_ranges(io))):
            _fail('text_refresh_cold_source_mismatch')
        self.text_refresh = text_refresh
        excluded = text_refresh.dynamic_keys if text_refresh is not None else frozenset()
        self._local_enabled = None
        if _local_proof is not None:
            from native.current_enabled_contract import _CurrentLocalEnabled, PLAIN_MENU_SCOPES
            if (type(_local_proof) is not _CurrentLocalEnabled or _local_proof.session is not session or
                    _local_proof.reads is not io or
                    type(self.baseline_packet_id) is not int or self.baseline_packet_id <= 0 or
                    self.baseline_packet_id != _local_proof.packet_id or
                    result['candidates'][0] is not _local_proof.candidate or
                    _local_proof.candidate['details']['menu_state'] not in PLAIN_MENU_SCOPES or
                    _local_proof.field_key in excluded or
                    io.saved.get(_local_proof.field_key) != _local_proof.raw):
                _fail('local_enabled_source_mismatch')
            self._local_enabled = (result, _local_proof.candidate,
                                   _local_proof.candidate['details']['menu_state'],
                                   _local_proof.focus, _local_proof.raw)
        self._group_expansion = None
        if _group_proof is not None:
            from native.current_group_expansion import _CurrentGroupExpanded, _group_boolean
            start_id = result.get('packet_start', {}).get('packet_id')
            if (type(_group_proof) is not _CurrentGroupExpanded or _group_proof.session is not session or
                    _group_proof.reads is not io or type(start_id) is not int or start_id <= 0 or
                    type(self.baseline_packet_id) is not int or start_id != self.baseline_packet_id or
                    type(_group_proof.packet_id) is not int or start_id != _group_proof.packet_id or
                    result['candidates'][0] is not _group_proof.candidate or
                    _group_proof.candidate['details']['menu_state'] != 'local_settings_focus' or
                    not _group_boolean(_group_proof.raw) or not _group_proof.heap or not _group_proof.modules or
                    io.saved.get(_group_proof.value_key) != _group_proof.raw or
                    any(key in excluded or io.saved.get(key) != raw for key, raw in _group_proof.heap) or
                    any(io.modules.get(key) != raw for key, raw in _group_proof.modules)):
                _fail('group_expansion_source_mismatch')
            self._group_expansion = (result, _group_proof.candidate, _group_proof.focus,
                                     _group_proof.row, _group_proof.raw)
        omissions = frozenset()
        if _home_label_membership is True and self._home_focus_read and _local_proof is not None and (
                text_refresh is not None and _receiver_generation is False):
            from native.current_home_input_mode import compile_home_input_mode_omissions
            omissions = compile_home_input_mode_omissions(
                io, result, text_refresh=text_refresh, local_key=_local_proof.field_key,
                focus_key=self._home_focus_read[0])
        self._home_input_mode_omissions = len(omissions)
        excluded |= omissions
        heap, objects, modules = self._compile(io, excluded=excluded)
        self._requests = (
            tuple(('module', (rva, len(raw)), raw, len(raw)) for rva, raw in modules)
            + tuple(('read', row.request, row.expected, len(row.expected)) for row in heap)
            + tuple(('object', (row.address, row.vtable_rva, row.fields),
                     dict(zip(row.fields, row.expected)), sum(map(len, row.expected))) for row in objects)
        )
        self.structural_request_count = len(self._requests)
        self.structural_byte_count = sum(row[3] for row in self._requests)
        self.request_count = self.structural_request_count + (text_refresh.request_count if text_refresh else 0)
        self.byte_count = self.structural_byte_count + (text_refresh.byte_count if text_refresh else 0)
        if not 1 <= self.request_count <= 12000 or self.byte_count > 4 * 1024 * 1024:
            _fail('compiled_plan_budget_exceeded')
        from native.current_root_name_counter_fence import (
            MAX_LATE_CHECKS, _compile_hmenu_skin_name_counters, _compile_root_name_counters,
        )
        self._name_counters = _compile_root_name_counters(io, result, self._requests, excluded=excluded)
        skin_names = _compile_hmenu_skin_name_counters(io, result, self._requests, excluded=excluded)
        self._hmenu_skin_name_counters = (skin_names if
            set(skin_names.values()).isdisjoint(self._name_counters.values()) else {})
        self._receiver_keys = ()
        self._receiver_recheck_budget = 0
        self._receiver_promoted = False
        if type(_receiver_generation) is not bool:
            _fail('receiver_generation_option_invalid')
        if _receiver_generation:
            from native.current_receiver_generation_fence import compile_receiver_generation, LATE_READS, PREFIX_SIZE
            if (self.request_count + LATE_READS <= 12000 and
                    self.byte_count + LATE_READS*PREFIX_SIZE <= 4*1024*1024):
                self._receiver_keys = compile_receiver_generation(
                    io, result, self._requests, excluded=excluded, counters=self._name_counters)
                if self._receiver_keys:
                    self._receiver_recheck_budget = LATE_READS
        self._counter_recheck_budget = min(MAX_LATE_CHECKS,
            len(self._name_counters) + len(self._hmenu_skin_name_counters),
            12000-self.request_count-self._receiver_recheck_budget,
            (4*1024*1024-self.byte_count)//40-self._receiver_recheck_budget)
        self._hmenu_dispatch_record = compile_dispatch_record(
            io, result, self._requests, scope='supported_help')
        self._training_registry_lock = None
        if any(compile_dispatch_record(io, result, self._requests, scope=scope) is not None
               for scope in ('supported_session_list', 'supported_session_action')):
            self._training_registry_lock = _compile_home_registry_fast_lock(io, result, self._requests)
        self._home_dispatch_record = None
        self._home_registry_fast_lock = None
        if (self._home_focus_read is not None and not self._receiver_keys
                and self.request_count + self._counter_recheck_budget + 2 <= 12000
                and self.byte_count + self._counter_recheck_budget * 40 + 8 + 0x4c <= 4*1024*1024):
            self._home_dispatch_record = compile_dispatch_record(io, result, self._requests, scope='supported_home')
            if (self._home_dispatch_record is not None
                    and self.request_count + self._counter_recheck_budget + 3 <= 12000
                    and self.byte_count + self._counter_recheck_budget * 40 + 16 + 0x4c <= 4*1024*1024):
                self._home_registry_fast_lock = _compile_home_registry_fast_lock(io, result, self._requests)
        self._home_membership = None
        self._home_membership_late = ()
        if (_home_label_membership is True and self._home_focus_read and self._local_enabled
                and not _receiver_generation):
            from native.current_home_label_membership import compile_home_label_membership
            membership = compile_home_label_membership(io, result, self._requests, text_refresh)
            if membership is not None:
                fixed = (membership.header_key, self._home_focus_read[0], _local_proof.field_key)
                extra = membership.key[1] + sum(key[1] for key in fixed)
                scheduler_reads = tuple(row for row in (self._home_dispatch_record, self._home_registry_fast_lock)
                                        if row is not None)
                if (self.request_count + self._counter_recheck_budget + len(fixed) + len(scheduler_reads) + 2 <= 12000
                        and self.byte_count + self._counter_recheck_budget * 40 + extra + 8
                        + sum(row[3] for row in scheduler_reads) <= 4*1024*1024):
                    self._home_membership = membership
                    self._home_membership_late = tuple((key, io.saved[key]) for key in fixed)

    def retire(self):
        """Host invalidation or failed publication revokes this plan."""
        self.retired = True
        self._local_enabled = None
        self._group_expansion = None
        self._home_membership = None
        self._home_membership_late = ()

    def _take_group_expansion_for(self, report, scope, focus, row):
        if self.retired:
            _fail('plan_retired')
        if self._group_expansion is None:
            return None
        source, candidate, expected_focus, expected_row, raw = self._group_expansion
        if (source is not report or report['candidates'][0] is not candidate or self.session.packet_id is not None or
                scope != 'local_settings_focus' or focus != expected_focus or row != expected_row):
            _fail('group_expansion_focus_mismatch')
        self._group_expansion = None
        return raw[16] == 1

    def _take_local_enabled_for(self, report, scope, focus):
        if self.retired:
            _fail('plan_retired')
        if self._local_enabled is None:
            return None
        source, candidate, expected_scope, expected_focus, raw = self._local_enabled
        if (source is not report or report['candidates'][0] is not candidate or
                self.session.packet_id is not None or expected_scope != scope or expected_focus != focus):
            _fail('local_enabled_focus_mismatch')
        self._local_enabled = None
        return raw == b'\1'

    @staticmethod
    def _compile(io, *, excluded=frozenset()):
        groups = {}
        for key, raw in io.saved.items():
            if (not isinstance(key, tuple) or len(key) != 5 or any(type(v) is not int for v in key)):
                _fail('heap_source_shape')
            address, size, slot, owner, span = key
            if (min(address, slot, owner) <= 0 or slot % 8 or
                    not 1 <= size <= 4096 or not 1 <= span <= 1048576 or
                    not owner <= address < address + size <= owner + span < 1 << 47 or
                    type(raw) is not bytes or len(raw) != size):
                _fail('heap_source_bounds')
            if key not in excluded:
                groups.setdefault((slot, owner, span), []).append((address, raw))
        heap = tuple(_Heap(address, raw, *owner) for owner, blocks in groups.items()
                     for address, raw in _merge(blocks))
        objects = []
        for (address, vt, fields), values in io.objects.items():
            if (type(address) is not int or address <= 0 or type(vt) is not int or vt < 0 or
                    not isinstance(fields, tuple) or not 1 <= len(fields) <= 64 or
                    len(set(fields)) != len(fields) or not isinstance(values, dict) or set(values) != set(fields)):
                _fail('object_source_shape')
            expected = []
            for off, size in fields:
                raw = values[off, size]
                if (type(off) is not int or type(size) is not int or not 0 <= off <= 1048576 or
                        not 1 <= size <= 4096 or off + size > 1048576 or
                        type(raw) is not bytes or len(raw) != size):
                    _fail('object_source_bounds')
                expected.append(raw)
            if sum(len(raw) for raw in expected) > 4096:
                _fail('object_source_byte_limit')
            objects.append(_Object(address, vt, fields, tuple(expected)))
        modules = []
        for (rva, size), raw in io.modules.items():
            if (type(rva) is not int or rva < 0 or type(size) is not int or
                    not 1 <= size <= 4096 or rva + size > io.session.module_size or
                    type(raw) is not bytes or len(raw) != size):
                _fail('module_source_bounds')
            # _merge requires positive starts. Module offset zero is valid.
            modules.append((rva + 1, raw))
        return heap, tuple(objects), tuple((start - 1, raw) for start, raw in _merge(modules))

    def check(self, session, *, max_seconds=.75, emit=lambda row: None, _early_home_focus=False,
              _home_input_superseded=None):
        if (type(max_seconds) not in (int, float) or not math.isfinite(max_seconds) or
                not .01 <= max_seconds <= 2):
            _fail('time_limit_invalid')
        if self.retired:
            _fail('plan_retired')
        if type(_early_home_focus) is not bool:
            _fail('early_home_focus_option_invalid')
        if _home_input_superseded is not None and not callable(_home_input_superseded):
            _fail('home_input_superseded_option_invalid')
        early_focus = self._home_focus_read if _early_home_focus and not self._receiver_keys else None
        if early_focus and (self.request_count + self._counter_recheck_budget >= 12000
                            or self.byte_count + self._counter_recheck_budget * 40 + 8 > 4 * 1024 * 1024):
            early_focus = None
        extra_requests = int(early_focus is not None)
        input_check = _home_input_superseded if early_focus else None
        dispatch_record = self._home_dispatch_record if early_focus else None
        registry_fast_lock = self._home_registry_fast_lock if early_focus else None
        training_lock = self._training_registry_lock
        training_control = None
        if training_lock is not None:
            kind, (rva, size), expected, _ = training_lock
            # Keep the writer nibble, upper four reader bits and slow word exact.
            training_control = (kind, (rva + 3, size - 3), expected[3:], size - 3)
        omitted_reader_bytes = 3 if training_control is not None else 0
        result = {'schema': 1, 'kind': 'same_reader_current_dependency_fence',
            'complete': False, 'product_eligible': False, 'atomic_snapshot': False,
            'aba_excluded': False, 'object_lifetime': 'unproven',
            'baseline_packet_id': self.baseline_packet_id,
            'baseline_finished_at': self.baseline_finished_at, 'request_count': 0,
            'expected_request_count': self.request_count + extra_requests, 'expected_bytes': self.byte_count + extra_requests * 8 - omitted_reader_bytes,
            'checked_bytes': 0, 'structural_request_count': self.structural_request_count,
            'structural_bytes': self.structural_byte_count - omitted_reader_bytes,
            'text_refresh_contract': 'same_cold_owned_utf16_tree_v2' if self.text_refresh else None}
        if self._home_input_mode_omissions:
            result['home_input_mode_diagnostic_omissions'] = self._home_input_mode_omissions
        started = self.clock()
        self.sequence += 1
        result.update(sequence=self.sequence, validation_started_at=self.utc_now(),
                      validation_started_monotonic=started)
        skin_names = self._hmenu_skin_name_counters if self.sequence == 1 else {}
        name_counters = self._name_counters | skin_names if skin_names else self._name_counters
        counter_budget = min(self._counter_recheck_budget, len(name_counters))
        current_names, late_home_names, changed_names, rechecked = {}, {}, set(), 0
        receiver_prefix = None
        receiver_seen = []
        receiver_changed = False
        receiver_rechecked = 0
        dispatch_changed = False
        registry_fast_changed = False
        home_membership = self._home_membership
        relocation = home_membership.relocation if home_membership is not None else None
        current_array_address, current_array_header = None, None
        fresh_membership = None
        membership_changed = False
        membership_rechecked = 0
        membership_late_count = 1 + len(self._home_membership_late) if home_membership else 0
        input_superseded = False
        discarded_reads = 0
        if training_control is not None:
            result['training_registry_lock_reader_contract'] = 'module_registry_fast_lock_omit_low24_v1'
        if dispatch_record is not None:
            result['home_scheduler_dispatch_reader_contract'] = 'owned_dispatch_lock_low28_v1'
        if registry_fast_lock is not None:
            from native.ui_scheduler_registry import _same_unlocked_registry_locks
            result['home_scheduler_registry_fast_reader_contract'] = 'module_registry_fast_lock_low28_v1'
        if self._receiver_keys:
            from native.current_receiver_generation_fence import transition
            result['receiver_generation_contract'] = 'owned_input_manager_queue_generation_increment_v1'
        if name_counters:
            from native.current_root_name_counter_fence import COUNTER_OFFSET, COUNTER_END, current_counter
        if self._name_counters:
            result['root_method_name_counter_contract'] = (
                'owned_home_slotinfo_method_name_refcount32_per_pass_v2'
                if self._home_focus_read is not None else 'owned_slotinfo_method_name_refcount32_v1')
            result['root_method_name_counter_owner_count'] = len(self._name_counters)
        if skin_names:
            result['hmenu_skin_name_counter_contract'] = 'owned_notification_slot_name_refcount32_v1'
            result['hmenu_skin_name_counter_owner_count'] = len(skin_names)

        def deadline():
            now = self.clock()
            if not math.isfinite(now) or not 0 <= now - started < max_seconds:
                _fail('validation_deadline')

        def superseded():
            nonlocal input_superseded
            if input_check is not None and not input_superseded:
                input_superseded = input_check()
                if type(input_superseded) is not bool:
                    _fail('home_input_superseded_result_invalid')
            return input_superseded

        def finish_superseded(end=None):
            # A cancelled fence confers no content authority. The only reuse
            # allowed is the existing plan on this exact, clean wire session.
            count = result['request_count']
            deadline()
            if end is None:
                if session.packet_id != packet or session.command_id != packet + count:
                    _fail('home_input_superseded_commands_unverified')
                end = session.end()
                deadline()
            ids = (
                ('packet_id', packet), ('commands', count),
                ('first_command_id', packet + 1 if count else 0),
                ('last_command_id', packet + count if count else 0),
                ('command_id', packet + count + 1),
                ('pid', self.identity[0]),
            )
            if (session.packet_id is not None or type(session.command_id) is not int
                    or session.command_id != packet + count + 1
                    or getattr(session, 'closed', False) or getattr(session, 'connection_failed', False)
                    or any(type(end.get(key)) is not int or end[key] != expected for key, expected in ids)
                    or str(end.get('creation_filetime')) != str(self.identity[1]) or end.get('build_id') != self.build
                    or end.get('pending') is not False or end.get('validated') is not True
                    or end.get('mapping_validation') != 'packet_observed_pages_initial_ranges_and_end_v3'
                    or end.get('anchor_validation') != 'per_request_and_end'
                    or end.get('identity_and_file_verified_at_end') is not True
                    or end.get('atomic_snapshot') is not False or end.get('aba_excluded') is not False):
                _fail('home_input_superseded_end_unverified')
            return {**result, 'superseded_home_packet_end': end,
                    'superseded_home_discarded_reads': discarded_reads,
                    'elapsed_seconds': self.clock() - started, 'plan_retired': False,
                    'error': {'type': 'ValueError', 'message': 'current_read_fence_home_input_superseded'}}

        def discard(event):
            nonlocal discarded_reads
            discarded_reads += 1
            emit({**event, 'event': 'completed', 'superseded_discarded': True})

        def wire_args(kind, args):
            if kind == 'read' and relocation is not None and current_array_address is not None:
                return relocation.rewrite(args, current_array_address)
            return args

        def request(kind, args, expected, size, *, counter_recheck=False, receiver_recheck=False,
                    scheduler_recheck=False, membership_recheck=False, dispatched=False):
            nonlocal receiver_prefix, receiver_changed, dispatch_changed, registry_fast_changed
            nonlocal fresh_membership, membership_changed, current_array_address, current_array_header
            deadline()
            if not dispatched and superseded():
                return False
            result['request_count'] += 1
            actual_args = wire_args(kind, args)
            event = {'kind': kind, 'request': list(actual_args), 'event': 'attempt',
                     'command_id_expected': session.command_id + 1}
            if counter_recheck:
                event['phase'] = ('hmenu_skin_name_counter_recheck' if args in skin_names
                                  else 'root_method_name_counter_recheck')
            elif receiver_recheck:
                event['phase'] = 'receiver_generation_late_recheck'
            elif scheduler_recheck:
                event['phase'] = ('home_scheduler_dispatch_reader_late_recheck' if kind == 'read'
                                  else 'home_scheduler_registry_fast_reader_late_recheck')
            elif membership_recheck:
                event['phase'] = 'home_label_membership_late_recheck'
            emit(event)
            value = read[kind](*actual_args)
            deadline()
            if superseded():
                discard(event)
                return dispatched
            late_home_name = (counter_recheck and self._home_focus_read is not None
                              and args in self._name_counters)
            node = (name_counters.get(args) if kind == 'read' and size == 40
                    and (not counter_recheck or late_home_name) else None)
            if node is not None:
                count = current_counter(value)
                if (count is None or value[:COUNTER_OFFSET] != expected[:COUNTER_OFFSET] or
                        value[COUNTER_END:] != expected[COUNTER_END:]):
                    _fail('dependency_bytes_changed')
                observed_names = late_home_names if late_home_name else current_names
                if observed_names.setdefault(node, count) != count:
                    _fail('root_method_name_counter_alias_disagrees')
                if not counter_recheck and value != expected:
                    changed_names.add(node)
            elif kind == 'read' and args in self._receiver_keys and not receiver_recheck:
                if not transition(expected,value):
                    _fail('dependency_bytes_changed')
                if receiver_prefix is not None and receiver_prefix != value:
                    _fail('receiver_generation_alias_disagrees')
                receiver_prefix = value
                receiver_seen.append(args)
                receiver_changed = value != expected
                if self._receiver_promoted and not receiver_changed:
                    _fail('receiver_generation_reverted')
            elif dispatch_record is not None and kind == 'read' and args == dispatch_record[1]:
                if value != expected:
                    if not same_dispatch_record(expected, value):
                        _fail('dependency_bytes_changed')
                    dispatch_changed = True
            elif registry_fast_lock is not None and kind == 'module' and args == registry_fast_lock[1]:
                if value != expected:
                    if not _same_unlocked_registry_locks(expected, value):
                        _fail('dependency_bytes_changed')
                    registry_fast_changed = True
            elif (kind == 'read' and relocation is not None and args == home_membership.header_key
                    and not membership_recheck):
                current_array_address = relocation.address(expected, value)
                if current_array_address is None:
                    _fail('home_label_array_header_changed')
                current_array_header = value
            elif (kind == 'read' and home_membership is not None and args == home_membership.key
                    and not membership_recheck):
                if not home_membership.matches(expected, value):
                    _fail('home_label_membership_changed')
                fresh_membership = value
                membership_changed = value != expected
            elif value != expected:
                _fail('dependency_bytes_changed')
            result['checked_bytes'] += size
            emit({**event, 'event': 'completed'})
            return True

        def current_text_read(*args):
            # Dynamic requests are serial because each current body address
            # comes from the immediately preceding, owner-checked header.
            deadline()
            if superseded():
                raise _SupersededHomeText
            if (relocation is not None and current_array_header is not None
                    and relocation.text_overlap(args, current_array_address)):
                _fail('home_label_array_text_overlap')
            result['request_count'] += 1
            event = {'kind': 'read', 'request': list(args), 'event': 'attempt',
                     'phase': 'current_text_refresh',
                     'command_id_expected': session.command_id + 1}
            emit(event)
            value = session.read(*args)
            deadline()
            if superseded():
                discard(event)
                raise _SupersededHomeText
            emit({**event, 'event': 'completed'})
            return value

        try:
            if (session is not self.session or identity_key(session.game) != self.identity or
                    session.build_id != self.build or session.module_base != self.base or
                    session.packet_id is not None or getattr(session, 'connection_failed', False) or
                    getattr(session, 'closed', False)):
                _fail('reader_or_process_context_changed')
            deadline()
            if self._receiver_keys and max_seconds > .75:
                _fail('receiver_generation_deadline_exceeded')
            reserved = (self.request_count + counter_budget + self._receiver_recheck_budget + extra_requests
                        + int(dispatch_record is not None) + int(registry_fast_lock is not None)
                        + membership_late_count)
            native_ms = math.ceil(max_seconds * 1000)
            result['packet_start'] = session.begin(reserved, native_ms)
            if (self._receiver_keys or dispatch_record is not None or home_membership is not None
                    or input_check is not None or self._home_input_mode_omissions or training_control is not None):
                start = result['packet_start']
                packet = session.packet_id
                if (type(packet) is not int or packet <= self.baseline_packet_id or
                        type(start.get('packet_id')) is not int or start['packet_id'] != packet or
                        type(start.get('max_commands')) is not int or start['max_commands'] != reserved or
                        type(start.get('max_elapsed_ms')) is not int or start['max_elapsed_ms'] != native_ms or
                        start.get('mapping_validation') != 'packet_observed_pages_ranges_end_pending_v3' or
                        start.get('pending') is not True or start.get('validated') is not False):
                    if training_control is not None:
                        _fail('training_registry_lock_native_start_unverified')
                    if self._home_input_mode_omissions:
                        _fail('home_input_mode_native_start_unverified')
                    _fail('receiver_generation_native_start_unverified' if self._receiver_keys else
                          'home_membership_native_start_unverified' if home_membership is not None else
                          'home_input_superseded_native_start_unverified' if input_check is not None else
                          'home_scheduler_dispatch_native_start_unverified')
            if superseded():
                return finish_superseded()
            if early_focus:
                args, expected = early_focus
                event = {'kind': 'read', 'phase': 'home_focus_entry_check', 'request': list(args),
                         'event': 'attempt', 'command_id_expected': session.command_id + 1}
                deadline()
                result['request_count'] += 1
                emit(event)
                observed = session.read(*args)
                deadline()
                if type(observed) is not bytes or len(observed) != len(expected):
                    _fail('home_focus_entry_read_unverified')
                if superseded():
                    discard(event)
                    return finish_superseded()
                emit({**event, 'event': 'completed'})
                if observed != expected:
                    # Only one serial request was sent. Finish the wire packet
                    # with its normal owner/mapping checks before rediscovering.
                    # Its bytes and end never complete a focus certificate.
                    end = session.end()
                    deadline()
                    if superseded():
                        return finish_superseded(end)
                    if end.get('validated') is not True or end.get('pending') is not False or session.packet_id is not None:
                        _fail('home_focus_entry_end_unvalidated')
                    return {**result, 'rejected_focus_packet_end': end, 'home_focus_value': observed.hex(),
                            'elapsed_seconds': self.clock() - started, 'plan_retired': False,
                            'error': {'type': 'ValueError', 'message': 'current_read_fence_home_focus_changed'}}
                result['checked_bytes'] += len(expected)
            read = {'module': session.module_read, 'read': session.read, 'object': session.object_fields}
            pipeline = getattr(session, 'pipeline_reads', None)
            window = session.max_pipeline_reads if pipeline is not None else 1
            offset = 0
            while offset < self.structural_request_count:
                deadline()
                if superseded():
                    return finish_superseded()
                stop = min(offset + window, self.structural_request_count)
                if relocation is not None:
                    for barrier in relocation.barriers:
                        if offset <= barrier < stop:
                            # The owned header determines the array address.
                            # Its membership is checked before issuing aliases.
                            stop = barrier + 1
                group = self._requests[offset:stop]
                if training_control is not None and training_lock in group:
                    group = tuple(training_control if row == training_lock else row for row in group)
                offset = stop
                with (pipeline(tuple((kind, wire_args(kind, args)) for kind, args, _, _ in group))
                      if pipeline is not None else nullcontext(False)) as dispatched:
                    if dispatched:
                        emit({'event': 'dispatched', 'kind': 'pipeline',
                              'first_command_id_expected': session.command_id + 1, 'request_count': len(group)})
                    for row in group:
                        # Already-issued commands still pass through the full
                        # native decoder. Semantic comparison is abandoned.
                        if not request(*row, dispatched=dispatched):
                            break
            if superseded():
                return finish_superseded()
            refreshed_texts = ()
            if self.text_refresh is not None:
                try:
                    refreshed_texts = self.text_refresh.verify(current_text_read)
                except _SupersededHomeText:
                    return finish_superseded()
                result['checked_bytes'] += self.text_refresh.byte_count
            if changed_names:
                checks = [(kind, args, expected, size) for kind, args, expected, size in self._requests
                          if kind == 'read' and name_counters.get(args) in changed_names]
                if len(checks) > counter_budget:
                    _fail('root_method_name_counter_recheck_budget')
                for kind, args, expected, size in reversed(checks):
                    current = (expected[:COUNTER_OFFSET] +
                               struct.pack('<I', current_names[name_counters[args]]) +
                               expected[COUNTER_END:])
                    if not request(kind, args, current, size, counter_recheck=True):
                        return finish_superseded()
                    rechecked += 1
            if self._receiver_keys:
                if (len(receiver_seen) != len(self._receiver_keys) or
                        set(receiver_seen) != set(self._receiver_keys) or receiver_prefix is None):
                    _fail('receiver_generation_alias_incomplete')
                if receiver_changed:
                    for args in reversed(receiver_seen):
                        if not request('read', args, receiver_prefix, 40, receiver_recheck=True):
                            return finish_superseded()
                        receiver_rechecked += 1
            for changed, row in ((dispatch_changed, dispatch_record), (registry_fast_changed, registry_fast_lock)):
                if changed:
                    if not request(*row, scheduler_recheck=True):
                        return finish_superseded()
                    result['expected_request_count'] += 1
                    result['expected_bytes'] += row[3]
            if home_membership is not None:
                if fresh_membership is None:
                    _fail('home_label_membership_missing')
                checks = ((home_membership.key, fresh_membership), *self._home_membership_late)
                for args, expected in checks:
                    if relocation is not None and args == home_membership.header_key:
                        if current_array_header is None:
                            _fail('home_label_array_header_missing')
                        expected = current_array_header
                    if not request('read', args, expected, len(expected), membership_recheck=True):
                        return finish_superseded()
                    membership_rechecked += 1
                    result['expected_bytes'] += len(expected)
                result['expected_request_count'] += membership_rechecked
            result['expected_request_count'] += rechecked + receiver_rechecked
            result['expected_bytes'] += (rechecked + receiver_rechecked)*40
            if (result['request_count'] != result['expected_request_count'] or
                    result['checked_bytes'] != result['expected_bytes']):
                _fail('completed_read_budget_disagrees')
            deadline()
            if superseded():
                return finish_superseded()
            end = session.end()
            deadline()
            if superseded():
                return finish_superseded(end)
            if end.get('validated') is not True or end.get('pending') is not False or session.packet_id is not None:
                _fail('native_end_unvalidated')
            scheduler_changed = dispatch_changed or registry_fast_changed
            if (self._receiver_keys or scheduler_changed or home_membership is not None
                    or self._home_input_mode_omissions or training_control is not None):
                count = result['request_count']
                if (any(type(end.get(key)) is not int or end[key] != value for key,value in (
                        ('packet_id',packet),('commands',count),('first_command_id',packet+1),
                        ('last_command_id',packet+count),('command_id',packet+count+1))) or
                        end.get('mapping_validation') != 'packet_observed_pages_initial_ranges_and_end_v3' or
                        end.get('anchor_validation') != 'per_request_and_end' or
                        end.get('identity_and_file_verified_at_end') is not True):
                    if training_control is not None:
                        _fail('training_registry_lock_native_end_unverified')
                    if self._home_input_mode_omissions:
                        _fail('home_input_mode_native_end_unverified')
                    _fail('receiver_generation_native_end_unverified' if self._receiver_keys else
                          'home_membership_native_end_unverified' if home_membership is not None else
                          'home_scheduler_dispatch_native_end_unverified')
            membership_relocated = relocation is not None and current_array_address != home_membership.key[0]
            structural_drift = receiver_changed or scheduler_changed or membership_changed or membership_relocated
            non_counter_bytes_equal = not (structural_drift or self._home_input_mode_omissions or omitted_reader_bytes)
            structural_bytes_equal = non_counter_bytes_equal and not changed_names
            result.update(complete=True, packet_end=end,
                          all_original_dependency_bytes_equal=structural_bytes_equal and all(
                              text['original_tree_bytes_equal'] for text in refreshed_texts),
                          all_structural_dependency_bytes_equal=structural_bytes_equal,
                          all_current_text_values_equal=True,
                          all_current_text_reread_bytes_equal=True,
                          all_current_text_raw_multisets_equal=True,
                          refreshed_texts=refreshed_texts,
                          validation_completed_at=self.utc_now(), validation_completed_monotonic=self.clock())
            if name_counters:
                result['all_non_counter_structural_bytes_equal'] = non_counter_bytes_equal
            if home_membership is not None:
                result.update(home_label_membership_verified=True, home_label_siblings_changed=membership_changed,
                              home_label_membership_rechecks=membership_rechecked,
                              home_label_array_relocated=membership_relocated)
            if dispatch_record is not None:
                result['home_scheduler_dispatch_reader_rechecked'] = dispatch_changed
            if registry_fast_lock is not None:
                result['home_scheduler_registry_fast_reader_rechecked'] = registry_fast_changed
            skin_changed = changed_names.intersection(skin_names.values())
            skin_rechecked = sum(node in skin_changed for node in skin_names.values())
            if self._name_counters:
                result.update(root_method_name_counter_changed_nodes=len(changed_names) - len(skin_changed),
                              root_method_name_counter_rechecked_owners=rechecked - skin_rechecked)
            if skin_names:
                result.update(hmenu_skin_name_counter_changed_nodes=len(skin_changed),
                              hmenu_skin_name_counter_rechecked_owners=skin_rechecked)
            if self._receiver_keys:
                result.update(receiver_generation_changed=receiver_changed,
                              receiver_generation_rechecked_owners=receiver_rechecked,
                              all_non_receiver_generation_structural_bytes_equal=not changed_names)
            deadline()
            if receiver_changed:
                self._receiver_promoted = True
        except Exception as error:
            self.retire()
            result.update(complete=False, error={'type': type(error).__name__, 'message': str(error)})
            for key in ('all_original_dependency_bytes_equal', 'all_structural_dependency_bytes_equal',
                        'all_non_counter_structural_bytes_equal', 'root_method_name_counter_changed_nodes',
                        'root_method_name_counter_rechecked_owners', 'hmenu_skin_name_counter_changed_nodes',
                        'hmenu_skin_name_counter_rechecked_owners', 'receiver_generation_changed',
                        'receiver_generation_rechecked_owners', 'all_non_receiver_generation_structural_bytes_equal',
                        'home_scheduler_dispatch_reader_rechecked', 'home_scheduler_registry_fast_reader_rechecked',
                        'home_label_membership_verified', 'home_label_siblings_changed', 'home_label_membership_rechecks',
                        'home_label_array_relocated',
                        'all_current_text_values_equal', 'all_current_text_reread_bytes_equal',
                        'all_current_text_raw_multisets_equal', 'refreshed_texts',
                        'validation_completed_at', 'validation_completed_monotonic'):
                result.pop(key, None)
        result['elapsed_seconds'] = self.clock() - started
        result['plan_retired'] = self.retired
        return result
