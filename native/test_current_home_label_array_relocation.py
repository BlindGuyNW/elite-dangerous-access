"""Exercise the typed Home membership relocation with the real wire decoder."""

from dataclasses import replace
import struct
import unittest

from native.current_home_label_membership import _HomeLabelRelocation, _overlaps
from native.current_text_fence import _Ranges
from native.test_current_home_label_membership import (
    ARRAY, ARRAY_KEY, BASELINE, ENABLED_KEY, FOCUS_KEY, HEADER_KEY, MOVED, ROLE, SKIN, WRAPPER, array,
)
from native.test_current_receiver_generation_fence import BASE, fixture


NEW_ARRAY = 0xa1000
CHILD_SLOT = ARRAY + 16
VTABLE = (WRAPPER, 8, CHILD_SLOT, WRAPPER, 0xe8)
PARENT = (WRAPPER+0x38, 8, CHILD_SLOT, WRAPPER, 0xe8)
FLAGS = (WRAPPER+0x6a, 4, CHILD_SLOT, WRAPPER, 0xe8)
ALIASES = frozenset((VTABLE, PARENT, FLAGS))


def plan_fixture():
    saved = {
        HEADER_KEY: struct.pack('<2Q', ARRAY, 3),
        ARRAY_KEY: BASELINE,
        VTABLE: struct.pack('<Q', BASE+0x4def008),
        PARENT: struct.pack('<Q', SKIN),
        FLAGS: bytes.fromhex('a06f0050'),
        FOCUS_KEY: struct.pack('<Q', ENABLED_KEY[3]),
        ENABLED_KEY: b'\1',
    }
    session, peer, plan = fixture(opted=False, change=lambda io, _: io.saved.update(saved))
    ordered = {args: index for index, (kind, args, _, _) in enumerate(plan._requests) if kind == 'read'}
    barriers = (ordered[HEADER_KEY], ordered[ARRAY_KEY])
    protected = _Ranges(([(BASE, BASE+0x6400000)] + [(a,b) for at, size, slot, owner, span in saved
        for a,b in ((at, at+size), (slot, slot+8), (owner, owner+span))]))
    plan._home_membership = replace(ROLE, relocation=_HomeLabelRelocation(ARRAY_KEY, ALIASES, barriers, protected))
    plan._home_membership_late = tuple((key, saved[key]) for key in (HEADER_KEY, FOCUS_KEY, ENABLED_KEY))
    peer.put(HEADER_KEY[0], struct.pack('<2Q', NEW_ARRAY, 3))
    peer.put(NEW_ARRAY, MOVED)
    return session, peer, plan


class HomeLabelArrayRelocationTests(unittest.TestCase):
    def test_rewrites_only_array_and_three_named_owned_reads(self):
        session, peer, plan = plan_fixture()
        emitted = []
        result = plan.check(session, emit=emitted.append)
        self.assertTrue(result['complete'], result)
        self.assertTrue(result['home_label_array_relocated'])
        self.assertFalse(result['all_original_dependency_bytes_equal'])
        self.assertEqual(result['packet_end']['commands'], plan.request_count+4)
        self.assertEqual(peer.ends, 1)
        source = plan._home_membership.relocation
        read_keys = [tuple(map(int, args)) for kind,args in peer.commands if kind == 'read']
        new_array_key = source.rewrite(ARRAY_KEY, NEW_ARRAY)
        self.assertEqual(read_keys.count(new_array_key), 2)
        self.assertEqual(read_keys.count(HEADER_KEY), 2)
        self.assertTrue(all(source.rewrite(key, NEW_ARRAY) in read_keys for key in ALIASES))
        self.assertFalse(any(a == ARRAY or _overlaps(ARRAY, 48, slot, 8) for a,_,slot,_,_ in read_keys))
        sent = [tuple(tuple(map(int, line.split()[1:])) for line in write if line.startswith('read '))
                for write in peer.writes]
        self.assertLess(next(i for i, group in enumerate(sent) if HEADER_KEY in group),
                        next(i for i, group in enumerate(sent) if new_array_key in group))
        self.assertLess(next(i for i, group in enumerate(sent) if new_array_key in group),
                        next(i for i, group in enumerate(sent) if source.rewrite(PARENT, NEW_ARRAY) in group))

    def test_header_rejects_count_drift_and_overlapping_protected_intervals(self):
        for address, count in ((NEW_ARRAY, 2), (NEW_ARRAY+4, 3), (ARRAY+16, 3), (SKIN, 3),
                               (HEADER_KEY[2], 3), (BASE+0x4000, 3), ((1<<47)-32, 3), (0, 3)):
            with self.subTest(address=address,count=count):
                session, peer, plan = plan_fixture()
                peer.put(HEADER_KEY[0], struct.pack('<2Q', address, count))
                result = plan.check(session)
                self.assertTrue(result['plan_retired'])
                self.assertEqual(result['error']['message'], 'current_read_fence_home_label_array_header_changed')
                self.assertFalse(any(kind == 'read' and int(args[0]) == address for kind,args in peer.commands))

    def test_missing_or_duplicated_wrapper_cannot_dispatch_new_owner_reads(self):
        for raw in (array(0x81000, 0x82000, 0x83000), array(WRAPPER, WRAPPER, 0x83000)):
            with self.subTest(raw=raw):
                session, peer, plan = plan_fixture()
                peer.put(NEW_ARRAY, raw)
                result = plan.check(session)
                self.assertTrue(result['plan_retired'])
                self.assertEqual(result['error']['message'], 'current_read_fence_home_label_membership_changed')
                self.assertFalse(any(kind == 'read' and int(args[2]) == NEW_ARRAY+16 for kind,args in peer.commands))

    def test_late_array_or_header_change_cannot_publish(self):
        for key, address, width, changed in (
                (ARRAY_KEY, NEW_ARRAY, 48, BASELINE),
                (HEADER_KEY, HEADER_KEY[0], 16, struct.pack('<2Q', NEW_ARRAY, 2))):
            with self.subTest(target=key):
                session, peer, plan = plan_fixture()
                def emit(event):
                    if (event['event'] == 'attempt' and event.get('phase') == 'home_label_membership_late_recheck'
                            and event['request'][:2] == [address, width]):
                        peer.put(address, changed)
                result = plan.check(session, emit=emit)
                self.assertTrue(result['plan_retired'])
                self.assertNotIn('home_label_array_relocated', result)
                self.assertEqual(peer.ends, 0)


if __name__ == '__main__':
    unittest.main()
