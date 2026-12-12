"""Standalone diagnostics reject mixed authority before opening a session."""
from contextlib import redirect_stderr
from io import StringIO
import unittest
from unittest.mock import patch
from native import registered_ui_probe as probe


class DiagnosticExclusionTests(unittest.TestCase):
    def test_training_never_combines_with_other_standalone_scopes(self):
        for name in ('world_activity', 'button_dispatch', 'dialog_text'):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'options_invalid'):
                probe.probe_registered_ui(None, game={}, session_id='unused', details=True,
                    focus_input_scope=True, training_list_impl=True, **{name: True})

    def test_cli_rejects_combinations_before_current_coordinator_access(self):
        for flag in ('--world-activity', '--button-dispatch', '--dialog-text'):
            with self.subTest(flag=flag), patch.object(probe, 'require_current_state') as current:
                with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    probe.main(['--state', 'unused.json', '--collector', 'unused.exe',
                                '--output', 'unused', '--training-list-impl', flag])
                current.assert_not_called()


if __name__ == '__main__':
    unittest.main()
