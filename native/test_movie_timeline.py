"""Pure byte fixtures. No game, process, input, output transport, or saved PID."""
import struct
import unittest

from native.movie_timeline import (BUILD_ID, DEFINITION_VTABLE_RVA, DISPLAY_VTABLE_RVA,
                            TimelineError, read_movie_timeline)


class Memory:
    def __init__(self, *, frame=29, entries=None, capacity=8):
        self.base = 0x140000000
        self.display, self.slot, self.definition, self.table = 0x20000, 0x10000, 0x30000, 0x40000
        self.data, self.requests = {}, []
        self.hook = None
        self.put(self.slot, struct.pack("<Q", self.display))
        self.put(self.display, struct.pack("<Q", self.base + DISPLAY_VTABLE_RVA))
        self.put(self.display + 0x110, struct.pack("<QII", self.definition, 1, frame))
        self.put(self.definition, bytes(0x30))
        self.put(self.definition, struct.pack("<Q", self.base + DEFINITION_VTABLE_RVA))
        self.put(self.definition + 0x28, struct.pack("<Q", self.table))
        if entries is None:
            entries = [(1, "focusDisabled", 38, 1, 3), (2, "idle", 10, 1, -1),
                       (3, "focus", 20, 1, 2), (5, "select", 30, 1, 6),
                       (6, "disabled", 0, 1, -1)]
        self.put(self.table, struct.pack("<QQ", len(entries), capacity - 1))
        for index in range(capacity):
            self.put(self.table + 0x10 + 32 * index, struct.pack("<q", -2) + bytes(24))
        for index, name, label_frame, tag, meta in entries:
            storage = 0x50000 + 0x100 * index
            raw = name.encode("utf-8") + b"\0" if isinstance(name, str) else name
            self.put(storage, bytes(12) + raw + bytes(max(0, 128 - len(raw))))
            self.put(self.table + 0x10 + 32 * index,
                     struct.pack("<qQQII", meta, 0, storage | tag, label_frame, 0))

    def put(self, address, data):
        self.data.update({address + i: value for i, value in enumerate(data)})

    def raw(self, address, size):
        return bytes(self.data[address + i] for i in range(size))

    def read(self, address, size, slot, owner, span):
        request = (address, size, slot, owner, span)
        self.requests.append(request)
        if self.hook:
            self.hook(request)
        actual = struct.unpack("<Q", self.raw(slot, 8))[0]
        if actual != owner:
            raise RuntimeError("fixture_owner_changed")
        assert owner <= address and address + size <= owner + span
        return self.raw(address, size)

    def parse(self, **options):
        args = dict(build_id=BUILD_ID, module_base=self.base, display=self.display, display_owner_slot=self.slot)
        args.update(options)
        return read_movie_timeline(self.read, **args)


class MovieTimelineTests(unittest.TestCase):
    def test_actual_table_shape_selects_highest_prior_frame_without_focus_claim(self):
        result = Memory().parse()
        self.assertEqual(result, {
            "frame_zero_based": 29, "current_frame": 30,
            "labels": [{"label": n, "frame_zero_based": f} for n, f in
                       (("disabled", 0), ("idle", 10), ("focus", 20), ("select", 30), ("focusDisabled", 38))],
            "current_label": "focus", "current_frame_label": None})
        self.assertFalse({"focused", "selected", "product_eligible"} & result.keys())

    def test_exact_label_and_between_label_frames_are_distinct(self):
        for frame, current, exact in ((0, "disabled", "disabled"), (19, "idle", None),
                                      (20, "focus", "focus"), (30, "select", "select"),
                                      (48, "focusDisabled", None)):
            with self.subTest(frame=frame):
                result = Memory(frame=frame).parse()
                self.assertEqual((result["current_label"], result["current_frame_label"]), (current, exact))
                self.assertEqual(result["current_frame"], frame + 1)

    def test_before_first_label_is_known_none(self):
        result = Memory(frame=3, entries=[(0, "later", 5, 1, -1)]).parse()
        self.assertIsNone(result["current_label"])
        self.assertIsNone(result["current_frame_label"])

    def test_verified_empty_table_is_not_null_unknown_table(self):
        result = Memory(entries=[], capacity=1).parse()
        self.assertEqual(result["labels"], [])
        self.assertIsNone(result["current_label"])
        memory = Memory()
        memory.put(memory.definition + 0x28, bytes(8))
        with self.assertRaisesRegex(TimelineError, "invalid_frame_label_table"):
            memory.parse()

    def test_tag_bits_are_masked_only_for_char_address_not_owner(self):
        for tag in range(4):
            with self.subTest(tag=tag):
                memory = Memory(frame=7, entries=[(0, "메뉴😀", 7, tag, -1)])
                result = memory.parse()
                self.assertEqual(result["current_frame_label"], "메뉴😀")
                string_reads = [r for r in memory.requests if r[2] == memory.table + 0x20]
                self.assertEqual(string_reads, [(0x5000c, 32, memory.table + 0x20, 0x50000 | tag, 12 - tag + 128)])

    def test_string_chunk_boundary_and_last_permitted_nul(self):
        for size in (31, 32, 63, 127):
            with self.subTest(size=size):
                memory = Memory(entries=[(0, "x" * size, 0, 3, -1)])
                self.assertEqual(memory.parse()["current_label"], "x" * size)
                strings = [r for r in memory.requests if r[2] == memory.table + 0x20]
                self.assertLessEqual(sum(r[1] for r in strings), 128)
                self.assertLessEqual(max(r[0] + r[1] for r in strings), 0x5000c + 128)

    def test_custom_lower_byte_bound_uses_partial_final_chunk(self):
        memory = Memory(entries=[(0, "x" * 34, 0, 1, -1)])
        self.assertEqual(memory.parse(max_label_bytes=35)["current_label"], "x" * 34)
        self.assertEqual([r[1] for r in memory.requests if r[2] == memory.table + 0x20], [32, 3])

    def test_utf8_is_checked_before_nul_only(self):
        memory = Memory(entries=[(0, b"valid\0\xff", 0, 1, -1)])
        self.assertEqual(memory.parse()["current_label"], "valid")
        for raw, reason in ((b"\xff\0", "invalid_utf8"), (b"\xc0\x80\0", "invalid_utf8"),
                            (b"\xed\xa0\x80\0", "invalid_utf8"), (b"\0", "empty"),
                            (b"x" * 128, "unterminated"), (b"x" * 128 + b"\0", "unterminated")):
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(TimelineError, "frame_label_" + reason):
                    Memory(entries=[(0, raw, 0, 1, -1)]).parse()

    def test_duplicate_names_fail_even_at_distinct_frames(self):
        with self.assertRaisesRegex(TimelineError, "duplicate_frame_label"):
            Memory(entries=[(0, "idle", 0, 1, -1), (1, "idle", 30, 1, -1)]).parse()

    def test_duplicate_frames_fail_even_when_they_are_in_the_future(self):
        for duplicate_frame in (0, 40):
            with self.subTest(frame=duplicate_frame):
                with self.assertRaisesRegex(TimelineError, "duplicate_label_frame"):
                    Memory(entries=[(0, "a", duplicate_frame, 1, -1), (1, "b", duplicate_frame, 1, -1)]).parse()

    def test_empty_bucket_payload_is_never_interpreted(self):
        memory = Memory(entries=[])
        memory.put(memory.table + 0x20, struct.pack("<QII", (1 << 64) - 1, (1 << 32) - 1, 0))
        self.assertEqual(memory.parse()["labels"], [])
        self.assertEqual(len(memory.requests), 5)

    def test_bucket_metadata_is_not_invented_as_a_link_graph(self):
        # Static getter uses exactly meta != -2, not a chain range/cycle test.
        for meta in (-3, 0, 3000):
            with self.subTest(meta=meta):
                result = Memory(entries=[(0, "token", 0, 1, meta)]).parse()
                self.assertEqual(result["current_label"], "token")

    def test_count_mismatch_rejects_before_reading_strings(self):
        memory = Memory()
        memory.put(memory.table, struct.pack("<Q", 4))
        with self.assertRaisesRegex(TimelineError, "frame_label_count_mismatch"):
            memory.parse()
        self.assertFalse(any(r[0] >= 0x50000 for r in memory.requests))

    def test_capacity_and_count_overflow_are_bounded_before_full_table_read(self):
        for count, last, error in ((1, 64, "bucket_limit"), (1, (1 << 64) - 1, "bucket_limit"),
                                  (9, 7, "count_exceeds_capacity"), ((1 << 64) - 1, 7, "count_exceeds_capacity")):
            with self.subTest(count=count, last=last):
                memory = Memory()
                memory.put(memory.table, struct.pack("<QQ", count, last))
                with self.assertRaisesRegex(TimelineError, "frame_label_" + error):
                    memory.parse()
                self.assertEqual(len(memory.requests), 4)

    def test_64_buckets_are_permitted_and_lower_caller_bound_is_enforced(self):
        memory = Memory(entries=[(63, "last", 0, 1, -1)], capacity=64)
        self.assertEqual(memory.parse()["current_label"], "last")
        self.assertIn((memory.table, 2064, memory.definition + 0x28, memory.table, 2064), memory.requests)
        with self.assertRaisesRegex(TimelineError, "bucket_limit"):
            Memory().parse(max_buckets=7)

    def test_header_change_between_bounded_header_and_full_table_fails(self):
        memory = Memory()
        def change(request):
            if request[0] == memory.table and request[1] > 16:
                memory.put(memory.table, struct.pack("<Q", 4))
        memory.hook = change
        with self.assertRaisesRegex(TimelineError, "frame_label_header_changed"):
            memory.parse()

    def test_wrong_vtables_and_null_or_unaligned_definition_fail(self):
        for address, raw, error in ((0x20000, struct.pack("<Q", 1), "display_vtable_mismatch"),
                                    (0x30000, struct.pack("<Q", 1), "definition_vtable_mismatch"),
                                    (0x20110, bytes(8), "invalid_timeline_definition"),
                                    (0x20110, struct.pack("<Q", 0x30001), "invalid_timeline_definition"),
                                    (0x30028, struct.pack("<Q", 0x40001), "invalid_frame_label_table")):
            with self.subTest(error=error, raw=raw):
                memory = Memory()
                memory.put(address, raw)
                with self.assertRaisesRegex(TimelineError, error):
                    memory.parse()

    def test_frame_conversion_overflow_is_rejected(self):
        with self.assertRaisesRegex(TimelineError, "current_frame_overflow"):
            Memory(frame=(1 << 32) - 1).parse()
        with self.assertRaisesRegex(TimelineError, "label_frame_overflow"):
            Memory(entries=[(0, "invalid", (1 << 32) - 1, 1, -1)]).parse()
        self.assertEqual(Memory(frame=(1 << 32) - 2).parse()["current_frame"], (1 << 32) - 1)

    def test_invalid_string_pointer_and_range_overflow_fail_without_read(self):
        for pointer in (0, 1, 2, 3, (1 << 47) - 4, (1 << 64) - 1):
            with self.subTest(pointer=pointer):
                memory = Memory(entries=[(0, "x", 0, 1, -1)])
                memory.put(memory.table + 0x20, struct.pack("<Q", pointer))
                with self.assertRaises(TimelineError):
                    memory.parse()
                self.assertEqual(len(memory.requests), 5)

    def test_build_arguments_and_pointer_overflow_fail_before_reader(self):
        for options in ({"build_id": "unknown"}, {"module_base": True}, {"module_base": 0x140000001},
                        {"module_base": (1 << 47) - 0x10000}, {"display": 0}, {"display": 0x20001},
                        {"display_owner_slot": True}, {"max_buckets": 0}, {"max_buckets": 65},
                        {"max_label_bytes": 129}, {"max_label_bytes": True}):
            with self.subTest(options=options):
                memory = Memory()
                with self.assertRaises(TimelineError):
                    memory.parse(**options)
                self.assertEqual(memory.requests, [])
        memory = Memory()
        with self.assertRaisesRegex(TimelineError, "read_range_overflow"):
            memory.parse(display=(1 << 47) - 8)
        self.assertEqual(memory.requests, [])

    def test_short_or_wrong_type_reader_result_fails(self):
        memory = Memory()
        for result in (b"", bytes(7), bytes(9), bytearray(8), None, "12345678"):
            with self.subTest(result=result):
                with self.assertRaisesRegex(TimelineError, "short_or_nonbytes_read"):
                    read_movie_timeline(lambda *args: result, build_id=BUILD_ID, module_base=memory.base,
                                        display=memory.display, display_owner_slot=memory.slot)

    def test_callback_owner_failure_is_not_replaced_by_a_partial_result(self):
        memory = Memory()
        def change(request):
            if request[2] == memory.table + 0x40:
                memory.put(request[2], bytes(8))
        memory.hook = change
        with self.assertRaisesRegex(RuntimeError, "fixture_owner_changed"):
            memory.parse()


if __name__ == "__main__":
    unittest.main()
