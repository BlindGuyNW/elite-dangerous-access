"""Exact types, mutable nesting and depth boundaries for sealed frames."""
from copy import deepcopy
from random import Random
import unittest
from native import current_cold_source_guard as NEW
from native.current_children_recipe import ChildrenUnsupported

def compare_result(module, baseline, value):
    try:
        return module._same(value, module._freeze(baseline))
    except (ChildrenUnsupported, TypeError) as error:
        return type(error), str(error)


class FlatFrameTests(unittest.TestCase):
    def check(self, original, current, expected):
        self.assertEqual(compare_result(NEW, original, current), expected)

    def test_flat_exact_leaves_and_order(self):
        original = (101, b'read', 'name', None)
        copied = tuple(list(original))
        self.assertIsNot(copied, original)
        self.check(original, copied, True)
        self.check(original, copied[::-1], False)
        self.check(original, copied + (4,), False)
        self.check(original, (101.0, *copied[1:]), False)

    def test_frozenset_typed_members(self):
        original = frozenset([1, 2, 3])
        copied = frozenset(list(original))
        self.assertIsNot(copied, original)
        self.check(original, copied, True)
        self.check(original, frozenset([True, 2, 3]), False)
        self.check(original, frozenset([1.0, 2, 3]), False)
        self.check(original, frozenset([1, 3, 4]), False)

    def test_leaf_subclasses_are_not_supported(self):
        class LikeBytes(bytes):
            pass

        self.check((b'a',), (LikeBytes(b'a'),), False)
        error = (ChildrenUnsupported, 'current_children_sealed_cold_source_unsupported_source_type')
        self.check((LikeBytes(b'a'),), (b'a',), error)
        self.check((True,), (1,), error)

    def test_dictionary_identity_never_admits_changed_nested_frame(self):
        for module in (NEW,):
            ledger = {(1, 2, 3): {'owner': (7, 8), 'raw': b'original'}}
            original = (ledger, ((1, 2), frozenset([3, 4])))
            frozen = module._freeze(original)
            self.assertTrue(module._same(deepcopy(original), frozen))
            ledger[(1, 2, 3)]['owner'] = (7.0, 8)
            self.assertFalse(module._same(original, frozen))
            ledger[(1, 2, 3)]['owner'] = (7, 8)
            self.assertTrue(module._same(original, frozen))
            ledger[(1, 2, 3)]['raw'] = b'new'
            self.assertFalse(module._same(original, frozen))

    def test_mutable_insertion_order_and_equal_numeric_keys(self):
        original = {(1, 2): b'a', (3, 4): b'b'}
        self.check(original, {(1.0, 2): b'a', (3, 4): b'b'}, False)
        self.check(original, {(3, 4): b'b', (1, 2): b'a'}, False)
        self.check(original, deepcopy(original), True)

    def test_existing_nesting_limit_is_unchanged(self):
        def wrap(value, times):
            for _ in range(times):
                value = (value,)
            return value

        original = wrap((1,), 23)
        self.check(original, deepcopy(original), True)
        self.check(wrap((), 24), wrap((), 24), True)
        error = (ChildrenUnsupported, 'current_children_sealed_cold_source_nesting_limit')
        self.check(wrap((1,), 24), wrap((1,), 24), error)

    def test_mixed_frozenset_failure_and_empty_frames(self):
        original = frozenset([1, 'x'])
        with self.assertRaises(TypeError):
            NEW._freeze(original)
        self.check((), (), True)
        self.check(frozenset(), frozenset(), True)
        self.check(frozenset(), (), False)

    def test_seeded_replacement_equivalence(self):
        rng = Random(96)
        for sample in range(300):
            numbers = tuple(rng.sample(range(1, 20), 5))
            original = ({numbers: tuple(numbers)}, (frozenset(numbers), b'a', None, 'name'))
            key = tuple(float(v) if i == sample % 5 else v for i, v in enumerate(numbers))
            replacements = [
                (dict(original[0]), original[1]),
                ({key: numbers}, original[1]),
                (original[0], (frozenset((*numbers[:4], 100)), b'a', None, 'name')),
                (original[0], (frozenset(numbers), b'b', None, 'name')),
            ]
            for value, expected in zip(replacements, (True, False, False, False)):
                self.assertIs(compare_result(NEW, original, value), expected)


if __name__ == '__main__':
    unittest.main()
