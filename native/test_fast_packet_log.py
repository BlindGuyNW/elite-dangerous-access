"""Owned, in-process pipe and file fixtures for fast packet raw logging."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
import json
import unittest

from elite_access.menu_acquisition import AcquisitionCancelled
from elite_access.native_client import NativeReadError, _RAW_PACKET_LOG_CHARS
from native import test_current_menu_reader_projection as reader_fixture
from native.module_watch import ModuleWatchSession


class _Log:
    def __init__(self, path):
        self.stream = path.open('w', encoding='utf-8', newline='\n')
        self.flushes = 0
        self.fail_flush = self.short_write = False

    @property
    def closed(self):
        return self.stream.closed

    def write(self, line):
        return self.stream.write(line[:-1] if self.short_write else line)

    def flush(self):
        self.flushes += 1
        if self.fail_flush:
            raise OSError('synthetic disk error')
        self.stream.flush()

    def close(self):
        self.stream.close()


class FastRawPacketLogTests(unittest.TestCase):
    def setUp(self):
        forbid = patch('subprocess.Popen', side_effect=AssertionError('process forbidden'))
        forbid.start()
        self.addCleanup(forbid.stop)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        binary = Path(directory.name) / 'fixture'
        binary.touch()
        self.output = binary.with_suffix('.jsonl')
        self.session = ModuleWatchSession(binary, {'pid': 8, 'creation': 123}, 'a' * 64,
                                          output=self.output, timeout=.001)
        self.session.log = _Log(self.output)
        self.addCleanup(self.session.log.close)
        self.stdin = Mock(closed=False)
        self.session.child = SimpleNamespace(stdin=self.stdin, stdout=Mock(closed=False), poll=lambda: 0)
        self.rows = []

    def send(self, kind, **data):
        row = {'schema': 1, 'source': 'native', 'kind': kind, 'payload': {
            'pid': 8, 'creation_filetime': '123', 'build_id': 'a' * 64, **data}}
        line = json.dumps(row, ensure_ascii=False) + '\n'
        self.rows.append(line)
        self.session.messages.put(line)

    def assert_all_written(self):
        self.assertEqual(self.output.read_bytes(), ''.join(self.rows).encode('utf-8'))

    def packet(self):
        self.send('native_packet_started', command_id=1, packet_id=1, max_commands=2, max_elapsed_ms=1000,
                  pending=True, validated=False, mapping_validation='packet_observed_pages_ranges_end_pending_v3')
        for command in (2, 3):
            self.send('native_pending_sample', command_id=command, packet_id=1,
                      pending=True, validated=False, mapping_validation='packet_observed_pages_ranges_end_pending_v3',
                      address='0x1000', size=1, owner_address='0x2000', expected_owner='0x1000', bytes_hex='01',
                      double_read_equal=True, owner_anchor_checked=True)
        self.send('native_packet_finished', command_id=4, packet_id=1, commands=2, first_command_id=2,
                  last_command_id=3, pending=False, validated=True, identity_and_file_verified_at_end=True,
                  atomic_snapshot=False, aba_excluded=False, anchor_validation='per_request_and_end',
                  mapping_validation='packet_observed_pages_initial_ranges_and_end_v3')
        self.session.child.poll = lambda: None

    def read_pending(self):
        session = self.session
        session.begin(2, 1000)
        request = (0x1000, 1, 0x2000, 0x1000, 0x20)
        with session.pipeline_reads((('read', request), ('read', request))) as dispatched:
            self.assertTrue(dispatched)
            self.assertEqual(session.read(*request), b'\1')
            self.assertEqual(session.read(*request), b'\1')
        self.assertEqual(session.pending_commands, 2)

    def test_default_rows_still_flush_individually(self):
        self.packet()
        self.read_pending()
        self.assertEqual(self.session.log.flushes, 3)
        self.session.end()
        self.assertEqual(self.session.log.flushes, 4)
        self.assert_all_written()

    def test_fast_end_flushes_original_bytes_before_observer_and_same_wire(self):
        self.packet()
        ends = []

        def observer(row):
            if row['kind'] == 'native_packet_finished':
                self.assert_all_written()
                ends.append(row['payload']['packet_id'])

        self.session.observer = observer
        with self.session._buffer_pending_raw_log():
            self.read_pending()
            self.assertEqual(self.session.log.flushes, 1)
            end = self.session.end()
            self.assertTrue(end['validated'])
            self.assertEqual(ends, [end['packet_id']])
            self.assertEqual(self.session.log.flushes, 2)
        self.assertEqual(self.session.log.flushes, 2)
        self.assertEqual(self.stdin.flush.call_count, 3)
        self.assertEqual([call.args[0] for call in self.stdin.write.call_args_list], [
            'begin 2 1000\n', 'read 4096 1 8192 4096 32\nread 4096 1 8192 4096 32\n', 'end 1\n'])
        self.assertIsNone(self.session._buffered_raw_chars)

    def test_buffer_bound_and_oversize_row_preserve_utf8(self):
        with self.session._buffer_pending_raw_log():
            for _ in range(3):
                self.send('native_pending_sample', opaque='🚀' * 8000)
                self.session._next()
                self.assertLess(self.session._buffered_raw_chars, _RAW_PACKET_LOG_CHARS)
            self.assertEqual(self.session.log.flushes, 2)
            self.send('native_pending_sample', opaque='🚀' * 18000)
            self.session._next()
            self.assertEqual(self.session._buffered_raw_chars, 0)
            self.assertEqual(self.session.log.flushes, 4)
            self.assert_all_written()

    def test_timeout_and_stop_keep_pending_raw_and_preserve_error(self):
        with self.assertRaisesRegex(NativeReadError, '^collector_timeout$'):
            with self.session._buffer_pending_raw_log():
                self.send('native_pending_sample', payload_bytes='abcd')
                self.session._next()
                self.session._next()
        self.assert_all_written()
        self.assertTrue(self.session.connection_failed)
        self.assertIsNone(self.session._buffered_raw_chars)

        # Model an independent session for the controlled stop path.
        self.session.connection_failed = False
        stop = AcquisitionCancelled('acquisition_cancelled')
        with self.assertRaises(AcquisitionCancelled) as seen:
            with self.session._buffer_pending_raw_log():
                self.send('native_pending_sample', payload_bytes='ef01')
                self.session._next()
                raise stop
        self.assertIs(seen.exception, stop)
        self.assert_all_written()

    def test_malformed_and_native_error_rows_are_written_without_reencoding(self):
        invalid = '{"schema":1,"oops":\n'
        with self.assertRaisesRegex(NativeReadError, '^collector_record_invalid$'):
            with self.session._buffer_pending_raw_log():
                self.send('native_pending_object_snapshot')
                self.session._next()
                self.rows.append(invalid)
                self.session.messages.put(invalid)
                self.session._next()
        self.assert_all_written()
        self.session.connection_failed = False
        with self.session._buffer_pending_raw_log():
            self.send('native_pending_module_sample')
            self.session._next()
            self.send('native_error', reason='synthetic')
            self.assertEqual(self.session._next()['kind'], 'native_error')
            self.assert_all_written()

    def test_failed_raw_flush_never_returns_the_end(self):
        self.packet()
        self.session.observer = Mock()
        with self.assertRaisesRegex(NativeReadError, '^collector_raw_packet_log_flush_failed$'):
            with self.session._buffer_pending_raw_log():
                self.read_pending()
                self.session.log.fail_flush = True
                self.session.end()
        self.assertTrue(self.session.connection_failed)
        self.assertIsNone(self.session._buffered_raw_chars)
        self.assertEqual(self.session.packet_id, 1)
        self.assertNotIn('native_packet_finished', [call.args[0]['kind']
                                                    for call in self.session.observer.call_args_list])
        # Owned close still flushes its real stream and retains those bytes.
        self.session.child.poll = lambda: 0
        self.session.close()
        self.assert_all_written()

    def test_short_write_fails_and_flush_error_does_not_replace_capture_error(self):
        self.session.log.short_write = True
        self.send('native_pending_sample')
        with self.assertRaisesRegex(NativeReadError, '^collector_raw_packet_log_write_failed$'):
            with self.session._buffer_pending_raw_log():
                self.session._next()
        self.assertTrue(self.session.connection_failed)
        self.session.connection_failed = self.session.log.short_write = False
        failure = RuntimeError('original read failure')
        with self.assertRaises(RuntimeError) as seen:
            with self.session._buffer_pending_raw_log():
                self.send('native_pending_sample')
                self.session._next()
                self.session.log.fail_flush = True
                raise failure
        self.assertIs(seen.exception, failure)
        self.assertEqual(failure.__notes__, ['collector_raw_packet_log_flush_failed'])
        self.assertTrue(self.session.connection_failed)


class FastRawPacketReaderTests(unittest.TestCase):
    setUp = reader_fixture.Tests.setUp
    prepare = reader_fixture.Tests.prepare
    prepare_fast = reader_fixture.Tests.prepare_fast
    validate = reader_fixture.Tests.validate

    def test_cold_and_fast_paths_opt_in_but_initial_plain_does_not(self):
        self.prepare_fast()
        self.assertEqual(self.r.session.raw_log_scopes, 1)
        initial_pin_checks = self.r.pin_calls
        result = self.validate()
        self.assertTrue(result.accepted)
        self.assertEqual(self.r.session.raw_log_scopes, 2)
        self.assertEqual(self.r.pin_calls - initial_pin_checks, 4)

    def test_cold_log_failure_cannot_prepare_or_publish_a_menu(self):
        self.prepare()
        old = self.r.plan

        def fail():
            raise NativeReadError('collector_raw_packet_log_flush_failed')

        self.r.session._buffer_pending_raw_log = fail
        with self.assertRaisesRegex(NativeReadError, 'collector_raw_packet_log_flush_failed'):
            self.prepare()
        self.assertTrue(old.retired)
        self.assertIsNone(self.r.prepared)
        self.assertFalse(self.validate().accepted)

    def test_raw_log_error_revokes_the_last_certificate_without_pair_or_fallback(self):
        self.prepare_fast()
        old = self.r.fast[0]
        raw_log = self.r.session._buffer_pending_raw_log

        def fail():
            raise NativeReadError('collector_raw_packet_log_flush_failed')

        self.r.session._buffer_pending_raw_log = fail
        self.assertFalse(self.validate().accepted)
        self.assertIsNone(self.o.current())
        self.assertIsNone(self.r.prepared)
        self.assertTrue(old.retired)
        self.assertEqual(self.r.plans[0].checks, 1)
        self.assertEqual(list(self.r.output.glob('*-pair.json')), [])
        self.r.session._buffer_pending_raw_log = raw_log
