"""Real trace + typed host receipt tests; no game, input or output devices."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from elite_access.accessibility import AccessibilityEngine
from elite_access.assistive_controls import AssistiveController
from elite_access.official_data import OfficialOrigin, OfficialSample
from elite_access.official_ingress import append_official_sample, ordered_official_batch
from elite_access.protocol import Observation, parse_timestamp
from elite_access.trace import TraceStore, replay


def make_sample(payload, *, source='status', reader='a' * 32, received=None,
                revision=1, started=10, completed=20, **changes):
    raw = (json.dumps(payload, ensure_ascii=False) + '\n').encode('utf-8')
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False,
                           allow_nan=False, separators=(',', ':')).encode('utf-8')
    values = dict(source=source, reader_run_id=reader,
        path=str(Path(tempfile.gettempdir()).resolve() / 'official-synthetic.json'),
        device_id='0x1', file_id='0x2', identity_method='os.fstat.st_dev_st_ino',
        continuity_epoch=1, continuity_reason='new_file', start_offset=0,
        end_offset=len(raw), raw_sha256=hashlib.sha256(raw).hexdigest(),
        canonical_payload_sha256=hashlib.sha256(canonical).hexdigest(),
        read_started_monotonic_ns=started, read_completed_monotonic_ns=completed,
        read_completed_at=(received or datetime.now(timezone.utc)).isoformat(),
        revision=revision)
    values.update(changes)
    return OfficialSample(payload, OfficialOrigin(**values))


class OfficialIngressTests(unittest.TestCase):
    def setUp(self):
        self.initial = datetime(2026, 11, 6, 1, tzinfo=timezone.utc)
        self.now = self.initial + timedelta(seconds=3)
        self.engine = AccessibilityEngine(now=lambda: self.now,
            expected_build_id='build', expected_session_id='session')
        self.engine.bind_official_reader('status', 'a' * 32)
        self.engine.bind_official_reader('journal', 'b' * 32)
        self.controller = AssistiveController(self.engine)
        self.seq = 0

    def payload(self, **changes):
        value = dict(event='Status', timestamp=(self.initial + timedelta(seconds=1)).isoformat(),
                     Flags=(1 << 24) | (1 << 19), Fuel={'FuelMain': 2})
        value.update(changes)
        return value

    def observation(self, payload, source='status', **changes):
        self.seq += 1
        values = dict(build_id='build', session_id='session', seq=self.seq,
                      observed_at=self.now.isoformat(), source=source,
                      kind=payload['event'], payload=payload)
        values.update(changes)
        return Observation(**values)

    def test_reader_receipt_survives_catalog_and_bounds_speech_and_repeat_expiry(self):
        payload = self.payload()
        sample = make_sample(payload, received=self.initial)
        obs = self.observation(payload)
        messages = self.controller.consume_official(obs, sample)
        self.assertIsNone(self.engine.last_rejection)
        row = self.engine.read_state('fuel.main')
        self.assertEqual(row.status, 'current')
        self.assertEqual(row.received_timestamp, sample.origin.read_completed_at)
        self.assertEqual(row.evidence[0].ingress_timestamp, obs.observed_at)
        self.assertEqual(row.evidence[0].origin, sample.origin)
        self.assertEqual(row.evidence[0].receipt_basis, 'typed_reader')
        self.assertFalse(row.evidence[0].origin.writer_process_verified)
        deadline = self.initial + timedelta(seconds=5)
        self.assertEqual(parse_timestamp(row.expires_at), deadline)
        self.assertTrue(messages)
        self.assertTrue(all(parse_timestamp(m.lease.expires_at) <= deadline for m in messages))
        self.now = deadline + timedelta(microseconds=1)
        self.assertEqual(self.engine.read_state('fuel.main').status, 'last_known')
        self.assertIsNone(self.engine.status_snapshot())
        self.assertEqual(self.engine.last_known_status_snapshot().observed_at,
                         sample.origin.read_completed_at)

    def test_delayed_receipt_cannot_be_refreshed_by_new_source_or_ingress_time(self):
        self.now = self.initial + timedelta(seconds=8)
        payload = self.payload(timestamp=self.now.isoformat())
        sample = make_sample(payload, received=self.initial)
        self.assertEqual(self.engine.consume_official(self.observation(payload), sample), [])
        self.assertEqual(self.engine.last_rejection, 'official_receipt_stale_or_future')
        self.assertEqual(self.engine.read_state('fuel.main').status, 'unknown')

    def test_receipt_after_ingress_is_rejected(self):
        payload = self.payload()
        sample = make_sample(payload, received=self.now + timedelta(microseconds=1))
        self.engine.consume_official(self.observation(payload), sample)
        self.assertEqual(self.engine.last_rejection, 'official_receipt_after_ingress')

    def test_source_reader_and_payload_mismatch_are_rejected(self):
        payload = self.payload()
        cases = (
            (make_sample(payload, source='journal', reader='b'*32, received=self.initial),
             payload, 'official_sample_source_mismatch'),
            (make_sample(payload, reader='c'*32, received=self.initial),
             payload, 'official_sample_reader_mismatch'),
            (make_sample(payload, received=self.initial),
             self.payload(Fuel={'FuelMain': 99}), 'official_sample_observation_mismatch'),
        )
        for sample, body, reason in cases:
            with self.subTest(reason=reason):
                self.engine.consume_official(self.observation(body), sample)
                self.assertEqual(self.engine.last_rejection, reason)
                self.assertEqual(self.engine.read_state('fuel.main').status, 'unknown')

    def test_saved_json_does_not_create_live_reader_provenance(self):
        payload = self.payload()
        sample = make_sample(payload, received=self.initial)
        self.engine.consume_official(self.observation(payload), sample.to_dict())
        self.assertEqual(self.engine.last_rejection, 'official_sample_not_typed')
        fake = self.payload(origin=sample.origin.to_dict())
        self.engine.consume(self.observation(fake))
        evidence = self.engine.read_state('fuel.main').evidence[0]
        self.assertIsNone(evidence.origin)
        self.assertEqual(evidence.receipt_basis, 'legacy_ingress_only')

    def test_registration_cannot_change_reader_without_new_engine(self):
        with self.assertRaisesRegex(ValueError, 'changed_without_new_engine'):
            self.engine.bind_official_reader('status', 'c'*32)
        self.engine.reset_session('build', 'session')
        sample = make_sample(self.payload(), received=self.initial)
        self.engine.consume_official(self.observation(sample.payload), sample)
        self.assertEqual(self.engine.last_rejection, 'official_sample_reader_mismatch')

    def test_reused_revision_and_reversed_completion_are_rejected(self):
        sample = make_sample(self.payload(), received=self.initial)
        self.engine.consume_official(self.observation(sample.payload), sample)
        for revision, completed in [(1, 30), (2, 19)]:
            with self.subTest(revision=revision, completed=completed):
                next_sample = make_sample(self.payload(Fuel={'FuelMain': 4}), received=self.initial,
                    revision=revision, completed=completed)
                self.engine.consume_official(self.observation(next_sample.payload), next_sample)
                self.assertEqual(self.engine.last_rejection, 'official_receipt_not_increasing')
                self.assertEqual(self.engine.read_state('fuel.main').value, 2)

    def test_overlapping_read_intervals_are_valid_when_completions_increase(self):
        sample = make_sample(self.payload(), received=self.initial, started=10, completed=20)
        self.engine.consume_official(self.observation(sample.payload), sample)
        newer = make_sample(self.payload(Fuel={'FuelMain': 4}), received=self.initial,
                            revision=2, started=5, completed=30)
        self.engine.consume_official(self.observation(newer.payload), newer)
        self.assertIsNone(self.engine.last_rejection)
        self.assertEqual(self.engine.read_state('fuel.main').value, 4)

    def test_duplicate_status_does_not_replace_original_receipt(self):
        sample = make_sample(self.payload(), received=self.initial)
        self.engine.consume_official(self.observation(sample.payload), sample)
        before = self.engine.read_state('fuel.main')
        newer = make_sample(sample.payload, received=self.now, revision=2, completed=30)
        self.engine.consume_official(self.observation(newer.payload), newer)
        self.assertEqual(self.engine.read_state('fuel.main'), before)

    def test_journal_file_origin_is_preserved_without_world_or_writer_claim(self):
        payload = dict(event='Location', timestamp=self.initial.isoformat(),
                       StarSystem='Synthetic', Docked=False)
        sample = make_sample(payload, source='journal', reader='b'*32, received=self.initial)
        self.controller.consume_official(self.observation(payload, source='journal'), sample)
        evidence = self.engine.read_state('location.system').evidence[0]
        self.assertEqual(evidence.origin, sample.origin)
        self.assertFalse(evidence.origin.writer_process_verified)

    def test_real_trace_keeps_original_payload_and_links_json_native_receipt(self):
        payload = self.payload()
        sample = make_sample(payload, received=self.initial)
        with tempfile.TemporaryDirectory() as folder:
            with TraceStore(folder, 'build', 'session') as store:
                trace_path = store.path
                def record(source, kind, body):
                    return store.append(source, kind, body, observed_at=self.now.isoformat())
                event = append_official_sample(record, sample, source='status', reader_run_id='a'*32)
                self.assertEqual(event['payload'], payload)
                self.assertNotIn('origin', event['payload'])
                persisted = store.query(limit=10)
            restored = replay(trace_path, strict=True)
            self.assertTrue(restored.complete)
            self.assertEqual(restored.records, persisted)
            self.assertEqual(len(persisted), 2)
            receipt = persisted[1]['payload']
            self.assertEqual(receipt['observation_seq'], event['seq'])
            self.assertEqual(receipt['origin'], sample.origin.to_dict())
            self.assertEqual(receipt['canonical_payload_sha256'], sample.origin.canonical_payload_sha256)
            self.assertGreater(parse_timestamp(event['observed_at']),
                               parse_timestamp(receipt['origin']['read_completed_at']))

    def test_wrong_reader_is_rejected_before_trace_append(self):
        sample = make_sample(self.payload(), received=self.initial)
        called = []
        with self.assertRaisesRegex(ValueError, 'official_sample_reader_mismatch'):
            append_official_sample(lambda *a: called.append(a), sample,
                                   source='status', reader_run_id='c'*32)
        self.assertEqual(called, [])

    def test_diagnostics_stay_before_between_and_after_the_corresponding_samples(self):
        first = make_sample(self.payload(), revision=4, received=self.initial)
        second = make_sample(self.payload(), revision=5, received=self.initial)
        diagnostics = [{'code': 'a', 'after_revision': 3},
                       {'code': 'b', 'after_revision': 4},
                       {'code': 'c', 'after_revision': 5}]
        batch = ordered_official_batch([first, second], diagnostics,
                                       source='status', reader_run_id='a'*32)
        self.assertEqual(batch, [('diagnostic', diagnostics[0]), ('sample', first),
            ('diagnostic', diagnostics[1]), ('sample', second), ('diagnostic', diagnostics[2])])

    def test_unpositioned_diagnostics_and_reversed_samples_cannot_establish_batch_order(self):
        sample = make_sample(self.payload(), received=self.initial)
        for diagnostic in ({}, {'after_revision': True}, {'after_revision': -1}):
            with self.assertRaisesRegex(ValueError, 'official_diagnostic_position_unknown'):
                ordered_official_batch([sample], [diagnostic], source='status', reader_run_id='a'*32)
        with self.assertRaisesRegex(ValueError, 'official_batch_revision_not_increasing'):
            ordered_official_batch([sample, sample], [], source='status', reader_run_id='a'*32)


if __name__ == '__main__':
    unittest.main()
