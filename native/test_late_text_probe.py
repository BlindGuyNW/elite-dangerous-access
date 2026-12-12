"""Invented byte fixtures only; no process, game, input or NVDA operations."""
from collections import deque
import struct
from threading import RLock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from native.test_current_menu_probe import MemoryFixture
from native.current_menu_probe import BUILD_ID, Limits, VT
from native.help_menu_probe import TEXT_BRIDGE_VTABLE, TEXT_INSTANCE_VTABLE
from native.late_text_probe import read_late_text, read_late_text_batch
from native.menu_discovery import DiscoveryPacket
from native.menu_watch_probe import WatchReads
from native.module_watch import ModuleWatchReads, ModuleWatchSession


class LateTextMemory(MemoryFixture):
    def __init__(self, paragraphs=('Fresh fixture text',)):
        super().__init__()
        self.build_id = BUILD_ID
        self.packet_id = 1
        self.add_field(paragraphs)

    def add_field(self, paragraphs):
        self.text_display = self.node('inventedField', kind='text')
        self.text_as3, self.text_owner_slot = self.alloc(0x300), self.alloc(8)
        self.pack(self.text_owner_slot, '<Q', self.text_as3)
        self.pack(self.text_as3, '<Q', self.module_base + TEXT_INSTANCE_VTABLE)
        self.pack(self.text_as3 + 0x28, '<Q', self.traits)
        self.pack(self.text_as3 + 0x88, '<Q', self.text_display)
        self.pack(self.text_display + 0x6d, '<B', 0x52)
        self.pack(self.text_display + 0x148, '<4Q', self.module_base + TEXT_BRIDGE_VTABLE,
                  self.text_as3, 0, self.text_display)
        self.set_paragraphs(paragraphs)

    def set_paragraphs(self, texts):
        self.view, self.document = self.alloc(0x18), self.alloc(0x28)
        self.array = self.alloc(len(texts) * 8) if texts else 0
        self.pack(self.text_display + 0xe0, '<Q', self.view)
        self.pack(self.view + 0x10, '<Q', self.document)
        self.pack(self.document + 0x18, '<2Q', self.array, len(texts))
        self.paragraphs, self.buffers = [], []
        for index, text in enumerate(texts):
            data = (text + '\0').encode('utf-16-le')
            paragraph, buffer = self.alloc(16), self.alloc(len(data))
            self.pack(self.array + index * 8, '<Q', paragraph)
            self.pack(paragraph, '<2Q', buffer, len(data) // 2)
            self.data[buffer:buffer + len(data)] = data
            self.paragraphs.append(paragraph)
            self.buffers.append(buffer)

    def prepare(self, *, recheck=True, limits=None):
        self.events = []
        io = WatchReads(self, limits or Limits(), self.events.append)
        packet = DiscoveryPacket(io, self.module_base)
        item = packet.instance(self.text_as3, self.text_owner_slot, text=True)
        if recheck:
            io.recheck()
        return packet, item, io


class LateTextTests(unittest.TestCase):
    def wire_reader(self, memory, window):
        session = object.__new__(ModuleWatchSession)
        session.game = {'pid': 7, 'creation': 8}
        session.build_id, session.module_base = memory.build_id, memory.module_base
        session.packet_id = session.command_id = 1
        session.pending_commands, session._packet_command_limit = 0, Limits().max_requests
        session.closed = session.connection_failed = False
        session.lock, session._pipelined = RLock(), None
        session.max_pipeline_reads = window
        wire, writes = deque(), []

        def write(data):
            self.assertFalse(wire)
            lines = data.splitlines()
            writes.append(lines)
            wire.extend(lines)

        def next_record():
            verb, *args = wire.popleft().split()
            payload = {'pid': 7, 'creation_filetime': '8', 'build_id': BUILD_ID,
                       'packet_id': 1, 'command_id': session.command_id}
            if verb == 'end':
                self.assertEqual(args, ['1'])
                self.assertFalse(wire)
                return {'kind': 'native_packet_finished', 'payload': {
                    **payload, 'pending': False, 'validated': True,
                    'commands': session.pending_commands, 'first_command_id': 2,
                    'last_command_id': session.command_id - 1, 'atomic_snapshot': False, 'aba_excluded': False,
                    'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3',
                    'anchor_validation': 'per_request_and_end', 'identity_and_file_verified_at_end': True}}
            self.assertEqual(verb, 'read')
            address, size, slot, owner, span = map(int, args)
            raw = memory.read(address, size, slot, owner, span)
            return {'kind': 'native_pending_sample', 'payload': {
                **payload, 'pending': True, 'validated': False,
                'mapping_validation': 'packet_observed_pages_ranges_end_pending_v3',
                'address': hex(address), 'size': size, 'owner_address': hex(slot), 'expected_owner': hex(owner),
                'bytes_hex': raw.hex(), 'double_read_equal': True, 'owner_anchor_checked': True}}

        session.child = SimpleNamespace(poll=lambda: None, stdin=SimpleNamespace(write=write, flush=Mock()))
        session._next = next_record
        events = []
        io = ModuleWatchReads(session, Limits(), events.append)
        packet = DiscoveryPacket(io, memory.module_base)
        item = packet.instance(memory.text_as3, memory.text_owner_slot, text=True)
        io.recheck()
        return packet, item, io, writes, events

    def test_pipeline_keeps_exact_wire_reads_and_original_end(self):
        def run(window):
            memory = LateTextMemory(tuple(f'paragraph {index}' for index in range(6)))
            packet, item, io, writes, events = self.wire_reader(memory, window)
            start = len(writes)
            result = read_late_text(packet, item, io=io)
            late_writes = writes[start:]
            end = io.session.end()
            self.assertEqual(writes[-1], ['end 1'])
            self.assertEqual(end['commands'], io.count)
            self.assertIsNone(io.session.packet_id)
            self.assertFalse(io.session.connection_failed)
            return result, late_writes, events, io.saved, end

        serial, batched = run(1), run(16)
        self.assertEqual(serial[0], batched[0])
        self.assertEqual(serial[3:], batched[3:])
        self.assertEqual([line for group in serial[1] for line in group],
                         [line for group in batched[1] for line in group])
        self.assertEqual(len(serial[1]) - len(batched[1]), 21)
        groups = [e for e in batched[2] if e['phase'] == 'late_text_recheck' and e['event'] == 'dispatched']
        self.assertEqual([e['request_count'] for e in groups], [16, 7])

    def test_value_mismatch_marks_dispatched_pipe_failed_without_output(self):
        memory = LateTextMemory()
        packet, item, io, writes, events = self.wire_reader(memory, 16)

        def change_array(address, size, count):
            if address == memory.document + 0x18 and count == 2:
                memory.pack(address + 8, '<Q', 2)

        memory.on_read = change_array
        with self.assertRaisesRegex(ValueError, 'packet_value_changed'):
            read_late_text(packet, item, io=io)
        self.assertTrue(io.session.connection_failed)
        self.assertEqual(io.phase, 'end_recheck')
        self.assertEqual(events[-1]['event'], 'failed')
        self.assertEqual(events[-1]['phase'], 'late_text_recheck')
        self.assertGreater(len(writes[-1]), 1)
        self.assertNotIn(['end 1'], writes)

    def test_text_is_last_and_each_dependency_is_actually_rechecked(self):
        memory = LateTextMemory(('새 문구\r', 'second 😀'))
        packet, item, io = memory.prepare()
        old_saved = dict(io.saved)
        before = io.count
        self.assertNotIn(memory.document + 0x18, memory.counts)
        result = read_late_text(packet, item, io=io)
        self.assertEqual(result['text'], '새 문구\rsecond 😀')
        self.assertTrue(result['dependency_rechecks_complete'])
        self.assertEqual(result['state'], 'pending_native_packet_end')
        self.assertFalse(result['native_packet_end_validated'])
        self.assertFalse(result['product_eligible'])
        self.assertFalse(result['atomic_snapshot'])
        self.assertTrue(result['caller_chain_recheck_required'])
        self.assertTrue(result['caller_coordinator_recheck_required'])
        self.assertEqual(io.phase, 'end_recheck')
        self.assertTrue(all(io.saved[key] == value for key, value in old_saved.items()))
        self.assertEqual(memory.counts[memory.document + 0x18], 2)
        self.assertEqual(result['first_request_id'], before + 1)
        attempts = [x for x in memory.events if x['event'] == 'attempt' and x['request_id'] > before]
        self.assertEqual({x['phase'] for x in attempts}, {'late_text_collection', 'late_text_recheck'})
        for dependency in result['dependencies']:
            self.assertEqual(dependency['recheck_reads'], 1)
            self.assertGreaterEqual(dependency['collection_reads'], 1)

    def test_empty_document_and_zero_unit_paragraph_remain_empty(self):
        for texts in ((), ('x',)):
            with self.subTest(texts=texts):
                memory = LateTextMemory(texts)
                if texts:
                    memory.pack(memory.paragraphs[0], '<2Q', 0, 0)
                packet, item, io = memory.prepare()
                result = read_late_text(packet, item, io=io)
                self.assertEqual(result['text'], '')
                self.assertEqual(result['text_identity']['total_utf16_units'], 0)

    def test_unread_body_may_change_before_late_collection(self):
        memory = LateTextMemory(('not previously sampled',))
        packet, item, io = memory.prepare()
        old_document = memory.document
        memory.set_paragraphs(('current body',))
        result = read_late_text(packet, item, io=io)
        self.assertEqual(result['text'], 'current body')
        self.assertEqual(result['text_identity']['document'], hex(memory.document))
        self.assertNotIn(old_document + 0x18, memory.counts)

    def test_closed_or_replaced_native_batch_cannot_return_text(self):
        memory = LateTextMemory()
        packet, item, io = memory.prepare()
        memory.packet_id = None
        with self.assertRaisesRegex(ValueError, 'native_packet_not_open'):
            read_late_text(packet, item, io=io)
        memory = LateTextMemory()
        packet, item, io = memory.prepare()
        def change_packet(address, size, count):
            if address == memory.buffers[0] and count == 1:
                memory.packet_id = 2
        memory.on_read = change_packet
        with self.assertRaisesRegex(ValueError, 'native_packet_changed'):
            read_late_text(packet, item, io=io)

    def test_preserves_embedded_nul_and_strips_only_one_terminal_nul(self):
        memory = LateTextMemory(('a\0b\0',))
        packet, item, io = memory.prepare()
        self.assertEqual(read_late_text(packet, item, io=io)['text'], 'a\0b\0')

    def test_rejects_missing_prior_recheck_and_foreign_reader_before_reads(self):
        memory = LateTextMemory()
        packet, item, io = memory.prepare(recheck=False)
        before = io.count
        with self.assertRaisesRegex(ValueError, 'prior_recheck_required'):
            read_late_text(packet, item, io=io)
        self.assertEqual(io.count, before)
        other = WatchReads(memory, Limits())
        with self.assertRaisesRegex(ValueError, 'reader_mismatch'):
            read_late_text(packet, item, io=other)
        self.assertEqual(other.count, 0)

    def test_rejects_foreign_build_module_and_unowned_instance(self):
        for kind in ('build', 'base', 'item'):
            with self.subTest(kind=kind):
                memory = LateTextMemory()
                packet, item, io = memory.prepare()
                if kind == 'build': memory.build_id = 'other'
                elif kind == 'base': memory.module_base += 0x10000
                else:
                    item = dict(item, owner_slot=item['owner_slot'] + 8)
                with self.assertRaises(ValueError):
                    read_late_text(packet, item, io=io)

    def test_as3_type_traits_bridge_display_and_parent_changes_are_rejected(self):
        mutations = (
            lambda m: m.pack(m.text_as3, '<Q', m.module_base + 0x04e15b00),
            lambda m: m.pack(m.text_as3 + 0x28, '<Q', m.traits + 8),
            lambda m: m.pack(m.text_display + 0x148, '<Q', m.module_base + VT['movieclip_bridge']),
            lambda m: m.pack(m.text_as3 + 0x88, '<Q', m.text_display + 8),
            lambda m: m.pack(m.text_display + 0x38, '<Q', 0x10000),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                memory = LateTextMemory()
                packet, item, io = memory.prepare()
                mutate(memory)
                with self.assertRaises(Exception):
                    read_late_text(packet, item, io=io)
                self.assertEqual(io.phase, 'end_recheck')
                self.assertNotIn(memory.document + 0x18, memory.counts)

    def test_doc_array_replacement_during_body_is_rejected_even_same_text(self):
        memory = LateTextMemory()
        packet, item, io = memory.prepare()
        replacement = memory.alloc(8)
        memory.pack(replacement, '<Q', memory.paragraphs[0])
        def mutate(address, size, count):
            if address == memory.buffers[0] and count == 1:
                memory.pack(memory.document + 0x18, '<Q', replacement)
        memory.on_read = mutate
        with self.assertRaisesRegex(ValueError, 'packet_value_changed'):
            read_late_text(packet, item, io=io)
        self.assertEqual(io.phase, 'end_recheck')

    def test_buffer_bytes_changed_on_immediate_recheck_are_rejected(self):
        memory = LateTextMemory(('original',))
        packet, item, io = memory.prepare()
        def mutate(address, size, count):
            if address == memory.buffers[0] and count == 2:
                memory.data[address:address + 2] = 'X'.encode('utf-16-le')
        memory.on_read = mutate
        with self.assertRaisesRegex(ValueError, 'packet_value_changed'):
            read_late_text(packet, item, io=io)

    def test_changed_duplicate_paragraph_under_different_owner_is_rejected(self):
        memory = LateTextMemory(('first', 'second'))
        first = memory.paragraphs[0]
        memory.pack(memory.array + 8, '<Q', first)
        packet, item, io = memory.prepare()
        def mutate(address, size, count):
            if address == first and count == 2:
                memory.pack(first, '<Q', memory.buffers[1])
        memory.on_read = mutate
        with self.assertRaisesRegex(ValueError, 'overlapping_bytes_changed'):
            read_late_text(packet, item, io=io)

    def test_stable_duplicate_pointer_is_recorded_without_inventing_identity(self):
        memory = LateTextMemory(('one', 'two'))
        memory.pack(memory.array + 8, '<Q', memory.paragraphs[0])
        packet, item, io = memory.prepare()
        result = read_late_text(packet, item, io=io)
        self.assertEqual(result['text'], 'oneone')
        paragraphs = result['text_identity']['paragraphs']
        self.assertEqual(paragraphs[0]['address'], paragraphs[1]['address'])
        self.assertNotEqual(paragraphs[0]['owner_slot'], paragraphs[1]['owner_slot'])

    def test_previously_read_body_is_not_reset_to_make_replacement_pass(self):
        memory = LateTextMemory()
        packet, item, io = memory.prepare()
        io.read(memory.document + 0x18, 8, memory.view + 0x10, memory.document, 0x28)
        io.recheck()
        replacement = memory.alloc(8)
        memory.pack(replacement, '<Q', memory.paragraphs[0])
        memory.pack(memory.document + 0x18, '<Q', replacement)
        # The previous 8-byte query overlaps this slice's 16-byte query.
        with self.assertRaisesRegex(ValueError, 'overlapping_bytes_changed'):
            read_late_text(packet, item, io=io)

    def test_prior_object_snapshot_overlap_is_also_compared(self):
        memory = LateTextMemory()
        packet, item, io = memory.prepare()
        io.object_fields(memory.text_display, VT['text'], ((0xe0, 8),))
        io.recheck()
        memory.set_paragraphs(('new backing document',))
        with self.assertRaisesRegex(ValueError, 'overlapping_bytes_changed'):
            read_late_text(packet, item, io=io)

    def test_owner_slot_change_is_not_recovered_by_using_old_pointer(self):
        memory = LateTextMemory()
        packet, item, io = memory.prepare()
        def mutate(address, size, count):
            if address == memory.buffers[0] and count == 1:
                memory.pack(memory.text_owner_slot, '<Q', 0)
        memory.on_read = mutate
        with self.assertRaisesRegex(Exception, 'owner_anchor_mismatch'):
            read_late_text(packet, item, io=io)

    def test_full_qword_counts_and_tagged_pointers_reject_before_body(self):
        mutations = (
            lambda m: m.pack(m.document + 0x20, '<Q', 2**32 + 1),
            lambda m: m.pack(m.document + 0x18, '<Q', m.array | 1),
            lambda m: m.pack(m.array, '<Q', m.paragraphs[0] | 1),
            lambda m: m.pack(m.paragraphs[0] + 8, '<Q', 2**32 + 1),
            lambda m: m.pack(m.paragraphs[0], '<Q', m.buffers[0] | 1),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                memory = LateTextMemory()
                mutate(memory)
                packet, item, io = memory.prepare()
                with self.assertRaises(ValueError):
                    read_late_text(packet, item, io=io)
                self.assertNotIn(memory.buffers[0], memory.counts)

    def test_bad_utf16_and_total_units_do_not_return_partial_text(self):
        memory = LateTextMemory(('bad',))
        memory.data[memory.buffers[0]:memory.buffers[0] + 2] = b'\x00\xd8'
        packet, item, io = memory.prepare()
        with self.assertRaises(UnicodeDecodeError):
            read_late_text(packet, item, io=io)
        memory = LateTextMemory(('abc', 'def'))
        packet, item, io = memory.prepare(limits=Limits(max_text_units=7))
        with self.assertRaisesRegex(ValueError, 'unit_count_limit'):
            read_late_text(packet, item, io=io)

    def test_request_and_deadline_budgets_apply_to_uncached_reads(self):
        memory = LateTextMemory()
        packet, item, io = memory.prepare()
        io.count = io.limits.max_requests
        with self.assertRaisesRegex(ValueError, 'request_budget_exceeded'):
            read_late_text(packet, item, io=io)
        memory = LateTextMemory()
        packet, item, io = memory.prepare()
        with patch('native.current_menu_probe.time.monotonic', return_value=io.started + io.limits.max_seconds + 1):
            with self.assertRaisesRegex(ValueError, 'time_budget_exceeded'):
                read_late_text(packet, item, io=io)

    def test_separate_packets_can_change_but_same_packet_keeps_original_bytes(self):
        memory = LateTextMemory(('first',))
        packet, item, io = memory.prepare()
        first = read_late_text(packet, item, io=io)
        memory.set_paragraphs(('second',))
        with self.assertRaisesRegex(ValueError, 'packet_value_changed'):
            read_late_text(packet, item, io=io)
        second_packet, second_item, second_io = memory.prepare()
        second = read_late_text(second_packet, second_item, io=second_io)
        memory.set_paragraphs(('third',))
        third_packet, third_item, third_io = memory.prepare()
        third = read_late_text(third_packet, third_item, io=third_io)
        self.assertEqual([x['text'] for x in (first, second, third)], ['first', 'second', 'third'])
        self.assertEqual(len({x['text_identity']['document'] for x in (first, second, third)}), 3)


if __name__ == '__main__':
    unittest.main()
