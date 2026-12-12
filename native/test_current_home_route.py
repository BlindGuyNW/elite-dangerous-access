import unittest
from pathlib import Path
from types import SimpleNamespace
import struct

from native.current_home_route import BUILD_ID, HomeRoute, _ColdRoute
from native.current_menu_probe import identity_key


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.session = SimpleNamespace(packet_id=12, module_base=0x10000, build_id=BUILD_ID,
            game={'pid': 42, 'creation': 10, 'path': str(Path.cwd() / 'EliteDangerous64.exe')},
            closed=False, connection_failed=False)
        self.route = HomeRoute(self.session, 10, self.session.module_base, identity_key(self.session.game),
            (((0x20000, 1, 0x30000, 0x20000, 1), b'\1'),),
            (((0x20000, 8, ((0, 1),)), (((0, 1), b'\2'),)),), (((8, 1), b'\3'),))
        self.calls = []
        self.io = SimpleNamespace(session=self.session, phase='home_route',
            read=self.sample(self.route.heap), object_fields=self.sample(self.route.objects, dict),
            module_read=self.sample(self.route.modules))

    def sample(self, rows, convert=lambda value: value):
        values = dict(rows)

        def read(*key):
            self.calls.append(key)
            return convert(values[key])

        return read

    def test_requires_original_session_fresh_packet_and_uncached_phase(self):
        for key, altered in (('packet_id', 10), ('packet_id', None), ('connection_failed', True)):
            with self.subTest(key=key, altered=altered):
                baseline = getattr(self.session, key)
                setattr(self.session, key, altered)
                with self.assertRaisesRegex(ValueError, 'fresh_packet_required'):
                    self.route.check(self.io)
                setattr(self.session, key, baseline)
        self.io.session = SimpleNamespace(**vars(self.session))
        with self.assertRaisesRegex(ValueError, 'fresh_packet_required'):
            self.route.check(self.io)
        self.io.session, self.io.phase = self.session, 'discovery'
        with self.assertRaisesRegex(ValueError, 'fresh_packet_required'):
            self.route.check(self.io)
        self.assertEqual(self.calls, [])

    def test_rechecks_each_exact_route_anchor_on_the_second_sample(self):
        self.route.check(self.io)
        self.assertEqual(len(self.calls), 3)
        for method, value, reason in (('read', b'\0', 'heap_changed'),
                ('object_fields', {(0, 1): b'\0'}, 'receiver_type_changed'),
                ('module_read', b'\0', 'dispatch_image_or_slot_changed')):
            with self.subTest(method=method):
                original = getattr(self.io, method)
                setattr(self.io, method, lambda *key: value)
                with self.assertRaisesRegex(ValueError, reason):
                    self.route.check(self.io)
                setattr(self.io, method, original)

    def test_packet_change_during_last_read_rejects_sample(self):
        def module_read(*key):
            self.session.packet_id += 1
            return b'\3'

        self.io.module_read = module_read
        with self.assertRaisesRegex(ValueError, 'fresh_packet_required'):
            self.route.check(self.io)

    def test_retained_registry_excludes_only_the_in_flight_handle(self):
        resource, address = 0x20000, 0x30000
        slot, width = resource + 0x600, 0x98
        source = bytes(range(width))
        header = address, width, slot, address, width
        cold = _ColdRoute(SimpleNamespace(saved={header: source}))
        cold.read(*header)
        registry = {'registry': hex(address), 'registry_owner_slot': hex(slot),
                    'resource': hex(resource), 'registry_header_hex': source.hex()}
        cold.retain_callback_registry(registry)
        route = HomeRoute(self.session, 10, self.session.module_base, identity_key(self.session.game),
                          tuple(cold.heap.items()), (), ())
        live = bytearray(source)
        live[0x78:0x7a] = b'\x71\x4d'

        def read(address_arg, length, anchor, owner, expected_span):
            self.assertEqual((anchor, owner, expected_span), (slot, address, width))
            offset = address_arg - address
            return bytes(live[offset:offset + length])

        self.io.read = read
        self.assertEqual(tuple(cold.heap), ((address, 0x78, slot, address, width),
                                          (address + 0x7a, 0x1e, slot, address, width)))
        self.assertEqual(cold.io.saved[header], source)
        route.check(self.io)
        for offset in (0, 0x10, 0x30, 0x38, 0x48, 0x58, 0x77, 0x7a, 0x90, 0x97):
            with self.subTest(offset=offset):
                live[offset] ^= 1
                with self.assertRaisesRegex(ValueError, 'heap_changed'):
                    route.check(self.io)
                live[offset] ^= 1

    def test_serialized_body_compacts_only_fully_observed_bytes(self):
        file, file_slot, abc = 0x2000, 0x1000, 0x3000
        table, mapping, address = 0x4000, 0x5000, 0x6000
        raw = b'\x00\x01\x02\xd0\x47\x00\x00'
        method = {'abc_file': file, 'abc_file_owner_slot': file_slot, 'method_id': 0,
            'original_abc': {'abc': abc},
            'original_body': {'body_index': 0, 'body_table': table, 'body_count': 1,
                'body_capacity': 1, 'body_owner_slot': table, 'original_body': address,
                'code_offset': 3, 'serialized_size': len(raw), 'code': address + 3,
                'code_hex': raw[3:5].hex()}}
        saved = {
            (file + 0xa0, 8, file_slot, file, 0x148): struct.pack('<Q', abc),
            (abc + 0xa8, 16, file + 0xa0, abc, 0x188): struct.pack('<2Q', mapping, 1),
            (mapping, 4, abc + 0xa8, mapping, 4): bytes(4),
            (abc + 0x90, 24, file + 0xa0, abc, 0x188): struct.pack('<3Q', table, 1, 1),
            (table, 8, abc + 0x90, table, 8): struct.pack('<Q', address),
            (address + 3, 2, table, address, 5): raw[3:5],
        }
        for position in (0, 1, 2, 5, 6):
            saved[address + position, 1, table, address, position + 1] = raw[position:position + 1]
        io = SimpleNamespace(saved=saved)
        original = _ColdRoute(io)
        original.original_body(method)
        self.assertEqual(original.heap, saved)

        compact = _ColdRoute(io, compact_body=True)
        compact.original_body(method)
        body = address, len(raw), table, address, len(raw)
        self.assertEqual(compact.heap[body], raw)
        self.assertEqual({k: v for k, v in compact.heap.items() if k != body},
                         {k: v for k, v in saved.items() if k[3] != address})

        del saved[address + 6, 1, table, address, 7]
        with self.assertRaises(KeyError):
            _ColdRoute(io, compact_body=True).original_body(method)
