"""Invented memory only: complete ownership/byte checks survive compaction."""
import copy
from dataclasses import replace
from pathlib import Path
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from native.current_read_fence import CurrentReadFence, _merge
from native.as3_catalog import BUILD_ID
from native.module_watch import ModuleWatchSession
from native.current_text_fence import compile_current_text_fence, current_text_exact_ranges
from native import test_current_text_fence as text_fixtures


class Session:
    def __init__(self):
        self.game = {'pid': 100, 'creation': 1234, 'path': 'C:/invented/game.exe'}
        self.build_id, self.module_base, self.module_size = BUILD_ID, 0x100000, 0x20000
        self.packet_id, self.command_id, self.closed, self.connection_failed = None, 20, False, False
        self.heap = {(0x30000, 8, 0x40000, 0x30000, 16): b'abcdefgh',
                     (0x30008, 8, 0x40000, 0x30000, 16): b'ijklmnop',
                     (0x30000, 4, 0x40008, 0x30000, 16): b'abcd'}
        self.modules = {(0, 8): b'module01', (8, 8): b'module02'}
        self.objects = {(0x50000, 0x6000, ((0, 8), (16, 1))): {(0, 8): b'object01', (16, 1): b'\1'}}
        self.calls, self.after_read = [], lambda: None
        self.bad_end = False

    def begin(self, count, ms):
        self.command_id += 1; self.packet_id = self.command_id
        self.calls.append(('begin', count, ms))
        return {'packet_id': self.packet_id, 'pending': True, 'validated': False}

    def read(self, address, size, slot, owner, span):
        self.command_id += 1; self.calls.append(('read', address, size, slot, owner, span))
        data = {}
        for (start, length, s, o, n), raw in self.heap.items():
            if (s, o, n) == (slot, owner, span):
                data.update({start + i: byte for i, byte in enumerate(raw)})
        result = bytes(data[address + i] for i in range(size))
        self.after_read(); return result

    def module_read(self, rva, size):
        self.command_id += 1; self.calls.append(('module', rva, size))
        data = {start + i: byte for (start, _), raw in self.modules.items() for i, byte in enumerate(raw)}
        return bytes(data[rva + i] for i in range(size))

    def object_fields(self, address, vt, fields):
        self.command_id += 1; self.calls.append(('object', address, vt, fields))
        return self.objects[address, vt, fields]

    def end(self):
        self.command_id += 1; packet, self.packet_id = self.packet_id, None
        self.calls.append(('end',))
        return {'packet_id': packet, 'validated': not self.bad_end, 'pending': False}


def make():
    session = Session()
    io = SimpleNamespace(session=session, count=10, saved=copy.deepcopy(session.heap),
                         modules=copy.deepcopy(session.modules), objects=copy.deepcopy(session.objects))
    result = {'kind': 'addressless_registered_ui_research', 'complete': True, 'build_id': BUILD_ID,
        'product_eligible': False, 'candidate_count': 1, 'request_count': 10, 'game': dict(session.game),
        'module_base': hex(session.module_base), 'packet_end': {'packet_id': 1, 'validated': True, 'pending': False},
        'finished_at': '2026-11-04T00:00:00Z'}
    return session, io, result


def make_home():
    session, io, result = make()
    slot = (0x30008, 8, 0x40000, 0x30000, 16)
    current_focus = 0x50000
    raw = struct.pack('<Q', current_focus)
    io.saved[slot] = session.heap[slot] = raw
    binding = {'name': '_currentFocus', 'storage_kind': 3, 'offset_or_index': 8}
    reference = {'address': hex(slot[0]), 'owner_slot': hex(slot[2]), 'owner': hex(slot[3]),
                 'raw_hex': raw.hex(), 'binding': binding}
    field = {**reference, 'span': slot[4], 'current_qname_pointer_identity_verified': True}
    details = {'menu_state': 'supported_home', 'named_and_content_focus_agree': True,
        'named_focus': {'state': 'current_named_reference_with_display_root_membership',
                        'all_dependencies_rechecked': True,
                        'reference': reference, 'current_focus': {'as3': hex(current_focus)}},
        'focus_input_scope': {'current_fields': {'_currentFocus': field}}}
    result['candidates'] = [{'root_class': 'MainMenuApp', 'target_mask_and_gate_pass': True, 'details': details}]
    return session, io, result, slot


def make_pipeline():
    original, io, result = make()
    session = ModuleWatchSession(Path(__file__), original.game, BUILD_ID, output=None)
    session.module_base, session.module_size = original.module_base, original.module_size
    session.child = Mock()
    session.child.poll.return_value = None
    io.session = session
    identity = {'pid': 100, 'creation_filetime': '1234', 'build_id': BUILD_ID, 'packet_id': 1}
    pending = {**identity, 'pending': True, 'validated': False,
               'mapping_validation': 'packet_observed_pages_ranges_end_pending_v3'}
    module = {'kind': 'native_pending_module_sample', 'payload': {**pending, 'command_id': 2,
        'module_base': hex(session.module_base), 'module_size': session.module_size,
        'rva': '0x0', 'address': hex(session.module_base), 'size': 16,
        'bytes_hex': b'module01module02'.hex(), 'double_read_equal': True,
        'owner_anchor_checked': False, 'main_image_mapping_verified': True,
        'atomic_snapshot': False, 'product_eligible': False, 'aba_excluded': False,
        'object_lifetime': 'unproven'}}
    heap = {'kind': 'native_pending_sample', 'payload': {**pending, 'command_id': 3,
        'address': '0x30000', 'size': 16, 'bytes_hex': b'abcdefghijklmnop'.hex(),
        'double_read_equal': True, 'owner_address': '0x40000', 'expected_owner': '0x30000',
        'owner_anchor_checked': True}}
    second_heap = {'kind': heap['kind'], 'payload': {**heap['payload'], 'command_id': 4,
        'size': 4, 'bytes_hex': b'abcd'.hex(), 'owner_address': '0x40008'}}
    obj = {'kind': 'native_pending_object_snapshot', 'payload': {**pending, 'command_id': 5,
        'object_address': '0x50000', 'vtable_rva': '0x6000', 'vtable_checked_per_field': True,
        'atomic_snapshot': False, 'owner_proven': False,
        'fields': [{'offset': hex(off), 'size': size, 'stable': True,
                    'first_hex': raw.hex(), 'second_hex': raw.hex()}
                   for (off, size), raw in next(iter(io.objects.values())).items()]}}
    started = {'kind': 'native_packet_started', 'payload': {**pending, 'command_id': 1,
        'max_commands': 4, 'max_elapsed_ms': 750}}
    end = {'kind': 'native_packet_finished', 'payload': {**identity, 'command_id': 6,
        'validated': True, 'pending': False, 'commands': 4, 'first_command_id': 2,
        'last_command_id': 5, 'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3',
        'anchor_validation': 'per_request_and_end', 'identity_and_file_verified_at_end': True,
        'atomic_snapshot': False, 'aba_excluded': False}}
    return session, io, result, [started, module, heap, second_heap, obj, end]


class FenceTests(unittest.TestCase):
    def test_home_focus_change_ends_one_read_without_certifying_the_plan(self):
        session, io, source, slot = make_home()
        plan = CurrentReadFence(io, source)
        session.heap[slot] = struct.pack('<Q', 0x50100)
        result = plan.check(session, _early_home_focus=True)
        self.assertFalse(result['complete'])
        self.assertFalse(plan.retired)
        self.assertIsNone(session.packet_id)
        self.assertFalse(session.connection_failed)
        self.assertTrue(result['rejected_focus_packet_end']['validated'])
        self.assertNotIn('packet_end', result)
        self.assertEqual(result['error']['message'], 'current_read_fence_home_focus_changed')
        self.assertEqual(result['home_focus_value'], struct.pack('<Q', 0x50100).hex())
        self.assertEqual(session.calls, [('begin', 5, 750), ('read', *slot), ('end',)])
        self.assertEqual(result['request_count'], 1)

    def test_stable_home_entry_preserves_full_fence_and_detects_late_focus_change(self):
        session, io, source, slot = make_home()
        plan = CurrentReadFence(io, source)
        result = plan.check(session, _early_home_focus=True)
        self.assertTrue(result['complete'], result.get('error'))
        self.assertEqual((result['request_count'], result['checked_bytes']), (5, 53))
        self.assertEqual(session.calls[1], ('read', *slot))
        self.assertIn(('read', 0x30000, 16, *slot[2:]), session.calls)

        def move_after_first_read():
            session.heap[slot] = struct.pack('<Q', 0x50100)

        session.after_read = move_after_first_read
        result = plan.check(session, _early_home_focus=True)
        self.assertFalse(result['complete'])
        self.assertNotIn('rejected_focus_packet_end', result)
        self.assertEqual(result['error']['message'], 'current_read_fence_dependency_bytes_changed')

    def test_home_early_read_requires_both_owned_sources_and_normal_end(self):
        session, io, source, slot = make_home()
        session.bad_end = True
        plan = CurrentReadFence(io, source)
        session.heap[slot] = struct.pack('<Q', 0x50100)
        result = plan.check(session, _early_home_focus=True)
        self.assertFalse(result['complete'])
        self.assertNotIn('rejected_focus_packet_end', result)
        self.assertEqual(result['error']['message'], 'current_read_fence_home_focus_entry_end_unvalidated')

        session, io, source, _ = make_home()
        source['candidates'][0]['details']['named_focus']['reference']['owner_slot'] = '0x40008'
        result = CurrentReadFence(io, source).check(session, _early_home_focus=True)
        self.assertTrue(result['complete'])
        self.assertEqual(session.calls[1][0], 'module')
        self.assertEqual(result['request_count'], 4)

    def test_pipeline_writes_same_commands_and_compares_each_before_end(self):
        session, io, result, replies = make_pipeline()
        session._next = Mock(side_effect=replies)
        observed = CurrentReadFence(io, result).check(session)
        self.assertTrue(observed['complete'], observed.get('error'))
        self.assertEqual(observed['checked_bytes'], 45)
        self.assertEqual([call.args[0] for call in session.child.stdin.write.call_args_list], [
            'begin 4 750\n',
            'module 0 16\nread 196608 16 262144 196608 16\nread 196608 4 262152 196608 16\n'
            'object 327680 24576 0:8 16:1\n',
            'end 1\n',
        ])
        self.assertEqual(session._next.call_count, 6)
        self.assertIsNone(session.packet_id)

    def test_pipeline_failure_retires_and_keeps_unread_responses_provisional(self):
        for row, key, value, completed in (
            (1, 'command_id', 3, 0), (1, 'creation_filetime', '1235', 0),
            (2, 'expected_owner', '0x30008', 16), (2, 'bytes_hex', b'xxxxxxxxxxxxxxxx'.hex(), 16),
            (3, 'mapping_validation', 'changed', 32), (4, 'vtable_checked_per_field', False, 36),
            (5, 'identity_and_file_verified_at_end', False, 45),
        ):
            with self.subTest(key=key):
                session, io, result, replies = make_pipeline()
                replies[row]['payload'][key] = value
                session._next = Mock(side_effect=replies)
                plan = CurrentReadFence(io, result)
                observed = plan.check(session)
                self.assertFalse(observed['complete'])
                self.assertEqual(observed['checked_bytes'], completed)
                self.assertNotIn('validation_completed_at', observed)
                self.assertEqual(session.child.stdin.write.call_count, 2 if row < 5 else 3)
                self.assertTrue(session.connection_failed)
                self.assertTrue(plan.retired)

    def test_pipeline_respects_window_and_falls_back_when_wire_budget_exceeded(self):
        session, io, result, replies = make_pipeline()
        session.max_pipeline_reads = 2
        session._next = Mock(side_effect=replies)
        self.assertTrue(CurrentReadFence(io, result).check(session)['complete'])
        self.assertEqual([call.args[0].count('\n') for call in session.child.stdin.write.call_args_list],
                         [1, 2, 2, 1])

        session, _, _, replies = make_pipeline()
        replies[0]['payload']['max_commands'] = 16
        session._next = Mock(side_effect=replies)
        session.begin(16, 750)
        fields = tuple((1048000 + n, 1) for n in range(64))
        group = (('object', (0x50000, 0x6000, fields)),) * 16
        with session.pipeline_reads(group) as dispatched:
            self.assertFalse(dispatched)
        session.child.stdin.write.assert_called_once_with('begin 16 750\n')
        with self.assertRaisesRegex(ValueError, 'collector_pipeline_size_invalid'):
            session.pipeline_reads(group + group)

    def test_pipeline_cancellation_and_elapsed_budget_do_not_issue_end(self):
        for reason in ('cancelled', 'late'):
            with self.subTest(reason=reason):
                session, io, result, replies = make_pipeline()
                session._next = Mock(side_effect=replies)
                now = [0.0]
                plan = CurrentReadFence(io, result, clock=lambda: now[0])

                def emit(event):
                    if event['event'] == 'completed':
                        if reason == 'cancelled':
                            raise RuntimeError('cancelled')
                        now[0] = 1.0

                observed = plan.check(session, emit=emit)
                self.assertFalse(observed['complete'])
                self.assertEqual(observed['checked_bytes'], 16)
                self.assertEqual(session.child.stdin.write.call_count, 2)
                self.assertTrue(session.connection_failed)
                self.assertTrue(plan.retired)

    def test_adjacent_ranges_merge_without_losing_independent_owner_anchors(self):
        session, io, result = make(); plan = CurrentReadFence(io, result)
        self.assertEqual(plan.request_count, 4)
        observed = plan.check(session)
        self.assertTrue(observed['complete'], observed.get('error'))
        self.assertIn(('read', 0x30000, 16, 0x40000, 0x30000, 16), session.calls)
        self.assertIn(('read', 0x30000, 4, 0x40008, 0x30000, 16), session.calls)
        self.assertIn(('module', 0, 16), session.calls)
        self.assertFalse(observed['product_eligible']); self.assertFalse(observed['aba_excluded'])
        self.assertEqual(observed['baseline_finished_at'], result['finished_at'])
        self.assertEqual(observed['checked_bytes'], observed['expected_bytes'])
        self.assertEqual(observed['checked_bytes'], 45)
        again = plan.check(session)
        self.assertTrue(again['complete']); self.assertEqual(again['sequence'], 2)

    def test_unobserved_gaps_never_enter_merged_read_and_4k_bound_is_kept(self):
        self.assertEqual(_merge([(100, b'ab'), (103, b'cd')]), ((100, b'ab'), (103, b'cd')))
        blocks = _merge([(100, b'a' * 4096), (4196, b'b')])
        self.assertEqual([len(raw) for _, raw in blocks], [4096, 1])
        with self.assertRaisesRegex(ValueError, 'disagree'):
            _merge([(100, b'abcd'), (102, b'XX')])

    def test_different_reader_even_same_identity_cannot_reuse_capability(self):
        session, io, result = make(); plan = CurrentReadFence(io, result)
        other = Session(); observed = plan.check(other)
        self.assertFalse(observed['complete']); self.assertEqual(other.calls, [])
        self.assertTrue(observed['plan_retired'])
        with self.assertRaisesRegex(ValueError, 'plan_retired'): plan.check(session)

    def test_restart_same_address_or_changed_bytes_retires_without_current_timestamp(self):
        for change in ('identity', 'heap', 'object', 'module'):
            session, io, result = make(); plan = CurrentReadFence(io, result)
            if change == 'identity': session.game['creation'] += 1
            elif change == 'heap': session.heap[next(iter(session.heap))] = b'xxxxxxxx'
            elif change == 'module': session.modules[(0, 8)] = b'xxxxxxxx'
            else: session.objects[next(iter(session.objects))][(16, 1)] = b'\0'
            with self.subTest(change=change):
                observed = plan.check(session)
                self.assertFalse(observed['complete'])
                self.assertNotIn('validation_completed_at', observed)
                self.assertNotIn('all_original_dependency_bytes_equal', observed)
                self.assertTrue(plan.retired)

    def test_native_end_failure_and_read_that_returns_after_deadline_are_not_fresh(self):
        for failure in ('end', 'late'):
            session, io, result = make(); now = [1.0]
            plan = CurrentReadFence(io, result, clock=lambda: now[0])
            if failure == 'end': session.bad_end = True
            else: session.after_read = lambda: now.__setitem__(0, 2.0)
            observed = plan.check(session, max_seconds=.5)
            self.assertFalse(observed['complete'])
            self.assertNotIn('validation_completed_monotonic', observed)
            self.assertTrue(plan.retired)

    def test_failed_byte_counts_include_only_completed_equal_comparisons(self):
        for change, expected in (('identity', 0), ('module', 0), ('heap', 16), ('object', 36)):
            session, io, result = make(); plan = CurrentReadFence(io, result)
            if change == 'identity': session.game['creation'] += 1
            elif change == 'module': session.modules[(0, 8)] = b'xxxxxxxx'
            elif change == 'heap': session.heap[next(iter(session.heap))] = b'xxxxxxxx'
            else: session.objects[next(iter(session.objects))][(16, 1)] = b'\0'
            with self.subTest(change=change):
                observed = plan.check(session)
                self.assertFalse(observed['complete'])
                self.assertEqual(observed['expected_bytes'], 45)
                self.assertEqual(observed['checked_bytes'], expected)

    def test_source_needs_completed_native_end_current_counts_and_unique_candidate(self):
        for key, value in (('complete', False), ('candidate_count', 2), ('request_count', 9),
                           ('packet_end', {'validated': False, 'pending': True})):
            session, io, result = make(); result[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'completed_current_capture_required'):
                CurrentReadFence(io, result)
            self.assertEqual(session.calls, [])


def make_text_fence(*, clock=None, bodies=None):
    session, io, result = make()
    field = text_fixtures.CurrentTextFenceTests()
    field.setUp()
    if bodies is not None:
        field.make_source(*bodies)
    io.saved.update(copy.deepcopy(field.saved))
    session.heap.update(copy.deepcopy(field.saved))
    io.count += len(field.saved)
    result['request_count'] = io.count
    dynamic = {(int(row['address'], 0), row['size'], int(row['owner_slot'], 0),
                int(row['expected_owner'], 0), row['span'])
               for row in field.observation['dependencies'] if not row['previously_read_in_packet']}
    refresh = compile_current_text_fence(io.saved, baseline_packet_id=1,
        exact_read_keys=set(io.saved) - dynamic,
        late_observations=[field.observation], other_exact_ranges=current_text_exact_ranges(io))
    kwargs = {'clock': clock} if clock else {}
    plan = CurrentReadFence(io, result, text_refresh=refresh, **kwargs)
    return session, io, result, field, refresh, plan


class TextFenceIntegrationTests(unittest.TestCase):
    def relocate(self, session, field, *, body=None):
        session.heap[field.header] = struct.pack('<2Q', field.current_buffer, field.units)
        session.heap[field.buffer_request(field.current_buffer)] = field.body if body is None else body

    def test_relocated_current_text_is_bound_to_same_reader_and_native_end(self):
        session, _io, _result, field, refresh, plan = make_text_fence()
        self.relocate(session, field)
        events = []
        observed = plan.check(session, emit=events.append)
        self.assertTrue(observed['complete'], observed.get('error'))
        self.assertEqual(session.calls[0], ('begin', plan.structural_request_count + 7, 750))
        self.assertEqual(session.calls[-1], ('end',))
        self.assertFalse(observed['all_original_dependency_bytes_equal'])
        self.assertTrue(observed['all_structural_dependency_bytes_equal'])
        self.assertTrue(observed['all_current_text_values_equal'])
        self.assertTrue(observed['all_current_text_reread_bytes_equal'])
        self.assertTrue(observed['all_current_text_raw_multisets_equal'])
        self.assertEqual(observed['text_refresh_contract'], 'same_cold_owned_utf16_tree_v2')
        self.assertNotIn('all_current_text_bytes_equal', observed)
        self.assertEqual(observed['refreshed_texts'][0]['text'], field.text)
        self.assertEqual(observed['request_count'], plan.request_count)
        self.assertEqual(observed['checked_bytes'], plan.structural_byte_count + refresh.byte_count)
        self.assertNotIn(('read', *field.body_key), session.calls)
        self.assertEqual([row for row in session.calls if row == ('read', *field.buffer_request(field.current_buffer))],
                         [('read', *field.buffer_request(field.current_buffer))] * 2)
        dynamic = [row for row in events if row.get('phase') == 'current_text_refresh']
        self.assertEqual(sum(row['event'] == 'completed' for row in dynamic), 7)

    def test_same_buffer_keeps_original_bytes_claim_and_reusable_plan(self):
        session, _io, _result, field, _refresh, plan = make_text_fence()
        for sequence in (1, 2):
            observed = plan.check(session)
            self.assertTrue(observed['complete'], observed.get('error'))
            self.assertTrue(observed['all_original_dependency_bytes_equal'])
            self.assertFalse(observed['refreshed_texts'][0]['paragraphs'][0]['buffer_relocated'])
            self.assertEqual(observed['sequence'], sequence)

    def test_same_addresses_changed_raw_paragraph_order_does_not_claim_original_bytes(self):
        session, _io, _result, _field, refresh, plan = make_text_fence(bodies=(b'\r\0', b'\0\0'))
        first, second = refresh.fields[0].paragraphs
        session.heap[first.request(first.baseline_buffer)] = second.body
        session.heap[second.request(second.baseline_buffer)] = first.body
        observed = plan.check(session)
        self.assertTrue(observed['complete'], observed.get('error'))
        self.assertFalse(observed['all_original_dependency_bytes_equal'])
        self.assertTrue(observed['all_current_text_raw_multisets_equal'])
        self.assertEqual(observed['refreshed_texts'][0]['text'], '\r')
        self.assertTrue(all(not row['buffer_relocated'] and not row['paragraph_relocated']
                            for row in observed['refreshed_texts'][0]['paragraphs']))
        self.assertEqual(session.calls[-1], ('end',))

    def test_current_paragraph_array_swap_requires_current_owned_headers_and_native_end(self):
        session, _io, _result, field, refresh, plan = make_text_fence(bodies=(b'\r\0', b'\0\0'))
        first, second = refresh.fields[0].paragraphs
        session.heap[field.array_key] = struct.pack('<2Q', second.header[0], first.header[0])
        new_headers = []
        for index, paragraph in enumerate((second, first)):
            key = (paragraph.header[0], 16, field.array + index * 8, paragraph.header[0], 16)
            session.heap[key] = session.heap[paragraph.header]
            new_headers.append(key)
        observed = plan.check(session)
        self.assertTrue(observed['complete'], observed.get('error'))
        self.assertFalse(observed['all_original_dependency_bytes_equal'])
        self.assertTrue(observed['refreshed_texts'][0]['paragraph_array_changed'])
        for key in new_headers:
            self.assertEqual(session.calls.count(('read', *key)), 2)
        self.assertEqual(observed['checked_bytes'], plan.byte_count)
        self.assertEqual(session.calls[-1], ('end',))

    def test_changed_text_length_owner_or_structure_never_issues_native_end(self):
        for change in ('body', 'length', 'owner', 'structure'):
            session, _io, _result, field, _refresh, plan = make_text_fence()
            self.relocate(session, field)
            if change == 'body':
                session.heap[field.buffer_request(field.current_buffer)] = b'X\0' + field.body[2:]
            elif change == 'length':
                session.heap[field.header] = struct.pack('<2Q', field.current_buffer, field.units - 1)
            elif change == 'owner':
                del session.heap[field.buffer_request(field.current_buffer)]
            else:
                session.heap[field.array_key] = struct.pack('<Q', field.paragraph + 0x100)
            with self.subTest(change=change):
                observed = plan.check(session)
                self.assertFalse(observed['complete'])
                self.assertTrue(plan.retired)
                self.assertNotIn(('end',), session.calls)
                self.assertNotIn('all_current_text_values_equal', observed)
                self.assertNotIn('validation_completed_monotonic', observed)

    def test_body_success_without_native_end_is_not_fresh(self):
        session, _io, _result, field, _refresh, plan = make_text_fence()
        self.relocate(session, field)
        session.bad_end = True
        observed = plan.check(session)
        self.assertFalse(observed['complete'])
        self.assertEqual(session.calls[-1], ('end',))
        self.assertNotIn('refreshed_texts', observed)
        self.assertNotIn('all_structural_dependency_bytes_equal', observed)
        self.assertNotIn('validation_completed_at', observed)

    def test_hot_text_deadline_and_cancellation_retire_before_end(self):
        for failure in ('late', 'cancelled'):
            now = [0.0]
            session, _io, _result, field, _refresh, plan = make_text_fence(clock=lambda: now[0])
            self.relocate(session, field)

            def emit(event):
                if event.get('phase') == 'current_text_refresh' and event['event'] == 'completed':
                    if failure == 'cancelled':
                        raise RuntimeError('cancelled')
                    now[0] = .751

            with self.subTest(failure=failure):
                observed = plan.check(session, emit=emit)
                self.assertFalse(observed['complete'])
                self.assertEqual(observed['checked_bytes'], plan.structural_byte_count)
                self.assertNotIn(('end',), session.calls)
                self.assertTrue(plan.retired)

    def test_text_recipe_cannot_mix_cold_bytes_packet_or_object_ranges(self):
        for change in ('bytes', 'packet', 'module', 'object'):
            session, io, result, field, refresh, _plan = make_text_fence()
            if change == 'bytes':
                io.saved[field.body_key] = b'X\0' + field.body[2:]
            elif change == 'packet':
                result['packet_end']['packet_id'] = 2
            elif change == 'module':
                io.modules[(0x100, 8)] = b'newrange'
            else:
                io.objects[(0x51000, 0x6000, ((16, 1),))] = {(16, 1): b'\0'}
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'text_refresh_cold_source_mismatch'):
                CurrentReadFence(io, result, text_refresh=refresh)
            self.assertEqual(session.calls, [])

    def test_combined_text_and_structure_budget_is_bounded_before_native_begin(self):
        session, io, result, field, _refresh, plan = make_text_fence()
        for index in range(12001 - plan.request_count):
            io.saved[(0x900000 + index * 8, 1, 0xb00000, 0x900000, 0x20000)] = b'\1'
        excessive = compile_current_text_fence(io.saved, baseline_packet_id=1,
            exact_read_keys=set(io.saved) - {field.array_key, field.header, field.body_key},
            late_observations=[field.observation], other_exact_ranges=current_text_exact_ranges(io))
        with self.assertRaisesRegex(ValueError, 'compiled_plan_budget_exceeded'):
            CurrentReadFence(io, result, text_refresh=excessive)
        self.assertEqual(session.calls, [])

    def test_removed_recipe_restores_exact_body_check(self):
        session, io, result, field, refresh, _plan = make_text_fence()
        plan = CurrentReadFence(io, result, text_refresh=replace(refresh, fields=()))
        session.heap[field.body_key] = b'X\0' + field.body[2:]
        observed = plan.check(session)
        self.assertFalse(observed['complete'])
        self.assertNotIn(('end',), session.calls)

    def test_recipe_cannot_replace_expected_body_while_retaining_the_cold_source(self):
        session, io, result, field, refresh, _plan = make_text_fence()
        paragraph = replace(refresh.fields[0].paragraphs[0], body=b'X\0' + field.body[2:])
        changed_field = replace(refresh.fields[0], text='X' + field.text[1:], paragraphs=(paragraph,))
        with self.assertRaisesRegex(ValueError, 'text_refresh_cold_source_mismatch'):
            CurrentReadFence(io, result, text_refresh=replace(refresh, fields=(changed_field,)))
        self.assertEqual(session.calls, [])

    def test_relocated_text_does_not_allow_another_reader(self):
        _session, _io, _result, _field, _refresh, plan = make_text_fence()
        other = Session()
        observed = plan.check(other)
        self.assertFalse(observed['complete'])
        self.assertEqual(other.calls, [])


if __name__ == '__main__':
    unittest.main()
