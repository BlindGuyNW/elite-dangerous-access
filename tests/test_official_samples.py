"""Typed file origins over temporary fixtures; no game or process access."""
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from elite_access.official_data import JournalTailer, OfficialSample, StatusReader
from elite_access.trace import TraceStore, replay


class OfficialSamplesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.path = self.directory / 'Journal.A.log'
        self.now = datetime(2026, 11, 6, 10, 0, tzinfo=timezone.utc)
        self.mono = 0

    def tick(self):
        self.mono += 10
        return self.mono

    def payload(self, kind='Location', **values):
        return {'timestamp': self.now.isoformat().replace('+00:00', 'Z'), 'event': kind, **values}

    def raw(self, value, *, ending=b'\n', bom=False):
        return (b'\xef\xbb\xbf' if bom else b'') + json.dumps(value, ensure_ascii=False).encode('utf-8') + ending

    def tailer(self, **kwargs):
        return JournalTailer(self.directory, clock=lambda: self.now, monotonic_ns=self.tick, **kwargs)

    def status(self, **kwargs):
        return StatusReader(self.directory / 'Status.json', clock=lambda: self.now,
                            monotonic_ns=self.tick, **kwargs)

    def append(self, data):
        with self.path.open('ab') as stream:
            stream.write(data)

    def test_immutable_sample_returns_independent_nested_json_and_scalar_origin(self):
        value = self.payload(Nested={'values': [1, {'name': '한글'}]})
        self.path.write_bytes(self.raw(value))
        reader = self.tailer(skip_existing=False)
        sample, = reader.poll_samples()
        first = sample.payload
        first['Nested']['values'][1]['name'] = 'changed'
        self.assertEqual(sample.payload, value)
        serialized = sample.to_dict()
        serialized['payload']['Nested']['values'].clear()
        serialized['origin']['path'] = 'changed'
        self.assertEqual(sample.payload, value)
        self.assertEqual(sample.origin.path, str(self.path.absolute()))
        with self.assertRaises(FrozenInstanceError): sample.origin.revision = 99
        with self.assertRaises(FrozenInstanceError): sample.origin = None
        with self.assertRaises(AttributeError): reader.reader_run_id = 'changed'
        self.assertFalse(sample.origin.writer_process_verified)
        self.assertNotEqual(reader.reader_run_id, self.tailer().reader_run_id)

    def test_source_payload_or_writer_claim_mismatch_is_rejected(self):
        value = self.payload()
        self.path.write_bytes(self.raw(value))
        sample, = self.tailer(skip_existing=False).poll_samples()
        with self.assertRaises(ValueError): OfficialSample({**value, 'extra': 1}, sample.origin)
        with self.assertRaises(ValueError): OfficialSample(value, replace(sample.origin, source='status'))
        with self.assertRaises(ValueError): replace(sample.origin, writer_process_verified=True)
        with self.assertRaises(ValueError): replace(sample.origin, revision=True)
        with self.assertRaises(ValueError): replace(sample.origin, end_offset=sample.origin.start_offset)

    def test_bom_unicode_crlf_raw_hash_and_exact_lf_byte_offsets(self):
        first, second = self.payload(StarSystem='서울'), self.payload('Docked', StationName='정거장')
        a, b = self.raw(first, ending=b'\r\n', bom=True), self.raw(second)
        self.path.write_bytes(a + b)
        samples = self.tailer(skip_existing=False).poll_samples()
        self.assertEqual([sample.payload for sample in samples], [first, second])
        self.assertEqual([(sample.origin.start_offset, sample.origin.end_offset) for sample in samples],
                         [(0, len(a)), (len(a), len(a + b))])
        for sample, raw in zip(samples, (a, b)):
            self.assertEqual(sample.origin.raw_sha256, hashlib.sha256(raw).hexdigest())
            canonical = json.dumps(sample.payload, sort_keys=True, ensure_ascii=False,
                                   allow_nan=False, separators=(',', ':')).encode('utf-8')
            self.assertEqual(sample.origin.canonical_payload_sha256, hashlib.sha256(canonical).hexdigest())
            self.assertEqual(sample.origin.read_completed_at, self.now.isoformat().replace('+00:00', 'Z'))
            self.assertEqual(sample.origin.identity_method, 'os.fstat.st_dev_st_ino')
        self.assertEqual([sample.origin.revision for sample in samples], [1, 2])

    def test_partial_row_retains_first_read_start_and_final_lf_receipt(self):
        value = self.payload(StarSystem='서울')
        raw = self.raw(value)
        reader = self.tailer(max_read_bytes=17)
        self.path.write_bytes(raw)
        samples = []
        for _ in range(20):
            samples.extend(reader.poll_samples())
            if samples: break
        sample, = samples
        self.assertEqual(sample.payload, value)
        self.assertEqual(sample.origin.start_offset, 0)
        self.assertEqual(sample.origin.end_offset, len(raw))
        self.assertEqual(sample.origin.read_started_monotonic_ns, 10)
        self.assertGreater(sample.origin.read_completed_monotonic_ns, 20)
        self.assertEqual(sample.origin.raw_sha256, hashlib.sha256(raw).hexdigest())

    def test_skip_existing_partial_prefix_offsets_and_epoch_do_not_claim_continuity(self):
        old, new = self.raw(self.payload('LoadGame')), self.raw(self.payload())
        self.path.write_bytes(old[:15])
        reader = self.tailer()
        self.append(old[15:] + new)
        sample, = reader.poll_samples()
        self.assertEqual(sample.origin.start_offset, len(old))
        self.assertEqual(sample.origin.end_offset, len(old + new))
        self.assertGreater(sample.origin.continuity_epoch, 1)
        self.assertEqual(sample.origin.continuity_reason, 'partial_discard')

    def test_legacy_poll_and_sample_poll_share_one_cursor(self):
        reader = self.tailer()
        self.path.write_bytes(self.raw(self.payload('LoadGame')))
        self.assertEqual(reader.poll()[0]['event'], 'LoadGame')
        self.assertEqual(reader.poll_samples(), [])
        self.append(self.raw(self.payload()))
        sample, = reader.poll_samples()
        self.assertEqual(sample.origin.revision, 2)
        self.assertEqual(reader.poll(), [])

    def test_rejected_lines_break_epoch_before_later_valid_record(self):
        gaps = (
            ('invalid_record', b'invalid\n'),
            ('blank_line', b'\n'),
            ('overlong_record', b'x' * 300 + b'\n'),
            ('stale_record', self.raw({**self.payload(), 'timestamp': (self.now - timedelta(days=1)).isoformat()})),
            ('future_record', self.raw({**self.payload(), 'timestamp': (self.now + timedelta(days=1)).isoformat()})),
        )
        for reason, gap in gaps:
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'Journal.A.log'
                first, last = self.raw(self.payload('LoadGame')), self.raw(self.payload())
                path.write_bytes(first + gap + last)
                samples = JournalTailer(directory, skip_existing=False, max_line_bytes=200,
                    clock=lambda: self.now).poll_samples()
                self.assertEqual(len(samples), 2)
                self.assertGreater(samples[1].origin.continuity_epoch, samples[0].origin.continuity_epoch)
                self.assertEqual(samples[1].origin.continuity_reason, reason)
                self.assertEqual(samples[1].origin.start_offset, len(first + gap))

    def test_overlong_partial_discards_suffix_and_preserves_next_row_range(self):
        prefix, valid = b'x' * 250 + b'\n', self.raw(self.payload())
        self.path.write_bytes(prefix + valid)
        reader = self.tailer(skip_existing=False, max_read_bytes=40, max_line_bytes=100)
        samples = []
        for _ in range(20): samples.extend(reader.poll_samples())
        sample, = samples
        self.assertEqual(sample.origin.start_offset, len(prefix))
        self.assertGreater(sample.origin.continuity_epoch, 1)
        self.assertIn('journal_line_too_large', {row['code'] for row in reader.drain_diagnostics()})

    def test_same_inode_truncation_and_rewrite_allocate_new_epochs(self):
        reader = self.tailer()
        self.path.write_bytes(self.raw(self.payload('LoadGame', padding='x' * 200)))
        first, = reader.poll_samples()
        self.path.write_bytes(self.raw(self.payload()))
        truncated, = reader.poll_samples()
        self.assertEqual(first.origin.file_id, truncated.origin.file_id)
        self.assertGreater(truncated.origin.continuity_epoch, first.origin.continuity_epoch)
        self.assertEqual(truncated.origin.continuity_reason, 'truncated')
        self.path.write_bytes(self.raw(self.payload('Docked', padding='y' * 400)))
        rewritten, = reader.poll_samples()
        self.assertEqual(rewritten.origin.continuity_reason, 'rewritten')
        self.assertGreater(rewritten.origin.continuity_epoch, truncated.origin.continuity_epoch)

    def test_file_replacement_and_independent_files_never_share_file_origin(self):
        reader = self.tailer()
        self.path.write_bytes(self.raw(self.payload('LoadGame')))
        first, = reader.poll_samples()
        replacement = self.directory / 'replacement.tmp'
        replacement.write_bytes(self.raw(self.payload()))
        os.replace(replacement, self.path)
        second, = reader.poll_samples()
        self.assertNotEqual(first.origin.file_id, second.origin.file_id)
        self.assertEqual(second.origin.continuity_reason, 'replaced')
        other = self.directory / 'Journal.B.log'
        other.write_bytes(self.raw(self.payload()))
        third, = reader.poll_samples()
        self.assertNotEqual(second.origin.file_id, third.origin.file_id)
        self.assertEqual(third.origin.continuity_reason, 'new_file')

    def test_same_physical_alias_is_not_emitted_twice_and_retains_consumed_cursor(self):
        self.path.write_bytes(self.raw(self.payload('LoadGame')))
        alias = self.directory / 'Journal.0.log'
        try: os.link(self.path, alias)
        except OSError as error: self.skipTest(str(error))
        reader = self.tailer(skip_existing=False)
        first, = reader.poll_samples()
        self.assertEqual(first.payload['event'], 'LoadGame')
        self.assertEqual(reader.poll_samples(), [])
        self.append(self.raw(self.payload()))
        second, = reader.poll_samples()
        self.assertEqual(second.origin.start_offset, first.origin.end_offset)
        alias.unlink()
        self.assertEqual(reader.poll_samples(), [])
        self.append(self.raw(self.payload('Docked')))
        third, = reader.poll_samples()
        self.assertEqual(third.origin.start_offset, second.origin.end_offset)
        self.assertIn('journal_alias_duplicate', {row['code'] for row in reader.drain_diagnostics()})

    def test_read_failure_and_temporary_absence_break_epoch_without_replaying_prefix(self):
        self.path.write_bytes(self.raw(self.payload('LoadGame')))
        reader = self.tailer(skip_existing=False)
        first, = reader.poll_samples()
        original_open = Path.open
        def failing(path, *args, **kwargs):
            if path == self.path: raise OSError('synthetic read gap')
            return original_open(path, *args, **kwargs)
        with patch.object(Path, 'open', failing): self.assertEqual(reader.poll_samples(), [])
        self.append(self.raw(self.payload()))
        second, = reader.poll_samples()
        self.assertGreater(second.origin.continuity_epoch, first.origin.continuity_epoch)
        self.assertEqual(second.origin.continuity_reason, 'read_gap')
        moved = self.directory / 'hidden.tmp'
        self.path.rename(moved)
        self.assertEqual(reader.poll_samples(), [])
        moved.rename(self.path)
        self.assertEqual(reader.poll_samples(), [])
        self.append(self.raw(self.payload('Docked')))
        third, = reader.poll_samples()
        self.assertGreater(third.origin.continuity_epoch, second.origin.continuity_epoch)
        self.assertEqual(third.origin.start_offset, second.origin.end_offset)

    def test_existing_path_replaced_by_consumed_physical_alias_does_not_replay(self):
        other = self.directory / 'Journal.B.log'
        self.path.write_bytes(self.raw(self.payload('LoadGame')))
        other.write_bytes(self.raw(self.payload()))
        reader = self.tailer(skip_existing=False)
        originals = reader.poll_samples()
        self.assertEqual(len(originals), 2)
        self.path.unlink()
        try: os.link(other, self.path)
        except OSError as error: self.skipTest(str(error))
        self.assertEqual(reader.poll_samples(), [])
        self.append(self.raw(self.payload('Docked')))
        sample, = reader.poll_samples()
        self.assertEqual(sample.payload['event'], 'Docked')
        self.assertEqual(sample.origin.start_offset, originals[1].origin.end_offset)
        self.assertGreater(sample.origin.continuity_epoch, originals[1].origin.continuity_epoch)
        self.assertEqual(sample.origin.continuity_reason, 'alias_replaced')

    def test_baseline_alias_cursors_are_unified_before_canonical_path_disappears(self):
        self.path.write_bytes(self.raw(self.payload('LoadGame')))
        alias = self.directory / 'Journal.0.log'
        try: os.link(self.path, alias)
        except OSError as error: self.skipTest(str(error))
        reader = self.tailer()  # Both aliases were independently baselined.
        self.append(self.raw(self.payload()))
        sample, = reader.poll_samples()
        self.assertEqual(sample.payload['event'], 'Location')
        alias.unlink()
        self.assertEqual(reader.poll_samples(), [])
        self.append(self.raw(self.payload('Docked')))
        final, = reader.poll_samples()
        self.assertEqual(final.origin.start_offset, sample.origin.end_offset)

    def test_new_unreadable_path_retains_gap_on_first_successful_sample(self):
        reader = self.tailer()
        self.path.write_bytes(self.raw(self.payload()))
        original_open = Path.open
        def failing(path, *args, **kwargs):
            if path == self.path: raise OSError('new unreadable path')
            return original_open(path, *args, **kwargs)
        with patch.object(Path, 'open', failing): self.assertEqual(reader.poll_samples(), [])
        sample, = reader.poll_samples()
        self.assertEqual(sample.origin.continuity_reason, 'read_gap')
        self.assertGreater(sample.origin.continuity_epoch, 1)

    def test_journal_raced_read_emits_no_provisional_bytes_and_marks_gap(self):
        reader = self.tailer()
        self.path.write_bytes(self.raw(self.payload()))
        original_fstat = os.fstat
        calls = 0
        def changed(fd):
            nonlocal calls
            calls += 1
            stat = original_fstat(fd)
            return SimpleNamespace(st_dev=stat.st_dev, st_ino=stat.st_ino,
                st_size=stat.st_size, st_mtime_ns=stat.st_mtime_ns + (calls > 1))
        with patch('elite_access.official_data.os.fstat', side_effect=changed):
            self.assertEqual(reader.poll_samples(), [])
        sample, = reader.poll_samples()
        self.assertEqual(sample.origin.continuity_reason, 'read_gap')
        self.assertIn('journal_changed_during_read', {row['code'] for row in reader.drain_diagnostics()})

    def test_status_raced_read_emits_no_sample_before_fresh_stable_retry(self):
        path = self.directory / 'Status.json'
        reader = self.status(skip_existing=False)
        path.write_bytes(self.raw(self.payload('Status', Flags=1)))
        stat = path.stat()
        changed = SimpleNamespace(st_dev=stat.st_dev, st_ino=stat.st_ino,
            st_size=stat.st_size, st_mtime_ns=stat.st_mtime_ns + 1)
        with patch('elite_access.official_data.os.fstat', side_effect=[stat, changed]):
            self.assertEqual(reader.poll_samples(), [])
        sample, = reader.poll_samples()
        self.assertEqual(sample.origin.revision, 1)
        self.assertEqual(sample.origin.continuity_reason, 'read_gap')

    def test_status_snapshot_raw_identity_revision_and_no_receipt_for_same_payload(self):
        path = self.directory / 'Status.json'
        value = self.payload('Status', Flags=1)
        raw = self.raw(value, bom=True)
        path.write_bytes(raw)
        reader = self.status(skip_existing=False)
        first, = reader.poll_samples()
        self.assertEqual(first.origin.source, 'status')
        self.assertEqual((first.origin.start_offset, first.origin.end_offset), (0, len(raw)))
        self.assertEqual(first.origin.raw_sha256, hashlib.sha256(raw).hexdigest())
        self.now += timedelta(seconds=1)
        path.write_text(json.dumps(value, indent=4), encoding='utf-8')
        self.assertEqual(reader.poll_samples(), [])
        path.write_bytes(self.raw(self.payload('Status', Flags=2)))
        second, = reader.poll_samples()
        self.assertEqual((first.origin.revision, second.origin.revision), (1, 2))
        self.assertNotEqual(first.origin.read_completed_at, second.origin.read_completed_at)
        self.assertEqual(reader.poll(), [])

    def test_status_invalid_gap_and_replacement_have_epochs_but_do_not_reset_freshness_policy(self):
        path = self.directory / 'Status.json'
        reader = self.status(skip_existing=False)
        path.write_bytes(self.raw(self.payload('Status', Flags=1)))
        first, = reader.poll_samples()
        path.write_bytes(b'{bad')
        self.assertEqual(reader.poll_samples(), [])
        path.write_bytes(self.raw(self.payload('Status', Flags=2)))
        second, = reader.poll_samples()
        self.assertGreater(second.origin.continuity_epoch, first.origin.continuity_epoch)
        self.assertEqual(second.origin.continuity_reason, 'invalid_snapshot')
        other = self.directory / 'replacement.tmp'
        other.write_bytes(self.raw(self.payload('Status', Flags=4)))
        os.replace(other, path)
        third, = reader.poll_samples()
        self.assertEqual(third.origin.continuity_reason, 'replaced')
        self.assertNotEqual(second.origin.file_id, third.origin.file_id)

    def test_sample_and_receipt_are_real_trace_json_and_strict_replay_compatible(self):
        self.path.write_bytes(self.raw(self.payload(Names=['서울', 'Matet'])))
        sample, = self.tailer(skip_existing=False).poll_samples()
        with TraceStore(self.directory / 'trace', 'synthetic-build', 'samples') as store:
            saved = store.append('system', 'official_sample', sample.to_dict())
            path = store.path
        restored = replay(path, strict=True)
        self.assertTrue(restored.complete)
        self.assertEqual(restored.records, [saved])
        self.assertEqual(restored.records[0]['payload']['payload'], sample.payload)

    def test_rotation_diagnostic_is_positioned_before_new_valid_location(self):
        self.path.write_bytes(self.raw(self.payload('LoadGame', padding='x' * 300)))
        reader = self.tailer(skip_existing=False)
        first, = reader.poll_samples()
        self.assertEqual(reader.drain_diagnostics(), [])
        self.path.write_bytes(self.raw(self.payload(StarSystem='New synthetic world')))
        current, = reader.poll_samples()
        diagnostic, = reader.drain_diagnostics()
        self.assertEqual(diagnostic['code'], 'journal_rotated')
        self.assertEqual(diagnostic['after_revision'], first.origin.revision)
        self.assertLess(diagnostic['after_revision'], current.origin.revision)

    def test_corruption_after_valid_sample_remains_after_that_revision(self):
        self.path.write_bytes(self.raw(self.payload()) + b'invalid\n')
        reader = self.tailer(skip_existing=False)
        sample, = reader.poll_samples()
        diagnostic, = reader.drain_diagnostics()
        self.assertEqual(diagnostic['code'], 'invalid_journal_record')
        self.assertEqual(diagnostic['after_revision'], sample.origin.revision)

    def test_same_code_path_diagnostics_at_distinct_sample_positions_are_preserved(self):
        self.path.write_bytes(self.raw(self.payload('LoadGame')) + b'invalid\n'
                              + self.raw(self.payload()) + b'invalid\n')
        reader = self.tailer(skip_existing=False)
        samples = reader.poll_samples()
        diagnostics = reader.drain_diagnostics()
        self.assertEqual([sample.origin.revision for sample in samples], [1, 2])
        self.assertEqual([row['after_revision'] for row in diagnostics], [1, 2])
        self.assertEqual({row['code'] for row in diagnostics}, {'invalid_journal_record'})
        self.assertEqual(len({row['path'] for row in diagnostics}), 1)

    def test_oversized_partial_and_invalid_prefix_have_correct_issuance_positions(self):
        self.path.write_bytes(b'invalid\n' + self.raw(self.payload()) + b'x' * 300)
        reader = self.tailer(skip_existing=False, max_line_bytes=200)
        sample, = reader.poll_samples()
        diagnostics = reader.drain_diagnostics()
        self.assertEqual(sample.origin.revision, 1)
        self.assertEqual([(row['code'], row['after_revision']) for row in diagnostics],
                         [('invalid_journal_record', 0), ('journal_line_too_large', 1)])

    def test_status_diagnostic_and_failed_sample_construction_do_not_issue_a_revision(self):
        path = self.directory / 'Status.json'
        path.write_bytes(self.raw(self.payload('Status', Flags=1)))
        reader = self.status(skip_existing=False)
        # A bad host interval cannot manufacture an issued sample revision.
        with patch.object(reader, '_monotonic_ns', side_effect=[20, 10]):
            self.assertEqual(reader.poll_samples(), [])
        diagnostic, = reader.drain_diagnostics()
        self.assertEqual(diagnostic['code'], 'invalid_status_snapshot')
        self.assertEqual(diagnostic['after_revision'], 0)
        sample, = reader.poll_samples()
        self.assertEqual(sample.origin.revision, 1)

    def test_status_reader_empty_file_still_reports_invalid_and_retries_mid_write_once(self):
        from datetime import datetime, timezone
        import json

        from elite_access.official_data import StatusReader

        now = datetime(2026, 11, 29, 9, 10, 0, tzinfo=timezone.utc)
        p = self.directory / 'Status.json'
        # Persistently empty file still reports invalid_status_snapshot
        p.write_bytes(b'')
        reader = StatusReader(p, skip_existing=False, clock=lambda: now)
        self.assertEqual(reader.poll_samples(), [])
        diags = reader.drain_diagnostics()
        self.assertEqual([d['code'] for d in diags], ['invalid_status_snapshot'])

        # Simulated 1-read truncate race: empty on attempt 0, populated during the 8ms sleep -> succeeds cleanly!
        payload = json.dumps({'event': 'Status', 'timestamp': now.isoformat(), 'Flags': 1 << 24}).encode('utf-8')
        p.write_bytes(b'')
        reader2 = StatusReader(p, skip_existing=False, clock=lambda: now)
        with patch('elite_access.official_data.time.sleep', side_effect=lambda _s: p.write_bytes(payload)):
            samples = reader2.poll_samples()
        self.assertEqual(len(samples), 1)
        self.assertEqual(reader2.drain_diagnostics(), [])


if __name__ == '__main__':
    unittest.main()
