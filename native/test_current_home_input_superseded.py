"""Exercise supersession using the real native decoder and a fixture peer."""

from io import StringIO
from pathlib import Path
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from native.fixtures.current_focus_children_wire_test_fixture import Peer
from native.current_read_fence import CurrentReadFence
from native.module_watch import ModuleWatchSession
from native.test_current_read_fence import make_home


def fixture(*, home=True, clock=None):
    original, io, result, focus = make_home()
    session = ModuleWatchSession(Path(__file__), original.game, original.build_id, output=None)
    session.command_id = 20
    session.log = StringIO()
    session.module_base, session.module_size = original.module_base, original.module_size
    session.max_pipeline_reads = 2
    peer = Peer(session, {})
    session.child = SimpleNamespace(stdin=peer, poll=lambda: None)
    io.session = session
    if not home:
        result['candidates'][0]['details']['menu_state'] = 'supported_options'
    for (address, size, slot, owner, span), raw in io.saved.items():
        peer.q(slot, owner)
        peer.put(address, raw)
    for (offset, size), raw in io.modules.items():
        peer.put(session.module_base+offset, raw)
    for (address, vt, fields), values in io.objects.items():
        values[0, 8] = struct.pack('<Q', session.module_base+vt)
        for (offset, size), raw in values.items():
            peer.put(address+offset, raw)
    options = {} if clock is None else {'clock': clock}
    return session, peer, CurrentReadFence(io, result, **options), focus


class HomeInputSupersededTests(unittest.TestCase):
    def test_true_drains_only_current_group_after_a_changed_value_and_preserves_plan(self):
        session, peer, plan, _ = fixture()
        peer.put(session.module_base, b'changed!')
        events = []
        def emit(event):
            events.append(event)
        status = plan.check(session, emit=emit, _early_home_focus=True,
                            _home_input_superseded=lambda: any(r['event'] == 'dispatched' for r in events))
        self.assertFalse(status['complete'])
        self.assertFalse(status['plan_retired'])
        self.assertEqual(status['error']['message'], 'current_read_fence_home_input_superseded')
        self.assertEqual(status['superseded_home_discarded_reads'], 2)
        self.assertEqual(status['checked_bytes'], 8)
        self.assertEqual(status['superseded_home_packet_end']['commands'], 3)
        self.assertNotIn('packet_end', status)
        self.assertNotIn('home_focus_value', status)
        self.assertEqual([len(write) for write in peer.writes], [1, 1, 2, 1])
        self.assertIsNone(session.packet_id)
        self.assertFalse(session.connection_failed)
        self.assertTrue(session.messages.empty())
        peer.put(session.module_base, b'module01')
        fresh = plan.check(session, _early_home_focus=True, _home_input_superseded=lambda: False)
        self.assertTrue(fresh['complete'], fresh)
        self.assertEqual(peer.ends, 2)

    def test_false_keeps_ordinary_semantic_failure(self):
        session, peer, plan, _ = fixture()
        peer.put(session.module_base, b'changed!')
        status = plan.check(session, _early_home_focus=True, _home_input_superseded=lambda: False)
        self.assertEqual(status['error']['message'], 'current_read_fence_dependency_bytes_changed')
        self.assertTrue(status['plan_retired'])
        self.assertTrue(session.connection_failed)
        self.assertNotIn('superseded_home_packet_end', status)
        self.assertEqual(peer.ends, 0)

    def test_earliest_read_can_finish_without_dispatching_another_group(self):
        session, peer, plan, focus = fixture()
        peer.q(focus[0], 0x61000)
        status = plan.check(session, _early_home_focus=True,
                            _home_input_superseded=lambda: session.pending_commands > 0)
        self.assertEqual(status['superseded_home_packet_end']['commands'], 1)
        self.assertEqual(status['superseded_home_discarded_reads'], 1)
        self.assertNotIn('rejected_focus_packet_end', status)
        self.assertEqual([len(write) for write in peer.writes], [1, 1, 1])

    def test_during_drain_bad_native_reply_still_retires(self):
        session, peer, plan, _ = fixture()
        peer.wrong_response = True
        status = plan.check(session, _early_home_focus=True,
                            _home_input_superseded=lambda: session.pending_commands > 0 and len(peer.writes) > 2)
        self.assertTrue(status['plan_retired'])
        self.assertTrue(session.connection_failed)
        self.assertNotIn('superseded_home_packet_end', status)
        self.assertEqual(peer.ends, 0)

    def test_during_cleanup_bad_native_owner_still_retires(self):
        session, peer, plan, focus = fixture()
        def before(kind, _args):
            if kind == 'end':
                peer.q(focus[2], 0x61000)
        peer.before = before
        status = plan.check(session, _early_home_focus=True,
                            _home_input_superseded=lambda: session.pending_commands > 0)
        self.assertTrue(status['plan_retired'])
        self.assertTrue(session.connection_failed)
        self.assertNotIn('superseded_home_packet_end', status)
        self.assertEqual(peer.ends, 1)

    def test_deadline_during_drain_still_retires(self):
        instant = [0.0]
        session, peer, plan, _ = fixture(clock=lambda: instant[0])
        def emit(event):
            if event.get('superseded_discarded'):
                instant[0] = 1.0
        status = plan.check(session, emit=emit, _early_home_focus=True,
                            _home_input_superseded=lambda: len(peer.writes) > 2)
        self.assertEqual(status['error']['message'], 'current_read_fence_validation_deadline')
        self.assertTrue(status['plan_retired'])
        self.assertTrue(session.connection_failed)
        self.assertEqual(peer.ends, 0)

    def test_disabled_and_non_home_do_not_inspect_the_input_guard(self):
        for is_home, early in ((False, True), (True, False)):
            with self.subTest(home=is_home, early=early):
                session, _, plan, _ = fixture(home=is_home)
                predicate = Mock(side_effect=AssertionError('predicate_not_applicable'))
                status = plan.check(session, _early_home_focus=early, _home_input_superseded=predicate)
                self.assertTrue(status['complete'], status)
                predicate.assert_not_called()

    def test_strict_boolean_callback_and_callable_interface(self):
        session, _, plan, _ = fixture()
        with self.assertRaisesRegex(ValueError, 'home_input_superseded_option_invalid'):
            plan.check(session, _early_home_focus=True, _home_input_superseded=True)
        status = plan.check(session, _early_home_focus=True, _home_input_superseded=lambda: 1)
        self.assertTrue(status['plan_retired'])
        self.assertNotIn('superseded_home_packet_end', status)


if __name__ == '__main__':
    unittest.main()
