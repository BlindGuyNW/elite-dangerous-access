"""Same reads and strict cross-field byte guards, with one late-slice ledger."""
import unittest

from native.test_late_text_probe import LateTextMemory
from native.current_menu_probe import Limits
from native.late_text_probe import read_late_text, read_late_text_batch
from native.menu_discovery import DiscoveryPacket
from native.menu_watch_probe import WatchReads


def two_fields():
    memory = LateTextMemory(('First text\r',))
    first = dict(as3=memory.text_as3, owner_slot=memory.text_owner_slot,
                 paragraph=memory.paragraphs[0], buffer=memory.buffers[0])
    memory.add_field(('Second text 😀',))
    second = dict(as3=memory.text_as3, owner_slot=memory.text_owner_slot,
                  paragraph=memory.paragraphs[0], buffer=memory.buffers[0])
    events = []
    io = WatchReads(memory, Limits(), events.append)
    packet = DiscoveryPacket(io, memory.module_base)
    items = [(packet, packet.instance(field['as3'], field['owner_slot'], text=True))
             for field in (first, second)]
    io.recheck()
    events.clear()
    return memory, first, second, items, io, events


class LateTextBatchTests(unittest.TestCase):
    def test_batch_retains_every_serial_read_recheck_and_field_dependency(self):
        _memory, _, _, items, io, serial_events = two_fields()
        serial = [read_late_text(packet, item, io=io) for packet, item in items]
        saved = dict(io.saved)
        _memory, _, _, items, io, batch_events = two_fields()
        batch = read_late_text_batch(items, io=io)
        self.assertEqual(batch, serial)
        self.assertEqual(dict(io.saved), saved)
        signature = lambda rows: [(r['phase'], r['kind'], r['event'], r.get('request')) for r in rows]
        self.assertEqual(signature(batch_events), signature(serial_events))
        self.assertEqual(io.phase, 'end_recheck')
        self.assertTrue(all(row['dependency_rechecks_complete'] for row in batch))
        self.assertFalse(any(row['native_packet_end_validated'] for row in batch))

    def test_repeated_field_is_rechecked_and_reports_prior_field_reads(self):
        _memory, _, _, items, io, _events = two_fields()
        first, second = read_late_text_batch([items[0], items[0]], io=io)
        self.assertEqual(first['text'], second['text'])
        self.assertGreater(first['new_dependency_count'], 0)
        self.assertEqual(second['new_dependency_count'], 0)
        self.assertEqual(first['last_request_id'] + 1, second['first_request_id'])
        self.assertTrue(all(d['recheck_reads'] == 1 for d in second['dependencies']))

    def test_research_prefix_reads_and_rechecks_whole_paragraphs_from_a_long_document(self):
        paragraphs = [f'Paragraph {index}\r' for index in range(101)]
        memory = LateTextMemory(paragraphs)
        packet, item, io = memory.prepare()
        result, = read_late_text_batch([(packet, item)], io=io, allow_prefix=True)
        identity = result['text_identity']
        count = io.limits.max_paragraphs
        self.assertEqual(result['text'], ''.join(paragraphs[:count]))
        self.assertEqual(identity['paragraph_count'], 101)
        self.assertEqual(len(identity['paragraphs']), count)
        self.assertFalse(identity['text_complete'])
        self.assertEqual(identity['text_stop_reason'], 'late_text_paragraph_count_limit')
        self.assertTrue(result['dependency_rechecks_complete'])
        self.assertFalse(result['product_eligible'])
        self.assertTrue(all(memory.counts[buffer] == 2 for buffer in memory.buffers[:count]))
        self.assertTrue(all(buffer not in memory.counts for buffer in memory.buffers[count:]))

    def test_research_prefix_stops_before_the_next_oversized_paragraph(self):
        memory = LateTextMemory(('Short', 'Oversized 😀'))
        packet, item, io = memory.prepare(limits=Limits(max_text_units=6))
        result, = read_late_text_batch([(packet, item)], io=io, allow_prefix=True)
        self.assertEqual(result['text'], 'Short')
        self.assertEqual(result['text_identity']['text_stop_reason'], 'late_text_unit_count_limit')
        self.assertFalse(result['text_identity']['text_complete'])
        self.assertEqual(memory.counts[memory.paragraphs[1]], 2)
        self.assertNotIn(memory.buffers[1], memory.counts)

        memory = LateTextMemory(('Short', 'Oversized 😀'))
        packet, item, io = memory.prepare(limits=Limits(max_text_units=6))
        with self.assertRaisesRegex(ValueError, 'late_text_unit_count_limit'):
            read_late_text_batch([(packet, item)], io=io)

    def test_overlapping_different_field_buffer_cannot_change_earlier_bytes(self):
        memory, first, second, items, io, _events = two_fields()
        # Second field uses a suffix of the first field's buffer. Its different
        # anchored key must still agree with bytes read for the earlier field.
        shared = first['buffer'] + 2
        memory.pack(second['paragraph'], '<2Q', shared, len('irst text\r\0'))
        def change(address, _size, count):
            if address == shared and count == 1:
                memory.pack(shared, '<H', ord('Z'))
        memory.on_read = change
        with self.assertRaisesRegex(ValueError, 'late_text_overlapping_bytes_changed'):
            read_late_text_batch(items, io=io)

    def test_packet_replacement_during_second_field_discards_batch(self):
        memory, _first, second, items, io, _events = two_fields()
        def change(address, _size, _count):
            if address == second['buffer']:
                memory.packet_id = 2
        memory.on_read = change
        with self.assertRaisesRegex(ValueError, 'native_packet_changed'):
            read_late_text_batch(items, io=io)

    def test_changed_second_field_at_immediate_recheck_discards_batch(self):
        memory, _first, second, items, io, _events = two_fields()
        def change(address, _size, count):
            if address == second['buffer'] and count == 2:
                memory.pack(address, '<H', ord('X'))
        memory.on_read = change
        with self.assertRaisesRegex(ValueError, 'packet_value_changed'):
            read_late_text_batch(items, io=io)

    def test_missing_prior_recheck_and_invalid_batch_are_rejected_before_reads(self):
        memory, _first, _second, items, io, _events = two_fields()
        before = io.count
        for value in (items * 129, [items[0] + (None,)], iter(items)):
            with self.assertRaisesRegex(ValueError, 'batch_items_invalid'):
                read_late_text_batch(value, io=io)
        io.phase = 'discovery'
        with self.assertRaisesRegex(ValueError, 'prior_recheck_required'):
            read_late_text_batch(items, io=io)
        self.assertEqual(io.count, before)
        self.assertEqual(read_late_text_batch([], io=io), [])


if __name__ == '__main__':
    unittest.main()
