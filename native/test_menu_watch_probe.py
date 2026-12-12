"""Watch verification uses invented bytes and locally spawned fixtures only."""
from datetime import datetime, timedelta, timezone
import hashlib
from io import StringIO
import json
from pathlib import Path
import struct
import subprocess
import tempfile
from threading import RLock
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from native.test_current_menu_probe import MemoryFixture
from native.menu_watch_probe import (BatchWatchSession, BUILD_ID, Limits, NativeReadError,
    WatchPlan, SavedReads, watch_once, VT)
from native.as3_catalog import catalog_slots
from native.menu_watch_probe import PacketAnchorChanged
from native.module_watch import ModuleWatchSession
from native.registered_ui_acquisition import COLLECTOR_RELATIVE
from native.test_collector import OwnedLines


ROOT = Path(__file__).resolve().parents[1]
COLLECTOR = ROOT / COLLECTOR_RELATIVE
LABELS = ('Continue', 'Social', 'Game Extras', 'Options', 'Help and Info', 'Exit')


class FrozenBytes:
    def __init__(self, value):
        self.data = bytes(value)

    def get(self, address, size):
        return self.data[address:address + size]


class WatchMemory(MemoryFixture):
    def __init__(self):
        super().__init__(LABELS)
        self.game = {'pid': 123, 'creation': 456, 'path': str(COLLECTOR.resolve())}
        self.build_id, self.packet_id = BUILD_ID, None
        self.end_failure = False
        self.scope_traits = self.alloc(0x100)
        self.data[self.scope_traits:self.scope_traits + 0x100] = self.data[self.traits:self.traits + 0x100]
        parent = struct.unpack_from('<Q', self.data, self.traits + 0x30)[0]
        rows = self.alloc(128)
        self.pack(self.scope_traits + 0x28, '<4Q', 4, parent, rows, 2)
        self.scope_offsets = {'_isFocused': 0x234, '_isChildFocused': 0x240, '_mostRecentlyFocusedChild': 0x248}
        for index, (name, offset, kind) in enumerate((('_isChildFocused', 0x240, 5), ('_mostRecentlyFocusedChild', 0x248, 3))):
            self.pack(rows + index * 64, '<QqIi', self.string(name), -1, kind << 6, offset)
        self.scope = []
        for display in (self.navigation, self.row_list):
            s = self.alloc(0x300)
            self.pack(display + 0x6d, '<B', 0x50)
            self.pack(display + 0x140, '<4Q', self.module_base + VT['movieclip_bridge'], s, 0, display)
            self.pack(s, '<Q', self.module_base + 0x04ec3fc0)
            self.pack(s + 0x28, '<Q', self.scope_traits)
            self.pack(s + 0x88, '<Q', display)
            self.pack(s + 0x240, '<B', 1)
            self.scope.append({'display': hex(display), 'as3': hex(s), 'traits': hex(self.scope_traits),
                               'owner_slot': hex(display + 0x148)})
        self.pack(int(self.scope[0]['as3'], 0) + 0x248, '<Q', int(self.scope[1]['as3'], 0))
        self.set_focus(1)
        source = self.probe()
        assert source['packet_consistent'], source.get('error')
        source['provenance'] = {'session_id': 'fixture', 'game': self.game}
        self.source = source
        extra = catalog_slots(self.read, build_id=BUILD_ID, instance=int(self.scope[0]['as3'], 0),
            instance_owner_slot=int(self.scope[0]['owner_slot'], 0), traits=self.scope_traits)
        focus = {'complete': True, 'product_eligible': False, 'session_id': 'fixture',
                 'game': self.game, 'build_id': BUILD_ID, 'finished_at': source['finished_at'],
                 'nodes': self.scope + [{'display': hex(self.controls[1]), 'as3': hex(self.instances[1]), 'traits': hex(self.traits)}]}
        self.plan = WatchPlan(source, FrozenBytes(self.data), focus, [extra], self.game, 'fixture', 'a' * 32, 300, {})
        self.command_id, self.requests, self.counts = 0, [], {}

    def set_focus(self, index):
        for i, s in enumerate(self.instances):
            self.pack(s + self.offsets['_isFocused'], '<B', int(i == index))
        if hasattr(self, 'scope') and len(self.scope) == 2:
            self.pack(int(self.scope[1]['as3'], 0) + 0x248, '<Q', self.instances[index])

    def begin(self, max_commands, max_elapsed_ms):
        assert self.packet_id is None
        self.command_id += 1
        self.packet_id = self.command_id
        return {'packet_id': self.packet_id, 'pending': True, 'validated': False}

    def end(self):
        if self.end_failure:
            raise NativeReadError('packet_mapping_changed')
        packet = self.packet_id
        self.packet_id = None
        self.command_id += 1
        return {'packet_id': packet, 'pending': False, 'validated': True,
                'atomic_snapshot': False, 'aba_excluded': False}

    def watch(self, **kwargs):
        return watch_once(self, self.plan, **kwargs)


class WatchVerificationTests(unittest.TestCase):
    def test_rechecks_current_focus_and_selected_text_without_full_catalog_or_tree(self):
        memory = WatchMemory()
        memory.set_focus(3)
        # Equal-length live text is intentionally different from the source packet.
        memory.data[memory.text_buffers[3]:memory.text_buffers[3] + 14] = 'Updated'.encode('utf-16-le')
        result = memory.watch()
        self.assertTrue(result['packet_consistent'], result.get('error'))
        self.assertEqual(result['focused_candidate']['label'], 'Updated')
        self.assertEqual(result['focused_candidate']['as3'], hex(memory.instances[3]))
        self.assertEqual([x['_isFocused'] for x in result['controls']], [False, False, False, True, False, False])
        self.assertTrue(result['packet_end']['validated'])
        self.assertFalse(result['product_eligible'])
        self.assertFalse(result['active_view_verified'])
        self.assertFalse(result['atomic_snapshot'])
        self.assertIsNone(result['generation'])
        self.assertLess(result['request_count'], memory.source['request_count'])
        requested = {(address, size) for address, size, *_ in memory.requests}
        for i, buffer in enumerate(memory.text_buffers):
            if i != 3:
                self.assertFalse(any(address == buffer for address, _ in requested))
        self.assertFalse(any(size > 64 for _, size, *_ in memory.requests))

    def test_current_child_membership_rejects_home_replaced_by_help_with_old_objects_retained(self):
        memory = WatchMemory()
        node = memory.plan.nodes[memory.navigation]
        replacement = memory.node('Help')
        memory.pack(node['slot'], '<Q', replacement)
        result = memory.watch()
        self.assertFalse(result['packet_consistent'])
        self.assertIsNone(result['focused_candidate'])
        self.assertEqual(result['error']['message'], 'current_child_membership_changed')

    def test_old_array_pointer_is_rejected_even_when_old_slot_still_points_to_row(self):
        memory = WatchMemory()
        memory.set_children(memory.row_list, memory.controls)
        result = memory.watch()
        self.assertFalse(result['packet_consistent'])
        self.assertEqual(result['error']['message'], 'current_child_array_or_count_changed')

    def test_navigation_child_focus_false_rejects_stale_recent_child_and_old_row_focus(self):
        memory = WatchMemory()
        memory.pack(int(memory.scope[0]['as3'], 0) + 0x240, '<B', 0)
        result = memory.watch()
        self.assertFalse(result['packet_consistent'])
        self.assertIsNone(result['focused_candidate'])
        self.assertEqual(result['error']['message'], 'home_navigation_child_focus_not_current')

    def test_focus_flags_and_reference_leaf_must_agree(self):
        memory = WatchMemory()
        memory.pack(int(memory.scope[1]['as3'], 0) + 0x248, '<Q', memory.instances[2])
        result = memory.watch()
        self.assertFalse(result['packet_consistent'])
        self.assertEqual(result['error']['message'], 'current_focus_leaf_and_six_rows_disagree')

    def test_ambiguous_focus_and_noncanonical_booleans_fail_closed(self):
        for value in (1, 2):
            memory = WatchMemory()
            memory.pack(memory.instances[0] + memory.offsets['_isFocused'], '<B', value)
            result = memory.watch()
            self.assertFalse(result['packet_consistent'])
            self.assertIsNone(result['focused_candidate'])

    def test_current_traits_and_used_binding_offsets_types_names_are_not_inherited(self):
        for mode in ('traits', 'offset', 'type', 'name'):
            memory = WatchMemory()
            row = memory.source['controls'][0]['fields']['_isFocused']['row_address']
            address = int(row, 0)
            if mode == 'traits':
                memory.pack(memory.instances[0] + 0x28, '<Q', memory.scope_traits)
            elif mode == 'offset':
                memory.pack(address + 20, '<i', 0x235)
            elif mode == 'type':
                memory.pack(address + 16, '<I', 6 << 6)
            else:
                node = struct.unpack_from('<Q', memory.data, address)[0]
                text = struct.unpack_from('<Q', memory.data, node)[0]
                memory.data[text] = ord('!')
            result = memory.watch()
            self.assertFalse(result['packet_consistent'], mode)
            self.assertIsNone(result['focused_candidate'])

    def test_hidden_ancestor_does_not_produce_candidate(self):
        memory = WatchMemory()
        memory.pack(memory.view + 0x6a, '<H', 0)
        result = memory.watch()
        self.assertFalse(result['packet_consistent'])
        self.assertIsNone(result['focused_candidate'])

    def test_visible_popup_container_is_recorded_without_inventing_modal_state(self):
        memory = WatchMemory()
        memory.pack(memory.popup + 0x6a, '<H', 0x4000)
        result = memory.watch()
        self.assertTrue(result['packet_consistent'], result.get('error'))
        self.assertTrue(result['negative_controls'][0]['visible_within_root'])
        self.assertIsNone(result['negative_controls'][0]['modal_presence'])
        self.assertFalse(result['modal_order_verified'])
        self.assertFalse(result['active_view_verified'])
        self.assertFalse(result['controls_usable'])
        self.assertFalse(result['product_eligible'])

    def test_label_change_during_final_recheck_discards_all_pending_values(self):
        memory = WatchMemory()
        def mutate(address, size, count):
            if address == memory.text_buffers[1] and count == 2:
                memory.data[address] ^= 1
        memory.on_read = mutate
        result = memory.watch()
        self.assertFalse(result['packet_consistent'])
        self.assertIsNone(result['focused_candidate'])
        self.assertIn('packet_value_changed', result['error']['message'])

    def test_mapping_end_failure_cannot_promote_pending_candidate(self):
        memory = WatchMemory()
        memory.end_failure = True
        result = memory.watch()
        self.assertFalse(result['packet_consistent'])
        self.assertIsNone(result['focused_candidate'])
        self.assertEqual(result['error']['message'], 'packet_mapping_changed')

    def test_plan_expiry_before_read_and_after_end_discards_candidate(self):
        memory = WatchMemory()
        memory.plan.finished = datetime.now(timezone.utc) - timedelta(seconds=301)
        result = memory.watch()
        self.assertEqual(result['request_count'], 0)
        self.assertEqual(result['error']['message'], 'plan_expired_or_future')
        memory = WatchMemory()
        original = memory.end
        def expire():
            value = original()
            memory.plan.finished = datetime.now(timezone.utc) - timedelta(seconds=301)
            return value
        memory.end = expire
        result = memory.watch()
        self.assertFalse(result['packet_consistent'])
        self.assertIsNone(result['focused_candidate'])

    def test_final_end_after_deadline_is_not_consistent(self):
        memory, clock = WatchMemory(), [0.0]
        memory.plan.monotonic_origin = 0.0
        original = memory.end
        def late():
            result = original()
            clock[0] = 2.0
            return result
        memory.end = late
        with patch('native.menu_watch_probe.time.monotonic', side_effect=lambda: clock[0]):
            result = memory.watch(limits=Limits(max_seconds=1))
        self.assertFalse(result['packet_consistent'])
        self.assertEqual(result['error']['message'], 'time_budget_exceeded_after_packet_end')

    def test_failed_request_tuple_and_phase_are_recorded(self):
        memory, events = WatchMemory(), []
        memory.pack(memory.controls[0] + 0x38, '<Q', 0)
        result = memory.watch(emit=events.append)
        self.assertFalse(result['packet_consistent'])
        attempts = [x for x in events if x['event'] == 'attempt']
        self.assertTrue(attempts)
        self.assertEqual(len(attempts[-1]['request']), 5)
        self.assertIn('collector_command_id_expected', attempts[-1])

    def test_plan_rejects_different_session_game_and_incomplete_source(self):
        for field in ('session', 'game', 'complete'):
            memory = WatchMemory()
            if field == 'session':
                memory.plan.focus['session_id'] = 'other'
            elif field == 'game':
                memory.plan.focus['game'] = {**memory.game, 'creation': 457}
            else:
                memory.plan.source['packet_consistent'] = False
            with self.assertRaises(ValueError):
                memory.plan.__post_init__()

    def test_current_collector_identity_must_match_plan_before_any_request(self):
        memory = WatchMemory()
        memory.game = {**memory.game, 'creation': 999}
        result = memory.watch()
        self.assertFalse(result['packet_consistent'])
        self.assertEqual(result['request_count'], 0)
        self.assertEqual(result['error']['message'], 'current_process_or_build_differs_from_plan')


class SavedArtifactTests(unittest.TestCase):
    def records(self):
        game = {'pid': 1, 'creation': 2, 'path': str(COLLECTOR.resolve())}
        identity = {'schema': 1, 'source': 'native', 'kind': 'native_identity',
                    'payload': {'pid': 1, 'creation_filetime': '2', 'image_sha256': BUILD_ID}}
        sample = {'schema': 1, 'source': 'native', 'kind': 'native_sample', 'payload': {
            'pid': 1, 'creation_filetime': '2', 'build_id': BUILD_ID, 'double_read_equal': True,
            'owner_anchor_checked': True, 'owner_address': '0x200', 'expected_owner': '0x100',
            'address': '0x100', 'size': 4, 'bytes_hex': '01020304'}}
        return game, identity, sample

    def test_exact_and_contained_historical_read_for_plan_only(self):
        game, identity, sample = self.records()
        saved = SavedReads([identity, sample], game, BUILD_ID)
        self.assertEqual(saved.get(0x101, 2), b'\x02\x03')
        with self.assertRaises(ValueError):
            saved.get(0x200, 8)

    def test_pending_conflicting_or_wrong_process_source_is_rejected(self):
        for mode in ('pending', 'identity', 'changed'):
            game, identity, sample = self.records()
            records = [identity, sample]
            if mode == 'pending':
                sample['kind'] = 'native_pending_sample'
            elif mode == 'identity':
                sample['payload']['pid'] = 9
            else:
                records.append({**sample, 'payload': {**sample['payload'], 'bytes_hex': '02020304'}})
            with self.assertRaises(ValueError):
                SavedReads(records, game, BUILD_ID)

    def packet_records(self):
        game, identity, sample = self.records()
        common = {'pid': 1, 'creation_filetime': '2', 'build_id': BUILD_ID,
                  'packet_id': 1, 'pending': True, 'validated': False,
                  'mapping_validation': 'packet_observed_pages_ranges_end_pending_v3', 'atomic_snapshot': False}
        start = {'schema': 1, 'source': 'native', 'kind': 'native_packet_started',
                 'payload': {**common, 'command_id': 1, 'max_commands': 10, 'max_elapsed_ms': 10000}}
        sample['kind'] = 'native_pending_sample'
        sample['payload'].update({**common, 'command_id': 2})
        obj = {'schema': 1, 'source': 'native', 'kind': 'native_pending_object_snapshot', 'payload': {
            **common, 'command_id': 3, 'object_address': '0x300', 'vtable_rva': '0x1000',
            'vtable_checked_per_field': True, 'owner_proven': False, 'runtime_semantics': None,
            'fields': [{'offset': '0x10', 'size': 1, 'first_hex': '01', 'second_hex': '01', 'stable': True}]}}
        end = {'schema': 1, 'source': 'native', 'kind': 'native_packet_finished', 'payload': {
            **common, 'command_id': 4, 'commands': 2, 'first_command_id': 2, 'last_command_id': 3,
            'pending': False, 'validated': True, 'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3',
            'anchor_validation': 'per_request_and_end', 'identity_and_file_verified_at_end': True,
            'aba_excluded': False}}
        return game, [identity, start, sample, obj, end]

    def test_completed_pending_source_preserves_kind_and_promotes_only_matching_end(self):
        game, records = self.packet_records()
        before = json.dumps(records)
        saved = SavedReads(records, game, BUILD_ID)
        self.assertEqual(saved.get(0x100, 4), b'\x01\x02\x03\x04')
        self.assertEqual(json.dumps(records), before)

    def test_closed_legacy_contract_is_preserved_but_mixed_packets_are_rejected(self):
        game, records = self.packet_records()
        for row in records[1:]:
            row['payload']['mapping_validation'] = (
                'packet_first_use_and_end' if row['kind'] == 'native_packet_finished' else 'packet_end_pending')
        original = json.dumps(records)
        self.assertEqual(SavedReads(records, game, BUILD_ID).get(0x100, 4), b'\x01\x02\x03\x04')
        self.assertEqual(json.dumps(records), original)
        for index, marker in ((1, 'packet_observed_pages_ranges_end_pending_v3'),
                              (2, 'packet_observed_pages_ranges_end_pending_v3'),
                              (4, 'packet_observed_pages_initial_ranges_and_end_v3')):
            changed = json.loads(original)
            changed[index]['payload']['mapping_validation'] = marker
            with self.assertRaises(ValueError):
                SavedReads(changed, game, BUILD_ID)

    def test_closed_v2_contract_remains_separate_from_current_v3(self):
        game, records = self.packet_records()
        for row in records[1:]:
            row['payload']['mapping_validation'] = (
                'packet_observed_pages_first_use_and_end_v2' if row['kind'] == 'native_packet_finished'
                else 'packet_observed_pages_end_pending_v2')
        original = json.dumps(records)
        self.assertEqual(SavedReads(records, game, BUILD_ID).get(0x100, 4), b'\x01\x02\x03\x04')
        self.assertEqual(json.dumps(records), original)
        for index in (1, 2, 3, 4):
            changed = json.loads(original)
            changed[index]['payload']['mapping_validation'] = (
                'packet_observed_pages_initial_ranges_and_end_v3' if index == 4
                else 'packet_observed_pages_ranges_end_pending_v3')
            with self.assertRaises(ValueError):
                SavedReads(changed, game, BUILD_ID)

    def test_overlapping_unscoped_samples_must_agree_in_both_orders(self):
        for start, data in ((0x101, 'aabb'), (0xff, '0001aabb'), (0x103, 'aa05')):
            for reverse in (False, True):
                game, identity, sample = self.records()
                partial = {**sample, 'payload': {**sample['payload'], 'address': hex(start),
                    'size': len(bytes.fromhex(data)), 'bytes_hex': data}}
                rows = [sample, partial]
                with self.assertRaisesRegex(ValueError, 'source_native_changed'):
                    SavedReads([identity, *reversed(rows)] if reverse else [identity, *rows], game, BUILD_ID)

    def test_completed_packet_overlaps_include_object_fields(self):
        for kind in ('sample', 'object'):
            game, records = self.packet_records()
            if kind == 'sample':
                records[3] = {**records[2], 'payload': {**records[2]['payload'],
                    'command_id': 3, 'address': '0x101', 'size': 2, 'bytes_hex': 'aabb'}}
            else:
                records[3]['payload']['object_address'] = '0xf1'
                records[3]['payload']['fields'][0].update(first_hex='aa', second_hex='aa')
            with self.assertRaisesRegex(ValueError, 'source_native_changed'):
                SavedReads(records, game, BUILD_ID)

    def test_agreeing_partial_overlaps_and_page_boundary_are_allowed(self):
        game, identity, sample = self.records()
        records = [identity]
        for start, data in ((0xffe, '01020304'), (0xfff, '0203'), (0x1001, '0405'), (0xffd, '000102')):
            records.append({**sample, 'payload': {**sample['payload'], 'address': hex(start),
                'size': len(bytes.fromhex(data)), 'bytes_hex': data}})
        saved = SavedReads(records, game, BUILD_ID)
        self.assertEqual(saved.get(0xfff, 2), b'\x02\x03')
        self.assertEqual(saved.get(0xffe, 4), b'\x01\x02\x03\x04')

    def test_missing_failed_wrong_identity_or_mismatched_end_is_rejected(self):
        for mode in ('missing', 'failed', 'packet', 'count', 'first', 'last', 'identity', 'not_validated'):
            game, records = self.packet_records()
            end = records[-1]['payload']
            if mode == 'missing':
                records.pop()
            elif mode == 'failed':
                records[-1]['kind'] = 'native_error'
            elif mode == 'packet':
                end['packet_id'] = 8
            elif mode == 'count':
                end['commands'] = 1
            elif mode == 'first':
                end['first_command_id'] = 3
            elif mode == 'last':
                end['last_command_id'] = 9
            elif mode == 'identity':
                end['creation_filetime'] = '9'
            else:
                end['validated'] = False
            with self.assertRaises(ValueError, msg=mode):
                SavedReads(records, game, BUILD_ID)

    def test_individual_pending_shape_and_sequence_must_be_valid(self):
        for mode in ('sample_identity', 'sample_packet', 'sample_size', 'sample_stability',
                     'sample_kind', 'sequence', 'object_stability', 'object_vtable', 'nested'):
            game, records = self.packet_records()
            sample, obj = records[2]['payload'], records[3]['payload']
            if mode == 'sample_identity':
                sample['pid'] = 9
            elif mode == 'sample_packet':
                sample['packet_id'] = 99
            elif mode == 'sample_size':
                sample['size'] = 1
            elif mode == 'sample_stability':
                sample['double_read_equal'] = False
            elif mode == 'sample_kind':
                records[2]['kind'] = 'native_sample'
            elif mode == 'sequence':
                sample['command_id'] = 3
            elif mode == 'object_stability':
                obj['fields'][0]['second_hex'] = '02'
            elif mode == 'object_vtable':
                obj['vtable_checked_per_field'] = False
            else:
                records[2] = {**records[1], 'payload': {**records[1]['payload'], 'command_id': 2, 'packet_id': 2}}
            with self.assertRaises(ValueError, msg=mode):
                SavedReads(records, game, BUILD_ID)


class AdapterEnvelopeTests(unittest.TestCase):
    def session(self):
        session = object.__new__(BatchWatchSession)
        session.game = {'pid': 1, 'creation': 2}
        session.build_id, session.command_id = BUILD_ID, 1
        session.packet_id, session.pending_commands, session.connection_failed = 1, 1, False
        return session

    def test_begin_rejects_legacy_or_missing_mapping_contract(self):
        for marker in ('packet_end_pending', 'packet_observed_pages_end_pending_v2', None,
                       'unknown', 'packet_observed_pages_ranges_end_pending_v3'):
            session = self.session()
            session.packet_id = None
            session._exchange = lambda line, kind: {
                'pid': 1, 'creation_filetime': '2', 'build_id': BUILD_ID,
                'packet_id': 1, 'pending': True, 'validated': False,
                'max_commands': 5, 'max_elapsed_ms': 1000, 'mapping_validation': marker}
            if marker == 'packet_observed_pages_ranges_end_pending_v3':
                session.begin(5, 1000)
                self.assertFalse(session.connection_failed)
            else:
                with self.assertRaises(NativeReadError):
                    session.begin(5, 1000)
                self.assertTrue(session.connection_failed)
                self.assertIsNone(session.packet_id)

    def test_wrong_end_identity_id_count_or_validation_rejects_packet(self):
        valid = {'pid': 1, 'creation_filetime': '2', 'build_id': BUILD_ID,
                 'packet_id': 1, 'commands': 1, 'first_command_id': 2, 'last_command_id': 2,
                 'validated': True, 'pending': False, 'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3',
                 'anchor_validation': 'per_request_and_end', 'identity_and_file_verified_at_end': True,
                 'atomic_snapshot': False, 'aba_excluded': False}
        for key, wrong in (('pid', 9), ('packet_id', 8), ('commands', 2), ('validated', False),
                           ('pending', True), ('last_command_id', 10), ('aba_excluded', True),
                           ('mapping_validation', 'packet_observed_pages_first_use_and_end_v2')):
            session = self.session()
            def exchange(line, kind):
                session.command_id = 3
                return {**valid, key: wrong}
            session._exchange = exchange
            with self.assertRaises(NativeReadError):
                session.end()
            self.assertTrue(session.connection_failed)
            self.assertIsNotNone(session.packet_id)

    def test_discarded_packet_requires_matching_current_end_proof(self):
        valid = {'command_id': 3, 'pid': 1, 'creation_filetime': '2', 'build_id': BUILD_ID,
                 'packet_id': 1, 'commands': 1, 'validated': False, 'pending': False,
                 'packet_invalidated': True, 'reason': 'packet_anchor_changed_at_end',
                 'product_eligible': False, 'atomic_snapshot': False, 'aba_excluded': False,
                 'runtime_semantics': None, 'anchor_mismatch': {'phase': 'packet_end',
                     'owner_slot': '0x10', 'expected_owner': '0x20', 'observed_owner': '0x30'}}
        for changes, available in (({'packet_id': True}, True), ({'commands': 2}, True),
                ({'pid': 2}, True), ({'command_id': 4}, True), ({'validated': True}, True),
                ({'product_eligible': True}, True), ({'anchor_mismatch': {
                    **valid['anchor_mismatch'], 'observed_owner': '0x20'}}, True), ({}, False)):
            with self.subTest(changes=changes, available=available):
                session = self.session()
                session.closed, session.command_id = False, 2
                session.child = SimpleNamespace(poll=lambda: None, stdin=StringIO())
                session.lock = RLock()
                session.module_greeting = {'packet_end_retry': available}
                session._next = lambda: {'kind': 'native_packet_discarded', 'payload': {**valid, **changes}}
                with self.assertRaises(NativeReadError):
                    session.end_retry()
                self.assertTrue(session.connection_failed)
                self.assertEqual(session.packet_id, 1)
                self.assertEqual(session.child.stdin.getvalue(), 'end_retry 1\n' if available else 'end 1\n')

    def test_discard_uses_fast_verb_when_advertised_and_rejects_mismatched_reply(self):
        valid = {'command_id': 3, 'pid': 1, 'creation_filetime': '2', 'build_id': BUILD_ID,
                 'packet_id': 1, 'commands': 1, 'elapsed_ms': 2, 'validated': False, 'pending': False,
                 'packet_invalidated': True, 'reason': 'packet_discarded_by_client',
                 'product_eligible': False, 'atomic_snapshot': False, 'aba_excluded': False,
                 'runtime_semantics': None}
        for attr in ('module_greeting', 'server_greeting'):
            with self.subTest(greeting_attr=attr):
                session = self.session()
                session.closed, session.command_id = False, 2
                session.child = SimpleNamespace(poll=lambda: None, stdin=StringIO())
                session.lock = RLock()
                setattr(session, attr, {'packet_discard': True})
                session._next = lambda: {'kind': 'native_packet_discarded', 'payload': dict(valid)}
                result = session.discard()
                self.assertEqual(result['packet_id'], 1)
                self.assertFalse(session.connection_failed)
                self.assertIsNone(session.packet_id)
                self.assertEqual(session.child.stdin.getvalue(), 'discard 1\n')
                self.assertIsNone(session.discard())

        for changes in ({'packet_id': 9}, {'commands': 2}, {'pid': 2}, {'reason': 'packet_anchor_changed_at_end'},
                        {'validated': True}, {'product_eligible': True}, {'packet_invalidated': False}):
            with self.subTest(changes=changes):
                session = self.session()
                session.closed, session.command_id = False, 2
                session.child = SimpleNamespace(poll=lambda: None, stdin=StringIO())
                session.lock = RLock()
                session.module_greeting = {'packet_discard': True}
                session._next = lambda: {'kind': 'native_packet_discarded', 'payload': {**valid, **changes}}
                with self.assertRaisesRegex(NativeReadError, '^collector_packet_discard_mismatch$'):
                    session.discard(1)
                self.assertTrue(session.connection_failed)
                self.assertEqual(session.packet_id, 1)

        session = self.session()
        session.closed, session.command_id = False, 2
        session.child = SimpleNamespace(poll=lambda: None, stdin=StringIO())
        session.lock = RLock()
        session.module_greeting = {'packet_discard': True}
        session._next = lambda: {
            'kind': 'native_error',
            'payload': {
                'command_id': 3, 'reason': 'packet_id_mismatch', 'win32_error': 0,
                'terminal': True, 'packet_id': 1, 'packet_invalidated': True,
                'pending': False, 'validated': False, 'product_eligible': False,
                'atomic_snapshot': False, 'aba_excluded': False, 'runtime_semantics': None,
            },
        }
        with self.assertRaisesRegex(NativeReadError, '^packet_id_mismatch$'):
            session.discard(1)
        self.assertTrue(session.connection_failed)
        self.assertEqual(session.packet_id, 1)

        session = self.session()
        with self.assertRaisesRegex(ValueError, '^packet_id_mismatch$'):
            session.discard(99)
        with self.assertRaisesRegex(ValueError, '^packet_id_invalid$'):
            session.discard(True)
        session.packet_id = None
        with self.assertRaisesRegex(ValueError, '^packet_not_started$'):
            session.discard(1)

    def test_discard_falls_back_to_end_retry_and_suppresses_anchor_changed(self):
        anchor_discarded = {
            'command_id': 3, 'pid': 1, 'creation_filetime': '2', 'build_id': BUILD_ID,
            'packet_id': 1, 'commands': 1, 'validated': False, 'pending': False,
            'packet_invalidated': True, 'reason': 'packet_anchor_changed_at_end',
            'product_eligible': False, 'atomic_snapshot': False, 'aba_excluded': False,
            'runtime_semantics': None, 'anchor_mismatch': {'phase': 'packet_end',
                'owner_slot': '0x10', 'expected_owner': '0x20', 'observed_owner': '0x30'},
        }
        session = self.session()
        session.closed, session.command_id = False, 2
        session.child = SimpleNamespace(poll=lambda: None, stdin=StringIO())
        session.lock = RLock()
        session.module_greeting = {'packet_end_retry': True}
        session._next = lambda: {'kind': 'native_packet_discarded', 'payload': anchor_discarded}
        result = session.discard()
        self.assertEqual(result['packet_id'], 1)
        self.assertTrue(result['packet_invalidated'])
        self.assertFalse(session.connection_failed)
        self.assertIsNone(session.packet_id)
        self.assertEqual(session.child.stdin.getvalue(), 'end_retry 1\n')

    def test_pipeline_preserves_connection_when_drained_before_abort_and_poisons_when_undrained(self):
        class UIAbort(Exception):
            pass

        def make_session():
            session = self.session()
            session.closed, session.command_id, session.pending_commands = False, 1, 0
            session._packet_command_limit = 10
            session._pipelined = None
            session.child = SimpleNamespace(poll=lambda: None, stdin=StringIO())
            session.lock = RLock()
            session.module_greeting = {'packet_discard': True}
            return session

        # Drained pipeline + caller abort -> connection stays healthy for discard().
        session = make_session()
        replies = iter([
            {'kind': 'native_pending_sample', 'payload': {
                'command_id': 2, 'pid': 1, 'creation_filetime': '2', 'build_id': BUILD_ID,
                'packet_id': 1, 'pending': True, 'validated': False,
                'mapping_validation': 'packet_observed_pages_ranges_end_pending_v3',
                'address': '0x100', 'size': 4, 'owner_address': '0x200', 'expected_owner': '0x100',
                'double_read_equal': True, 'owner_anchor_checked': True, 'bytes_hex': '01020304'}},
            {'kind': 'native_packet_discarded', 'payload': {
                'command_id': 3, 'pid': 1, 'creation_filetime': '2', 'build_id': BUILD_ID,
                'packet_id': 1, 'commands': 1, 'elapsed_ms': 1, 'validated': False, 'pending': False,
                'packet_invalidated': True, 'reason': 'packet_discarded_by_client',
                'product_eligible': False, 'atomic_snapshot': False, 'aba_excluded': False,
                'runtime_semantics': None}},
        ])
        session._next = lambda: next(replies)
        line = session._read_line(0x100, 4, 0x200, 0x100, 16)
        with self.assertRaises(UIAbort):
            with session._pipeline((line,)) as dispatched:
                self.assertTrue(dispatched)
                self.assertEqual(session.read(0x100, 4, 0x200, 0x100, 16), b'\x01\x02\x03\x04')
                raise UIAbort()
        self.assertFalse(session.connection_failed)
        self.assertIsNone(session._pipelined)
        self.assertEqual(session.discard()['packet_id'], 1)
        self.assertFalse(session.connection_failed)
        self.assertIsNone(session.packet_id)

        # Undrained pipeline + caller abort -> wire has unread response, connection must be poisoned.
        session = make_session()
        line = session._read_line(0x100, 4, 0x200, 0x100, 16)
        with self.assertRaises(UIAbort):
            with session._pipeline((line,)) as dispatched:
                self.assertTrue(dispatched)
                raise UIAbort()
        self.assertTrue(session.connection_failed)
        self.assertIsNone(session._pipelined)

    def test_metrics_flag_forwards_through_watch_sessions(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_bin = Path(tmpdir) / 'collector.exe'
            fake_bin.write_bytes(b'stub')
            game = {'pid': 1, 'creation': 2, 'path': str(fake_bin)}
            self.assertTrue(BatchWatchSession(fake_bin, game, BUILD_ID).metrics)
            self.assertFalse(BatchWatchSession(fake_bin, game, BUILD_ID, metrics=False).metrics)
            self.assertTrue(ModuleWatchSession(fake_bin, game, BUILD_ID).metrics)
            self.assertFalse(ModuleWatchSession(fake_bin, game, BUILD_ID, metrics=False).metrics)


@unittest.skipUnless(COLLECTOR.is_file(), 'build the separate packet collector')
class OwnProcessBatchTests(unittest.TestCase):
    def setUp(self):
        self.fixture = subprocess.Popen([str(COLLECTOR), '--fixture'], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.fixture_lines = OwnedLines(self.fixture)
        self.ready = self.fixture_lines.next()['payload']
        self.game = {'pid': self.fixture.pid, 'creation': int(self.ready['creation_filetime']), 'path': str(COLLECTOR)}
        self.build = hashlib.sha256(COLLECTOR.read_bytes()).hexdigest()
        self.temp = tempfile.TemporaryDirectory()
        self.output = Path(self.temp.name) / 'raw.jsonl'

    def tearDown(self):
        if self.fixture.poll() is None:
            self.fixture.stdin.write('exit\n')
            self.fixture.stdin.flush()
            self.fixture.wait(timeout=5)
        for stream in (self.fixture.stdin, self.fixture.stdout, self.fixture.stderr):
            stream.close()
        self.temp.cleanup()

    def test_pending_read_and_object_require_matching_end_and_log_original_kinds(self):
        address, slot = int(self.ready['address'], 0), int(self.ready['heap_owner_address'], 0)
        text = b'EliteAccessOwnProcessFixture'
        with BatchWatchSession(COLLECTOR, self.game, self.build, output=self.output) as session:
            with self.assertRaises(ValueError):
                session.read(address, len(text), slot, address, 4096)
            first = session.begin(10, 10000)
            self.assertEqual(session.read(address, len(text), slot, address, 4096), text)
            fields = session.object_fields(address + 256, int(self.ready['vtable_rva'], 0), ((0, 8), (8, 16)))
            self.assertEqual(len(fields[(8, 16)]), 16)
            last = session.end()
            self.assertEqual(last['packet_id'], first['packet_id'])
            self.assertEqual(last['commands'], 2)
            self.assertTrue(last['validated'])
            session.begin(1, 10000)
            session.read(address, len(text), slot, address, 4096)
            self.assertTrue(session.end()['validated'])
        records = [json.loads(x) for x in self.output.read_text().splitlines()]
        kinds = [x['kind'] for x in records]
        self.assertIn('native_pending_sample', kinds)
        self.assertIn('native_pending_object_snapshot', kinds)
        self.assertNotIn('native_sample', kinds)
        self.assertEqual(kinds.count('native_packet_finished'), 2)
        saved = SavedReads(records, self.game, self.build)
        self.assertEqual(saved.get(address, len(text)), text)

    def test_anchor_change_at_packet_end_invalidates_all_pending_bytes(self):
        address, slot = int(self.ready['address'], 0), int(self.ready['heap_owner_address'], 0)
        with BatchWatchSession(COLLECTOR, self.game, self.build, output=self.output) as session:
            session.begin(10, 10000)
            session.read(address, 8, slot, address, 4096)
            self.fixture_lines.send('invalidate')
            with self.assertRaises(NativeReadError):
                session.end()
            self.assertTrue(session.connection_failed)
        records = [json.loads(x) for x in self.output.read_text().splitlines()]
        self.assertTrue(any(x['kind'] == 'native_error' and x['payload'].get('packet_invalidated') for x in records))
        self.assertFalse(any(x['kind'] == 'native_packet_finished' for x in records))

    def test_enabled_end_retry_reads_replacement_in_fresh_packet_on_same_connection(self):
        address, slot = int(self.ready['address'], 0), int(self.ready['heap_owner_address'], 0)
        replacement = b'FreshOwnedReplacement'
        with ModuleWatchSession(COLLECTOR, self.game, self.build, output=self.output) as session:
            first = session.begin(10, 10000)
            initial = session.read(address, 8, slot, address, 4096)
            self.assertEqual(initial, b'EliteAcc')
            new_address = int(self.fixture_lines.send('relocate-owner')['payload']['address'], 0)
            with self.assertRaises(PacketAnchorChanged) as caught:
                session.end_retry()
            self.assertEqual(caught.exception.packet_id, first['packet_id'])
            self.assertFalse(session.connection_failed)
            self.assertIsNone(session.packet_id)
            next_packet = session.begin(10, 10000)
            self.assertEqual(session.read(new_address, len(replacement), slot, new_address, 4096), replacement)
            self.assertTrue(session.end_retry()['validated'])
        rows = [json.loads(row) for row in self.output.read_text().splitlines()]
        scoped = [(row['kind'], row['payload']['packet_id']) for row in rows
                  if row['kind'] in ('native_packet_discarded', 'native_packet_finished')]
        self.assertEqual(scoped, [('native_packet_discarded', first['packet_id']),
                                  ('native_packet_finished', next_packet['packet_id'])])

    def test_discard_and_metrics_false_recover_after_anchor_change_on_same_connection(self):
        address, slot = int(self.ready['address'], 0), int(self.ready['heap_owner_address'], 0)
        replacement = b'FreshOwnedReplacement'
        with ModuleWatchSession(COLLECTOR, self.game, self.build, output=self.output, metrics=False) as session:
            first = session.begin(10, 10000)
            self.assertEqual(session.read(address, 8, slot, address, 4096), b'EliteAcc')
            new_address = int(self.fixture_lines.send('relocate-owner')['payload']['address'], 0)
            discarded = session.discard()
            self.assertEqual(discarded['packet_id'], first['packet_id'])
            self.assertTrue(discarded['packet_invalidated'])
            self.assertFalse(session.connection_failed)
            self.assertIsNone(session.packet_id)
            next_packet = session.begin(10, 10000)
            self.assertEqual(session.read(new_address, len(replacement), slot, new_address, 4096), replacement)
            self.assertTrue(session.end_retry()['validated'])
        rows = [json.loads(row) for row in self.output.read_text().splitlines()]
        self.assertFalse(any(row['kind'] == 'native_metrics' for row in rows))
        scoped = [(row['kind'], row['payload']['packet_id']) for row in rows
                  if row['kind'] in ('native_packet_discarded', 'native_packet_finished')]
        self.assertEqual(scoped, [('native_packet_discarded', first['packet_id']),
                                  ('native_packet_finished', next_packet['packet_id'])])


if __name__ == '__main__':
    unittest.main()
