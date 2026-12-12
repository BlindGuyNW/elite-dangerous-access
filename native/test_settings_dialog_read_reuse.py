"""Packet-local reuse preserves ownership boundaries and final fresh checks."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from native import settings_dialog_semantics as module


class DialogReadReuseTests(unittest.TestCase):
    key = (0x10018, 8, 0x20000, 0x10000, 0x30)

    def test_distinct_owner_and_span_are_read_and_rechecked_separately(self):
        calls = []

        def read(*key):
            calls.append(key)
            return b'12345678'

        first = self.key
        alias = (*first[:2], 0x20008, *first[3:])
        larger = (*alias[:4], 0x40)
        reader = module._Reads(SimpleNamespace(read=read), 6, 3)
        for key in (first, first, alias, first, larger, alias):
            self.assertEqual(reader.read(*key), b'12345678')
        reader.finish()
        self.assertEqual(calls, [first, alias, larger, larger, alias, first])

    def test_persistent_mutation_is_rejected_by_uncached_final_read(self):
        state = {'bytes': b'12345678'}
        reader = module._Reads(SimpleNamespace(read=lambda *a: state['bytes']), 4, 3)
        reader.read(*self.key)
        state['bytes'] = b'X2345678'
        with self.assertRaisesRegex(ValueError, 'dependency_bytes_changed'):
            reader.finish()

    def test_changed_alias_is_not_hidden_by_same_address(self):
        replies = iter((b'12345678', b'X2345678'))
        reader = module._Reads(SimpleNamespace(read=lambda *a: next(replies)), 4, 3)
        reader.read(*self.key)
        with self.assertRaisesRegex(ValueError, 'dependency_bytes_changed'):
            reader.read(*self.key[:2], 0x20008, *self.key[3:])

    def test_reuse_still_enforces_deadline_and_exact_argument_types(self):
        clock = {'now': 0.0}
        with patch.object(module.time, 'monotonic', side_effect=lambda: clock['now']):
            reader = module._Reads(SimpleNamespace(read=lambda *a: b'12345678'), 4, 3)
            reader.read(*self.key)
            with self.assertRaisesRegex(ValueError, 'read_bounds_invalid'):
                reader.read(*self.key[:2], True, *self.key[3:])
            clock['now'] = 3.0
            with self.assertRaisesRegex(ValueError, 'time_budget_exceeded'):
                reader.read(*self.key)


if __name__ == '__main__':
    unittest.main()
