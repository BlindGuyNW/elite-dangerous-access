"""Independent rejection cases for the bounded research-only routes."""
import unittest
from unittest.mock import patch

from native.test_current_world_sibling import Memory as WorldMemory, world as world_route
from native import test_training_filtered_source as filtered_fixture
from native.test_training_filtered_source import Memory, method, world as training


class WorldBoundaryTests(unittest.TestCase):
    def test_corrupt_dense_sentinel_rejects(self):
        memory = WorldMemory()
        memory.pack(memory.dense, '<I', 0)
        with self.assertRaisesRegex(ValueError, 'dense_sentinel_changed'):
            memory.collect()

    def test_unknown_sparse_or_excessive_prefix_does_not_read_dense(self):
        for mode in ('prefix', 'sparse'):
            with self.subTest(mode=mode):
                memory = WorldMemory()
                if mode == 'prefix':
                    memory.pack(memory.descriptor + 0x18, '<I', world_route.MAX_SERVICE_DENSE_COUNT + 1)
                else:
                    memory.pack(memory.descriptor + 0x30, '<Q', 0)
                result = memory.collect()['context_boundary']
                self.assertIsNone(result['service_sibling_dense_index_candidate'])
                self.assertFalse(any(row[0] == memory.dense for row in memory.requests))

    def test_second_self_slot_late_change_rejects(self):
        memory = WorldMemory()
        watch = memory.complete + 0x3f8

        def mutate(address, size, count):
            if address == watch and count == 2:
                memory.pack(watch, '<Q', 0)

        memory.on_read = mutate
        with self.assertRaisesRegex(ValueError, 'dependency_changed'):
            memory.collect()


class TrainingBoundaryTests(unittest.TestCase):
    setUp = filtered_fixture.FilteredTests.setUp
    collect = filtered_fixture.FilteredTests.collect

    def test_unsupported_getter_has_no_lookup_or_selection(self):
        self.methods['getSelectedItem']['method'] = method(bytes.fromhex('d0302048'), {})
        with patch.object(training, '_resolve') as lookup:
            result = self.collect()
        self.assertEqual(result['state'], 'selected_item_route_unreviewed')
        self.assertIsNone(result['selected_item_value'])
        self.assertFalse(result['actual_invocation_verified'])
        lookup.assert_not_called()

    def test_self_or_null_parent_does_not_claim_provider_class(self):
        for mode in ('self', 'null'):
            with self.subTest(mode=mode):
                memory = Memory()
                traits = memory.q(memory.provider + 0x28)
                memory.pack(memory.provider, '<Q', memory.base + training.EVENT_DISPATCHER_INSTANCE)
                memory.pack(traits + 0xb0, '<Q', traits if mode == 'self' else 0)
                result = memory.collect()['selection_route']['data_provider']
                self.assertIsNone(result['target_class'])
                self.assertNotIn('target_native_parent', result)
