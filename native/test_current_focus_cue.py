from dataclasses import FrozenInstanceError, replace
import unittest
from unittest.mock import patch

from elite_access.menu_acquisition import AcquisitionCancelled
from elite_access.native_client import NativeReadError
from native.current_focus_cue import FocusCue, read_focus_cue
from native.current_hmenu_read import HMenuReadProgram
from native.current_home_read import HomeReadProgram
from native.current_home_roster import HomeRoster
from native.current_home_route import HomeRoute
from native.current_menu_content import CurrentContent, PreparedCurrentMenu
from native.current_menu_probe import BUILD_ID, identity_key
from native.current_read_fence import CurrentReadFence
from native.menu_watch_probe import PacketAnchorChanged


_KEY = (0x10078, 8, 0x20000, 0x10000, 0x80)
_PRIOR = 10
_FIRST = (0x30000).to_bytes(8, 'little')
_LAST = (0x40000).to_bytes(8, 'little')


class _Session:
    def __init__(self, *samples):
        self.game = {'pid': 12, 'creation': 34, 'path': 'C:/test/game.exe'}
        self.build_id, self.module_base = BUILD_ID, 0x1000000
        self.command_id, self.packet_id = 20, None
        self.connection_failed = self.closed = False
        self.trace, self.samples = [], iter(samples or (_FIRST, _LAST))

    def begin(self, count, max_ms):
        self.trace.append(('begin', count, max_ms))
        self.command_id += 1
        self.packet_id = self.command_id
        self.receipt = {'pid': self.game['pid'], 'creation_filetime': str(self.game['creation']),
                        'build_id': self.build_id, 'product_eligible': False, 'atomic_snapshot': False,
                        'packet_id': self.packet_id}
        return {**self.receipt, 'command_id': self.command_id, 'pending': True, 'validated': False,
                'max_commands': count, 'max_elapsed_ms': max_ms,
                'mapping_validation': 'packet_observed_pages_ranges_end_pending_v3'}

    def read(self, *key):
        self.trace.append(('read', key))
        self.command_id += 1
        return next(self.samples)

    def end_retry(self):
        self.trace.append(('end_retry', self.packet_id))
        first, last = self.packet_id + 1, self.command_id
        self.command_id += 1
        self.packet_id = None
        commands = last - first + 1
        return {**self.receipt, 'command_id': self.command_id, 'pending': False, 'validated': True,
                'commands': commands, 'first_command_id': first if commands else 0,
                'last_command_id': last if commands else 0,
                'identity_and_file_verified_at_end': True, 'anchor_validation': 'per_request_and_end',
                'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3'}


def _program(session, scope='supported_home', *, key=_KEY):
    baseline = PreparedCurrentMenu(CurrentContent('screen', 'button', 'button', 'Card', focused=True),
                                   'context', 'binding', scope)
    route = HomeRoute(session, _PRIOR, session.module_base, identity_key(session.game), (), (), ())
    if scope == 'supported_home':
        roster = HomeRoster(session, _PRIOR, {}, (), (), (), (key, ()), ())
        return HomeReadProgram(roster, route, baseline, {}, {}, (), frozenset(), (), None)
    fence = CurrentReadFence.__new__(CurrentReadFence)
    fence.session, fence.baseline_packet_id, fence.retired = session, _PRIOR, False
    return HMenuReadProgram(route, baseline, session, fence, {}, None, (), (), {}, key, {}, {}, {})


class FocusCueTests(unittest.TestCase):
    def test_bounded_packet_and_exact_retained_read_for_each_scope(self):
        for scope in ('supported_home', 'supported_help', 'supported_options'):
            with self.subTest(scope=scope):
                session = _Session()
                program = _program(session, scope)
                with patch('native.current_focus_cue.perf_counter_ns', side_effect=(100, 101)):
                    cue = read_focus_cue(program, session)
                self.assertIs(type(cue), FocusCue)
                self.assertIs(cue.program, program)
                self.assertEqual((cue.previous_sample, cue.sample), (_FIRST, _LAST))
                self.assertEqual((cue.first_started_perf_counter_ns, cue.last_returned_perf_counter_ns), (100, 101))
                self.assertEqual((cue.packet_id, cue.native_end_command, cue.scope), (21, 24, scope))
                self.assertEqual(session.trace, [('begin', 2, 200), ('read', _KEY), ('read', _KEY), ('end_retry', 21)])
                with self.assertRaises(FrozenInstanceError):
                    cue.sample = _FIRST

    def test_equal_and_null_words_remain_literal(self):
        for previous, current in ((_FIRST, _FIRST), (_FIRST, bytes(8))):
            with self.subTest(previous=previous, current=current):
                session = _Session(previous, current)
                cue = read_focus_cue(_program(session), session)
                self.assertEqual((cue.previous_sample, cue.sample), (previous, current))

    def test_wrong_session_bad_baseline_retired_fence_and_open_packet_fail_before_begin(self):
        for problem in ('session', 'retired', 'foreign_fence', 'route_baseline', 'open_packet'):
            with self.subTest(problem=problem):
                session = _Session()
                program = _program(session, 'supported_options')
                if problem == 'session':
                    session = _Session()
                elif problem == 'retired':
                    program.fence.retire()
                elif problem == 'foreign_fence':
                    program.fence.session = _Session()
                elif problem == 'route_baseline':
                    program = replace(program, route=replace(program.route, baseline_packet_id=_PRIOR + 1))
                else:
                    session.packet_id = 1
                with self.assertRaises(ValueError):
                    read_focus_cue(program, session)
                self.assertEqual(session.trace, [])

    def test_key_integer_types_and_pointer_width_are_required(self):
        for key in ((_KEY[0], True, *_KEY[2:]), (_KEY[0], 4, *_KEY[2:]), (*_KEY[:4], 0x7f)):
            with self.subTest(key=key):
                session = _Session()
                with self.assertRaisesRegex(ValueError, 'field_key_invalid'):
                    read_focus_cue(_program(session, key=key), session)
                self.assertEqual(session.trace, [])

    def test_malformed_words_and_invalid_native_end_never_return_cue(self):
        for invalid in (True, b'\x01', bytearray(8), None):
            with self.subTest(invalid=invalid):
                session = _Session(_FIRST, invalid)
                with self.assertRaisesRegex(ValueError, 'sample_invalid'):
                    read_focus_cue(_program(session), session)
                self.assertIsNone(session.packet_id)

        for defect in ({'identity_and_file_verified_at_end': False}, {'commands': 1}, {'command_id': 25}):
            with self.subTest(defect=defect):
                session = _Session()
                end = session.end_retry
                with patch.object(session, 'end_retry', side_effect=lambda: {**end(), **defect}):
                    with self.assertRaisesRegex(ValueError, 'native_packet_unverified'):
                        read_focus_cue(_program(session), session)

    def test_terminal_read_leaves_cleanup_to_the_owner(self):
        session = _Session()

        def terminal(*key):
            session.connection_failed = True
            raise NativeReadError('owner_anchor_mismatch')

        with patch.object(session, 'read', side_effect=terminal), self.assertRaises(NativeReadError):
            read_focus_cue(_program(session), session)
        self.assertEqual(session.packet_id, 21)
        self.assertTrue(all(event[0] != 'end_retry' for event in session.trace))

    def test_usable_interrupted_packet_is_drained_without_a_cue(self):
        for when in (0, 1):
            with self.subTest(reads_before_stop=when):
                session = _Session()
                read = session.read

                def interrupted(*key):
                    if session.command_id == 21 + when:
                        raise AcquisitionCancelled('fixture_cancelled')
                    return read(*key)

                with patch.object(session, 'read', side_effect=interrupted), self.assertRaises(AcquisitionCancelled):
                    read_focus_cue(_program(session), session)
                self.assertIsNone(session.packet_id)
                self.assertEqual(session.trace[-1], ('end_retry', 21))

    def test_discarded_native_end_never_yields_a_cue(self):
        session = _Session()
        end = session.end_retry

        def discard():
            end()
            raise PacketAnchorChanged(21)

        with patch.object(session, 'end_retry', side_effect=discard), self.assertRaises(PacketAnchorChanged):
            read_focus_cue(_program(session), session)
        self.assertIsNone(session.packet_id)


if __name__ == '__main__':
    unittest.main()
