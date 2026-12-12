"""Diagnostic buffering must not leave an accepted but unrecorded observation."""
from contextlib import contextmanager
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from elite_access.menu_acquisition import CaptureControl, AcquisitionCancelled
from native.current_menu_reader import CurrentMenuReader
from native import test_current_menu_reader as fixtures


class EventRecordingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.output = Path(self.tmp.name)
        self.reader = CurrentMenuReader(self.output, SimpleNamespace())
        self.reader.output = self.output
        self.cancel = threading.Event()
        self.control = CaptureControl(self.cancel, threading.Event(), time.monotonic() + 10)

    def test_cancelled_capture_closes_and_preserves_only_emitted_records(self):
        rows = [{'label': '현재 초점', 'seq': i} for i in range(200)]
        with self.assertRaises(AcquisitionCancelled):
            with self.reader._events('partial.jsonl', self.control) as emit:
                for row in rows:
                    emit(row)
                self.cancel.set()
                emit({'seq': 200, 'must_not_be_recorded': True})
        actual = [json.loads(row) for row in (self.output / 'partial.jsonl').read_text('utf8').splitlines()]
        self.assertEqual(actual, rows)
        # A closed file remains readable and cannot be silently overwritten.
        self.cancel.clear()
        with self.assertRaises(FileExistsError):
            with self.reader._events('partial.jsonl', self.control):
                pass

    def test_serialization_failure_preserves_complete_preceding_line(self):
        with self.assertRaises(ValueError):
            with self.reader._events('invalid.jsonl', self.control) as emit:
                emit({'seq': 1, 'text': '확인'})
                emit({'seq': 2, 'value': float('nan')})
        actual = (self.output / 'invalid.jsonl').read_text('utf8').splitlines()
        self.assertEqual([json.loads(row) for row in actual], [{'seq': 1, 'text': '확인'}])


class EventCloseFailureTests(unittest.TestCase):
    def test_close_failure_after_native_success_revokes_previous_current_value(self):
        fixture = fixtures.ReaderTests('test_failed_fence_discards_plan_and_requires_new_preparation')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.prepare()
        first = fixture.verify()
        self.assertTrue(first.accepted)
        reader, plan = fixture.reader, fixture.reader.plan
        real_output = reader.output

        class FailedClosePath:
            def __truediv__(self, name):
                class File:
                    @contextmanager
                    def open(self, *args, **kwargs):
                        with (real_output / name).open(*args, **kwargs) as stream:
                            yield stream
                        raise OSError('invented_buffer_close_failure')
                return File()

        reader.output = FailedClosePath()
        failed = fixture.verify()
        self.assertFalse(failed.accepted)
        self.assertIsNone(fixture.observation.current())
        self.assertFalse(fixture.observation.lease_is_current(first.current.lease))
        self.assertTrue(plan.retired)
        self.assertIsNone(reader.prepared)
        self.assertEqual(reader.last_failure['type'], 'OSError')
        self.assertEqual(reader.last_failure['message'], 'invented_buffer_close_failure')
        self.assertEqual(plan.checks, 2)


if __name__ == '__main__':
    unittest.main()
