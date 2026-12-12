"""Pure owned cockpit fixture with an independently selected service object."""
import unittest

from native import current_world_activity as world
from native.test_cockpit_world_context import Memory as CockpitMemory


class DistinctMemory(CockpitMemory):
    def __init__(self):
        super().__init__()
        self.prior_leaf = self.alloc(0x140)
        self.set_prior_leaf(self.prior_leaf)

    def set_prior_leaf(self, address):
        self.pack(self.cockpit + 0x10, '<Q', address)
        self.pack(address, '<Q', self.module_base + world.CONTEXT_RESULT_TABLE)
        self.pack(address + 0x138, '<Q', self.lookup)


class DistinctServiceTests(unittest.TestCase):
    diagnostic = 'service_sibling_previous_context_matches_service_subobject'

    def test_distinct_context_still_requires_owned_typed_service_and_reverse(self):
        m = DistinctMemory()
        result = m.collect()
        route = result['context_boundary']
        self.assertEqual(route['state'], 'service_sibling_result_world_writer_layout_observed')
        self.assertEqual(route['leaf_result_pointer'], hex(m.prior_leaf))
        self.assertIs(route[self.diagnostic], False)
        self.assertEqual(route['service_sibling_slot0_model_result'], hex(m.interface))
        self.assertEqual(route['service_sibling_result_writer_state_byte_raw'], 1)
        self.assertEqual(route['service_sibling_base_self_values'], [hex(m.complete)] * 2)
        self.assertEqual(route['service_sibling_complete_vtable_rva'], '0x512a940')
        self.assertFalse(route['service_sibling_result_world_writer_execution_verified'])
        self.assertTrue(result['all_dependencies_rechecked'])
        self.assertTrue(result['caller_native_end_required'])
        self.assertFalse(result['product_eligible'])
        self.assertIsNone(result['current_world'])
        for command in ((m.prior_leaf, 8, m.cockpit + 0x10, m.prior_leaf, 8),
                        (m.stored, 8, m.holder + 0xc8, m.stored, 16),
                        (m.sibling, 8, m.holder + 0xc8, m.stored, 16),
                        (m.complete + 0x3e8, 8, m.holder + 0xc8, m.stored, 0x3d0),
                        (m.complete + 0x3f8, 8, m.holder + 0xc8, m.stored, 0x3d0),
                        (m.complete, 8, m.complete + 0x3e8, m.complete, 0x28),
                        (m.complete + 0x10, 24, m.complete + 0x3e8, m.complete, 0x28),
                        (m.entry, 16, m.descriptor + 0x30, m.sparse, m.sparse_min)):
            self.assertEqual(m.requests.count(command), 2, command)

    def test_same_subobject_is_positive_address_diagnostic(self):
        route = CockpitMemory().collect()['context_boundary']
        self.assertEqual(route['state'], 'service_sibling_result_world_writer_layout_observed')
        self.assertIs(route[self.diagnostic], True)

    def test_wrong_typed_vptr_or_self_links_cannot_open_descriptor(self):
        for role in ('stored', 'sibling', 'complete', 'self_first', 'self_second'):
            with self.subTest(role=role):
                m = DistinctMemory()
                address = {'stored': m.stored, 'sibling': m.sibling, 'complete': m.complete,
                           'self_first': m.complete + 0x3e8, 'self_second': m.complete + 0x3f8}[role]
                m.pack(address, '<Q', m.complete + 8 if role.startswith('self_') else 0)
                route = m.collect()['context_boundary']
                self.assertIsNone(route.get(self.diagnostic))
                self.assertIsNone(route.get('service_sibling_slot0_model_result'))
                self.assertNotIn(m.complete + 0x10, [command[0] for command in m.requests])

    def test_previous_leaf_extent_cannot_overlap_new_self_owner(self):
        m = DistinctMemory()
        m.set_prior_leaf(m.complete + 0x3e8)
        with self.assertRaisesRegex(ValueError, 'service_slot18_model_range_alias_or_outside'):
            m.collect()
        self.assertNotIn(m.complete + 0x10, [command[0] for command in m.requests])

    def test_late_change_to_each_new_owner_or_producer_invalidates(self):
        for role in ('stored', 'sibling', 'complete', 'self_first', 'self_second', 'entry'):
            with self.subTest(role=role):
                m = DistinctMemory()
                watched = {'stored': m.stored, 'sibling': m.sibling, 'complete': m.complete,
                           'self_first': m.complete + 0x3e8, 'self_second': m.complete + 0x3f8,
                           'entry': m.entry}[role]

                def change(address, size, count):
                    if address == watched and count == 2:
                        m.pack(address, '<Q', 0)

                m.on_read = change
                with self.assertRaisesRegex(ValueError, 'dependency_changed|owner_anchor_mismatch'):
                    m.collect()


if __name__ == '__main__':
    unittest.main()
