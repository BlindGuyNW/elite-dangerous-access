"""Unit tests for read-only cockpit Scaleform panel probe helpers."""
from __future__ import annotations

import unittest

from native.cockpit_panel_probe import extract_cockpit_focus_summary


class CockpitPanelProbeTests(unittest.TestCase):
    def test_extracts_completed_cockpit_focus_summaries_and_rejects_incomplete(self):
        self.assertEqual(extract_cockpit_focus_summary({'complete': False, 'cockpit_roots': []}), [])
        report = {
            'complete': True,
            'cockpit_roots': [
                {
                    'root_class': 'Elite4CockpitServicesPanelApp',
                    'focused_control': {'class': {'qualified_name': 'components::NavListRow'}},
                    'focused_texts': ['  Mawson Dock ', '', '1.25 Ls'],
                },
                {
                    'root_class': 'ChatWindowApp',
                    'focused_control': None,
                    'focused_texts': [],
                },
            ],
        }
        summary = extract_cockpit_focus_summary(report)
        self.assertEqual(len(summary), 2)
        self.assertEqual(summary[0], {
            'root_class': 'Elite4CockpitServicesPanelApp',
            'focus_class': 'components::NavListRow',
            'texts': ['  Mawson Dock ', '1.25 Ls'],
            'has_focus': True,
        })
        self.assertFalse(summary[1]['has_focus'])


if __name__ == '__main__':
    unittest.main()
