from types import SimpleNamespace
import struct
import unittest

from native.current_home_fast_label import _path, compile_home_labels, read_home_label
from native.current_menu_probe import BUILD_ID, Limits, VT
from native.module_watch import ModuleWatchReads


class LabelPathFixture:
    base = 0x500000
    display_path = (0x2000, 0x3000, 0x4000, 0x5000)
    start_slot = 0x1000

    def __init__(self):
        self.parent = dict(zip(self.display_path, (*self.display_path[1:], 0x6000)))
        self.visible = dict.fromkeys(self.display_path, True)
        self.anchors = {self.start_slot: self.display_path[0]}
        self.arrays = {}
        self.requests = []
        for index, (child, parent) in enumerate(zip(self.display_path, self.display_path[1:])):
            self.anchors[child + 0x38] = parent
            self.replace_array(parent, 0x10000 + 0x100 * index, (child, 0x7000 + 0x100 * index))

    def replace_array(self, parent, address, children):
        self.arrays[parent] = address, children
        self.anchors[parent + 0xd8] = address
        self.anchors.update((address + index * 16, child) for index, child in enumerate(children))

    def read(self, address, size, slot, expected, span):
        if self.anchors.get(slot) != expected:
            raise ValueError('fixture_invalid_owner')
        self.requests.append((address, size, slot, expected, span))
        if expected in self.parent:
            offset = address - expected
            if offset == 0:
                kind = 'text' if expected == self.display_path[0] else 'container'
                return struct.pack('<Q', self.base + VT[kind])
            if offset == 0x38:
                return struct.pack('<Q', self.parent[expected])
            if offset == 0x6a:
                return struct.pack('<HBB', 0x4000 if self.visible[expected] else 0, 0, 8)
            if offset == 0xd8:
                array, children = self.arrays[expected]
                return struct.pack('<2Q', array, len(children))
        for array, children in self.arrays.values():
            if address == expected == array and size == len(children) * 16 and size == span:
                return b''.join(struct.pack('<2Q', child, 0) for child in children)
        raise AssertionError((address, size, slot, expected, span))

    def sample(self):
        _path(self.read, self.display_path, self.start_slot, self.base)


class CompactHomeLabelTests(unittest.TestCase):
    def test_child_array_can_relocate_and_siblings_can_change(self):
        fixture = LabelPathFixture()
        fixture.sample()
        child, parent = fixture.display_path[:2]
        fixture.requests.clear()
        fixture.replace_array(parent, 0x20000, (0x8000, 0x9000, child))
        fixture.sample()
        self.assertIn((0x20000, 48, parent + 0xd8, 0x20000, 48), fixture.requests)
        self.assertIn((child, 8, 0x20020, child, 0xe8), fixture.requests)

    def test_removed_duplicate_and_ancestor_membership_are_rejected(self):
        for children in ((0x8000,), (0x2000, 0x2000), (0x2000, 0x4000)):
            with self.subTest(children=children), self.assertRaisesRegex(ValueError, 'display_membership_changed'):
                fixture = LabelPathFixture()
                fixture.replace_array(0x3000, 0x20000, children)
                fixture.sample()

    def test_hidden_text_or_container_is_rejected(self):
        for item in LabelPathFixture.display_path:
            with self.subTest(item=item), self.assertRaisesRegex(ValueError, 'display_hidden'):
                fixture = LabelPathFixture()
                fixture.visible[item] = False
                fixture.sample()

    def test_wrong_parent_backlink_and_wrong_member_owner_are_rejected(self):
        fixture = LabelPathFixture()
        fixture.parent[0x2000] = 0x4000
        with self.assertRaisesRegex(ValueError, 'display_parent_changed'):
            fixture.sample()
        fixture = LabelPathFixture()
        fixture.anchors[0x10000] = 0x8000
        with self.assertRaisesRegex(ValueError, 'fixture_invalid_owner'):
            fixture.sample()

    def test_missing_cold_and_fresh_authority_are_rejected(self):
        session = SimpleNamespace(packet_id=None, build_id=BUILD_ID)
        io = ModuleWatchReads(session, Limits())
        self.assertIsNone(compile_home_labels(io, {}, None))
        with self.assertRaisesRegex(ValueError, 'fresh_reader_required'):
            read_home_label(io, None)


if __name__ == '__main__':
    unittest.main()
