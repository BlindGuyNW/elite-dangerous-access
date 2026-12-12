import json
from pathlib import Path
import unittest

from elite_access.scenegraph import (
    BUILD_ID, LAYOUT, Limits, MissingObservationError, OwnerChangedError, ScenegraphParser,
)


class Memory:
    """Synthetic bounded reader with the same pointer-anchor condition."""
    def __init__(self):
        self.data = {}
        self.next_address = 0x100000
        self.calls = []
        self.anchor = self.allocate()

    def allocate(self):
        address = self.next_address
        self.next_address += 0x10000
        return address

    def put(self, address, data):
        self.data.update((address + i, value) for i, value in enumerate(data))

    def number(self, address, value, size=8):
        self.put(address, value.to_bytes(size, "little"))

    def raw(self, address, size):
        try:
            return bytes(self.data[address + i] for i in range(size))
        except KeyError as error:
            raise OSError("unmapped synthetic memory") from error

    def read(self, address, size, owner_slot, expected_owner, span):
        self.calls.append((address, size, owner_slot, expected_owner, span))
        if int.from_bytes(self.raw(owner_slot, 8), "little") != expected_owner:
            raise OwnerChangedError()
        if not expected_owner <= address < address + size <= expected_owner + span:
            raise OSError("outside synthetic owner")
        return self.raw(address, size)

    def display(self, *, vtable=0x04DEF008, parent=0, name=None, visible=True):
        display = self.allocate()
        self.number(display, vtable)
        self.number(display + 0x38, parent)
        self.number(display + 0x6A, 0x4000 if visible else 0, 2)
        self.number(display + 0x70, 0)
        self.number(display + 0xD8, 0)
        self.number(display + 0xE0, 0)
        if name is not None:
            extra, node, buffer = self.allocate(), self.allocate(), self.allocate()
            data = name.encode("utf-8")
            self.number(display + 0x70, extra)
            self.number(extra + 0x10, node)
            self.number(node, buffer)
            self.number(node + 0x20, len(data), 4)
            self.put(buffer, data)
        return display

    def children(self, display, children):
        array = self.allocate()
        self.number(display + 0xD8, array)
        self.number(display + 0xE0, len(children))
        for i, child in enumerate(children):
            self.number(array + 16 * i, child)
            self.number(array + 16 * i + 8, 0)
        return array

    def text(self, display, paragraphs):
        view, doc, array = self.allocate(), self.allocate(), self.allocate()
        self.number(display + 0xE0, view)
        self.number(view + 0x10, doc)
        self.number(doc + 0x18, array)
        self.number(doc + 0x20, len(paragraphs))
        for i, raw in enumerate(paragraphs):
            paragraph, buffer = self.allocate(), self.allocate()
            self.number(array + 8 * i, paragraph)
            self.number(paragraph, buffer)
            self.number(paragraph + 8, len(raw) // 2)
            self.put(buffer, raw)
        return doc

    def parse(self, display, *, kind="container", reader=None, **options):
        self.number(self.anchor, display)
        return ScenegraphParser(reader or self.read, build_id=BUILD_ID,
                                type_by_vtable={0x04DEF008: "container", 0x05800B60: "text_field"},
                                **options).snapshot(display, owner_slot=self.anchor,
                                                    expected_owner=display, root_kind=kind)


class ScenegraphTests(unittest.TestCase):
    def test_empty_and_unknown_are_different_and_never_product_state(self):
        memory = Memory()
        root = memory.display(name="")
        result = memory.parse(root)
        self.assertEqual(result["status"], "candidate")
        self.assertEqual(result["root"]["name"]["state"], "empty")
        self.assertEqual(result["root"]["children"], [])
        self.assertFalse(result["product_eligible"])
        for key in ("role", "focused", "selected", "generation"):
            self.assertIsNone(result["root"][key])
        self.assertEqual(result["root"]["lifetime"], "unproven")
        other = memory.display()
        self.assertEqual(memory.parse(other)["root"]["name"]["state"], "unknown")

    def test_named_tree_and_utf16_surrogates_follow_exact_paragraph_order(self):
        memory = Memory()
        root = memory.display(name="root1")
        child = memory.display(vtable=0x05800B60, parent=root, name="시작Label")
        memory.children(root, [child])
        memory.text(child, [("시작 🚀\n\0").encode("utf-16-le"), "옵션\0".encode("utf-16-le")])
        result = memory.parse(root)
        self.assertEqual(result["status"], "candidate")
        child_result = result["root"]["children"][0]
        self.assertEqual(child_result["name"]["value"], "시작Label")
        self.assertEqual(child_result["text"]["value"], "시작 🚀\n옵션")
        self.assertIsNone(child_result["focused"])

    def test_unknown_type_never_interprets_overlapping_e0(self):
        memory = Memory()
        root = memory.display(vtable=0x520000)
        memory.number(root + 0xE0, 0xFFFFFFFFFFFFFFFF)
        result = memory.parse(root, kind="unknown")
        self.assertEqual(result["status"], "partial")
        self.assertFalse(result["complete"])
        self.assertIsNone(result["root"]["children"])
        self.assertNotIn(root + 0xE0, [row[0] for row in memory.calls])

    def test_high_child_count_is_rejected_before_array_read(self):
        memory = Memory()
        root = memory.display()
        memory.number(root + 0xE0, 1 << 32)
        result = memory.parse(root)
        self.assertEqual(result["diagnostics"], [{"code": "child_count_limit"}])
        self.assertIsNone(result["root"])

    def test_nonempty_null_array_is_invalid(self):
        memory = Memory()
        root = memory.display()
        memory.number(root + 0xE0, 1)
        result = memory.parse(root)
        self.assertEqual(result["status"], "unknown")
        self.assertTrue(all(address >= 0x10000 for address, *_ in memory.calls))

    def test_parent_mismatch_invalidates_whole_snapshot(self):
        memory = Memory()
        root, child = memory.display(), memory.display(parent=0)
        memory.children(root, [child])
        result = memory.parse(root)
        self.assertEqual(result["diagnostics"], [{"code": "parent_mismatch"}])
        self.assertIsNone(result["root"])

    def test_cycle_does_not_recurse_forever(self):
        memory = Memory()
        root = memory.display()
        memory.children(root, [root])
        result = memory.parse(root)
        self.assertEqual(result["diagnostics"], [{"code": "display_cycle_or_alias"}])

    def test_depth_limit_keeps_only_reread_validated_partial_tree(self):
        memory = Memory()
        root = memory.display(name="root")
        child = memory.display(parent=root, name="child")
        grandchild = memory.display(parent=child, name="unread")
        memory.children(root, [child])
        memory.children(child, [grandchild])
        result = memory.parse(root, limits=Limits(depth=1))
        self.assertEqual(result["status"], "partial")
        self.assertFalse(result["complete"])
        node = result["root"]["children"][0]
        self.assertEqual(node["name"]["value"], "child")
        self.assertEqual(node["children"], [])
        self.assertEqual(node["unread_child_addresses"], [hex(grandchild)])
        self.assertFalse(node["children_complete"])
        self.assertNotIn(grandchild, [call[0] for call in memory.calls])

    def test_node_limit_partial_still_rejects_owner_change(self):
        memory = Memory()
        root = memory.display()
        child = memory.display(parent=root)
        memory.children(root, [child])
        good = memory.parse(root, limits=Limits(nodes=1))
        self.assertEqual(good["status"], "partial")
        memory.calls.clear()
        def reader(*args):
            data = memory.read(*args)
            if args[0] == root + 0xE0:
                memory.number(memory.anchor, root + 0x1000)
            return data
        bad = memory.parse(root, reader=reader, limits=Limits(nodes=1))
        self.assertEqual(bad["status"], "unknown")
        self.assertIsNone(bad["root"])

    def test_malformed_utf16_is_not_replaced_with_guessed_text(self):
        memory = Memory()
        root = memory.display(vtable=0x05800B60)
        memory.text(root, [b"\x00\xd8"])
        result = memory.parse(root, kind="text_field")
        self.assertEqual(result["diagnostics"], [{"code": "invalid_utf16"}])
        self.assertIsNone(result["root"])

    def test_empty_document_and_empty_paragraph_are_valid(self):
        for paragraphs in ([], [b""], [b"\0\0"]):
            with self.subTest(paragraphs=paragraphs):
                memory = Memory()
                root = memory.display(vtable=0x05800B60)
                memory.text(root, paragraphs)
                result = memory.parse(root, kind="text_field")
                self.assertEqual(result["root"]["text"]["value"], "")

    def test_document_count_high_bits_are_rejected(self):
        memory = Memory()
        root = memory.display(vtable=0x05800B60)
        doc = memory.text(root, [])
        memory.number(doc + 0x20, 1 << 32)
        result = memory.parse(root, kind="text_field")
        self.assertEqual(result["diagnostics"], [{"code": "paragraph_count_limit"}])

    def test_long_text_uses_owner_preserving_bounded_chunks(self):
        memory = Memory()
        root = memory.display(vtable=0x05800B60)
        expected = "가나다라" * 1500
        memory.text(root, [(expected + "\0").encode("utf-16-le")])
        def reader(*args):
            self.assertLessEqual(args[1], 4096)
            return memory.read(*args)
        result = memory.parse(root, kind="text_field", reader=reader)
        self.assertEqual(result["root"]["text"]["value"], expected)
        chunk_calls = [call for call in memory.calls if call[4] > 4096]
        self.assertGreater(len(chunk_calls), 2)
        self.assertEqual(len({call[2:] for call in chunk_calls}), 1)

    def test_owner_change_during_traversal_discards_all_candidates(self):
        memory = Memory()
        root = memory.display(name="root1")
        def reader(*args):
            data = memory.read(*args)
            if len(memory.calls) == 3:
                memory.number(memory.anchor, root + 0x1000)
            return data
        result = memory.parse(root, reader=reader)
        self.assertEqual(result["diagnostics"], [{"code": "owner_changed"}])
        self.assertIsNone(result["root"])

    def test_changed_bytes_during_final_reread_are_rejected(self):
        memory = Memory()
        root = memory.display()
        def reader(*args):
            data = memory.read(*args)
            if args[0] == root and sum(call[0] == root for call in memory.calls) == 2:
                return (0x600000).to_bytes(8, "little")
            return data
        result = memory.parse(root, reader=reader)
        self.assertEqual(result["diagnostics"], [{"code": "owner_changed"}])

    def test_short_read_and_budget_exhaustion_are_unknown(self):
        memory = Memory()
        root = memory.display()
        result = memory.parse(root, reader=lambda *args: b"x")
        self.assertEqual(result["diagnostics"], [{"code": "incomplete_read"}])
        result = memory.parse(root, limits=Limits(reads=2))
        self.assertEqual(result["diagnostics"], [{"code": "read_budget_exceeded"}])

    def test_hidden_parent_preserves_child_own_visibility_and_scopes_conjunction(self):
        memory = Memory()
        root = memory.display(visible=False)
        child = memory.display(vtable=0x05800B60, parent=root, visible=True)
        memory.children(root, [child])
        memory.text(child, ["보이지 않는 기본 문구\0".encode("utf-16-le")])
        result = memory.parse(root)
        node = result["root"]["children"][0]
        self.assertTrue(node["own_visible"])
        self.assertFalse(node["visible_within_snapshot"])
        self.assertIsNone(node["visible"])
        self.assertEqual(node["own_visible_provenance"]["native_getter_rva"], "0x002a1d50")
        self.assertEqual(result["visibility_scope"]["outside_snapshot_ancestors"], "unknown")
        self.assertEqual(result["visibility_scope"]["active_movie"], "unknown")
        self.assertFalse(result["product_eligible"])

    def test_missing_old_visibility_observation_is_unknown_not_false(self):
        memory = Memory()
        root = memory.display()
        def reader(*args):
            if args[0] == root + 0x6A:
                raise MissingObservationError()
            return memory.read(*args)
        result = memory.parse(root, reader=reader)
        self.assertIsNone(result["root"]["own_visible"])
        self.assertIsNone(result["root"]["visible_within_snapshot"])
        self.assertFalse(result["root"]["own_visible_provenance"]["observed"])

    def test_changed_visibility_during_reread_discards_snapshot(self):
        memory = Memory()
        root = memory.display()
        def reader(*args):
            data = memory.read(*args)
            if args[0] == root + 0x6A and sum(call[0] == root + 0x6A for call in memory.calls) == 2:
                return b"\0\0"
            return data
        result = memory.parse(root, reader=reader)
        self.assertEqual(result["diagnostics"], [{"code": "owner_changed"}])
        self.assertIsNone(result["root"])

    def test_type_hint_conflict_cannot_interpret_textfield_as_container(self):
        memory = Memory()
        root = memory.display(vtable=0x05800B60)
        result = memory.parse(root, kind="container")
        self.assertEqual(result["diagnostics"], [{"code": "type_hint_conflict"}])
        self.assertIsNone(result["root"])

    def test_contract_is_build_specific_and_matches_parser_layout(self):
        path = Path(__file__).resolve().parents[1] / "native" / "research-contracts" / "scenegraph-ed5a8f8c.json"
        contract = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(contract["build_id"], BUILD_ID)
        self.assertEqual(contract["offsets"], LAYOUT)
        self.assertFalse(contract["product_eligible"])
        with self.assertRaises(ValueError):
            ScenegraphParser(lambda *args: b"", build_id="different-build")


if __name__ == "__main__":
    unittest.main()
