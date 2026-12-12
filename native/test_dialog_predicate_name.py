"""Invented bytes and one closed recording only; no process or VM access."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import struct
import unittest
from unittest.mock import patch

from native.dialog_predicate_name import (
    BUILD_ID, IMAGE_SIZE, PROPERTY_ID, USER_LIMIT, VT, PredicateNameError,
    read_dialog_predicate_name,
)

ROOT = Path(__file__).resolve().parents[1]
RECORDING = ROOT / "runtime/sessions/20261103T141247Z-701a9641/internal/dialog-availability-namespace-01/reads.jsonl"
RECORDING_SHA256 = "916669409bca56966b32882b61bdff22c59279916d8c88c4a062f9877637cb46"


class Memory:
    def __init__(self):
        self.data = bytearray(0x100000)
        self.cursor, self.base = 0x10000, 0x140000000
        self.calls, self.hook = [], None
        self.slot = self.alloc(8)
        self.file, self.abc = self.alloc(0xb0), self.alloc(0x160)
        self.pool = self.alloc((PROPERTY_ID + 1) * 16)
        self.cache, self.ns_cache = self.alloc(5 * 8), self.alloc(3 * 8)
        self.name_node, self.name_data = self.alloc(40), self.alloc(128) + 1
        self.ns_set, self.ns_array = self.alloc(64), self.alloc(16)
        self.vm, self.default, self.other, self.uri = self.alloc(0x1e0), self.alloc(64), self.alloc(64), self.alloc(40)
        self.row = self.pool + PROPERTY_ID * 16
        self.pack(self.slot, "Q", self.file)
        for address, kind in ((self.file, "file"), (self.abc, "abc"), (self.ns_set, "namespace_set"),
                              (self.default, "namespace"), (self.other, "namespace")):
            self.pack(address, "Q", self.base + VT[kind])
        self.pack(self.file + 0xa0, "Q", self.abc)
        self.pack(self.abc + 0x148, "3Q", self.pool, PROPERTY_ID + 1, PROPERTY_ID + 1)
        self.pack(self.row, "4I", 1, 0xffffffff, 3, 2)
        self.pack(self.file + 0x58, "3Q", self.cache, 5, 5)
        self.pack(self.cache + 3 * 8, "Q", self.name_node)
        self.pack(self.name_node, "Q", self.name_data)
        self.name(b"selectable")
        self.pack(self.file + 0x40, "3Q", self.ns_cache, 3, 3)
        self.pack(self.ns_cache + 8, "Q", self.ns_set)
        self.pack(self.ns_set + 0x28, "3Q", self.ns_array, 2, 2)
        self.pack(self.ns_array, "2Q", self.other, self.default)
        self.pack(self.file + 0x28, "Q", self.vm)
        self.pack(self.vm + 0x1d8, "Q", self.default)
        for address in (self.default, self.other):
            self.pack(address + 0x28, "Q", 0xb0)  # Only low four bits are kind.
            self.pack(address + 0x38, "Q", self.uri)

    def alloc(self, size):
        address = self.cursor
        self.cursor += (size + 15) & ~15
        return address

    def pack(self, address, fmt, *values):
        struct.pack_into("<" + fmt, self.data, address, *values)

    def name(self, raw):
        self.pack(self.name_node + 32, "I", len(raw))
        self.data[self.name_data:self.name_data + len(raw)] = raw

    def read(self, address, size, slot, owner, span):
        self.calls.append((address, size, slot, owner, span))
        if self.hook:
            self.hook(self, address, size, slot, owner, span)
        if struct.unpack_from("<Q", self.data, slot)[0] != owner:
            raise ValueError("owner_anchor_changed")
        if not (owner <= address < address + size <= owner + span <= len(self.data)):
            raise ValueError("fixture_range_invalid")
        return bytes(self.data[address:address + size])

    def resolve(self, **kwargs):
        options = dict(build_id=BUILD_ID, module_base=self.base, abc_file=self.file, file_owner_slot=self.slot)
        options.update(kwargs)
        return read_dialog_predicate_name(self.read, **options)


class ClosedReplay:
    """A byte-union replay of one complete native packet, not a live reader."""
    def __init__(self, rows):
        self.data, self.samples = {}, []
        identities = [r["payload"] for r in rows if r["kind"] == "native_identity"]
        starts = [r["payload"] for r in rows if r["kind"] == "native_packet_started"]
        ends = [r["payload"] for r in rows if r["kind"] == "native_packet_finished"]
        if len(identities) != 1 or len(starts) != 1 or len(ends) != 1:
            raise ValueError("closed_packet_required")
        identity, start, end = identities[0], starts[0], ends[0]
        if (identity.get("image_sha256") != BUILD_ID or identity.get("module_size") != IMAGE_SIZE or
                end.get("validated") is not True or end.get("pending") is not False or
                end.get("identity_and_file_verified_at_end") is not True or
                end.get("anchor_validation") != "per_request_and_end" or
                end.get("mapping_validation") != "packet_first_use_and_end"):
            raise ValueError("closed_packet_unverified")
        expected = identity["pid"], identity["creation_filetime"], BUILD_ID, start["packet_id"]
        pending = []
        for row in rows:
            if row.get("source") != "native" or row.get("schema") != 1:
                raise ValueError("record_source_changed")
            p, kind = row["payload"], row["kind"]
            if kind in {"native_packet_started", "native_packet_finished", "native_pending_sample", "native_pending_object_snapshot"}:
                if (p.get("pid"), p.get("creation_filetime"), p.get("build_id"), p.get("packet_id")) != expected:
                    raise ValueError("record_identity_changed")
            if not kind.startswith("native_pending_"):
                continue
            if p.get("pending") is not True or p.get("validated") is not False:
                raise ValueError("pending_shape_invalid")
            pending.append(p["command_id"])
            if kind == "native_pending_sample":
                if p.get("double_read_equal") is not True or p.get("owner_anchor_checked") is not True:
                    raise ValueError("sample_unverified")
                raw = bytes.fromhex(p["bytes_hex"])
                if len(raw) != p["size"]:
                    raise ValueError("sample_size_mismatch")
                self.remember(int(p["address"], 0), raw)
                self.remember(int(p["owner_address"], 0), struct.pack("<Q", int(p["expected_owner"], 0)))
                self.samples.append(p)
            elif kind == "native_pending_object_snapshot":
                for field in p["fields"]:
                    if field.get("stable") is not True or field.get("error") is not None or field["first_hex"] != field["second_hex"]:
                        raise ValueError("object_field_unverified")
                    self.remember(int(p["object_address"], 0) + int(field["offset"], 0), bytes.fromhex(field["first_hex"]))
            else:
                raise ValueError("unsupported_pending_kind")
        if (pending != list(range(end["first_command_id"], end["last_command_id"] + 1)) or
                len(pending) != end["commands"] or start["command_id"] + 1 != pending[0] or
                end["command_id"] != pending[-1] + 1):
            raise ValueError("packet_commands_incomplete")
        self.base = int(identity["module_base"], 0)
        candidates = {(int(p["address"], 0), int(p["owner_address"], 0)) for p in self.samples
            if p["size"] >= 8 and int.from_bytes(bytes.fromhex(p["bytes_hex"])[:8], "little") == self.base + VT["file"]}
        if len(candidates) != 1:
            raise ValueError("unique_current_file_candidate_required")
        self.file, self.slot = candidates.pop()

    def remember(self, address, raw):
        for offset, value in enumerate(raw):
            if self.data.setdefault(address + offset, value) != value:
                raise ValueError("recorded_bytes_conflict")

    def read(self, address, size, slot, owner, span):
        if not owner <= address < address + size <= owner + span:
            raise ValueError("replay_range_invalid")
        try:
            anchor = bytes(self.data[slot + i] for i in range(8))
            result = bytes(self.data[address + i] for i in range(size))
        except KeyError as error:
            raise ValueError("uncaptured_replay_byte") from error
        if int.from_bytes(anchor, "little") != owner:
            raise ValueError("replay_owner_mismatch")
        return result


class PredicateNameTests(unittest.TestCase):
    def test_current_ids_are_derived_and_owner_slot_is_cache_entry(self):
        m = Memory()
        result = m.resolve()
        self.assertEqual(result["property_name"], "selectable")
        self.assertEqual(result["string_id"], 3)
        self.assertEqual(result["namespace"]["id"], 1)
        self.assertEqual(result["name_node"], hex(m.name_node))
        self.assertEqual(result["name_owner_slot"], hex(m.cache + 24))
        self.assertEqual(result["namespace"]["member_indices"], [1])
        self.assertEqual(result["namespace"]["kind_low4"], 0)
        self.assertTrue(result["namespace"]["kind_and_uri_same_object"])
        self.assertFalse(result["namespace"]["uri_node_contents_read"])
        self.assertIsNone(result["namespace"]["uri_text"])
        self.assertEqual(result["read_count"], 2 * len(result["dependencies"]))
        self.assertTrue(result["caller_recheck_required"])
        self.assertEqual(result["packet_validation"], "caller_required")
        self.assertFalse(result["product_eligible"])
        self.assertFalse(result["active_view_verified"])
        self.assertIsNone(result["current_focus"])
        self.assertIsNone(result["runtime_semantics"])
        self.assertTrue(all(address != m.uri for address, *_ in m.calls))

    def test_nonexample_indices_can_move_within_current_caches(self):
        m = Memory()
        m.pack(m.row, "4I", 2, 0xffffffff, 4, 2)
        m.pack(m.cache + 32, "Q", m.name_node)
        m.pack(m.ns_cache + 16, "Q", m.ns_set)
        result = m.resolve()
        self.assertEqual(result["string_id"], 4)
        self.assertEqual(result["namespace"]["id"], 2)
        self.assertEqual(result["name_owner_slot"], hex(m.cache + 32))

    def test_build_arguments_and_limits_fail_before_reads(self):
        for kwargs in ({"build_id": "0" * 64}, {"module_base": 1},
                       {"module_base": USER_LIMIT - 0x10000}, {"abc_file": 0},
                       {"file_owner_slot": USER_LIMIT - 4}, {"max_reads": True},
                       {"max_reads": 129}, {"max_seconds": 0}, {"max_seconds": 4},
                       {"max_seconds": float("nan")}, {"max_seconds": float("inf")},
                       {"max_seconds": True}):
            with self.subTest(kwargs=kwargs):
                m = Memory()
                with self.assertRaises(PredicateNameError):
                    m.resolve(**kwargs)
                self.assertFalse(m.calls)

    def test_each_supported_type_is_required(self):
        for member in ("file", "abc", "ns_set", "default"):
            with self.subTest(member=member):
                m = Memory()
                m.pack(getattr(m, member), "Q", m.base)
                with self.assertRaisesRegex(PredicateNameError, "vtable_mismatch"):
                    m.resolve()

    def test_multiname_kind_is_not_guessed(self):
        for kind in (0, 1, 3, 0x10002):
            m = Memory()
            m.pack(m.row + 12, "I", kind)
            with self.assertRaisesRegex(PredicateNameError, "unsupported_multiname_kind"):
                m.resolve()

    def test_exact_utf8_name_no_case_null_or_malformed_fallback(self):
        for raw in (b"Selectable", b"selectable\0", b"other", b"\xff", b"", b"x" * 129):
            m = Memory()
            m.name(raw)
            with self.subTest(raw=raw), self.assertRaises(PredicateNameError):
                m.resolve()

    def test_pool_and_cache_counts_and_indices_are_bounded(self):
        for target, offset, fmt, value in (
            ("abc", 0x150, "Q", PROPERTY_ID), ("abc", 0x158, "Q", 8193),
            ("file", 0x60, "Q", 0), ("file", 0x68, "Q", 8193),
            ("file", 0x48, "Q", 4), ("file", 0x50, "Q", 8193),
            ("row", 8, "I", 5), ("row", 0, "I", 3),
            ("ns_set", 0x30, "Q", 0), ("ns_set", 0x30, "Q", 65),
            ("ns_set", 0x38, "Q", 65), ("ns_set", 0x38, "Q", 1)):
            m = Memory()
            m.pack(getattr(m, target) + offset, fmt, value)
            with self.subTest(target=target, offset=offset, value=value), self.assertRaises(PredicateNameError):
                m.resolve()

    def test_pointer_alignment_and_overflow_rejected(self):
        for target, offset, value in (("file", 0xa0, 0), ("file", 0x58, 3),
            ("abc", 0x148, USER_LIMIT - 8), ("cache", 24, 1),
            ("name_node", 0, USER_LIMIT - 4), ("ns_cache", 8, 7),
            ("ns_set", 0x28, 2), ("ns_array", 0, 0),
            ("file", 0x28, 0), ("vm", 0x1d8, 5), ("default", 0x38, 0)):
            m = Memory()
            m.pack(getattr(m, target) + offset, "Q", value)
            with self.subTest(target=target, offset=offset), self.assertRaises(PredicateNameError):
                m.resolve()

    def test_same_kind_and_uri_in_distinct_namespace_are_not_enough(self):
        m = Memory()
        m.pack(m.ns_array + 8, "Q", m.other)
        self.assertEqual(m.data[m.default:m.default + 64], m.data[m.other:m.other + 64])
        with self.assertRaisesRegex(PredicateNameError, "default_namespace_not_direct_member"):
            m.resolve()

    def test_unknown_default_namespace_kind_is_not_supported(self):
        m = Memory()
        m.pack(m.default + 0x28, "B", 0xb1)
        with self.assertRaisesRegex(PredicateNameError, "unsupported_default_namespace_kind"):
            m.resolve()

    def test_owner_change_during_recheck_returns_no_evidence(self):
        m = Memory()
        initial_reads = len(Memory().resolve()["dependencies"])
        def change(memory, address, size, slot, owner, span):
            if len(memory.calls) == initial_reads + 1:
                memory.pack(memory.slot, "Q", memory.file + 8)
        m.hook = change
        with self.assertRaisesRegex(ValueError, "owner_anchor_changed"):
            m.resolve()

    def test_changed_row_and_name_dependencies_are_rechecked(self):
        for target, offset in (("row", 8), ("name_data", 0), ("default", 0x38)):
            m = Memory()
            initial_reads = len(Memory().resolve()["dependencies"])
            def change(memory, address, size, slot, owner, span):
                if len(memory.calls) == initial_reads + 1:
                    memory.data[getattr(memory, target) + offset] ^= 1
            m.hook = change
            with self.subTest(target=target), self.assertRaisesRegex(PredicateNameError, "observed_bytes_changed"):
                m.resolve()

    def test_read_limit_counts_final_rechecks(self):
        count = Memory().resolve()["read_count"]
        self.assertEqual(Memory().resolve(max_reads=count)["read_count"], count)
        with self.assertRaisesRegex(PredicateNameError, "read_limit_exceeded"):
            Memory().resolve(max_reads=count - 1)

    def test_short_or_nonbytes_callback_is_rejected(self):
        for output in (b"", bytearray(8), None):
            m = Memory()
            with self.subTest(output=output), self.assertRaisesRegex(PredicateNameError, "short_or_nonbytes_read"):
                read_dialog_predicate_name(lambda *args: output, build_id=BUILD_ID, module_base=m.base,
                                           abc_file=m.file, file_owner_slot=m.slot)

    def test_timeout_checks_slow_callback_and_final_return(self):
        count = Memory().resolve()["read_count"]
        for slow_call in (1, count):
            m, clock = Memory(), [0.0]
            def delay(memory, *args):
                if len(memory.calls) == slow_call:
                    clock[0] = 3.1
            m.hook = delay
            with patch("native.dialog_predicate_name.time.monotonic", side_effect=lambda: clock[0]):
                with self.assertRaisesRegex(PredicateNameError, "time_limit_exceeded"):
                    m.resolve()
            self.assertEqual(len(m.calls), slow_call)
        calls = 1 + 2 * count
        m = Memory()
        with patch("native.dialog_predicate_name.time.monotonic", side_effect=[0.0] * calls + [3.0]):
            with self.assertRaisesRegex(PredicateNameError, "time_limit_exceeded"):
                m.resolve()

    @unittest.skipUnless(RECORDING.exists(), "closed local recording not distributed in Git")
    def test_closed_actual_packet_resolves_name_and_direct_namespace(self):
        raw = RECORDING.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), RECORDING_SHA256)
        rows = [json.loads(line) for line in raw.splitlines()]
        replay = ClosedReplay(rows)
        result = read_dialog_predicate_name(replay.read, build_id=BUILD_ID, module_base=replay.base,
            abc_file=replay.file, file_owner_slot=replay.slot)
        self.assertEqual(result["property_name"], "selectable")
        self.assertEqual(result["string_id"], 1264)
        self.assertEqual(result["namespace"]["id"], 26)
        self.assertTrue(result["namespace"]["direct_pointer_membership"])
        self.assertEqual(result["namespace"]["kind_low4"], 0)
        self.assertFalse(result["product_eligible"])
        self.assertIsNone(result["runtime_semantics"])
        with self.assertRaisesRegex(ValueError, "closed_packet_required"):
            ClosedReplay([row for row in rows if row["kind"] != "native_packet_finished"])
        for key, value in (("validated", False), ("identity_and_file_verified_at_end", False),
                           ("commands", 1), ("creation_filetime", "1")):
            changed = copy.deepcopy(rows)
            next(row for row in changed if row["kind"] == "native_packet_finished")["payload"][key] = value
            with self.subTest(end_field=key), self.assertRaises(ValueError):
                ClosedReplay(changed)


if __name__ == "__main__":
    unittest.main()
