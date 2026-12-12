import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from native.static_resource_index import BUCKETS, build_resource_index


class ResourceIndexTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.product = self.root / "product"
        self.exe = self.product / "game.exe"
        self.assets = self.product / "Win64"
        for bucket in BUCKETS:
            (self.assets / bucket).mkdir(parents=True)
        self.exe.write_bytes(b"example build")
        self.build = hashlib.sha256(self.exe.read_bytes()).hexdigest()
        self.first, self.second = "0" * 40, "1" * 40
        (self.assets / "0a" / self.first).write_bytes(b"first")
        (self.assets / "09" / self.second).write_bytes(b"second")
        self.catalog = self.assets / "data.ovx"
        self.output = self.root / "result"

    def rows(self, *names):
        self.catalog.write_bytes(b"".join(name.encode("ascii") + b"a" * 128 + b"\r\n" for name in names))

    def test_exact_join_uses_discovered_bucket_and_catalog_order(self):
        self.rows(self.first, self.second)
        result = build_resource_index(self.exe, self.build, self.output)
        self.assertEqual(result["rows"], 2)
        self.assertEqual(result["file_bytes"], 11)
        self.assertIsNone(result["catalog_metadata_semantics"])
        index = self.output / "resources.jsonl"
        rows = [json.loads(line) for line in index.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(rows, [{"catalog_offset": 0, "relative_path": "Win64/0a/" + self.first, "file_bytes": 5},
                                {"catalog_offset": 170, "relative_path": "Win64/09/" + self.second, "file_bytes": 6}])
        self.assertEqual(result["index_sha256"], hashlib.sha256(index.read_bytes()).hexdigest())
        with self.assertRaises(FileExistsError):
            build_resource_index(self.exe, self.build, self.output)

    def test_rejects_bad_or_incomplete_catalog_and_wrong_build(self):
        for names in ((self.second, self.first), (self.first, self.first), (self.first,), (self.first, "2" * 40)):
            with self.subTest(names=names), self.assertRaises(ValueError):
                self.rows(*names)
                build_resource_index(self.exe, self.build, self.output)
            self.assertFalse(self.output.exists())
        self.rows(self.first, self.second)
        with self.assertRaisesRegex(ValueError, "differs"):
            build_resource_index(self.exe, "0" * 64, self.output)
        with self.assertRaisesRegex(ValueError, "outside"):
            build_resource_index(self.exe, self.build, self.product / "output")

    def test_rejects_truncated_record(self):
        self.rows(self.first, self.second)
        self.catalog.write_bytes(self.catalog.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, "byte 170"):
            build_resource_index(self.exe, self.build, self.output)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
