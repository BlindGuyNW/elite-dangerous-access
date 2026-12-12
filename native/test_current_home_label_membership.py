import struct
import unittest

from native.current_home_label_membership import _HomeLabelMembership
from native.test_current_receiver_generation_fence import fixture


ARRAY = 0x91000
SKIN = 0x92000
WRAPPER = 0x93000
FOCUS = 0x94000
SELECTED = 0x95000
ARRAY_KEY = (ARRAY, 48, SKIN+0xd8, ARRAY, 48)
HEADER_KEY = (SKIN+0xd8, 16, WRAPPER+0x38, SKIN, 0xe8)
FOCUS_KEY = (FOCUS+0x88, 8, 0x96000, FOCUS, 0x1000)
ENABLED_KEY = (SELECTED+0xb9, 1, FOCUS+0x88, SELECTED, 0xba)
ROLE = _HomeLabelMembership(ARRAY_KEY, HEADER_KEY, (1,), frozenset((SKIN, 0x98000)))


def array(left, child, right):
    return struct.pack('<6Q', left, 1, child, 2, right, 3)


BASELINE = array(0x81000, WRAPPER, 0x83000)
MOVED = array(0x83000, WRAPPER, 0x84000)


def plan_fixture():
    saved = {ARRAY_KEY: BASELINE, HEADER_KEY: struct.pack('<2Q', ARRAY, 3),
             FOCUS_KEY: struct.pack('<Q', SELECTED), ENABLED_KEY: b'\1'}
    session, peer, plan = fixture(opted=False, change=lambda io, _: io.saved.update(saved))
    plan._home_membership = ROLE
    plan._home_membership_late = tuple((key, saved[key]) for key in (HEADER_KEY, FOCUS_KEY, ENABLED_KEY))
    peer.put(ARRAY, MOVED)
    return session, peer, plan


class HomeLabelMembershipTests(unittest.TestCase):
    def test_keeps_identity_of_named_child_and_all_entry_metadata(self):
        self.assertTrue(ROLE.matches(BASELINE, MOVED))
        for current in (array(WRAPPER, 0x81000, 0x83000), array(WRAPPER, WRAPPER, 0x83000),
                        array(0x81000, WRAPPER, 0x81000), array(SKIN, WRAPPER, 0x83000),
                        array(0x98000, WRAPPER, 0x83000), array(0, WRAPPER, 0x83000),
                        array(0x81004, WRAPPER, 0x83000), array(1 << 47, WRAPPER, 0x83000),
                        MOVED[:-8] + b'\0'*8, MOVED[:-1]):
            with self.subTest(raw=current):
                self.assertFalse(ROLE.matches(BASELINE, current))

    def test_same_retained_session_rechecks_current_membership_and_native_end(self):
        session, peer, plan = plan_fixture()
        events = []
        result = plan.check(session, emit=events.append)
        self.assertTrue(result['complete'], result)
        self.assertTrue(result['home_label_membership_verified'])
        self.assertTrue(result['home_label_siblings_changed'])
        self.assertFalse(result['all_original_dependency_bytes_equal'])
        self.assertFalse(result['all_structural_dependency_bytes_equal'])
        self.assertEqual(result['packet_end']['commands'], plan.request_count + 4)
        self.assertEqual(result['checked_bytes'], plan.byte_count + 48 + 16 + 8 + 1)
        self.assertEqual(peer.ends, 1)
        self.assertEqual([tuple(record['request']) for record in events if record['event'] == 'attempt'
            and record.get('phase') == 'home_label_membership_late_recheck'],
            [ARRAY_KEY, HEADER_KEY, FOCUS_KEY, ENABLED_KEY])

    def test_late_changes_reject_even_when_the_array_still_has_the_named_child(self):
        for target, new in ((ARRAY_KEY, BASELINE), (HEADER_KEY, struct.pack('<2Q', ARRAY, 2)),
                            (FOCUS_KEY, struct.pack('<Q', SELECTED+8)), (ENABLED_KEY, b'\0')):
            with self.subTest(target=target):
                session, peer, plan = plan_fixture()
                def emit(record):
                    if (record['event'] == 'attempt' and record.get('phase') == 'home_label_membership_late_recheck'
                            and tuple(record['request']) == target):
                        peer.put(target[0], new)
                result = plan.check(session, emit=emit)
                self.assertFalse(result['complete'])
                self.assertTrue(result['plan_retired'])
                self.assertNotIn('home_label_membership_verified', result)
                self.assertEqual(peer.ends, 0)


if __name__ == '__main__':
    unittest.main()
