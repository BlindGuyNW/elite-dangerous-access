"""Source parse reuse preserves current files, paths, pins and cancellation."""
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from native import registered_ui_acquisition as candidate
from native.test_registered_ui_acquisition import control

SEEDS = ('native/registered_ui_acquisition.py', 'native/registered_ui_probe.py',
         'native/module_watch.py', 'src/elite_access/menu_acquisition.py')


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for seed in SEEDS:
            self.write(seed, '# source\n')
        with candidate._IMPORT_PARSE_LOCK:
            candidate._IMPORT_PARSE_CACHE.clear()
            candidate._IMPORT_PARSE_BYTES = 0

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf8')
        return path

    def closure(self, **options):
        return candidate.required_source_paths(self.root, **options)

    def test_parse_reuse_still_resolves_new_and_removed_optional_files(self):
        self.write(SEEDS[1], 'if False:\n    from . import appeared\n')
        self.assertNotIn('native/appeared.py', self.closure())
        extra = self.write('native/appeared.py', '# source\n')
        with patch.object(candidate.ast, 'parse', side_effect=AssertionError('unnecessary parse')):
            self.assertIn('native/appeared.py', self.closure())
            extra.unlink()
            self.assertNotIn('native/appeared.py', self.closure())

    def test_same_size_and_timestamp_source_change_recomputes_closure(self):
        source = self.write(SEEDS[1], 'from . import alpha\n')
        self.write('native/alpha.py', '# source\n')
        self.write('native/omega.py', '# source\n')
        before = source.stat()
        self.assertIn('native/alpha.py', self.closure())
        source.write_text('from . import omega\n', encoding='utf8')
        os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
        after = self.closure()
        self.assertIn('native/omega.py', after)
        self.assertNotIn('native/alpha.py', after)

    def test_current_malformed_source_cannot_reuse_prior_parse(self):
        source = self.write(SEEDS[1], 'import native\n')
        self.closure()
        source.write_bytes(b'import (     \n')
        with self.assertRaises(SyntaxError):
            self.closure()
        source.write_bytes(b'\xff')
        with self.assertRaises(UnicodeDecodeError):
            self.closure()

    def test_same_relative_import_bytes_keep_package_identity(self):
        self.write(SEEDS[1], 'from native.one import a\nfrom native.two import a\n')
        for name in ('one', 'two'):
            self.write(f'native/{name}/a.py', 'from . import dependency\n')
            self.write(f'native/{name}/dependency.py', '# source\n')
        paths = self.closure()
        self.assertIn('native/one/dependency.py', paths)
        self.assertIn('native/two/dependency.py', paths)

    def test_warm_cache_still_checks_cancellation_and_pinned_content(self):
        paths = self.closure()
        binary = self.root / candidate.COLLECTOR_RELATIVE
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b'fixture-only')
        pins = candidate.ReadOnlyPins('a' * 64, sha256(binary.read_bytes()).hexdigest(),
            {p: sha256((self.root / p).read_bytes()).hexdigest() for p in paths})
        backend = candidate.RegisteredUiAcquisitionBackend(self.root, pins)
        self.assertTrue(backend._verify_pins(control()))
        with self.assertRaisesRegex(RuntimeError, 'cancel'):
            self.closure(check=lambda: (_ for _ in ()).throw(RuntimeError('cancel')))
        self.write(SEEDS[2], '# changed, same imports\n')
        with self.assertRaisesRegex(candidate.AcquisitionNotReady, 'source_pin_mismatch'):
            backend._verify_pins(control())

    def test_parse_cache_bound_does_not_change_returned_names(self):
        expected = ('native.dep',)
        with patch.object(candidate, '_IMPORT_PARSE_MAX_BYTES', 4096), \
             patch.object(candidate, '_IMPORT_PARSE_MAX_ENTRIES', 3):
            for index in range(12):
                raw = f'import native.dep\n# {index}'.encode()
                self.assertEqual(candidate._source_import_names(raw, 'native', lambda: None), expected)
                self.assertLessEqual(candidate._IMPORT_PARSE_BYTES, 4096)
                self.assertLessEqual(len(candidate._IMPORT_PARSE_CACHE), 3)
            oversized = b'import native.dep\n#' + b'x' * 4096
            self.assertEqual(candidate._source_import_names(oversized, 'native', lambda: None), expected)
            self.assertNotIn(('native', oversized), candidate._IMPORT_PARSE_CACHE)
