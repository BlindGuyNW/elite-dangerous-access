"""Validate the installed Win64/data.ovx catalog against local resource filenames."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import stat


BUCKETS = tuple(f"{i:02x}" for i in range(16))
RESOURCE_ID = re.compile(r"[0-9a-f]{40}")
CATALOG_ROW = re.compile(rb"([0-9a-f]{40})[0-9a-f]{128}\r\n")
CATALOG_ROW_SIZE = 170


def _unlinked_stat(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError(f"Linked resource path is unsupported: {path}")
    return info


def _file_identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _check_build(path, expected):
    info = _unlinked_stat(path)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Expected a regular executable file")
    with path.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
        if (digest != expected or _file_identity(info) != _file_identity(os.fstat(stream.fileno()))
                or _file_identity(info) != _file_identity(_unlinked_stat(path))):
            raise ValueError("Executable SHA-256 differs from the expected build or the file changed")
    return _file_identity(info)


def _resources(asset_root):
    if not stat.S_ISDIR(_unlinked_stat(asset_root).st_mode):
        raise ValueError("Win64 must be a regular directory")
    resources = {}
    counts = {}
    for bucket in BUCKETS:
        folder = asset_root / bucket
        if not stat.S_ISDIR(_unlinked_stat(folder).st_mode):
            raise ValueError(f"Unsupported resource directory {bucket}")
        count = 0
        for path in folder.iterdir():
            info = _unlinked_stat(path)
            if not stat.S_ISREG(info.st_mode) or not RESOURCE_ID.fullmatch(path.name):
                raise ValueError(f"Unsupported resource entry in {bucket}")
            if path.name in resources:
                raise ValueError("Duplicate resource filename")
            resources[path.name] = (f"Win64/{bucket}/{path.name}", info.st_size)
            count += 1
        counts[bucket] = count
    return resources, counts


def _catalog(catalog_path, resources):
    identity = _unlinked_stat(catalog_path)
    if not stat.S_ISREG(identity.st_mode):
        raise ValueError("data.ovx must be a regular file")
    digest = sha256()
    entries = []
    previous = ""
    with catalog_path.open("rb") as stream:
        if _file_identity(identity) != _file_identity(os.fstat(stream.fileno())):
            raise ValueError("data.ovx changed before indexing")
        for offset, raw in enumerate(iter(lambda: stream.read(CATALOG_ROW_SIZE), b"")):
            match = CATALOG_ROW.fullmatch(raw)
            if match is None:
                raise ValueError(f"Unsupported data.ovx record at byte {offset * CATALOG_ROW_SIZE}")
            name = match[1].decode("ascii")
            if name <= previous:
                raise ValueError("data.ovx names must be strictly sorted")
            if name not in resources:
                raise ValueError("Catalog filename missing from the installed buckets")
            relative, size = resources[name]
            entries.append((offset * CATALOG_ROW_SIZE, relative, size))
            digest.update(raw)
            previous = name
        if _file_identity(identity) != _file_identity(_unlinked_stat(catalog_path)):
            raise ValueError("data.ovx changed while indexing")
    if not entries or len(entries) != len(resources):
        raise ValueError("Catalog does not account for the installed resource set")
    return entries, digest.hexdigest()


def build_resource_index(executable, expected_sha256, output_dir):
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise ValueError("Expected a lowercase SHA-256")
    path = Path(executable).absolute()
    product = path.parent.resolve(strict=True)
    executable = product / path.name
    output = Path(output_dir).resolve()
    asset_root = product / "Win64"
    if output.is_relative_to(product):
        raise ValueError("Write the index outside the installation")
    if output.exists():
        raise FileExistsError("Use a new output directory")
    identity = _check_build(executable, expected_sha256)
    resources, counts = _resources(asset_root)
    entries, catalog_digest = _catalog(asset_root / "data.ovx", resources)
    if _check_build(executable, expected_sha256) != identity:
        raise ValueError("Executable file identity changed while indexing resources")
    output.mkdir(parents=True, exist_ok=False)
    index = output / "resources.jsonl"
    with index.open("x", encoding="utf-8", newline="\n") as stream:
        for offset, name, size in entries:
            stream.write(json.dumps({"catalog_offset": offset, "relative_path": name, "file_bytes": size},
                                    separators=(",", ":")) + "\n")
    with index.open("rb") as stream:
        index_digest = file_digest(stream, "sha256").hexdigest()
    result = {
        "schema": 1, "source": "installed_file_metadata", "build_id": expected_sha256,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "catalog": "Win64/data.ovx", "catalog_sha256": catalog_digest, "record_bytes": CATALOG_ROW_SIZE,
        "rows": len(entries), "file_bytes": sum(size for _, _, size in entries), "bucket_counts": counts,
        "index_sha256": index_digest, "name_binding": "catalog_column_0_to_exact_disk_filename",
        "catalog_metadata_semantics": None, "resource_content_verified": False, "runtime_semantics": None,
    }
    with (output / "manifest.json").open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("expected_sha256")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(build_resource_index(args.executable, args.expected_sha256, args.output)))


if __name__ == "__main__":
    main()
