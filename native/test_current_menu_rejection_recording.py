"""Rejections after staged projection must remain rejected and diagnosable."""
import json
import unittest
from unittest.mock import patch
from native import test_current_menu_reader_projection as fixtures


class RejectionRecordingTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Tests('test_fast_three_focus_pairs_same_request')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_take_failure_preserves_phase_without_publishing_staged_result(self):
        f = self.fixture
        f.prepare_fast()
        old = f.o.current()
        plan, program = f.r.plan, f.r._projection_program
        with patch.object(fixtures.Ticket, 'take', side_effect=ValueError('invented_post_result_take_failure')):
            result = f.validate()
        self.assertFalse(result.accepted)
        self.assertIsNone(f.o.current())
        self.assertFalse(f.o.lease_is_current(old.lease))
        self.assertTrue(plan.retired)
        self.assertTrue(program.retired)
        records = list(f.r.output.glob('*-rejection.json'))
        self.assertEqual(len(records), 1)
        record = json.loads(records[0].read_text('utf8'))
        self.assertIs(record['authority'], False)
        self.assertEqual(record['failure']['phase'], 'take')
        self.assertEqual(record['failure'], f.r.last_failure)

    def test_rejection_write_error_cannot_replace_original_failure(self):
        f = self.fixture
        f.prepare_fast()
        original = f.r._save
        def save(name, value):
            if name.endswith('-rejection.json'):
                raise OSError('invented_rejection_disk_failure')
            original(name, value)
        f.r._save = save
        with patch.object(fixtures.Ticket, 'take', side_effect=ValueError('invented_post_result_take_failure')):
            result = f.validate()
        self.assertFalse(result.accepted)
        self.assertIsNone(f.r.prepared)
        self.assertIsNone(f.o.current())
        self.assertEqual(f.r.last_failure['phase'], 'take')
        self.assertNotEqual(f.r.last_failure['message'], 'invented_rejection_disk_failure')
        self.assertEqual(f.r.last_failure['rejection_artifact_error'],
            {'type':'OSError','message':'invented_rejection_disk_failure'})

    def test_success_creates_no_rejection_record(self):
        f = self.fixture
        f.prepare_fast()
        self.assertTrue(f.validate().accepted)
        self.assertEqual(list(f.r.output.glob('*-rejection.json')), [])


if __name__ == '__main__':
    unittest.main()
