"""Independent path changes and simultaneous source parser eviction."""
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
import os
import unittest

from native import registered_ui_acquisition as m

class Independent(unittest.TestCase):
 def setup_project(self,root):
  for file in ('native/registered_ui_acquisition.py','native/registered_ui_probe.py','native/module_watch.py','src/elite_access/menu_acquisition.py'):
   p=root/file;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('',encoding='utf8')
 def test_equal_mtime_edit_creation_and_deletion_recomputed(self):
  with TemporaryDirectory() as d:
   root=Path(d);self.setup_project(root);p=root/'native/registered_ui_probe.py'
   p.write_text('import native.a\n'); stat=p.stat();a=root/'native/a.py';a.write_text('')
   self.assertIn('native/a.py',m.required_source_paths(root))
   p.write_text('import native.b\n');os.utime(p,ns=(stat.st_atime_ns,stat.st_mtime_ns));b=root/'native/b.py';b.write_text('')
   paths=m.required_source_paths(root);self.assertIn('native/b.py',paths);self.assertNotIn('native/a.py',paths)
   b.unlink();self.assertNotIn('native/b.py',m.required_source_paths(root));b.write_text('');self.assertIn('native/b.py',m.required_source_paths(root))
 def test_relative_package_affects_same_source_bytes(self):
  raw=b'from . import child\n';a=m._source_import_names(raw,'native.a',lambda:None);b=m._source_import_names(raw,'native.b',lambda:None)
  self.assertIn('native.a.child',a);self.assertIn('native.b.child',b);self.assertNotEqual(a,b)
 def test_parse_failure_and_hit_cancel_do_not_grant_result(self):
  with self.assertRaises(SyntaxError):m._source_import_names(b'def (', 'native',lambda:None)
  raw=b'import native.ok\n';m._source_import_names(raw,'native',lambda:None)
  def stop():raise RuntimeError('stop')
  with self.assertRaisesRegex(RuntimeError,'stop'):m._source_import_names(raw,'native',stop)
 def test_concurrent_eviction_and_accounting(self):
  def go(i): return m._source_import_names(('import native.t%d\n'%i).encode(),'native',lambda:None)
  with ThreadPoolExecutor(max_workers=12) as pool: rows=list(pool.map(go,range(450)))
  self.assertEqual(len(rows),450)
  with m._IMPORT_PARSE_LOCK:
   self.assertLessEqual(len(m._IMPORT_PARSE_CACHE),128);self.assertLessEqual(m._IMPORT_PARSE_BYTES,8*1024*1024)
   self.assertEqual(m._IMPORT_PARSE_BYTES,sum(v[1] for v in m._IMPORT_PARSE_CACHE.values()))
