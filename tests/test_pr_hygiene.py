"""Offline unit tests for scripts/check_pr_hygiene.py."""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / 'scripts'
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_pr_hygiene  # noqa: E402


def _git(root: Path, *args: str) -> str:
    res = subprocess.run(
        ['git', '-C', str(root), *args],
        text=True,
        capture_output=True,
        encoding='utf-8',
        check=True,
    )
    return res.stdout.strip()


def _init_repo(root: Path, *, with_research: bool = False) -> str:
    _git(root, 'init', '-b', 'main')
    _git(root, 'config', 'user.email', 'test@example.com')
    _git(root, 'config', 'user.name', 'Test User')
    (root / 'src' / 'pkg').mkdir(parents=True)
    (root / 'native').mkdir(parents=True)
    (root / 'README.md').write_text('# EN\n', encoding='utf-8')
    (root / 'README-kr.md').write_text('# KO\n', encoding='utf-8')
    if with_research:
        (root / 'research.py').write_text('# internal marker\n', encoding='utf-8')
    _git(root, 'add', '.')
    _git(root, 'commit', '-m', 'init')
    return _git(root, 'rev-parse', 'HEAD')


class PRHygieneTests(unittest.TestCase):
    def test_clean_paired_docs_and_small_module_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = _init_repo(root)
            (root / 'README.md').write_text('# EN\nUpdated\n', encoding='utf-8')
            (root / 'README-kr.md').write_text('# KO\n업데이트\n', encoding='utf-8')
            (root / 'src' / 'pkg' / 'small.py').write_text('x = 1\n', encoding='utf-8')
            _git(root, 'add', '.')
            _git(root, 'commit', '-m', 'clean')
            head = _git(root, 'rev-parse', 'HEAD')
            self.assertEqual(check_pr_hygiene.check_hygiene(root, base, head), [])

    def test_line_limit_and_legacy_mega_module_ratchet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_repo(root)
            legacy = root / 'native' / 'datastore_bridge.py'
            legacy.write_text('a = 1\n' * 850, encoding='utf-8')
            _git(root, 'add', '.')
            _git(root, 'commit', '-m', 'add legacy')
            base = _git(root, 'rev-parse', 'HEAD')

            # Shrink legacy passes, adding >800 new module fails, growing legacy fails.
            legacy.write_text('a = 1\n' * 845, encoding='utf-8')
            (root / 'src' / 'pkg' / 'too_big.py').write_text('x = 1\n' * 805, encoding='utf-8')
            _git(root, 'add', '.')
            _git(root, 'commit', '-m', 'big new')
            head = _git(root, 'rev-parse', 'HEAD')
            viols = check_pr_hygiene.check_hygiene(root, base, head)
            self.assertTrue(any('[line-limit]' in v and 'too_big.py' in v for v in viols), viols)
            self.assertFalse(any('[line-ratchet]' in v for v in viols), viols)

            # Growing legacy fails ratchet.
            legacy.write_text('a = 1\n' * 852, encoding='utf-8')
            _git(root, 'add', 'native/datastore_bridge.py')
            _git(root, 'commit', '-m', 'grow legacy')
            head2 = _git(root, 'rev-parse', 'HEAD')
            viols2 = check_pr_hygiene.check_hygiene(root, base, head2)
            self.assertTrue(any('[line-ratchet]' in v and 'datastore_bridge.py' in v for v in viols2), viols2)

    def test_bilingual_doc_drift_detected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = _init_repo(root)
            (root / 'README.md').write_text('# EN\nOnly EN changed\n', encoding='utf-8')
            _git(root, 'add', 'README.md')
            _git(root, 'commit', '-m', 'en only')
            head = _git(root, 'rev-parse', 'HEAD')
            viols = check_pr_hygiene.check_hygiene(root, base, head)
            self.assertEqual(len(viols), 1)
            self.assertIn('[bilingual-docs]', viols[0])
            self.assertIn('README-kr.md', viols[0])

    def test_forbidden_patterns_and_public_private_re_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = _init_repo(root, with_research=False)
            (root / 'src' / 'pkg' / 'bad.py').write_text(
                'import pytesseract\n'
                'from native import re_radar_recipes\n'
                'p = r"C:\\Users\\alice\\notes.txt"\n'
                'ok = r"C:\\Users\\<user>\\notes.txt"\n',
                encoding='utf-8',
            )
            (root / 'native' / 'bad.cpp').write_text('WriteProcessMemory(0, 0, 0, 0, 0);\n', encoding='utf-8')
            _git(root, 'add', '.')
            _git(root, 'commit', '-m', 'bad')
            head = _git(root, 'rev-parse', 'HEAD')

            pub_viols = check_pr_hygiene.check_hygiene(root, base, head, is_public=True)
            joined = '\n'.join(pub_viols)
            self.assertIn('[no-ocr-violation]', joined)
            self.assertIn('[public-export-safety]', joined)
            self.assertIn('[personal-path]', joined)
            self.assertIn('[read-only-violation]', joined)
            self.assertNotIn('<user>', joined)

            int_viols = check_pr_hygiene.check_hygiene(root, base, head, is_public=False)
            self.assertFalse(any('[public-export-safety]' in v for v in int_viols))


if __name__ == '__main__':
    unittest.main()
