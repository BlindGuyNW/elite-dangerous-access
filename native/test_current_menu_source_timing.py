"""Same-reader timing diagnostics with the existing pure projection fixture."""
from itertools import count
import json
import unittest
from unittest.mock import Mock, patch

from native import current_menu_reader as module
from native import test_current_menu_reader as reader_fixture
from native import test_current_menu_reader_projection as fixtures


class SourceTimingTests(unittest.TestCase):
    setUp = fixtures.Tests.setUp
    prepare = fixtures.Tests.prepare
    prepare_fast = fixtures.Tests.prepare_fast
    validate = fixtures.Tests.validate

    def document(self, name):
        return json.loads((self.r.output / name).read_bytes())

    def test_fast_records_separate_gates_and_keeps_original_certificate(self):
        self.prepare_fast()
        host = self.host = Mock()
        pins_before = self.r.pin_calls
        clock = count(1000, 100)
        with patch.object(module, 'perf_counter_ns', side_effect=lambda: next(clock)):
            result = self.validate()
        self.assertTrue(result.accepted)
        self.assertEqual(self.r.pin_calls - pins_before, 4)
        self.assertEqual(host.call_count, 4)
        pair = self.document('fence-000002-pair.json')
        self.assertIs(pair['authority'], False)
        self.assertEqual(pair['completed_ns'], result.current.certificate.completed_ns)
        self.assertEqual(result.current.certificate.expires_ns - pair['completed_ns'], 10_000_000_000)
        self.assertIs(pair['timing']['incomplete'], False)
        times = pair['timing']['elapsed_ns']
        self.assertEqual(set(times), module._FenceTiming._STAGES - {'pair_save'})
        self.assertTrue(all(type(elapsed) is int and elapsed > 0 for elapsed in times.values()))
        self.assertGreaterEqual(times['ticket_take'], times['source_take'] + times['host_take'])
        self.assertGreaterEqual(times['projection_with_request_artifacts'], times['projection_call'])
        self.assertEqual(self.document('fence-000002-result.json'), {'kind': 'fixture', 'product_eligible': False})

    def test_source_mutation_after_result_is_still_rejected_by_fourth_check(self):
        self.prepare_fast()
        program = self.r.fast[0]
        save, verify = self.r._save, self.r._verify_pins
        changed = False
        pin_calls_before = self.r.pin_calls

        def save_and_change(name, value):
            nonlocal changed
            save(name, value)
            if name.endswith('-result.json'):
                changed = True

        def source_check(control):
            result = verify(control)
            return {**result, 'source_sha256': {'fixture': 'f' * 64}} if changed else result

        self.r._save, self.r._verify_pins = save_and_change, source_check
        self.assertFalse(self.validate().accepted)
        self.assertTrue(changed)
        self.assertEqual(self.r.pin_calls - pin_calls_before, 4)
        self.assertIsNone(self.o.current())
        self.assertTrue(program.retired)
        self.assertEqual(list(self.r.output.glob('*-pair.json')), [])
        rejected = self.document('fence-000002-rejection.json')
        self.assertEqual(rejected['failure'], {'phase': 'take', 'type': 'ValueError', 'message': 'take_invalid'})
        timings = rejected['timing']['elapsed_ns']
        self.assertIn('ticket_take', timings)
        self.assertIn('source_take', timings)
        self.assertNotIn('host_take', timings)

    def test_pair_write_error_has_original_rejection_with_its_elapsed_time(self):
        self.prepare_fast()
        save = self.r._save

        def broken(name, value):
            if name.endswith('-pair.json'):
                raise OSError('original_pair_failure')
            save(name, value)

        self.r._save = broken
        self.assertFalse(self.validate().accepted)
        self.assertIsNone(self.o.current())
        rejected = self.document('fence-000002-rejection.json')
        self.assertEqual(rejected['failure'], {'phase': 'pair_artifact', 'type': 'OSError', 'message': 'original_pair_failure'})
        self.assertIn('pair_save', rejected['timing']['elapsed_ns'])

    def test_timer_errors_do_not_change_result_or_gate_count(self):
        self.prepare_fast()
        calls = self.r.pin_calls
        with patch.object(module, 'perf_counter_ns', side_effect=OSError('timer failure')):
            self.assertTrue(self.validate().accepted)
        self.assertEqual(self.r.pin_calls - calls, 4)
        pair = self.document('fence-000002-pair.json')
        self.assertEqual(pair['timing'], {'schema': 1, 'incomplete': True, 'elapsed_ns': {}})

    def test_plain_fence_has_no_new_output(self):
        self.r.prepared_value.scope = 'supported_home'
        self.prepare()
        with patch.object(module, 'perf_counter_ns', side_effect=AssertionError('unused')) as clock:
            self.assertTrue(self.validate().accepted)
        clock.assert_not_called()
        self.assertEqual(list(self.r.output.glob('*-pair.json')), [])


class TimingBoundsTests(unittest.TestCase):
    def test_unknown_and_duplicate_stages_never_expand_record(self):
        timings = module._FenceTiming()
        with patch.object(module, 'perf_counter_ns', side_effect=[2, 8]):
            with timings.span('source_take'):
                pass
            for stage in ['source_take', *[f'untrusted_{i}' for i in range(50)]]:
                with timings.span(stage):
                    pass
            with timings.gate('source', object()):
                pass
        self.assertEqual(timings.to_record(), {'schema': 1, 'incomplete': True, 'elapsed_ns': {'source_take': 6}})

    def test_wrong_type_negative_oversized_and_reversed_clock_stay_diagnostic(self):
        for start, end in [(True, 2), (-1, 1), (1, 1 << 63), (3, 2), (1.5, 3)]:
            with self.subTest(start=start, end=end):
                timings = module._FenceTiming()
                with patch.object(module, 'perf_counter_ns', side_effect=[start, end]):
                    with timings.span('ticket_take'):
                        pass
                self.assertEqual(timings.to_record(), {'schema': 1, 'incomplete': True, 'elapsed_ns': {}})

    def test_secondary_timer_interrupt_does_not_mask_original_error(self):
        timings = module._FenceTiming()
        original = ValueError('original fence failure')
        with patch.object(module, 'perf_counter_ns', side_effect=[0, KeyboardInterrupt()]):
            with self.assertRaises(ValueError) as seen, timings.span('result_save'):
                raise original
        self.assertIs(seen.exception, original)
        self.assertTrue(timings.incomplete)

    def test_keyboard_interrupt_remains_an_interrupt_without_primary_error(self):
        timings = module._FenceTiming()
        with patch.object(module, 'perf_counter_ns', side_effect=KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt), timings.span('source_take'):
                self.fail('interruption did not propagate')


class ColdAndPlainMarkersTests(unittest.TestCase):
    setUp = reader_fixture.ReaderTests.setUp
    prepare = reader_fixture.ReaderTests.prepare
    verify = reader_fixture.ReaderTests.verify

    def test_stages_share_existing_artifacts_and_original_readback(self):
        new_session, probe = self.reader._new_session, self.reader._invented_probe

        def session(*args):
            value = new_session(*args)
            value.end = Mock(return_value={'validated': True})
            return value

        def timed_probe(guarded, **kwargs):
            guarded.end()
            return probe(guarded, **kwargs)

        self.reader._new_session = session
        self.reader._invented_probe = timed_probe
        with patch.object(module, 'monotonic_ns', side_effect=[100, 200, 300, 400]):
            self.prepare()
            result = self.verify()
        self.assertTrue(result.accepted)
        cert = result.current.certificate
        output = self.reader.output
        raw = json.loads((output / 'capture-000001-raw.json').read_bytes())
        self.assertIs(raw['product_eligible'], False)
        self.assertEqual(raw['stage_timing'], {
            'clock': 'worker_monotonic_ns', 'reader_artifact_id': output.name, 'capture_sequence': 1,
            'cold_native_end_return_ns': 100, 'cold_compile_return_ns': 200})
        plain = json.loads((output / 'fence-000001-result.json').read_bytes())
        self.assertEqual(plain['stage_timing'], {
            **raw['stage_timing'], 'prepare_return_ns': 300, 'verify_entry_ns': 400,
            'fence_sequence': 1, 'observation_seq': cert.observation_seq,
            'readback_completed_ns': cert.completed_ns})
        self.assertEqual(plain['stage_timing'], self.reader.last_verify_stage_timing)
        self.assertEqual(cert.expires_ns - cert.completed_ns, 500_000_000)
        self.assertEqual({path.name for path in output.iterdir()}, {
            'capture-000001-requests.jsonl', 'capture-000001-raw.json',
            'fence-000001-requests.jsonl', 'fence-000001-result.json'})
        self.reader.guarded.end()
        self.assertEqual(self.reader.guarded.cold_end_return_ns, 100)

    def test_failed_post_readback_still_retires_lease_and_keeps_rejection_marker(self):
        self.prepare()
        self.assertTrue(self.verify().accepted)
        self.reader.after_pins = lambda n: (_ for _ in ()).throw(ValueError('source')) if n == 6 else None
        self.assertFalse(self.verify().accepted)
        self.assertIsNone(self.observation.current())
        self.assertIsNone(self.reader.last_verify_stage_timing)
        output = self.reader.output
        rejected = json.loads((output / 'fence-000002-rejection.json').read_bytes())
        self.assertEqual(rejected['failure']['phase'], 'pins_after')
        self.assertIn('readback_completed_ns', rejected['stage_timing'])
        self.assertNotIn('validation_return_ns', rejected['stage_timing'])


class FastMarkersTests(unittest.TestCase):
    setUp = fixtures.Tests.setUp
    prepare = fixtures.Tests.prepare
    prepare_fast = fixtures.Tests.prepare_fast
    validate = fixtures.Tests.validate

    def test_clock_failure_stays_diagnostic(self):
        self.prepare_fast()
        with patch.object(module, 'monotonic_ns', side_effect=OSError('timer')):
            result = self.validate()
        self.assertTrue(result.accepted)
        pair = json.loads((self.r.output / 'fence-000002-pair.json').read_bytes())
        timing = pair['stage_timing']
        cert = result.current.certificate
        self.assertIsNone(timing['verify_entry_ns'])
        self.assertEqual(timing['readback_completed_ns'], cert.completed_ns)
        self.assertEqual(timing['observation_seq'], cert.observation_seq)
        self.assertIs(pair['authority'], False)
