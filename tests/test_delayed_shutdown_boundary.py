"""Bounded delayed Shutdown tests with fake clocks and a mocked host."""
import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

from elite_access.accessibility import AccessibilityEngine
from elite_access.protocol import Observation
from test_official_ingress import make_sample
from test_state_link import ProductStatusContinuityTests


class DelayedShutdownChecks(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 11, 8, tzinfo=timezone.utc)
        self.now = self.start
        self.seq = 0
        self.engine = AccessibilityEngine(now=lambda: self.now, expected_build_id='build',
                                          expected_session_id='session')
        self.engine.bind_official_reader('journal', 'a' * 32)
        self.engine.bind_official_reader('status', 'b' * 32)

    def make(self, event, *, source='journal', time=None, revision=1, offset=0, session='session',
             build='build', observed=None, **changes):
        payload = {'event': event, 'timestamp': (time or self.now).isoformat()}
        if event == 'Location':
            payload['StarSystem'] = 'Sol'
        if event == 'Status':
            payload.update(Flags=(1 << 24) | (1 << 19), Fuel={'FuelMain': 5})
        self.seq += 1
        expected = {'start_offset': offset, 'end_offset': offset + len((json.dumps(payload) + '\n').encode()),
                    'completed': self.seq * 10 + 1, 'started': self.seq * 10, 'received': self.now,
                    'reader': ('a' if source == 'journal' else 'b') * 32}
        expected.update(changes)
        sample = make_sample(payload, source=source, revision=revision, **expected)
        obs = Observation(build, session, self.seq, (observed or self.now).isoformat(), source, event, payload)
        return obs, sample

    def predecessor(self, *, timestamp=None):
        obs, sample = self.make('Location', time=timestamp)
        self.engine.consume_official(obs, sample)
        self.assertIsNone(self.engine.last_rejection)
        return sample.origin.end_offset

    def test_exact_same_physical_continuity_retires_newer_status_without_a_value_or_process_exit(self):
        offset = self.predecessor()
        self.now += timedelta(seconds=7)
        warning, = self.engine.consume_official(*self.make('Status', source='status'))
        value = self.engine.read_state('fuel.main')
        self.assertEqual(value.status, 'current')
        self.assertTrue(self.engine.message_is_current(warning))
        obs, sample = self.make('Shutdown', time=self.start + timedelta(seconds=1), revision=2, offset=offset)
        self.assertEqual(self.engine.consume_official(obs, sample), [])
        self.assertIsNone(self.engine.last_rejection)
        self.assertTrue(self.engine.session_active)
        self.assertFalse(self.engine.message_is_current(warning))
        retired = self.engine.read_state('fuel.main')
        self.assertEqual((retired.status, retired.value), ('last_known', 5.0))
        self.assertEqual(retired.received_timestamp, value.received_timestamp)
        self.assertEqual(retired.expires_at, value.expires_at)
        self.now += timedelta(seconds=1)
        self.engine.consume_official(*self.make('Status', source='status', revision=2))
        self.assertEqual(self.engine.last_rejection, 'official_stream_awaiting_new_session')
        self.engine.end_session()
        self.assertFalse(self.engine.session_active)
        self.assertEqual(self.engine.read_state('fuel.main').status, 'unknown')

    def test_distinct_or_missing_journal_continuity_is_rejected(self):
        for mode in ('first', 'different_device', 'different_file', 'other_path', 'new_epoch',
                     'skipped_raw', 'skipped_revision', 'host_gap', 'other_run', 'other_session',
                     'other_build', 'pre_enrollment', 'reversed_event', 'late_receipt',
                     'future_event', 'beyond_reader_window', 'old_ingress', 'stale_location',
                     'legacy', 'saved_receipt_dict'):
            with self.subTest(mode=mode):
                self.setUp()
                event_time = self.start + timedelta(seconds=1)
                age = 6
                changes = {}
                if mode == 'pre_enrollment':
                    offset = self.predecessor(timestamp=self.start - timedelta(seconds=2))
                    event_time = self.start - timedelta(seconds=1)
                elif mode == 'reversed_event':
                    self.now += timedelta(seconds=2)
                    offset = self.predecessor()
                else:
                    offset = self.predecessor() if mode != 'first' else 0
                self.now = event_time + timedelta(seconds=age)
                event = 'Location' if mode == 'stale_location' else 'Shutdown'
                revision = 1 if mode == 'first' else 2
                expected = 'official_event_stale_or_future'
                if mode == 'different_device': changes['device_id'] = '0x7'
                elif mode == 'different_file': changes['file_id'] = '0x7'
                elif mode == 'other_path': changes['path'] = str((ROOT / 'synthetic.other.log').resolve())
                elif mode == 'new_epoch': changes['continuity_epoch'] = 2
                elif mode == 'skipped_raw': offset += 1
                elif mode == 'skipped_revision': revision += 1
                elif mode == 'host_gap': self.engine.invalidate_official_source('journal', 'synthetic_gap')
                elif mode == 'other_run':
                    changes['reader'] = 'c' * 32
                    expected = 'official_sample_reader_mismatch'
                elif mode == 'other_session':
                    changes['session'] = 'different-session'
                    expected = 'session_changed'
                elif mode == 'other_build':
                    changes['build'] = 'different-build'
                    expected = 'build_changed'
                elif mode == 'reversed_event': expected = 'official_timestamp_reversed'
                elif mode == 'late_receipt':
                    changes['received'] = event_time
                    expected = 'official_receipt_stale_or_future'
                elif mode == 'future_event': event_time = self.now + timedelta(seconds=3)
                elif mode == 'beyond_reader_window': self.now = event_time + timedelta(seconds=120.01)
                elif mode == 'old_ingress':
                    changes['observed'] = event_time
                    expected = 'observation_stale_or_future'
                obs, sample = self.make(event, time=event_time, revision=revision, offset=offset, **changes)
                if mode == 'legacy':
                    self.engine.consume(obs)
                elif mode == 'saved_receipt_dict':
                    self.engine.consume_official(obs, sample.to_dict())
                    expected = 'official_sample_not_typed'
                else:
                    self.engine.consume_official(obs, sample)
                self.assertEqual(self.engine.last_rejection, expected)
                self.engine.consume_official(*self.make('Status', source='status'))
                self.assertIsNone(self.engine.last_rejection)
                self.assertTrue(self.engine.session_active)

    def test_upper_bound_matches_the_reader_limit_without_extending_any_field_ttl(self):
        offset = self.predecessor()
        event_time = self.start + timedelta(seconds=1)
        self.now = event_time + timedelta(seconds=120)
        self.engine.consume_official(*self.make('Shutdown', time=event_time, revision=2, offset=offset))
        self.assertIsNone(self.engine.last_rejection)
        self.assertEqual(self.engine.read_state('location.system').status, 'last_known')


class DelayedShutdownProductChecks(unittest.TestCase):
    setUp = ProductStatusContinuityTests.setUp
    rows = ProductStatusContinuityTests.rows

    def append(self, event, **fields):
        value = {'event': event, 'timestamp': self.now.isoformat(), **fields}
        with self.journal_path.open('ab') as stream:
            stream.write((json.dumps(value) + '\n').encode())

    def test_delayed_real_tailer_row_blocks_status_admission_but_leaves_process_and_receipts(self):
        self.append('Docked', StarSystem='Sol')
        self.worker.poll()
        self.now += timedelta(seconds=1)
        self.append('Shutdown')
        self.now += timedelta(seconds=6)
        self.status_path.write_text(json.dumps({'event': 'Status', 'timestamp': self.now.isoformat(),
            'Flags': 1 << 24, 'Fuel': {'FuelMain': 5}}), encoding='utf-8')
        self.worker.poll()
        engine = self.worker.engine
        self.assertTrue(engine.session_active)
        self.assertEqual(engine.last_rejection, 'official_stream_awaiting_new_session')
        self.assertEqual(engine.read_state('fuel.main').status, 'unknown')
        self.assertEqual(engine.read_state('location.system').status, 'last_known')
        self.assertEqual(len(self.rows('journal', 'Shutdown')), 1)
        self.assertEqual(len(self.rows('status')), 1)
        self.assertEqual(len(self.rows('system', 'official_source_receipt')), 3)
        self.fixture.handle.close.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)
