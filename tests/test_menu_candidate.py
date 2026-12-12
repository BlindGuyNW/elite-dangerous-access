"""No process access, GUI, speech, or product-support registration."""
from dataclasses import replace
from pathlib import Path
import struct
import unittest

from elite_access.menu_candidate import (
    BUILD_ID, CandidateError, EvidenceRef, LabelBinding, MenuCandidateValidator,
    NativeRecording, bind_qualified_class, replay_menu_probe,
)
from elite_access.scenegraph import MissingObservationError


def synthetic_probe():
    """Construct independent memory relationships, not a saved production probe."""
    base, display, as3, traits = 0x140000000, 0x10000, 0x20000, 0x30000
    owner, as3_owner, array = 0x90000, display + 0x148, 0x40000
    stamp = "2026-11-03T01:00:00Z"
    records = [{"source": "native", "kind": "native_identity", "observed_at": stamp,
                "payload": {"pid": 7, "creation_filetime": "987654", "image_sha256": BUILD_ID,
                            "image_path": "C:/game/EliteDangerous64.exe", "module_base": hex(base)}}]

    def add(address, raw, slot, expected, repeat=1):
        for _ in range(repeat):
            records.append({"source": "native", "kind": "native_sample", "observed_at": stamp,
                            "payload": {"pid": 7, "creation_filetime": "987654", "build_id": BUILD_ID,
                                        "address": hex(address), "size": len(raw), "bytes_hex": raw.hex(),
                                        "owner_address": hex(slot), "expected_owner": hex(expected),
                                        "double_read_equal": True, "owner_anchor_checked": True,
                                        "object_lifetime": "unproven", "runtime_semantics": None}})

    add(display + 0x6D, b"\x50", owner, display)
    add(display + 0x140, struct.pack("<4Q", base + 0x04DF30E0, as3, 0, display), owner, display)
    prefix = bytearray(0x90)
    struct.pack_into("<Q", prefix, 0x28, traits)
    struct.pack_into("<Q", prefix, 0x88, display)
    add(as3, prefix, as3_owner, as3)
    add(as3 + 0x28, struct.pack("<Q", traits), as3_owner, as3)
    fields = [("_enabled", 0xB9, True, "boolean"), ("_focusable", 0xBA, True, "boolean"),
              ("_isFocused", 0xBB, True, "boolean"), ("_selectable", 0x1C2, False, "boolean"),
              ("_disabledState", 0x1C8, 0, "int32")]
    add(traits + 0x28, struct.pack("<4Q", 10, 0, array, len(fields)), as3 + 0x28, traits)
    slot_rows, raw_rows, claimed = [], bytearray(), {}
    for i, (name, offset, value, storage) in enumerate(fields):
        node, text = 0x50000 + 0x100*i, 0x60000 + 0x100*i
        kind = 5 if storage == "boolean" else 6
        raw = bytearray(64)
        struct.pack_into("<QqIi", raw, 0, node, -1, (kind << 6) | 4, offset)
        raw_rows.extend(raw)
        slot_rows.append({"name": name, "relative_index": i, "row_address": hex(array + 64*i),
                          "name_node": hex(node), "storage_kind": kind, "storage": storage,
                          "offset_or_index": offset, "raw_hex": raw.hex()})
        header = bytearray(40)
        struct.pack_into("<Q", header, 0, text)
        struct.pack_into("<I", header, 32, len(name))
        add(node, header, array + 64*i, node)
        add(text, name.encode(), node, text)
        add(as3 + offset, bytes([value]) if kind == 5 else struct.pack("<i", value), as3_owner, as3, 2)
        claimed[name] = {"offset": hex(offset), "type": storage, "value": value}
    add(array, raw_rows, traits + 0x38, array, 2)
    add(display + 0x6A, b"\0\x40", owner, display)
    control = {"display": hex(display), "owner_slot": hex(owner), "as3": hex(as3),
               "as3_owner_slot": hex(as3_owner), "traits": hex(traits), "fields": claimed,
               "own_visible": True, "product_eligible": False}
    catalog = {"build_id": BUILD_ID, "source": "native_research", "product_eligible": False,
               "instance": hex(as3), "traits": hex(traits), "containers": [
                   {"address": hex(traits + 0x28), "base_index": 10, "parent_container": "0x0",
                    "slot_array": hex(array), "own_count": len(fields), "slots": slot_rows}]}
    return records, control, catalog


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.records, self.control, self.catalog = synthetic_probe()

    def recording(self):
        return NativeRecording(self.records, artifact="synthetic-untrusted.jsonl", sha256="a"*64)

    def validate(self, **kwargs):
        return MenuCandidateValidator(self.recording(), session_id="test").validate(self.control, self.catalog, **kwargs)

    def test_focusable_nonselectable_enabled_are_independent(self):
        candidate = self.validate()
        result = candidate.to_dict()
        self.assertTrue(result["focused"])
        self.assertTrue(result["focusable"])
        self.assertTrue(result["enabled"])
        self.assertFalse(result["selectable"])
        self.assertIsNone(result["selected"])
        self.assertIsNone(result["role"])
        self.assertFalse(result["product_eligible"])
        self.assertFalse(result["support_registered"])
        self.assertEqual(result["lifetime"], "unproven")
        self.assertIsNone(result["runtime_semantics"])
        states = {p.name: p.state for p in candidate.preconditions}
        self.assertEqual(states["current_screen_chain"], "unknown")
        self.assertEqual(states["lifecycle"], "unknown")

    def test_summary_boolean_cannot_be_substituted_with_integer(self):
        self.control["fields"]["_enabled"]["value"] = 1
        with self.assertRaisesRegex(CandidateError, "field_value_mismatch"):
            self.validate()

    def test_summary_offset_cannot_override_named_storage(self):
        self.control["fields"]["_isFocused"]["offset"] = "0xba"
        with self.assertRaisesRegex(CandidateError, "field_value_mismatch"):
            self.validate()

    def test_name_must_match_raw_string(self):
        self.catalog["containers"][0]["slots"][0]["name"] = "_toggled"
        with self.assertRaisesRegex(CandidateError, "slot_name_mismatch"):
            self.validate()

    def test_slot_catalog_parent_chain_cannot_be_relabelled(self):
        self.catalog["containers"][0]["address"] = "0x30030"
        with self.assertRaisesRegex(CandidateError, "catalog_parent_chain_mismatch"):
            self.validate()

    def test_changed_field_rejected_even_if_summary_matches_one_read(self):
        rows = [row for row in self.records if row.get("payload", {}).get("address") == "0x200bb"]
        rows[-1]["payload"]["bytes_hex"] = "00"
        with self.assertRaisesRegex(CandidateError, "recorded_bytes_changed"):
            self.validate()

    def test_one_field_read_is_not_a_complete_probe(self):
        for i, row in enumerate(self.records):
            if row.get("payload", {}).get("address") == "0x200bb":
                self.records.pop(i)
                break
        with self.assertRaisesRegex(CandidateError, "separate_reread_missing"):
            self.validate()

    def test_process_creation_change_rejects_same_pid(self):
        self.records[-1]["payload"]["creation_filetime"] = "987655"
        with self.assertRaisesRegex(CandidateError, "sample_process_mismatch"):
            self.recording()

    def test_build_mismatch_and_fixture_native_substitution_rejected(self):
        self.records[-1]["payload"]["build_id"] = "0"*64
        with self.assertRaisesRegex(CandidateError, "sample_process_mismatch"):
            self.recording()
        self.records[-1]["payload"]["build_id"] = BUILD_ID
        self.records[-1]["source"] = "fixture"
        with self.assertRaisesRegex(CandidateError, "sample_process_mismatch"):
            self.recording()

    def test_source_checks_are_required_not_truthy(self):
        self.records[-1]["payload"]["owner_anchor_checked"] = 1
        with self.assertRaisesRegex(CandidateError, "sample_not_owner_checked"):
            self.recording()

    def test_as3_reverse_owner_mismatch_rejected(self):
        row = next(row for row in self.records if row.get("payload", {}).get("address") == "0x20000")
        raw = bytearray.fromhex(row["payload"]["bytes_hex"])
        struct.pack_into("<Q", raw, 0x88, 0x10008)
        row["payload"]["bytes_hex"] = raw.hex()
        with self.assertRaisesRegex(CandidateError, "as3_display_mismatch"):
            self.validate()

    def test_old_label_is_historical_and_wrong_owner_is_rejected(self):
        recording = self.recording()
        label = LabelBinding(recording.identity, ("2026-11-02T00:00:00Z",)*2,
                             0x10000, 0x90000, 0x80000, "Test", (0x10000, 0x80000), True,
                             EvidenceRef("older.jsonl", "b"*64, (1,), ("2026-11-02T00:00:00Z",)), 0x10000)
        candidate = self.validate(label=label)
        self.assertEqual(next(p.state for p in candidate.preconditions if p.name == "parent_type_text_binding"), "historical")
        self.assertFalse(candidate.product_eligible)
        with self.assertRaisesRegex(CandidateError, "label_owner_or_process_mismatch"):
            self.validate(label=replace(label, owner_slot=0x90008))
        with self.assertRaisesRegex(CandidateError, "label_owner_or_process_mismatch"):
            self.validate(label=replace(label, identity=replace(recording.identity, creation=111)))

    def test_true_product_claim_rejected(self):
        self.control["product_eligible"] = True
        with self.assertRaisesRegex(CandidateError, "control_claims_product_support"):
            self.validate()

    def test_reordered_observation_rejected(self):
        self.records[-2]["observed_at"] = "2026-11-03T01:00:01Z"
        with self.assertRaisesRegex(CandidateError, "recording_time_reordered"):
            self.recording()

    def test_qualified_name_requires_namespace_link_and_retains_unknown_role(self):
        def add(address, raw, slot, owner):
            payload = dict(self.records[-1]["payload"], address=hex(address), size=len(raw),
                           bytes_hex=raw.hex(), owner_address=hex(slot), expected_owner=hex(owner))
            self.records.append(dict(self.records[-1], payload=payload))

        def string(node, value, owner_slot):
            data = node + 0x80
            header = bytearray(40)
            struct.pack_into("<Q", header, 0, data)
            struct.pack_into("<I", header, 32, len(value.encode()))
            add(node, header, owner_slot, node)
            if value:
                add(data, value.encode(), node, data)

        add(0x30000, struct.pack("<Q", 0x140000000 + 0x04DFC0B0), 0x20028, 0x30000)
        add(0x300D8, struct.pack("<2Q", 0x70000, 0x71000), 0x20028, 0x30000)
        string(0x71000, "HomeButton", 0x300E0)
        with self.assertRaises(MissingObservationError):
            bind_qualified_class(self.recording(), traits=0x30000, traits_owner_slot=0x20028)
        add(0x70038, struct.pack("<Q", 0x72000), 0x300D8, 0x70000)
        string(0x72000, "ui", 0x70038)
        binding = bind_qualified_class(self.recording(), traits=0x30000, traits_owner_slot=0x20028)
        self.assertEqual(binding.qualified_name, "ui::HomeButton")
        self.assertIsNone(self.validate(qualified_class=binding).role)
        self.assertFalse(self.validate(qualified_class=binding).product_eligible)


class ActualRecordingTests(unittest.TestCase):
    """Clone-local evidence regression. Absence is a skip, never a synthetic pass."""
    root = Path(__file__).resolve().parents[1] / "runtime" / "pilot"

    @classmethod
    def setUpClass(cls):
        cls.paths = ["menu-focus-options-01", "menu-focus-help-01", "menu-focus-options-02",
                     "menu-focus-social-01", "menu-focus-social-after-space"]
        needed = [cls.root / name / "reads.jsonl" for name in cls.paths]
        needed += [cls.root / "mainmenu-view-tree-01" / "scenegraph.json"]
        if any(not path.is_file() for path in needed):
            raise unittest.SkipTest("Actual clone-local recordings are unavailable; no live coverage claimed")
        cls.results = {name: replay_menu_probe(cls.root / name,
                           tree_path=cls.root / "mainmenu-view-tree-01" / "scenegraph.json",
                           tree_reads_path=cls.root / "mainmenu-view-tree-01" / "reads.jsonl") for name in cls.paths}

    def test_recorded_a_b_a_and_independent_expectations(self):
        first, second, third = [self.results[name] for name in self.paths[:3]]
        self.assertEqual(first["focused_labels"], ["Options"])
        self.assertEqual(first["comparison"]["state"], "unknown")
        self.assertEqual(second["focused_labels"], ["Help and Info"])
        self.assertEqual(third["focused_labels"], ["Options"])
        self.assertEqual(second["comparison"]["state"], "match")
        self.assertEqual(third["comparison"]["state"], "match")
        self.assertTrue(all(not result["support_registered"] for result in self.results.values()))

    def test_gray_social_can_have_focus_without_selectability(self):
        for name in self.paths[3:]:
            result = self.results[name]
            social = next(candidate for candidate in result["candidates"] if candidate["label_text"] == "Social")
            self.assertEqual(result["comparison"]["state"], "match")
            self.assertTrue(social["enabled"])
            self.assertTrue(social["focused"])
            self.assertFalse(social["selectable"])
            self.assertIsNone(social["selected"])
            self.assertEqual(social["lifetime"], "unproven")

    def test_after_space_fields_unchanged_is_not_an_activation_claim(self):
        before = self.results["menu-focus-social-01"]["candidates"]
        after = self.results["menu-focus-social-after-space"]["candidates"]
        extract = lambda items: {c["display"]: {f["name"]: f["value"] for f in c["fields"]} for c in items}
        self.assertEqual(extract(before), extract(after))
        self.assertTrue(all(c["current_screen"] is None and c["generation"] is None for c in after))


if __name__ == "__main__":
    unittest.main()
