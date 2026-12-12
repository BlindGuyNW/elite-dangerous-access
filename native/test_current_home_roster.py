from dataclasses import FrozenInstanceError, replace
from types import SimpleNamespace
import unittest

from native.current_home_roster import HomeRoster, _retained_row, compile_home_roster


def _key(address, width):
    return address, width, address - 0x100, address, width


class HomeRosterTests(unittest.TestCase):
    def setUp(self):
        self.root_open = _key(0x1000, 1)
        self.parent = _key(0x1100, 8)
        self.members = _key(0x1200, 32)
        self.named = _key(0x1300, 8)
        self.box = _key(0x1400, 8)
        self.flags = tuple(_key(address, 1) for address in (0x1500, 0x1600, 0x1700))
        self.addresses = (0x2000, 0x3000, 0x4000)
        self.fixed = {self.root_open: b'\1', self.parent: bytes(8), self.members: bytes(32)}
        self.roster = HomeRoster(object(), 1, {}, tuple({'as3': hex(a)} for a in self.addresses),
                                 self.addresses, tuple(self.fixed.items()), (self.named, self.box), self.flags)

    def reads(self, index):
        address = self.addresses[index].to_bytes(8, 'little')
        values = {**self.fixed, self.named: address, self.box: address}
        values.update({key: bytes([i == index]) for i, key in enumerate(self.flags)})
        return values

    def sample(self, values, **options):
        return self.roster.sample(lambda keys: tuple(values[key] for key in keys), **options)

    def test_current_row_can_change_with_same_roster_and_without_a_cold_label(self):
        before = self.sample(self.reads(0))
        self.assertEqual(before.index, 0)
        source = self.reads(2)
        after = self.sample(source)
        self.assertEqual(after.index, 2)
        self.assertNotEqual(before, after)
        calls = []

        def read_many(keys):
            calls.extend(keys)
            return tuple(source[key] for key in keys)

        self.assertEqual(self.roster.sample(read_many, reverse=True), after)
        self.assertEqual(tuple(calls), tuple(reversed(tuple(source))))
        with self.assertRaises(FrozenInstanceError):
            after.index = 0

    def test_rejects_wrong_width_and_incomplete_read(self):
        source = self.reads(0)
        with self.assertRaisesRegex(ValueError, 'sample_shape'):
            self.roster.sample(lambda keys: tuple(source[key] for key in keys[:-1]))
        with self.assertRaisesRegex(ValueError, 'sample_width'):
            self.sample({**source, self.named: b'\1'})

    def test_short_research_sample_checks_live_scope_and_selection(self):
        with self.assertRaisesRegex(ValueError, 'short_scope_unavailable'):
            self.sample(self.reads(1), short=True)
        self.roster = replace(self.roster, _short_fixed=((self.root_open, b'\1'),))
        source = self.reads(1)
        calls = []

        def read_many(keys):
            calls.extend(keys)
            return tuple(source[key] for key in keys)

        self.assertEqual(self.roster.sample(read_many, short=True, reverse=True).index, 1)
        self.assertEqual(calls, list(reversed((self.root_open, self.named, self.box, *self.flags))))
        with self.assertRaisesRegex(ValueError, 'scope_changed'):
            self.sample({**source, self.root_open: b'\0'}, short=True)
        with self.assertRaisesRegex(ValueError, 'selection_disagrees'):
            self.sample({**source, self.box: bytes(8)}, short=True)

    def test_rejects_mixed_missing_or_ambiguous_focus(self):
        source = self.reads(0)
        faults = ({self.named: bytes(8)}, {self.box: self.addresses[1].to_bytes(8, 'little')},
                  {self.flags[0]: b'\0'}, {self.flags[1]: b'\1'}, {self.flags[1]: b'\2'})
        for fault in faults:
            with self.subTest(fault=fault), self.assertRaisesRegex(ValueError, 'selection_'):
                self.sample({**source, **fault})

    def test_rejects_closed_root_changed_parent_and_replaced_member_array(self):
        source = self.reads(1)
        for key, changed in ((self.root_open, b'\0'), (self.parent, b'X' * 8), (self.members, b'X' * 32)):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'scope_changed'):
                self.sample({**source, key: changed})

    def test_retained_rows_have_no_cold_label_or_focus_values(self):
        row = dict(as3='0x10', traits='0x20', display='0x30', owner_slot='0x40', display_owner_slot='0x50',
                   label='stale', label_state='observed', values={'_isFocused': True},
                   **{'class': {'qualified_name': 'components.itemRenderers::HomeButton'}})
        retained = _retained_row(row)
        self.assertEqual(retained['as3'], row['as3'])
        self.assertEqual(retained['class'], row['class'])
        self.assertIsNot(retained['class'], row['class'])
        self.assertTrue({'label', 'label_state', 'values'}.isdisjoint(retained))

    def test_unowned_cold_evidence_does_not_enroll(self):
        self.assertIsNone(compile_home_roster(SimpleNamespace(), {}, object()))


if __name__ == '__main__':
    unittest.main()
