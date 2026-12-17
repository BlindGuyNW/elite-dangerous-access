"""The first spoken line after start must be player language with the help key."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'tests'), str(ROOT)]

import test_product_runtime as fixtures
from elite_access.i18n import use_language


class StartupNoticeTests(unittest.TestCase):
    def test_start_cycle_speaks_plain_ready_line_with_help_key(self):
        for lang, expected in (('en', 'Elite Dangerous Access is on'), ('ko', 'Elite Dangerous Access가 켜졌습니다')):
            with self.subTest(lang=lang):
                case = fixtures.ProductWorkerTests(methodName='runTest')
                case.setUp()
                self.addCleanup(case.doCleanups)
                # The shared fixture pins Korean; switch after it is built.
                self.enterContext(use_language(lang))
                worker = case.worker
                notices = []
                with patch.object(worker, 'notice', side_effect=lambda text, **_kw: notices.append(text)):
                    self.assertTrue(worker.start_cycle())
                self.addCleanup(worker.pause)
                self.assertEqual(len(notices), 1, notices)
                self.assertIn(expected, notices[0])
                self.assertIn('Ctrl+Alt+F9', notices[0])
                self.assertNotIn('Scaleform', notices[0])


if __name__ == '__main__':
    unittest.main(verbosity=2)
