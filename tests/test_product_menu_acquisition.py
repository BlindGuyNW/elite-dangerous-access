"""The product's fixed manifest cannot be supplied by observations or a CLI."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from elite_access.menu_acquisition import AcquisitionNotReady, BackendCapture
from elite_access.product_menu_acquisition import create_menu_acquisition, _DiagnosticReasonBackend


class ProductMenuManifestTests(unittest.TestCase):
    def setUp(self):
        no_process = patch('subprocess.Popen', side_effect=AssertionError('process_forbidden'))
        no_process.start(); self.addCleanup(no_process.stop)

    def test_missing_or_malformed_manifest_creates_no_backend(self):
        from native import registered_ui_acquisition
        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(registered_ui_acquisition, 'RegisteredUiAcquisitionBackend') as backend:
            root = Path(temporary)
            acquisition = create_menu_acquisition(root)
            with self.assertRaises(AcquisitionNotReady):
                acquisition.factory()
            folder = root / 'config'; folder.mkdir()
            for value in ({'sources': {}}, {'schema': True}, [], None):
                (folder / 'menu-acquisition-pins.json').write_text(json.dumps(value), encoding='utf-8')
                with self.subTest(value=value), self.assertRaises(AcquisitionNotReady):
                    acquisition.factory()
            backend.assert_not_called()

    def test_fixed_manifest_supplies_exact_pins_without_generating_them(self):
        from native import registered_ui_acquisition
        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(registered_ui_acquisition, 'RegisteredUiAcquisitionBackend') as backend:
            root = Path(temporary); folder = root / 'config'; folder.mkdir()
            path = folder / 'menu-acquisition-pins.json'
            document = {'schema': 1, 'scope': 'read_only_menu_diagnostics', 'build_id': 'a' * 64,
                        'collector_sha256': 'b' * 64, 'sources': {'native/fixture.py': 'c' * 64}}
            path.write_text(json.dumps(document), encoding='utf-8'); before = path.read_bytes()
            acquisition = create_menu_acquisition(root)
            self.assertIs(acquisition.factory().backend, backend.return_value)
            self.assertEqual(backend.call_args.args[0], root.resolve())
            pins = backend.call_args.args[1]
            self.assertEqual(dict(pins.sources), document['sources'])
            self.assertEqual(pins.collector_sha256, 'b' * 64)
            self.assertEqual(path.read_bytes(), before)

    def result(self, message=None, *, error_type='ValueError', outcome='invalidated', **raw_changes):
        raw = {'kind': 'addressless_registered_ui_research', 'product_eligible': False,
               'complete': False, 'state': 'invalidated',
               'error': {'type': error_type, 'message': message}}
        raw.update(raw_changes)
        return BackendCapture(outcome, {'raw_result': raw}, pins_verified=True)

    def test_known_error_codes_preserve_original_result_and_same_cleanup_owner(self):
        cases = [
            ('UISchedulerDiscoveryError', 'ui_scheduler_discovery_group_count_outside_supported_bounds', 'registry_group_count_unverified'),
            ('ValueError', 'focus_current_binding_missing_or_ambiguous:bubbleInputThroughFocusChain', 'focus_binding_unverified'),
            ('NativeReadError', 'memory_mapping_changed', 'native_mapping_changed'),
        ]
        for error_type, message, code in cases:
            with self.subTest(code=code):
                original = self.result(message, error_type=error_type)
                backend = Mock(capture=Mock(return_value=original), close=Mock(return_value=object()))
                wrapper = _DiagnosticReasonBackend(backend)
                context, control = object(), object()
                result = wrapper.capture(context, control)
                backend.capture.assert_called_once_with(context, control)
                self.assertEqual(result.checked_copy().reason_code, code)
                self.assertEqual(result.outcome, original.outcome)
                self.assertEqual(result.diagnostics, original.diagnostics)
                self.assertIsNone(original.reason_code)
                self.assertEqual(result.local_fields, ())
                self.assertIs(wrapper.close(), backend.close.return_value)
                backend.close.assert_called_once_with()

    def test_unknown_or_malformed_nested_errors_never_become_status_text(self):
        examples = [
            self.result('private arbitrary message 0x1234'),
            self.result('focus_current_binding_missing_or_ambiguous:untrusted name'),
            self.result('memory_mapping_changed', error_type='unrecognized_type'),
            self.result('memory_mapping_changed', error_type='NativeReadError', complete=True),
            self.result(error=[]), self.result(error={'type': [], 'message': {}}),
            BackendCapture('invalidated', {'raw_result': []}, pins_verified=True),
            BackendCapture('invalidated', {'raw_result': None}, pins_verified=True),
        ]
        for original in examples:
            with self.subTest(original=original):
                result = _DiagnosticReasonBackend(Mock(capture=Mock(return_value=original))).capture(None, None)
                self.assertEqual(result.reason_code, 'capture_invalidated')
                self.assertEqual(result.diagnostics, original.diagnostics)

    def test_unsupported_and_success_reasons_cannot_promote_diagnostics(self):
        empty = self.result(outcome='unsupported', complete=True,
                            state='no_registered_target_root', candidates=[])
        generic = BackendCapture('unsupported', {}, pins_verified=True)
        success = BackendCapture('captured', {'product_eligible': False},
                                 local_fields=('fixture/local',), pins_verified=True)
        for original, code in [(empty, 'registered_target_root_absent'),
                               (generic, 'capture_unsupported'), (success, None)]:
            result = _DiagnosticReasonBackend(Mock(capture=Mock(return_value=original))).capture(None, None)
            self.assertEqual(result.reason_code, code)
            self.assertEqual(result.outcome, original.outcome)
            self.assertEqual(result.local_fields, original.local_fields)
            self.assertEqual(result.diagnostics, original.diagnostics)

    def test_capture_and_close_exceptions_are_not_swallowed_by_reason_adapter(self):
        capture_error, close_error = ValueError('capture'), OSError('close')
        backend = Mock(capture=Mock(side_effect=capture_error), close=Mock(side_effect=close_error))
        wrapper = _DiagnosticReasonBackend(backend)
        with self.assertRaises(ValueError) as raised:
            wrapper.capture(None, None)
        self.assertIs(raised.exception, capture_error)
        with self.assertRaises(OSError) as raised:
            wrapper.close()
        self.assertIs(raised.exception, close_error)


if __name__ == '__main__':
    unittest.main()
