"""Owned range reuse and current-screen refresh require fresh native evidence."""
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from elite_access.observation_context import FenceRejected
from native.current_menu_reader import CurrentMenuReader, _SnapshotVisit
from native.current_menu_probe import Limits
from native.current_ui_snapshot import CurrentUiSnapshot, OwnedReadSnapshot
from native.module_watch import ModuleWatchReads


class OwnedReadTests(unittest.TestCase):
    def test_only_contiguous_bytes_under_one_owner_and_span_are_joined(self):
        snapshot = OwnedReadSnapshot.from_reads({
            (0x2000, 2, 0x1000, 0x2000, 32): b'ab',
            (0x2001, 3, 0x1000, 0x2000, 32): b'bcd',
            (0x2005, 1, 0x1000, 0x2000, 32): b'f',
            (0x2004, 1, 0x1008, 0x2000, 32): b'e',
            (0x2004, 1, 0x1000, 0x2000, 16): b'e',
        })
        self.assertEqual(snapshot.blocks, (
            ((0x2000, 4, 0x1000, 0x2000, 32), b'abcd'),
            ((0x2005, 1, 0x1000, 0x2000, 32), b'f'),
            ((0x2004, 1, 0x1008, 0x2000, 32), b'e'),
            ((0x2004, 1, 0x1000, 0x2000, 16), b'e'),
        ))

    def test_inconsistent_overlapping_reads_cannot_enroll(self):
        with self.assertRaisesRegex(ValueError, 'overlapping_reads_disagree'):
            OwnedReadSnapshot.from_reads({
                (0x2000, 2, 0x1000, 0x2000, 32): b'ab',
                (0x2001, 2, 0x1000, 0x2000, 32): b'zc',
            })

    def test_compacted_checkpoint_is_fresh_logs_failures_and_keeps_source_reads(self):
        def fixture():
            raw = b'abcd'
            calls, events = [], []
            session = SimpleNamespace(command_id=1)

            def read(*key):
                calls.append(key)
                session.command_id += 1
                address, size = key[:2]
                return raw[address - 0x2000:address - 0x2000 + size]

            session.read = read
            io = ModuleWatchReads(session, Limits(), events.append)
            io.saved.update({
                (0x2000, 2, 0x1000, 0x2000, 16): b'ab',
                (0x2002, 2, 0x1000, 0x2000, 16): b'cd',
            })
            return io, calls, events

        io, calls, events = fixture()
        source = io.saved.copy()
        io.recheck(_owned_snapshot=True)
        self.assertEqual(calls, [(0x2000, 4, 0x1000, 0x2000, 16)])
        self.assertEqual(io.saved, source)
        self.assertEqual(io.snapshot_read_counts, {'original': 2, 'compacted': 1})
        self.assertEqual([(r['phase'], r['event']) for r in events],
                         [('snapshot_end_recheck', 'attempt'), ('snapshot_end_recheck', 'completed')])

        io, _, events = fixture()
        io.session.read = lambda *_: b'abXd'
        with self.assertRaisesRegex(ValueError, 'owned_bytes_changed'):
            io.recheck(_owned_snapshot=True)
        self.assertEqual(events[-1]['event'], 'failed')
        self.assertEqual(io.saved, source)


class CurrentSnapshotTests(unittest.TestCase):
    def fixture(self):
        session = SimpleNamespace(command_id=20, packet_id=None, connection_failed=False, closed=False)
        baseline = SimpleNamespace(scope='supported_home', label='Continue')
        program = SimpleNamespace(baseline=baseline)
        current = SimpleNamespace(scope=baseline.scope, label='Exit')
        end = {'packet_id': 21, 'command_id': 24, 'commands': 2, 'pending': False, 'validated': True,
               'identity_and_file_verified_at_end': True,
               'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3'}
        result = {'complete': True, 'request_count': 2, 'packet_end': end}

        def live(program, active, *, guard, emit):
            self.assertIs(active, session)
            active.command_id = 24
            return current, result

        return CurrentUiSnapshot(session, baseline.scope, program, live), result, current

    def test_original_session_requires_a_new_closed_packet(self):
        snapshot, result, current = self.fixture()
        guard = Mock()
        self.assertEqual(snapshot.read(snapshot.session, guard=guard, emit=Mock()), (current, result))
        self.assertEqual(guard.call_count, 2)
        with self.assertRaisesRegex(ValueError, 'refresh_unverified'):
            snapshot.read(snapshot.session, guard=guard, emit=Mock())
        with self.assertRaisesRegex(ValueError, 'session_changed'):
            snapshot.read(SimpleNamespace(**vars(snapshot.session)), guard=guard, emit=Mock())

    def test_changed_scope_or_failed_native_end_has_no_reusable_output(self):
        for field in ('scope', 'validated'):
            with self.subTest(field=field):
                snapshot, result, current = self.fixture()
                if field == 'scope':
                    current.scope = 'supported_help'
                else:
                    result['packet_end']['validated'] = False
                with self.assertRaisesRegex(ValueError, 'refresh_unverified'):
                    snapshot.read(snapshot.session, guard=Mock(), emit=Mock())

    def test_reentry_uses_the_original_wrapper_once_and_discards_another_collector(self):
        reader = CurrentMenuReader(Path(__file__).resolve().parents[1], None, ui_snapshot=True)
        snapshot, _, _ = self.fixture()
        collector = object()
        snapshot.session._session = collector
        reader.session = collector
        fence = Mock(retired=False)
        reader._snapshot_visits[snapshot.scope] = _SnapshotVisit(snapshot, fence, {'capture_sequence': 1})
        reader._last_snapshot_scope = 'supported_help'
        self.assertIs(reader._take_snapshot_visit(), snapshot.baseline)
        self.assertIs(reader.guarded, snapshot.session)
        self.assertIs(reader.plan, fence)
        self.assertIsNone(reader._take_snapshot_visit())
        reader._clear_prepared()
        fence.retire.assert_called_once()

        other = Mock(retired=False)
        reader._snapshot_visits[snapshot.scope] = _SnapshotVisit(snapshot, other, {})
        reader._last_snapshot_scope = 'supported_help'
        reader.session = object()
        self.assertIsNone(reader._take_snapshot_visit())
        other.retire.assert_called_once()

    def test_rejected_settings_snapshot_returns_to_normal_discovery(self):
        reader = CurrentMenuReader(Path(__file__).resolve().parents[1], None, ui_snapshot=True)
        reader.observations = Mock()
        reader._verify_pins = Mock(return_value={})
        reader._save = Mock()
        reader._events = Mock(return_value=nullcontext(Mock()))
        reader.session = SimpleNamespace(packet_id=None, closed=False, connection_failed=False)
        reader.guarded = SimpleNamespace(_buffer_pending_raw_log=nullcontext)
        reader.plan = Mock(baseline_packet_id=1)
        reader.prepared = SimpleNamespace(scope='local_settings_choice_list',
                                          content=SimpleNamespace(local_enabled=None, role='choice'))
        reader._ui_snapshot = Mock(scope=reader.prepared.scope)
        reader._ui_snapshot.read.side_effect = ValueError('a current setting byte changed')
        request = Mock()
        with self.assertRaisesRegex(FenceRejected, 'dependency_changed'):
            reader.verify(request, Mock(before_packet=True), host_check=Mock())
        self.assertIsNone(reader.prepared)
        self.assertEqual(reader._settings_snapshot_misses, {'local_settings_choice_list'})
        request.complete.assert_not_called()
