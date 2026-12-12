"""Invented current-ABC/domain bytes. No process or AS3 execution."""
import copy
import json
from pathlib import Path
import struct
import unittest
from unittest.mock import patch

from native.as3_catalog import BUILD_ID
from native.focus_manager_domain import read_focus_manager_domain, DomainReader, VT


class Memory:
    def __init__(self):
        self.data, self.next = bytearray(0x40000), 0x1000
        self.base = 0x140000000
        self.slot, self.file, self.abc = self.alloc(8), self.alloc(0x148), self.alloc(0x188)
        self.pack(self.slot, '<Q', self.file)
        self.pack(self.file, '<Q', self.base + VT['file'])
        self.pack(self.file + 0xa0, '<Q', self.abc)
        self.pack(self.abc, '<Q', self.base + VT['abc'])
        self.pool = self.alloc(16 * 5)
        self.row = struct.pack('<4I', 3, 0xffffffff, 2, 0)
        self.pack(self.abc + 0x148, '<3Q', self.pool, 5, 5)
        self.data[self.pool + 64:self.pool + 80] = self.row
        self.name, self.uri = self.text('FocusManager', 6), self.text('core.focus', 2)
        self.names = self.alloc(24)
        self.pack(self.names + 16, '<Q', self.name)
        self.pack(self.file + 0x58, '<3Q', self.names, 3, 3)
        self.ns = self.namespace(self.uri)
        self.nsmap = self.table()
        self.pack(self.file + 0x38, '<Q', self.nsmap)
        h = 0x1505
        for b in reversed(struct.pack('<Qq', 3, -1)):
            h = (h * 0x1003f + b) & ((1 << 64) - 1)
        self.ns_bucket = h & 7
        self.entry(self.nsmap, self.ns_bucket, -1, self.ns_bucket, 3, (1 << 64) - 1, self.ns)
        self.domain, self.parent = self.alloc(0x78), self.alloc(0x78)
        self.map, self.parent_map = self.table(), self.table()
        self.pack(self.file + 0x30, '<Q', self.domain)
        for domain, parent, table in ((self.domain, self.parent, self.map), (self.parent, 0, self.parent_map)):
            self.pack(domain, '<Q', self.base + VT['domain'])
            self.pack(domain + 0x28, '<2Q', parent, table)
        self.target = self.alloc(0xf0)
        self.pack(self.target, '<Q', self.base + VT['class_descriptor'])
        self.bucket = (6 ^ (2 << 2)) & 7
        self.entry(self.map, self.bucket, -1, self.bucket, self.name, self.ns, self.target)
        qname = {'index': 4, 'kind': 0, 'raw_hex': self.row.hex(),
                 'namespace_id': 3, 'string_id': 2, 'string': {'text': 'FocusManager'},
                 'original_namespace': {'uri_text': 'core.focus', 'native_kind': 0}}
        self.method = {'abc_file': hex(self.file), 'abc_file_owner_slot': hex(self.slot),
            'instruction_symbols': {'instructions': [{'name': 'getlex', 'multiname': qname}]}}

    def alloc(self, size):
        address = self.next
        self.next += (size + 15) & ~15
        return address

    def pack(self, address, fmt, *values):
        struct.pack_into(fmt, self.data, address, *values)

    def text(self, text, hash24):
        raw = text.encode()
        node, data = self.alloc(40), self.alloc(max(1, len(raw)))
        self.pack(node, '<Q', data)
        self.pack(node + 28, '<II', hash24, len(raw))
        self.data[data:data + len(raw)] = raw
        return node

    def namespace(self, uri):
        ns = self.alloc(0x40)
        self.pack(ns, '<Q', self.base + VT['namespace'])
        self.pack(ns + 0x38, '<Q', uri)
        return ns

    def table(self):
        address = self.alloc(16 + 40 * 8)
        self.pack(address, '<2Q', 1, 7)
        for index in range(8):
            self.pack(address + 16 + 40 * index, '<q', -2)
        return address

    def entry(self, table, index, nxt, bucket, a, b, value):
        self.pack(table + 16 + 40 * index, '<q4Q', nxt, bucket, a, b, value)

    def read(self, address, size, slot, owner, span):
        if struct.unpack_from('<Q', self.data, slot)[0] != owner:
            raise ValueError('synthetic_owner_changed')
        if not owner <= address < address + size <= owner + span:
            raise ValueError('synthetic_bounds')
        return bytes(self.data[address:address + size])

    def inspect(self, **kwargs):
        return read_focus_manager_domain(self.read, build_id=BUILD_ID, module_base=self.base,
            abc_file=self.file, file_owner_slot=self.slot, method=self.method, **kwargs)


class DomainTests(unittest.TestCase):
    def test_exact_current_namespace_name_and_parent_first_lookup(self):
        m = Memory()
        r = m.inspect()
        self.assertEqual(r['class_descriptor_candidate']['address'], hex(m.target))
        self.assertEqual([v['domain'] for v in r['domain_lookups']], [hex(m.parent), hex(m.domain)])
        self.assertTrue(r['all_dependencies_rechecked'])
        self.assertFalse(r['singleton_verified'])
        self.assertIsNone(r['singleton'])
        self.assertFalse(r['product_eligible'])
        other = m.alloc(0xf0)
        m.entry(m.parent_map, m.bucket, -1, m.bucket, m.name, m.ns, other)
        self.assertEqual(m.inspect()['class_descriptor_candidate']['address'], hex(other))

    def test_same_uri_text_different_node_does_not_match(self):
        m = Memory()
        ns = m.namespace(m.text('core.focus', 2))
        m.entry(m.map, m.bucket, -1, m.bucket, m.name, ns, m.target)
        self.assertEqual(m.inspect()['reason'], 'class_descriptor_not_found_in_current_domain_chain')

    def test_same_uri_node_and_kind_in_different_namespace_is_supported_by_consumer(self):
        m = Memory()
        ns = m.namespace(m.uri)
        m.entry(m.map, m.bucket, -1, m.bucket, m.name, ns, m.target)
        self.assertEqual(m.inspect()['state'], 'class_descriptor_candidate')

    def test_missing_or_null_name_cache_is_unknown_without_vm_initialization(self):
        for used in (2, 3):
            m = Memory()
            m.pack(m.file + 0x60, '<Q', used)
            m.pack(m.names + 16, '<Q', 0)
            self.assertEqual(m.inspect()['reason'], 'name_cache_not_materialized')

    def test_unmaterialized_namespace_is_unknown(self):
        m = Memory()
        m.pack(m.file + 0x38, '<Q', 0)
        self.assertEqual(m.inspect()['reason'], 'namespace_cache_not_materialized')

    def test_collision_chain_resolves_exact_key(self):
        m = Memory()
        other = (m.bucket + 1) & 7
        m.entry(m.map, m.bucket, other, m.bucket, 0, 0, 0)
        m.entry(m.map, other, -1, m.bucket, m.name, m.ns, m.target)
        self.assertEqual(m.inspect()['class_descriptor_candidate']['address'], hex(m.target))

    def test_cycle_foreign_chain_and_out_of_bounds_are_rejected(self):
        for mode in ('cycle', 'foreign', 'oob', 'empty'):
            m = Memory()
            nxt = (m.bucket + 1) & 7
            m.entry(m.map, m.bucket, nxt, m.bucket, 0, 0, 0)
            if mode == 'cycle': m.entry(m.map, nxt, m.bucket, m.bucket, 0, 0, 0)
            elif mode == 'foreign': m.entry(m.map, nxt, -1, nxt, 0, 0, 0)
            elif mode == 'oob': m.entry(m.map, nxt, 100, m.bucket, 0, 0, 0)
            with self.subTest(mode=mode), self.assertRaises(ValueError): m.inspect()

    def test_wrong_owner_type_original_row_namespace_and_parent_cycle_fail(self):
        for mode in ('owner', 'file_type', 'domain_type', 'row', 'namespace', 'parent'):
            m = Memory()
            if mode == 'owner': m.pack(m.slot, '<Q', m.file + 8)
            elif mode == 'file_type': m.pack(m.file, '<Q', 0)
            elif mode == 'domain_type': m.pack(m.domain, '<Q', 0)
            elif mode == 'row': m.pack(m.pool + 64, '<I', 4)
            elif mode == 'namespace': m.pack(m.ns + 0x28, '<B', 8)
            else: m.pack(m.parent + 0x28, '<Q', m.domain)
            with self.subTest(mode=mode), self.assertRaises(ValueError): m.inspect()

    def test_end_recheck_detects_changed_bytes(self):
        m = Memory()
        reader, seen = m.read, [False]
        def changing(*args):
            if args[0] == m.target:
                if seen[0]: m.pack(m.target + 8, '<Q', 1)
                seen[0] = True
            return reader(*args)
        m.read = changing
        with self.assertRaisesRegex(ValueError, 'bytes_changed'): m.inspect()

    def test_namespace_uri_rechecks_consumed_storage_with_full_hash_word(self):
        m = Memory()
        slot = m.alloc(8)
        m.pack(slot, '<Q', m.ns)
        io = DomainReader(m.read, m.base, 64, 3)
        original = io.namespace(m.ns, slot, 'core.focus')
        self.assertEqual(original['uri']['hash24'], 2)
        self.assertIn((m.uri, 8, m.ns + 0x38, m.uri, 40), io.dependencies)
        self.assertIn((m.uri + 0x1c, 8, m.ns + 0x38, m.uri, 40), io.dependencies)
        self.assertNotIn((m.uri, 40, m.ns + 0x38, m.uri, 40), io.dependencies)
        m.pack(m.uri + 0x18, '<I', 477)
        self.assertEqual(io.namespace(m.ns, slot, 'core.focus'), original)
        io.finish()
        m.pack(m.uri + 0x1c, '<I', 0x01000002)
        with self.assertRaisesRegex(ValueError, 'focus_domain_bytes_changed'):
            io.finish()

    def test_namespace_uri_finish_rejects_payload_and_owner_changes(self):
        for kind in ('characters', 'length', 'pointer', 'owner'):
            with self.subTest(kind=kind):
                m = Memory()
                slot = m.alloc(8)
                m.pack(slot, '<Q', m.ns)
                io = DomainReader(m.read, m.base, 32, 3)
                io.namespace(m.ns, slot, 'core.focus')
                if kind == 'characters':
                    pointer, = struct.unpack_from('<Q', m.data, m.uri)
                    m.pack(pointer, '<B', ord('C'))
                elif kind == 'length':
                    m.pack(m.uri + 0x20, '<I', 3)
                elif kind == 'pointer':
                    m.pack(m.uri, '<Q', m.alloc(16))
                else:
                    m.pack(m.ns + 0x38, '<Q', m.text('core.focus', 2))
                with self.assertRaisesRegex(ValueError, 'focus_domain_bytes_changed|synthetic_owner_changed'):
                    io.finish()

    def test_existing_overlap_dependency_is_still_compared(self):
        m = Memory()
        slot = m.alloc(8)
        m.pack(slot, '<Q', m.ns)
        io = DomainReader(m.read, m.base, 32, 3)
        io.read(m.uri + 0x18, 12, m.ns + 0x38, m.uri, 40)
        io.namespace(m.ns, slot, 'core.focus')
        m.pack(m.uri + 0x18, '<I', 477)
        with self.assertRaisesRegex(ValueError, 'focus_domain_bytes_changed'):
            io.finish()

    def test_deadline_and_read_budget_include_final_callbacks(self):
        with self.assertRaisesRegex(ValueError, 'read_limit'): Memory().inspect(max_reads=1)
        m, tick = Memory(), [0.0]
        reader = m.read
        def late(*args):
            raw = reader(*args)
            tick[0] = 4.0
            return raw
        m.read = late
        with patch('native.focus_manager_domain.time.monotonic', side_effect=lambda: tick[0]):
            with self.assertRaisesRegex(ValueError, 'deadline'): m.inspect()

    def test_unsupported_build_and_qname_file_mismatch(self):
        m = Memory()
        with self.assertRaisesRegex(ValueError, 'unsupported_build'):
            read_focus_manager_domain(m.read, build_id='other', module_base=m.base,
                abc_file=m.file, file_owner_slot=m.slot, method=m.method)
        m.method['abc_file'] = hex(m.file + 8)
        with self.assertRaisesRegex(ValueError, 'method_file_mismatch'): m.inspect()
        m = Memory()
        second = copy.deepcopy(m.method['instruction_symbols']['instructions'][0])
        second['multiname']['index'] = 3
        m.method['instruction_symbols']['instructions'].append(second)
        with self.assertRaisesRegex(ValueError, 'ambiguous'): m.inspect()

    def class_anchors(self):
        m = Memory()
        traits, link = m.alloc(0xf0), m.alloc(0x30)
        m.pack(m.target + 0xd8, '<Q', traits)
        m.pack(traits, '<Q', m.base + VT['instance_traits'])
        m.pack(traits + 0xd8, '<3Q', m.ns, m.name, link)
        m.pack(link, '<Q', m.base + VT['class'])
        return m, traits, link

    def test_optional_typed_class_anchors_do_not_become_singleton(self):
        m, traits, link = self.class_anchors()
        result = m.inspect(include_class_anchors=True)
        anchors = result['class_anchors']
        self.assertEqual(anchors['class_name']['qualified_name'], 'core.focus::FocusManager')
        self.assertEqual(anchors['linked_object']['address'], hex(link))
        self.assertTrue(anchors['qname_pointer_identity_matched'])
        self.assertFalse(result['singleton_verified'])
        self.assertIsNone(anchors['linked_object_semantics'])

    def test_optional_class_anchor_owner_and_identity_changes_rejected(self):
        for failure in ('type', 'name_identity', 'namespace_identity'):
            m, traits, link = self.class_anchors()
            if failure == 'type': m.pack(traits, '<Q', 0)
            elif failure == 'name_identity': m.pack(traits + 0xe0, '<Q', m.text('FocusManager', 6))
            else: m.pack(traits + 0xd8, '<Q', m.namespace(m.text('core.focus', 2)))
            with self.subTest(failure=failure), self.assertRaises(ValueError): m.inspect(include_class_anchors=True)

    def test_narrow_traits_reject_changes_to_consumed_fields_and_owner(self):
        for field, narrow, fails in ((11, True, False), (24, True, False), (11, False, True),
                                     (0, True, True), (0xd8, True, True), (0xe0, True, True),
                                     (0xe8, True, True), ('owner', True, True)):
            with self.subTest(field=field, narrow=narrow):
                memory, traits, _ = self.class_anchors()
                original = memory.read
                chosen = (traits + 0xd8, 24) if narrow else (traits, 240)
                changed = False

                def read(*request):
                    nonlocal changed
                    result = original(*request)
                    if not changed and request[:2] == chosen:
                        changed = True
                        if field == 'owner':
                            memory.pack(memory.target + 0xd8, '<Q', traits + 0x10)
                        else:
                            memory.data[traits + field] ^= 1
                    return result

                memory.read = read
                options = {'include_class_anchors': True, '_focus_type_fields_only': narrow}
                if fails:
                    with self.assertRaisesRegex(ValueError, 'bytes_changed|synthetic_owner_changed'):
                        memory.inspect(**options)
                else:
                    self.assertTrue(memory.inspect(**options)['all_dependencies_rechecked'])
                self.assertTrue(changed)

    def test_product_linked_object_reads_only_vtable_with_original_owner(self):
        for kind in ('class', 'class_object_traits'):
            with self.subTest(kind=kind):
                memory, traits, link = self.class_anchors()
                memory.pack(link, '<Q', memory.base + VT[kind])
                options = {'include_class_anchors': True}
                original = memory.inspect(**options)['class_anchors']['linked_object'].copy()
                owner = (traits + 0xe8, link, 0x30)
                key = (link, 8, *owner)
                with patch.object(memory, 'read', wraps=memory.read) as read:
                    current = memory.inspect(**options, _focus_type_fields_only=True)
                requests = [call.args for call in read.call_args_list]
                self.assertEqual(requests.count(key), 2)
                self.assertNotIn((link, 0x30, *owner), requests)
                linked = current['class_anchors']['linked_object'].copy()
                raw = bytes.fromhex(original.pop('raw_hex'))
                self.assertEqual(len(raw), 0x30)
                self.assertEqual(linked.pop('vtable_read'), {'request': list(key), 'raw_hex': raw[:8].hex()})
                self.assertEqual(linked, original)

    def test_product_linked_vtable_must_survive_recheck(self):
        for offset, product, fails in ((11, True, False), (11, False, True), (0, True, True)):
            with self.subTest(offset=offset, product=product):
                memory, traits, link = self.class_anchors()
                key = (link, 8 if product else 0x30, traits + 0xe8, link, 0x30)
                read = memory.read
                changed = False

                def changing_read(*request):
                    nonlocal changed
                    value = read(*request)
                    if request == key and not changed:
                        changed = True
                        memory.data[link + offset] ^= 1
                    return value

                memory.read = changing_read
                options = {'include_class_anchors': True, '_focus_type_fields_only': product}
                if fails:
                    with self.assertRaisesRegex(ValueError, 'bytes_changed'):
                        memory.inspect(**options)
                else:
                    self.assertTrue(memory.inspect(**options)['all_dependencies_rechecked'])
                self.assertTrue(changed)

    def test_unmaterialized_traits_and_null_link_are_explicit(self):
        self.assertEqual(Memory().inspect(include_class_anchors=True)['class_anchors']['state'],
                         'instance_traits_not_materialized')
        m, traits, link = self.class_anchors()
        m.pack(traits + 0xe8, '<Q', 0)
        self.assertIsNone(m.inspect(include_class_anchors=True)['class_anchors']['linked_object'])


class ClosedReplayTests(unittest.TestCase):
    """Locally available completed raw bytes; never a replacement for live proof."""
    root = Path(__file__).resolve().parents[1]
    session = root / 'runtime/sessions/20261103T220801Z-19c3f4bc/internal'

    def source(self, name):
        from native.menu_watch_probe import SavedReads
        directory = self.session / name
        if not directory.exists():
            self.skipTest('closed local raw artifact not available in this checkout')
        summary = json.loads((directory / 'summary.json').read_text(encoding='utf-8'))
        rows = [json.loads(v) for v in (directory / 'reads.jsonl').read_text(encoding='utf-8').splitlines()]
        saved = SavedReads(rows, summary['game'], BUILD_ID)
        def read(address, size, slot, owner, span):
            if struct.unpack('<Q', saved.get(slot, 8))[0] != owner:
                raise ValueError('closed_owner_mismatch')
            if not owner <= address < address + size <= owner + span:
                raise ValueError('closed_owner_bounds')
            return saved.get(address, size)
        return summary, rows, read

    def test_two_completed_sources_replay_current_maps_and_keep_singleton_unknown(self):
        for name, extension, extra_reads in (('general-controls-current-focus-domain-01', False, 3),
                                             ('general-controls-current-focus-class-01', True, 7)):
            summary, rows, read = self.source(name)
            method = summary['callback_registry']['methods']['OnInputButton']['callbacks'][0]['target']['method']
            result = read_focus_manager_domain(read, build_id=BUILD_ID,
                module_base=int(summary['module_base'], 0), abc_file=int(method['abc_file'], 0),
                file_owner_slot=int(method['abc_file_owner_slot'], 0), method=method,
                include_class_anchors=extension)
            # The new narrow ranges are projected from observed legacy bytes.
            # This checks interpretation, not a new acquisition or packet end.
            wanted = copy.deepcopy(summary['focus_manager_domain'])
            self.assertEqual(result.pop('read_count'), wanted.pop('read_count') + extra_reads)
            for value in (result, wanted):
                value.pop('elapsed_seconds', None)
            self.assertEqual(result, wanted)
            self.assertFalse(result['singleton_verified'])
            self.assertFalse(result['product_eligible'])
            if extension:
                self.assertEqual(result['class_anchors']['class_name']['qualified_name'], 'core.focus::FocusManager')

    def test_pending_only_closed_records_do_not_authorize_lookup(self):
        from native.menu_watch_probe import SavedReads
        summary, rows, read = self.source('general-controls-current-focus-class-01')
        with self.assertRaises(ValueError):
            SavedReads([row for row in rows if row['kind'] != 'native_packet_finished'], summary['game'], BUILD_ID)


if __name__ == '__main__':
    unittest.main()
