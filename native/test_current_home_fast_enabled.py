from dataclasses import replace
import struct
import unittest
from types import SimpleNamespace

from native.current_home_fast_enabled import BUILD_ID, HomeFastEnabled, _Layout


class HomeFastEnabledTests(unittest.TestCase):
    def setUp(self):
        self.session = SimpleNamespace(packet_id=12, module_base=0x10000, build_id=BUILD_ID,
                                       connection_failed=False, closed=False)
        self.small, self.large = ('components.itemRenderers::HomeButton', 0x40000), (
            'components::GlowingHomeButtonLarge', 0x50000)
        self.exemplar = (0x20000, 0x60000, self.small[1], 0x70000)
        self.peer = (0x21000, 0x60008, self.small[1], 0x71000)
        self.uncovered = (0x22000, 0x60010, self.large[1], 0x72000)
        self.row = self.record(self.peer, self.small)
        s, owner, traits, _display = self.peer
        self.traits = (s + 0x28, 8, owner, s, 0x90)
        self.lookup = (traits + 0x68, 8, s + 0x28, traits, 0xf0)
        self.field = (s + 0xb9, 1, owner, s, 0xba)
        self.heap = {self.traits: struct.pack('<Q', traits), self.lookup: b'\x23' * 8, self.field: b'\1'}
        self.image = {(0x800, 1): b'\x25'}
        stored_key = (*self.lookup[:2], self.exemplar[0] + 0x28, *self.lookup[3:])
        layout = _Layout(self.small, self.exemplar[0], 0xb9,
                         ((stored_key, self.heap[self.lookup]),), tuple(self.image.items()))
        self.program = HomeFastEnabled(self.session, 10, self.session.module_base,
            ((self.exemplar, self.small), (self.peer, self.small), (self.uncovered, self.large)), (layout,))
        self.reads = []
        self.pipeline = []

        def read(*key):
            self.reads.append(key)
            return self.heap[key]

        def batch(keys, check, remaining, deadline):
            deadline()
            self.pipeline.extend(keys)
            for key in keys:
                check(key)

        self.io = SimpleNamespace(session=self.session, phase='home_enabled', read=read,
            module_read=lambda *key: self.image[key], batch_heap_recheck=batch)

    @staticmethod
    def record(identity, key):
        return {**dict(zip(('as3', 'owner_slot', 'traits', 'display'), identity)),
                'class': {'qualified_name': key[0]}}

    def test_preflight_only_accepts_exact_enrolled_row_and_compiled_traits(self):
        self.assertTrue(self.program.supports(self.row))
        self.assertFalse(self.program.supports(self.record(self.uncovered, self.large)))
        self.assertFalse(self.program.supports({**self.row, 'owner_slot': 0x80000}))
        self.assertFalse(self.program.supports({**self.row, 'class': {'qualified_name': self.large[0]}}))
        self.assertEqual(self.reads, [])

    def test_peer_rebases_only_live_traits_anchor_and_reads_current_disabled_byte(self):
        self.assertEqual(self.program.read(self.io, self.row), (True, self.field))
        self.heap[self.field] = b'\0'
        self.assertEqual(self.program.read(self.io, self.row), (False, self.field))
        self.assertEqual(self.pipeline, [self.lookup, self.lookup])
        self.assertEqual(self.reads, [self.traits, self.lookup, self.field] * 2)

    def test_current_namespace_occupancy_can_change_with_the_original_layout(self):
        namespace_header = (0x90000, 16, 0x80008, 0x90000, 16)
        initial = struct.pack('<2Q', 600, 1023)
        layout, = self.program.layouts
        program = replace(self.program, layouts=(replace(layout,
            heap=layout.heap + ((namespace_header, initial),), namespace_header=namespace_header,
            namespace_min_used=3),))
        self.io.call = lambda _kind, _request, action: action()
        self.session.read = self.io.read
        for used in (604, 607):
            self.heap[namespace_header] = struct.pack('<2Q', used, 1023)
            self.assertEqual(program.read(self.io, self.row), (True, self.field))
        for used, mask in ((607, 2047), (1025, 1023), (2, 1023)):
            with self.subTest(used=used, mask=mask):
                self.heap[namespace_header] = struct.pack('<2Q', used, mask)
                with self.assertRaisesRegex(ValueError, 'namespace_header_changed'):
                    program.read(self.io, self.row)

    def test_rejects_noncanonical_field_replaced_traits_changed_lookup_or_old_packet(self):
        for key, value, reason in ((self.field, b'\2', 'noncanonical_enabled'),
                (self.traits, bytes(8), 'row_traits_changed'), (self.lookup, bytes(8), 'lookup_anchor_changed')):
            with self.subTest(key=key):
                prior = self.heap[key]
                self.heap[key] = value
                with self.assertRaisesRegex(ValueError, reason):
                    self.program.read(self.io, self.row)
                self.heap[key] = prior
        self.session.packet_id = 10
        with self.assertRaisesRegex(ValueError, 'fresh_packet_required'):
            self.program.read(self.io, self.row)
