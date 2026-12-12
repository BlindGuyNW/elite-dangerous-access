"""Invented AS3 class/getter bytes and closed-read boundaries; no processes."""
import json
from pathlib import Path
import struct
import unittest
from unittest.mock import patch

from native.as3_catalog import BUILD_ID
from native.focus_manager_domain import VT
from native.focus_manager_static import read_focus_manager_static, VT_CLASS, VT_GLOBAL_TRAITS
from native.test_focus_manager_domain import Memory as DomainMemory


class Memory(DomainMemory):
    def __init__(self):
        super().__init__()
        self.pool = self.alloc(6 * 16)
        self.pack(self.abc + 0x148, '<3Q', self.pool, 6, 6)
        self.data[self.pool + 64:self.pool + 80] = self.row
        self.instance_name = self.text('instance', 3)
        self.public_uri = self.text('', 0)
        self.public_ns = self.namespace(self.public_uri)
        self.instance_row = struct.pack('<4I', 1, 0xffffffff, 3, 0)
        self.data[self.pool + 80:self.pool + 96] = self.instance_row
        self.names = self.alloc(4 * 8)
        self.pack(self.file + 0x58, '<3Q', self.names, 4, 4)
        self.pack(self.names + 16, '<2Q', self.name, self.instance_name)
        h = 0x1505
        for byte in reversed(struct.pack('<Qq', 1, -1)):
            h = (h * 0x1003f + byte) & ((1 << 64) - 1)
        assert h & 7 != self.ns_bucket
        self.entry(self.nsmap, h & 7, -1, h & 7, 1, (1 << 64) - 1, self.public_ns)
        self.pack(self.nsmap, '<Q', 2)
        self.method['instruction_symbols']['instructions'].append({'name': 'getproperty', 'multiname': {
            'index': 5, 'kind': 0, 'raw_hex': self.instance_row.hex(),
            'string': {'text': 'instance'}, 'original_namespace': {'uri_text': '', 'native_kind': 0}}})
        self.it, self.global_object, self.gt, self.cls = (
            self.alloc(0xf0), self.alloc(4096), self.alloc(0x108), self.alloc(4096))
        self.pack(self.target + 0xd8, '<Q', self.it)
        self.pack(self.target + 0xe8, '<Q', self.file)
        self.pack(self.it, '<Q', self.base + VT['instance_traits'])
        self.pack(self.it + 0xa8, '<Q', self.cls)
        self.pack(self.it + 0xd8, '<3Q', self.ns, self.name, self.global_object)
        self.pack(self.global_object, '<Q', self.base + VT['class'])
        self.pack(self.global_object + 0x28, '<Q', self.gt)
        self.pack(self.global_object + 0x48, '<Q', self.cls)
        self.pack(self.gt, '<Q', self.base + VT_GLOBAL_TRAITS)
        self.pack(self.gt + 0x100, '<Q', self.file)
        self.pack(self.cls, '<Q', self.base + VT_CLASS)
        self.pack(self.cls + 0x28, '<Q', self.target)
        self.global_rows = self.alloc(64)
        self.pack(self.gt + 0x28, '<4Q', 0, 0, self.global_rows, 1)
        self.make_row(self.global_rows, self.name, self.ns, 3, 0x48)
        self.rows = self.alloc(3 * 64)
        self.pack(self.target + 0x28, '<4Q', 0, 0, self.rows, 3)
        self.make_row(self.rows, self.instance_name, self.public_ns, 12, 0, self.file)
        self.make_row(self.rows + 64, self.text('_inventedStored', 9), self.public_ns, 3, 0x80)
        self.make_row(self.rows + 128, self.text('inventedEnabled', 12), self.public_ns, 5, 0x88)
        self.pack(self.cls + 0x80, '<Q', 0xabc0)
        self.pack(self.cls + 0x88, '<B', 1)
        self.table, self.values = self.alloc(24), self.alloc(32)
        self.pack(self.target + 0xb8, '<Q', self.table)
        self.pack(self.table, '<3Q', self.target, self.values, 1)
        self.pack(self.values, '<I', 6)
        self.pack(self.values + 16, '<IIQ', 7, 0x12345678, self.target)
        self.source, self.original_bodies, self.mapping, self.runtime_bodies = (
            self.alloc(0x228), self.alloc(8), self.alloc(32), self.alloc(80))
        self.pack(self.abc + 0x180, '<Q', self.source)
        self.pack(self.source + 0x18, '<I', 0x200)
        self.pack(self.source + 0x28, '<HH', 16, 46)
        self.pack(self.abc + 0x20, '<HH', 16, 46)
        self.pack(self.abc + 0x10, '<I', 0x200)
        self.pack(self.abc + 0x90, '<3Q', self.original_bodies, 1, 1)
        self.pack(self.abc + 0xa8, '<2Q', self.mapping, 8)
        self.pack(self.file + 0x130, '<3Q', self.runtime_bodies, 1, 1)
        self.record = self.source + 0x81
        self.raw_body = bytes([7, 1, 1, 0, 1, 4, 0xd0, 0x30, 0x20, 0x48, 0, 0])
        self.data[self.record:self.record + len(self.raw_body)] = self.raw_body
        self.pack(self.original_bodies, '<Q', self.record)
        self.pack(self.runtime_bodies + 8, '<Q', self.record + len(self.raw_body))

    def make_row(self, address, name, ns, kind, offset, file=0):
        self.pack(address, '<QqIiQQQ', name, -1, kind << 6, offset, ns, 0, file)

    def inspect(self, **kwargs):
        return read_focus_manager_static(self.read, build_id=BUILD_ID, module_base=self.base,
            abc_file=self.file, file_owner_slot=self.slot, method=self.method, **kwargs)


class StaticTests(unittest.TestCase):
    def test_current_instance_type_reads_keep_the_original_owner(self):
        from native.test_input_route_gate import RouteMemory

        memory = RouteMemory()
        full = memory.current()
        instance = full['focus_manager_static']['current_instance']
        address, slot = (int(instance[key], 0) for key in ('address', 'owner_slot'))
        memory.pack(address + 0x20, '<B', 1)
        with patch.object(memory, 'read', wraps=memory.read) as reads:
            current = memory.current(_focus_type_fields_only=True)
        fields = current['focus_manager_static']['current_instance']
        self.assertEqual(full['current_focus'], current['current_focus'])
        self.assertNotIn('raw_prefix_hex', fields)
        self.assertNotIn((address, 48, slot, address, 48), [call.args for call in reads.call_args_list])
        for name, offset in (('vtable_read', 0), ('instance_traits_pointer_read', 0x28)):
            key = (address + offset, 8, slot, address, 48)
            self.assertEqual(fields[name]['request'], list(key))
            self.assertGreaterEqual([call.args for call in reads.call_args_list].count(key), 2)

    def test_owned_descriptor_fields_recheck_type_and_traits_pointer(self):
        for narrow, offset, fails in ((False, 0x18, True), (True, 0x18, False),
                                     (True, 0, True), (True, 0xd8, True)):
            with self.subTest(narrow=narrow, offset=offset):
                memory = Memory()
                target = memory.target
                slot = memory.map + 16 + 40 * memory.bucket + 32
                key = (target + (0xd8 if offset == 0xd8 else 0), 8 if narrow else 0xf0,
                       slot, target, 0xf0)
                original_read = memory.read
                samples = 0

                def changing_read(*request):
                    nonlocal samples
                    if request == key:
                        samples += 1
                        if samples == 2:
                            memory.data[target + offset] ^= 1
                    return original_read(*request)

                with patch.object(memory, 'read', side_effect=changing_read):
                    if fails:
                        with self.assertRaisesRegex(ValueError, 'focus_domain_bytes_changed'):
                            memory.inspect(_focus_type_fields_only=narrow)
                    else:
                        proof = memory.inspect(_focus_type_fields_only=narrow)
                        self.assertTrue(proof['all_dependencies_rechecked'])
                        self.assertEqual(proof['domain']['class_descriptor_candidate']['vtable_read']['request'],
                                         list(key))
                self.assertGreaterEqual(samples, 2)

    def direct_instance(self):
        m = Memory()
        m.instance = m.alloc(4096)
        m.make_row(m.rows, m.instance_name, m.public_ns, 3, 0x58, m.file)
        m.pack(m.rows + 32, '<Q', m.target)
        m.pack(m.cls + 0x58, '<Q', m.instance)
        m.pack(m.instance, '<Q', m.base + 0x04ea6dd0)
        m.pack(m.instance + 0x28, '<Q', m.it)
        m.instance_rows = m.alloc(3 * 64)
        m.pack(m.it + 0x28, '<4Q', 0, 0, m.instance_rows, 3)
        m.make_row(m.instance_rows, m.text('inventedOwner', 13), m.public_ns, 3, 0x60)
        m.make_row(m.instance_rows + 64, m.text('inventedFlag', 14), m.public_ns, 5, 0x68)
        m.make_row(m.instance_rows + 128, m.text('uninterpretedArray', 15), m.public_ns, 1, 0x78)
        m.pack(m.instance + 0x60, '<Q', 0xccc2)
        m.pack(m.instance + 0x68, '<B', 1)
        return m

    def test_actual_storage_kind_branch_reads_named_field_without_fabricating_getter(self):
        m = self.direct_instance()
        result = m.inspect()
        self.assertEqual(result['state'], 'current_named_static_instance_reference')
        self.assertEqual(result['current_instance']['address'], hex(m.instance))
        self.assertEqual(result['instance_binding']['field']['address'], hex(m.cls + 0x58))
        self.assertTrue(result['current_instance']['same_instance_traits_as_class'])
        self.assertNotIn('instance_getter', result)
        self.assertFalse(result['instance_binding']['getter_method_exists'])
        self.assertFalse(result['singleton_verified'])
        self.assertFalse(result['current_input_target_verified'])
        self.assertFalse(result['product_eligible'])
        fields = result['current_instance']['data_fields']
        self.assertEqual(fields[0]['raw_reference'], '0xccc2')
        self.assertIsNone(fields[0]['target_type'])
        self.assertTrue(fields[1]['value'])
        self.assertEqual(fields[2]['state'], 'uninterpreted')

    def test_direct_instance_null_tag_type_declared_type_and_identity_reject_or_stay_unknown(self):
        m = self.direct_instance()
        m.pack(m.cls + 0x58, '<Q', 0)
        self.assertEqual(m.inspect()['state'], 'current_static_instance_null')
        for failure in ('tag', 'type', 'traits', 'declaration'):
            m = self.direct_instance()
            if failure == 'tag': m.pack(m.cls + 0x58, '<Q', m.instance | 1)
            elif failure == 'type': m.pack(m.instance, '<Q', m.base + VT_CLASS)
            elif failure == 'traits': m.pack(m.instance + 0x28, '<Q', m.it + 8)
            else: m.pack(m.rows + 32, '<Q', m.target + 8)
            with self.subTest(failure=failure), self.assertRaises(ValueError): m.inspect()

    def test_direct_instance_change_after_class_name_read_is_rejected(self):
        m = self.direct_instance()
        original, seen = m.read, [0]
        def read(*args):
            if args[0] == m.cls + 0x58:
                seen[0] += 1
                if seen[0] > 1: m.pack(m.cls + 0x58, '<Q', m.instance + 16)
            return original(*args)
        m.read = read
        with self.assertRaises(ValueError): m.inspect()

    def test_instance_scalar_noncanonical_is_unknown_and_metadata_change_rejects(self):
        m = self.direct_instance()
        m.pack(m.instance + 0x68, '<B', 2)
        result = m.inspect()
        self.assertIsNone(result['current_instance']['data_fields'][1]['value'])
        self.assertEqual(result['current_instance']['data_fields'][1]['value_state'], 'unknown_noncanonical_boolean')
        m = self.direct_instance()
        original, count = m.read, [0]
        def changed(*args):
            if args[0] == m.instance_rows:
                count[0] += 1
                if count[0] > 1: m.pack(m.instance_rows + 20, '<i', 0x70)
            return original(*args)
        m.read = changed
        with self.assertRaises(ValueError): m.inspect()

    def event_dispatcher_instance(self):
        m = self.direct_instance()
        m.parent = m.alloc(0x88)
        m.pack(m.parent, '<Q', m.base + 0x04eb8960)
        m.pack(m.parent + 0x80, '<I', 0x80)
        m.pack(m.it + 0xb0, '<Q', m.parent)
        m.pack(m.it + 0x30, '<Q', m.parent + 0x28)
        m.pack(m.instance, '<Q', m.base + 0x04eb8890)
        m.pack(m.instance_rows + 20, '<i', 0x90)
        m.pack(m.instance_rows + 64 + 20, '<i', 0x98)
        m.pack(m.instance + 0x90, '<Q', 0xddd0)
        m.pack(m.instance + 0x98, '<B', 1)
        return m

    def test_native_event_dispatcher_type_is_chosen_by_current_parent_factory(self):
        m = self.event_dispatcher_instance()
        r = m.inspect()['current_instance']
        self.assertEqual(r['vtable_rva'], '0x4eb8890')
        self.assertEqual(r['native_base_proof']['parent'], hex(m.parent))
        self.assertEqual(r['native_base_proof']['factory_rva'], '0x458bf0')
        self.assertEqual(r['data_fields'][0]['raw_reference'], '0xddd0')
        self.assertTrue(r['data_fields'][1]['value'])
        for failure in ('unknown_parent', 'wrong_vptr', 'invalid_size', 'field_in_native_prefix'):
            m = self.event_dispatcher_instance()
            if failure == 'unknown_parent': m.pack(m.parent, '<Q', m.base + 0x04eaa570)
            elif failure == 'wrong_vptr': m.pack(m.instance, '<Q', m.base + 0x04ea6dd0)
            elif failure == 'invalid_size': m.pack(m.parent + 0x80, '<I', 0x38)
            else: m.pack(m.instance_rows + 20, '<i', 0x60)
            with self.subTest(failure=failure), self.assertRaises(ValueError): m.inspect()

    def test_current_global_class_cache_and_getter_are_distinct_from_singleton(self):
        m = Memory()
        result = m.inspect()
        self.assertEqual(result['state'], 'current_class_and_static_getter_metadata')
        self.assertTrue(result['global_qname_class_cache_match'])
        self.assertEqual(result['class_object']['address'], hex(m.cls))
        getter = result['instance_getter']
        self.assertEqual(getter['method_id'], 7)
        self.assertEqual(getter['unused_upper_dword'], 0x12345678)
        self.assertEqual(getter['original_body']['code_hex'], 'd0302048')
        self.assertEqual([row['name'] for row in getter['instruction_symbols']['instructions']],
                         ['getlocal0', 'pushscope', 'pushnull', 'returnvalue'])
        self.assertEqual(result['static_data_fields'][0]['raw_hex'], 'c0ab000000000000')
        # The test getter returns null despite a non-null invented data field.
        self.assertIsNone(result['singleton'])
        self.assertFalse(result['getter_return_storage_verified'])
        self.assertFalse(result['singleton_verified'])
        self.assertFalse(result['product_eligible'])
        self.assertTrue(result['all_dependencies_rechecked'])

    def test_null_class_is_unknown_and_never_initializes_vm(self):
        m = Memory()
        m.pack(m.it + 0xa8, '<Q', 0)
        result = m.inspect()
        self.assertEqual(result['state'], 'unknown')
        self.assertNotIn('instance_getter', result)
        self.assertEqual(result['reason'], 'class_cache_not_materialized_no_vm_initialization')

    def test_global_supports_only_explicit_strong_reference_representations(self):
        for kind in (2, 3, 4):
            m = Memory()
            m.make_row(m.global_rows, m.name, m.ns, kind, 0x48)
            if kind == 2:
                m.data[m.global_object + 0x48:m.global_object + 0x68] = bytes(32)
                m.pack(m.global_object + 0x48, '<I', 12)
                m.pack(m.global_object + 0x58, '<Q', m.cls)
            with self.subTest(kind=kind): self.assertTrue(m.inspect()['global_qname_class_cache_match'])
        for failure in ('tag', 'weak', 'primitive', 'disagreement'):
            m = Memory()
            if failure == 'tag': m.pack(m.global_object + 0x48, '<Q', m.cls | 1)
            elif failure == 'weak':
                m.make_row(m.global_rows, m.name, m.ns, 2, 0x48)
                m.pack(m.global_object + 0x48, '<I', 12 | 512)
            elif failure == 'primitive': m.make_row(m.global_rows, m.name, m.ns, 5, 0x48)
            else: m.pack(m.global_object + 0x48, '<Q', m.cls + 16)
            with self.subTest(failure=failure), self.assertRaises(ValueError): m.inspect()

    def test_same_text_different_name_or_namespace_node_is_not_same_qname(self):
        for field in ('name', 'namespace'):
            m = Memory()
            if field == 'name': m.pack(m.global_rows, '<Q', m.text('FocusManager', 6))
            else: m.pack(m.global_rows + 24, '<Q', m.namespace(m.text('core.focus', 2)))
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'global_binding'): m.inspect()

    def test_duplicate_current_getter_binding_is_rejected(self):
        m = Memory()
        m.make_row(m.rows + 64, m.instance_name, m.public_ns, 12, 0, m.file)
        with self.assertRaisesRegex(ValueError, 'instance_binding_missing_or_ambiguous'): m.inspect()

    def test_class_file_owner_type_and_backlink_must_all_match(self):
        for field, target, value in (
            ('descriptor_file', lambda m: m.target + 0xe8, lambda m: m.file + 8),
            ('class_type', lambda m: m.cls, lambda m: m.base + VT['class']),
            ('class_traits', lambda m: m.cls + 0x28, lambda m: m.target + 8),
            ('global_type', lambda m: m.global_object, lambda m: m.base + VT_CLASS),
            ('global_traits', lambda m: m.gt, lambda m: 0),
            ('global_file', lambda m: m.gt + 0x100, lambda m: m.file + 8)):
            m = Memory()
            m.pack(target(m), '<Q', value(m))
            with self.subTest(field=field), self.assertRaises(ValueError): m.inspect()

    def test_getter_binding_value_declaring_traits_and_file_are_not_guessed(self):
        for failure in ('data', 'index', 'count', 'table_owner', 'method_kind', 'declaring', 'file', 'body'):
            m = Memory()
            if failure == 'data': m.pack(m.rows + 16, '<I', 5 << 6)
            elif failure == 'index': m.pack(m.rows + 20, '<i', -1)
            elif failure == 'count': m.pack(m.table + 16, '<Q', 2049)
            elif failure == 'table_owner': m.pack(m.table, '<Q', m.it)
            elif failure == 'method_kind': m.pack(m.values, '<I', 5)
            elif failure == 'declaring': m.pack(m.values + 24, '<Q', m.it)
            elif failure == 'file': m.pack(m.rows + 40, '<Q', m.file + 8)
            else: m.pack(m.record, '<B', 6)
            with self.subTest(failure=failure), self.assertRaises(ValueError): m.inspect()

    def test_oversized_counts_and_field_offsets_are_rejected(self):
        for failure in ('rows', 'data_offset', 'global_offset', 'cycle'):
            m = Memory()
            if failure == 'rows': m.pack(m.target + 0x40, '<Q', 513)
            elif failure == 'data_offset': m.pack(m.rows + 64 + 20, '<i', 0x28)
            elif failure == 'global_offset': m.pack(m.global_rows + 20, '<i', 4093)
            else: m.pack(m.target + 0x30, '<Q', m.target + 0x28)
            with self.subTest(failure=failure), self.assertRaises(ValueError): m.inspect()

    def test_changed_slot_during_final_recheck_drops_candidate(self):
        m = Memory()
        original, seen = m.read, [0]
        def reader(*args):
            if args[0] == m.cls + 0x80:
                seen[0] += 1
                if seen[0] > 1: m.pack(m.cls + 0x80, '<Q', 0xabd0)
            return original(*args)
        m.read = reader
        with self.assertRaisesRegex(ValueError, 'bytes_changed'): m.inspect()

    def test_budget_deadline_and_unrelated_instance_qname_fail(self):
        with self.assertRaisesRegex(ValueError, 'read_limit'): Memory().inspect(max_reads=1)
        m = Memory()
        m.method['instruction_symbols']['instructions'][-1]['multiname']['string']['text'] = 'other'
        with self.assertRaisesRegex(ValueError, 'qname'): m.inspect()
        m, clock = Memory(), [0.0]
        reader = m.read
        def late(*args):
            raw = reader(*args)
            clock[0] = 5.0
            return raw
        m.read = late
        with patch('native.focus_manager_domain.time.monotonic', side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(ValueError, 'deadline'): m.inspect()

    def test_closed_class_capture_does_not_fabricate_uncollected_class_bytes(self):
        directory = Path(__file__).resolve().parents[1] / 'runtime/sessions/20261103T220801Z-19c3f4bc/internal/general-controls-current-focus-class-01'
        if not directory.is_dir(): self.skipTest('clone-local closed evidence absent')
        from native.menu_watch_probe import SavedReads
        summary = json.loads((directory / 'summary.json').read_text(encoding='utf-8'))
        records = [json.loads(line) for line in (directory / 'reads.jsonl').read_text().splitlines()]
        saved = SavedReads(records, summary['game'], BUILD_ID)
        def read(address, size, slot, owner, span):
            if struct.unpack('<Q', saved.get(slot, 8))[0] != owner:
                raise ValueError('closed_owner_mismatch')
            return saved.get(address, size)
        method = summary['callback_registry']['methods']['OnInputButton']['callbacks'][0]['target']['method']
        with self.assertRaisesRegex(ValueError, 'source_required_bytes_missing_or_conflicting:0x21946a272a0:8'):
            read_focus_manager_static(read, build_id=BUILD_ID, module_base=int(summary['module_base'], 0),
                abc_file=int(method['abc_file'], 0), file_owner_slot=int(method['abc_file_owner_slot'], 0), method=method)

    def test_completed_home_data_field_source_replays_without_getter_or_global_claim(self):
        directory = Path(__file__).resolve().parents[1] / 'runtime/sessions/20261103T235244Z-ada48247/internal/home-focus-static-03'
        if not directory.is_dir(): self.skipTest('clone-local closed evidence absent')
        from native.menu_watch_probe import SavedReads
        summary = json.loads((directory / 'summary.json').read_text(encoding='utf-8'))
        records = [json.loads(line) for line in (directory / 'reads.jsonl').read_text().splitlines()]
        saved = SavedReads(records, summary['game'], BUILD_ID)
        def read(address, size, slot, owner, span):
            if struct.unpack('<Q', saved.get(slot, 8))[0] != owner:
                raise ValueError('closed_owner_mismatch')
            if not owner <= address < address + size <= owner + span:
                raise ValueError('closed_owner_bounds')
            return saved.get(address, size)
        method = summary['callback_registry']['methods']['OnInputButton']['callbacks'][0]['target']['method']
        result = read_focus_manager_static(read, build_id=BUILD_ID, module_base=int(summary['module_base'], 0),
            abc_file=int(method['abc_file'], 0), file_owner_slot=int(method['abc_file_owner_slot'], 0), method=method)
        expected = summary['focus_manager_static']
        self.assertEqual(result['read_count'], expected['read_count'] + 15)
        self.assertEqual(result['domain']['read_count'], expected['domain']['read_count'] + 7)

        def deterministic(value):
            if isinstance(value, dict):
                return {k: deterministic(v) for k, v in value.items()
                        if k not in ('elapsed_seconds', 'read_count')}
            if isinstance(value, list): return [deterministic(v) for v in value]
            return value
        self.assertEqual(deterministic(result), deterministic(expected))
        self.assertEqual(result['instance_binding']['kind'], 'direct_static_reference_field')
        self.assertNotIn('instance_getter', result)
        self.assertFalse(result['current_instance']['global_uniqueness_verified'])
        self.assertFalse(result['current_input_target_verified'])
        self.assertFalse(result['product_eligible'])


if __name__ == '__main__':
    unittest.main()
