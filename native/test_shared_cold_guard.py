"""Same cold source checks at each child and integrated compiler boundary."""
import unittest
from unittest.mock import patch

from native.current_children_recipe import ChildrenUnsupported, _program
from native.current_cold_source_guard import seal_cold_source
from native.current_read_fence import CurrentReadFence
from native.module_watch import ModuleWatchReads
from native.test_current_children_recipe import Fixture


class SharedGuardTests(unittest.TestCase):
    def test_standalone_keeps_full_check_and_shared_has_same_roles(self):
        f = Fixture()
        guard = seal_cold_source(f.cold, f.fence)
        with patch('native.current_children_recipe._program', wraps=_program) as original:
            self.assertEqual(f.compile().to_record(), f.recipe.to_record())
            self.assertEqual(original.call_count, 1)
            self.assertEqual(f.compile(_shared_source=guard).to_record(), f.recipe.to_record())
            self.assertEqual(original.call_count, 1)

    def test_cross_io_and_cross_fence_rejected_even_with_equal_values(self):
        f = Fixture()
        guard = seal_cold_source(f.cold, f.fence)
        old_io, old_fence = f.cold, f.fence
        from copy import copy
        f.cold = copy(old_io)
        self.assertIs(type(f.cold), ModuleWatchReads)
        with self.assertRaisesRegex(ChildrenUnsupported, 'source_identity_changed'):
            f.compile(_shared_source=guard)
        f.cold = old_io
        f.fence = CurrentReadFence(f.cold, f.result)
        self.assertEqual(f.fence._requests, old_fence._requests)
        with self.assertRaisesRegex(ChildrenUnsupported, 'source_identity_changed'):
            f.compile(_shared_source=guard)

    def test_shared_check_runs_after_prior_success_and_rejects_mutation(self):
        f = Fixture()
        guard = seal_cold_source(f.cold, f.fence)
        f.compile(_shared_source=guard)
        key = next(iter(f.cold.saved))
        raw = f.cold.saved[key]
        f.cold.saved[key] = bytes((raw[0] ^ 1,)) + raw[1:]
        with self.assertRaisesRegex(ChildrenUnsupported, 'source_content_or_type_changed'):
            f.compile(_shared_source=guard)
        with self.assertRaisesRegex(ChildrenUnsupported, 'cold_ledger_changed_after_fence'):
            f.compile()

    def test_equal_type_lookalike_rejected(self):
        f = Fixture()
        guard = seal_cold_source(f.cold, f.fence)
        key = next(iter(f.cold.saved))
        f.cold.saved[key] = bytearray(f.cold.saved[key])
        with self.assertRaisesRegex(ChildrenUnsupported, 'source_content_or_type_changed'):
            f.compile(_shared_source=guard)
        with self.assertRaisesRegex(ChildrenUnsupported, 'exact_shared_cold_source_required'):
            f.compile(_shared_source=object())

    def test_retired_fence_cannot_be_reenrolled(self):
        f = Fixture()
        guard = seal_cold_source(f.cold, f.fence)
        f.fence.retire()
        with self.assertRaisesRegex(ChildrenUnsupported, 'actual_completed_cold_required'):
            f.compile(_shared_source=guard)
