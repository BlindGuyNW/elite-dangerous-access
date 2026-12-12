import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from elite_access import captures
from elite_access.protocol import utc_now


class CaptureArgumentsTests(unittest.TestCase):
    def test_arguments_are_bounded_and_cannot_add_shell_or_identity_options(self):
        request = {'mode': 'object', 'questions': ['소유 필드가 같은가'], 'object_address': '0x1000',
                   'vtable_rva': '0x2000', 'fields': [{'offset': 8, 'size': 16}], 'samples': 2, 'interval_ms': 20}
        arguments, timeout = captures.capture_arguments(request)
        self.assertIn('8:16', arguments)
        self.assertEqual(timeout, 15.02)
        for changes in ({'command': 'anything'}, {'pid': 20}, {'fields': [{'offset': 1048575, 'size': 2}]},
                        {'samples': 101}, {'samples': True}, {'samples': 100, 'interval_ms': 5000}):
            with self.assertRaises(ValueError):
                captures.capture_arguments({**request, **changes})

    def test_scan_budget_and_request_shape_are_explicit(self):
        base = {'mode': 'scan', 'questions': ['vtable 후보'], 'vtables': [256]}
        for value in (None, [], {'mode': []}, {**base, 'time_ms': 60001}, {**base, 'samples': 2},
                      {**base, 'start': 100, 'end': 100}, {**base, 'budget_bytes': 16 * 1024**3 + 1}):
            with self.assertRaises(ValueError):
                captures.capture_arguments(value)


class NativeJobsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        self.binary = self.project / 'native/build/elite-native-collector.exe'
        self.binary.parent.mkdir(parents=True)
        self.binary.write_bytes(b'fixture collector; never executed')
        self.game = {'pid': 42, 'creation': 100, 'path': str(self.project / 'game.exe')}
        self.build = 'a' * 64
        self.session = self.project / 'session-fixture'
        self.child_identity = {'pid': 888, 'creation': 200, 'path': str(self.binary)}
        self.worker_identity = {'pid': 999, 'creation': 50, 'path': str(self.project / 'python.exe')}
        self.jobs = captures.NativeJobs(self.project, self.session, self.game, self.build)
        self.raw = b''
        self.code = 0
        self.children = []
        owner = self

        class FakeChild:
            pid = 888

            def __init__(self):
                self.returncode = owner.code
                self.terminated = False

            def poll(self):
                return self.returncode

            def terminate(self):
                self.terminated = True
                self.returncode = -15

            def wait(self, timeout):
                return self.returncode

        def spawn(command, **kwargs):
            self.command = command
            kwargs['stdout'].write(self.raw)
            child = FakeChild()
            self.children.append(child)
            return child

        self.patches = [patch.object(captures.subprocess, 'Popen', side_effect=spawn),
                        patch.object(captures, 'same_process', return_value=True),
                        patch.object(captures, 'process_identity', side_effect=lambda pid: self.child_identity if pid == 888 else self.worker_identity)]
        for item in self.patches:
            item.start()
        self.addCleanup(lambda: [item.stop() for item in reversed(self.patches)])

    def identity(self):
        return self.item('native_identity', {'pid': 42, 'creation_filetime': '100', 'image_path': self.game['path'],
                                             'image_sha256': self.build, 'runtime_semantics': None})

    def item(self, kind, payload):
        return {'schema': 1, 'source': 'native', 'kind': kind, 'observed_at': utc_now(), 'payload': payload}

    def run_capture(self, items, *, newline=True):
        self.raw = ('\n'.join(json.dumps(item, ensure_ascii=False) for item in items) + ('\n' if newline else '')).encode('utf-8')
        self.metadata = self.jobs.start({'mode': 'identity', 'questions': ['current process identity']})
        return self.jobs.poll()

    def test_identity_and_sample_preserve_research_provenance(self):
        sample = self.item('native_sample', {'pid': 42, 'creation_filetime': '100', 'build_id': self.build, 'bytes_hex': '00'})
        records, errors = self.run_capture([self.identity(), sample])
        self.assertEqual(errors, [])
        self.assertEqual(len(records), 2)
        for item in records:
            self.assertFalse(item['payload']['product_source'])
            self.assertEqual(item['payload']['capture_job_id'], self.metadata['job_id'])
        self.assertIn('--expected-creation', self.command)
        self.assertEqual(self.metadata['collector_process'], self.child_identity)

    def test_bad_shapes_timestamps_nan_and_extra_fields_are_job_diagnostics(self):
        base = self.identity()
        for malformed in (None, [], {**base, 'schema': True}, {**base, 'observed_at': 'no time'},
                          {key: value for key, value in base.items() if key != 'observed_at'},
                          {**base, 'trusted': True}, {**base, 'payload': {'value': float('nan')}}):
            with self.subTest(malformed=malformed):
                records, errors = self.run_capture([malformed])
                self.assertEqual(records, [])
                self.assertTrue(errors)

    def test_each_observation_is_checked_against_its_game(self):
        records, errors = self.run_capture([self.identity(), self.item('native_sample', {'pid': 77, 'build_id': self.build})])
        self.assertEqual(records, [])
        self.assertTrue(errors)

    def test_path_mismatch_or_missing_identity_cannot_succeed(self):
        wrong = self.identity()
        wrong['payload']['image_path'] = str(self.project / 'different.exe')
        for items in ([wrong], [], [self.item('native_metrics', {})]):
            records, errors = self.run_capture(items)
            self.assertEqual(records, [])
            self.assertTrue(errors)

    def test_truncated_record_cannot_become_evidence(self):
        records, errors = self.run_capture([self.identity()], newline=False)
        self.assertEqual(records, [])
        self.assertTrue(errors)

    def test_native_error_and_metrics_before_identity_are_preserved_as_failed_job(self):
        self.code = 2
        records, errors = self.run_capture([self.item('native_error', {'reason': 'image_sha256_mismatch'}), self.item('native_metrics', {})])
        self.assertEqual([item['kind'] for item in records], ['native_error', 'native_metrics'])
        self.assertTrue(errors)

    def test_timeout_terminates_only_the_owned_child(self):
        self.code = None
        self.raw = (json.dumps(self.identity()) + '\n').encode()
        self.jobs.start({'mode': 'identity', 'questions': ['identity']})
        self.jobs.active['deadline'] = 0
        records, errors = self.jobs.poll()
        self.assertTrue(self.children[0].terminated)
        self.assertTrue(any(item['error'] == 'collector_timeout' for item in errors))

    def test_lost_child_identity_refuses_termination(self):
        self.code = None
        self.jobs.start({'mode': 'identity', 'questions': ['identity']})
        with patch.object(captures, 'same_process', return_value=False):
            with self.assertRaisesRegex(RuntimeError, '소유'):
                self.jobs.close()
        self.assertFalse(self.children[0].terminated)

    def test_collector_replacement_invalidates_all_observations(self):
        self.raw = (json.dumps(self.identity()) + '\n').encode()
        self.jobs.start({'mode': 'identity', 'questions': ['identity']})
        self.binary.write_bytes(b'replaced fixture collector')
        records, errors = self.jobs.poll()
        self.assertEqual(records, [])
        self.assertTrue(errors)

    def test_concurrent_capture_does_not_spawn_a_second_child(self):
        self.code = None
        request = {'mode': 'identity', 'questions': ['identity']}
        self.jobs.start(request)
        with self.assertRaises(RuntimeError):
            self.jobs.start(request)
        self.assertEqual(len(self.children), 1)


if __name__ == '__main__':
    unittest.main()
