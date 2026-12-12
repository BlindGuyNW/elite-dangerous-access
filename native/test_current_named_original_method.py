import struct
from types import SimpleNamespace
import unittest

from native.as3_catalog import BUILD_ID
from native.current_named_original_method import read_current_named_original_method
from native.test_dropdown_expansion import ExpansionMemory


INTERFACE = 'core.focus:IFocusElement'
SELECTOR = {'name': 'handleInput', 'namespace_kind_low4': 0, 'namespace_uri': INTERFACE, 'storage_kind': 11}


class Memory(ExpansionMemory):
    def __init__(self):
        super().__init__()
        self.session = SimpleNamespace(packet_id=3, build_id=BUILD_ID, module_base=self.module_base)
        self.phase = 'named_method_uncached'
        self.handler_row = self.skin_rows + 64
        self.handler_name = self.string('handleInput')
        self.interface = self.namespace(INTERFACE, 0)
        self.pack(self.handler_row, '<Q', self.handler_name)
        self.pack(self.handler_row + 24, '<Q', self.interface)

    def add_derived_methods(self, count, *, last_namespace=None):
        rows = self.alloc(count * 64)
        irrelevant = self.string('unrelatedMethod')
        for index in range(count):
            name, namespace = irrelevant, self.public_ns
            if last_namespace is not None and index == count - 1:
                name, namespace = self.handler_name, last_namespace
            self.pack(rows + index * 64, '<QqIiQ', name, -1, (11 << 6) | 4, 123, namespace)
        self.pack(self.skin_t + 0x38, '<2Q', rows, count)

    def probe(self, **kwargs):
        return read_current_named_original_method(self, build_id=BUILD_ID, module_base=self.module_base,
            item=self.skin, expected_class='frontend.skins::OptionComboBoxSkin', selector=SELECTOR, **kwargs)


class CurrentNamedOriginalMethodTests(unittest.TestCase):
    def test_one_inherited_interface_method_among_unrelated_methods(self):
        memory = Memory()
        memory.add_derived_methods(300, last_namespace=memory.public_ns)
        original = memory.probe()
        method, = original['methods']
        self.assertEqual(method['qname']['namespace_address'], hex(memory.interface))
        self.assertEqual(method['metadata_index'], 1)
        self.assertEqual(method['method_id'], 1)
        self.assertEqual(method['state'], 'original_instructions_and_current_names')
        self.assertEqual(method['declaration']['class']['qualified_name'], 'core.skins::AbstractComboBoxSkin')
        self.assertEqual(original['native_packet_id'], 3)
        self.assertTrue(original['caller_native_end_required'])
        self.assertFalse(original['caller_interface_qname_identity_verified'])
        self.assertFalse(original['actual_invocation_verified'])
        self.assertIsNone(original['effective_availability'])
        self.assertLess(original['read_count'], 1200)
        other_method_values = [request for request in memory.requests if request[0] == memory.skin_values + 123 * 32]
        self.assertEqual(other_method_values, [])

    def test_same_text_namespace_ambiguity_and_nonmethod_are_rejected(self):
        for case, reason in (('duplicate', 'exact_qname_not_unique'), ('missing', 'exact_qname_not_unique'),
                             ('storage', 'qname_storage_mismatch')):
            with self.subTest(case=case):
                memory = Memory()
                if case == 'duplicate':
                    memory.add_derived_methods(1, last_namespace=memory.namespace(INTERFACE, 0))
                elif case == 'missing':
                    memory.pack(memory.handler_row + 24, '<Q', memory.public_ns)
                else:
                    memory.pack(memory.handler_row + 16, '<I', (5 << 6) | 4)
                with self.assertRaisesRegex(ValueError, reason):
                    memory.probe()

    def test_actual_declaration_file_and_script_value_are_required(self):
        for case, reason in (('declaring', 'declaring_traits_not_current_ancestor'),
                             ('file', 'row_and_dispatch_file_mismatch'), ('value', 'current_script_method_required')):
            with self.subTest(case=case):
                memory = Memory()
                if case == 'declaring':
                    memory.pack(memory.skin_values + 32 + 24, '<Q', memory.object_t)
                elif case == 'file':
                    memory.pack(memory.handler_row + 40, '<Q', memory.file + 0x1000)
                else:
                    memory.pack(memory.skin_values + 32, '<I', 5)
                with self.assertRaisesRegex(ValueError, reason):
                    memory.probe()

    def test_row_change_during_recheck_invalidates_named_selection(self):
        memory = Memory()
        read = memory.read
        row_reads = 0

        def changing(*args):
            nonlocal row_reads
            if args[:2] == (memory.skin_rows, 128):
                row_reads += 1
                if row_reads == 2:
                    memory.pack(memory.handler_row + 24, '<Q', memory.public_ns)
            return read(*args)

        memory.read = changing
        with self.assertRaisesRegex(ValueError, 'focus_domain_bytes_changed'):
            memory.probe()

    def test_cached_phase_packet_change_and_budget_fail(self):
        for case in ('phase', 'packet', 'budget'):
            with self.subTest(case=case):
                memory = Memory()
                read = memory.read

                def changing(*args):
                    value = read(*args)
                    if case == 'phase':
                        memory.phase = 'discovery'
                    elif case == 'packet':
                        memory.session.packet_id += 1
                    return value

                memory.read = changing
                with self.assertRaisesRegex(ValueError, 'open_uncached_packet_required|read_limit'):
                    memory.probe(**({'max_reads': 1} if case == 'budget' else {}))


if __name__ == '__main__':
    unittest.main()
