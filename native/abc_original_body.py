"""Current-build original ABC bytes, using a caller-owned read callback only.

The serialized body table is populated by 0x00425880 and consumed before lazy
wordcode translation by 0x003934f0. No VM operation, process access or input is
performed here. A caller must validate its method-to-file ownership, recheck
all dependencies without a cache, and complete the native packet.
"""
from __future__ import annotations

import hashlib
import math
import struct
import time
from typing import Callable

from native.as3_catalog import BUILD_ID, USER_LIMIT

VT_FILE, VT_ABC = 0x04ea00f8, 0x04ea1fd8
MAX_BODY_TABLE_ENTRIES = 8192
Reader = Callable[[int, int, int, int, int], bytes]


class OriginalABCError(ValueError):
    pass


def pointer(value, name, alignment=8):
    if type(value) is not int or not 0 < value < USER_LIMIT or value % alignment:
        raise OriginalABCError("invalid_" + name)
    return value


def u30(data: bytes, offset: int = 0) -> tuple[int, int]:
    """Decode one bounded canonical u30, failing on truncated/overlong input."""
    if not isinstance(data, bytes) or type(offset) is not int or offset < 0:
        raise OriginalABCError("invalid_u30_input")
    start, value = offset, 0
    for index in range(5):
        if offset >= len(data):
            raise OriginalABCError("truncated_u30")
        byte = data[offset]
        offset += 1
        if index == 4 and byte & 0xfc:
            raise OriginalABCError("u30_overflow")
        value |= (byte & 0x7f) << (7 * index)
        if not byte & 0x80:
            if offset - start > 1 and byte == 0:
                raise OriginalABCError("noncanonical_u30")
            return value, offset
    raise OriginalABCError("u30_overflow")


class OriginalABC:
    """A bounded current file view; it is not a lifetime or VM capability."""

    def __init__(self, read: Reader, *, build_id: str, module_base: int,
                 abc_file: int, file_owner_slot: int, max_reads=512,
                 max_seconds=3.0):
        if build_id != BUILD_ID:
            raise OriginalABCError("unsupported_build")
        if not callable(read):
            raise OriginalABCError("reader_not_callable")
        pointer(module_base, "module_base", 0x10000)
        pointer(abc_file, "abc_file")
        pointer(file_owner_slot, "file_owner_slot")
        if type(max_reads) is not int or not 1 <= max_reads <= 3000:
            raise OriginalABCError("invalid_read_limit")
        if (type(max_seconds) not in (int, float) or not math.isfinite(max_seconds)
                or not 0 < max_seconds <= 3.0):
            raise OriginalABCError("invalid_time_limit")
        self.reader, self.base = read, module_base
        self.file, self.file_slot = abc_file, file_owner_slot
        self.limit, self.seconds = max_reads, max_seconds
        self.started, self.read_count = time.monotonic(), 0
        self.requests, self.observed = {}, {}
        self.typed(self.file, self.file_slot, 0x148, VT_FILE, "file")
        self.abc = self.q(self.file + 0xa0, self.file_slot, self.file, 0x148)
        pointer(self.abc, "abc")
        self.typed(self.abc, self.file + 0xa0, 0x188, VT_ABC, "abc")
        version = self.read(self.abc + 0x20, 4, self.file + 0xa0, self.abc, 0x188)
        if struct.unpack("<HH", version) != (16, 46):
            raise OriginalABCError("abc_version_mismatch")
        self.source = self.q(self.abc + 0x180, self.file + 0xa0, self.abc, 0x188)
        pointer(self.source, "serialized_source")
        self.source_length = struct.unpack("<I", self.read(
            self.source + 0x18, 4, self.abc + 0x180, self.source, 0x28))[0]
        if not 4 <= self.source_length <= 16 * 1024 * 1024:
            raise OriginalABCError("serialized_source_length_invalid")
        self.source_start = self.source + 0x28
        self.source_end = self.source_start + self.source_length
        if self.source_end >= USER_LIMIT:
            raise OriginalABCError("serialized_source_overflow")
        # The loader copies [source+0x18] to A+0x10 and passes source+0x28 to
        # the parser (0x003b8d26..84). This second length prevents a guessed
        # allocation range from being treated as a serialization boundary.
        if struct.unpack("<I", self.read(self.abc + 0x10, 4,
                self.file + 0xa0, self.abc, 0x188))[0] != self.source_length:
            raise OriginalABCError("serialized_source_length_backlink_mismatch")
        if self.read(self.source_start, 4, self.abc + 0x180, self.source,
                     0x2c) != version:
            raise OriginalABCError("serialized_source_version_mismatch")

    def elapsed(self):
        elapsed = time.monotonic() - self.started
        if elapsed < 0 or elapsed >= self.seconds:
            raise OriginalABCError("time_limit_exceeded")
        return elapsed

    def read(self, address, size, slot, owner, span):
        self.elapsed()
        pointer(address, "read_address", 1)
        pointer(slot, "owner_slot")
        pointer(owner, "owner", 1)
        if (type(size) is not int or not 1 <= size <= 4096 or
                type(span) is not int or not 1 <= span <= 1048576 or
                not owner <= address < address + size <= owner + span < USER_LIMIT
                or slot + 8 >= USER_LIMIT):
            raise OriginalABCError("read_range_invalid")
        if self.read_count >= self.limit:
            raise OriginalABCError("read_limit_exceeded")
        self.read_count += 1
        raw = self.reader(address, size, slot, owner, span)
        self.elapsed()
        if not isinstance(raw, bytes) or len(raw) != size:
            raise OriginalABCError("short_or_nonbytes_read")
        for index, byte in enumerate(raw):
            if self.observed.setdefault(address + index, byte) != byte:
                raise OriginalABCError("observed_bytes_changed")
        self.requests.setdefault((address, size, slot, owner, span), raw)
        return raw

    def q(self, address, slot, owner, span):
        return struct.unpack("<Q", self.read(address, 8, slot, owner, span))[0]

    def typed(self, address, slot, span, vtable, name):
        if self.q(address, slot, address, span) != self.base + vtable:
            raise OriginalABCError(name + "_vtable_mismatch")

    def array(self, offset, *, owner=None, owner_slot=None, span=0x188,
              minimum=1, maximum=8192):
        owner = self.abc if owner is None else owner
        owner_slot = self.file + 0xa0 if owner_slot is None else owner_slot
        data, count, capacity = struct.unpack("<3Q", self.read(
            owner + offset, 24, owner_slot, owner, span))
        pointer(data, "array")
        if not minimum <= count <= capacity <= maximum:
            raise OriginalABCError("array_bounds_invalid")
        return data, count, capacity

    def serialized(self, record, slot, offset, size):
        pointer(record, "serialized_record", 1)
        if not self.source_start <= record <= record + offset < record + offset + size <= self.source_end:
            raise OriginalABCError("record_outside_original_source")
        return self.read(record + offset, size, slot, record, offset + size)

    def record_u30(self, record, slot, offset):
        # Read just enough for a varint. Source ownership is checked by every
        # callback; bytes at neighbouring serialized records are not guessed.
        raw = bytearray()
        for _ in range(5):
            raw += self.serialized(record, slot, offset + len(raw), 1)
            if not raw[-1] & 0x80:
                value, end = u30(bytes(raw))
                return value, offset + end
        raise OriginalABCError("u30_overflow")

    def method(self, method_id: int, *, max_code_bytes=1024) -> dict:
        if type(method_id) is not int or not 0 <= method_id < 8192:
            raise OriginalABCError("invalid_method_id")
        if type(max_code_bytes) is not int or not 1 <= max_code_bytes <= 4096:
            raise OriginalABCError("invalid_code_limit")
        mapping, mapping_count = struct.unpack("<2Q", self.read(
            self.abc + 0xa8, 16, self.file + 0xa0, self.abc, 0x188))
        pointer(mapping, "method_map")
        if not method_id < mapping_count <= 8192:
            raise OriginalABCError("method_id_out_of_range")
        body_index = struct.unpack("<I", self.read(mapping + 4 * method_id, 4,
            self.abc + 0xa8, mapping, 4 * mapping_count))[0]
        # The Options ABC has 4,748 bodies. Cardinality is independently
        # bounded; only the requested pointer and its 80-byte runtime body
        # are read. Code size, per-read bytes, request/time budgets are unchanged.
        table, count, capacity = self.array(0x90, maximum=MAX_BODY_TABLE_ENTRIES)
        if body_index >= count:
            raise OriginalABCError("method_body_index_out_of_range")
        slot = table + 8 * body_index
        record = self.q(slot, self.abc + 0x90, table, 8 * count)
        pointer(record, "original_body", 1)
        offset, header = 0, {}
        for name in ("method_id", "max_stack", "local_count", "init_scope_depth",
                     "max_scope_depth", "code_length"):
            header[name], offset = self.record_u30(record, slot, offset)
        if header["method_id"] != method_id:
            raise OriginalABCError("original_body_method_id_mismatch")
        if not (1 <= header["code_length"] <= max_code_bytes and
                0 <= header["init_scope_depth"] <= header["max_scope_depth"] <= 4096 and
                1 <= header["local_count"] <= 4096 and header["max_stack"] <= 4096):
            raise OriginalABCError("method_body_header_bounds_invalid")
        code_offset = offset
        code = self.serialized(record, slot, offset, header["code_length"])
        offset += len(code)
        exception_count, offset = self.record_u30(record, slot, offset)
        if exception_count > 32:
            raise OriginalABCError("exception_count_limit_exceeded")
        exceptions = []
        for _ in range(exception_count):
            entry = []
            for _ in range(5):
                value, offset = self.record_u30(record, slot, offset)
                entry.append(value)
            begin, end, target, exception_type, variable_name = entry
            if not 0 <= begin < end <= len(code) or not 0 <= target < len(code):
                raise OriginalABCError("exception_range_invalid")
            exceptions.append(dict(zip(("from", "to", "target", "type", "name"), entry)))
        trait_count, offset = self.record_u30(record, slot, offset)
        if trait_count:
            raise OriginalABCError("method_body_traits_unsupported")
        runtime, runtime_count, runtime_capacity = self.array(0x130,
            owner=self.file, owner_slot=self.file_slot, span=0x148, maximum=MAX_BODY_TABLE_ENTRIES)
        if runtime_count != count:
            raise OriginalABCError("original_runtime_body_count_mismatch")
        runtime_body = runtime + 80 * body_index
        runtime_header = self.read(runtime_body, 80, self.file + 0x130,
                                   runtime, 80 * runtime_count)
        # 0x0037d18f/19b stores trait_count and the cursor after it in the
        # runtime body, independently corroborating this serialized record.
        if struct.unpack_from("<I", runtime_header)[0] != trait_count or struct.unpack_from("<Q", runtime_header, 8)[0] != record + offset:
            raise OriginalABCError("original_runtime_body_cursor_mismatch")
        wordcode, words, word_capacity = struct.unpack_from("<3Q", runtime_header, 0x38)
        if not ((wordcode == words == word_capacity == 0) or
                (0 < wordcode < USER_LIMIT and wordcode % 8 == 0 and 0 < words <= word_capacity <= 65536)):
            raise OriginalABCError("runtime_wordcode_header_invalid")
        return {"method_id": method_id, "body_index": body_index,
                "original_body": hex(record), "body_owner_slot": hex(slot),
                "body_table": hex(table), "body_count": count, "body_capacity": capacity,
                "header": header, "code": hex(record + code_offset), "code_offset": code_offset,
                "code_hex": code.hex(), "code_sha256": hashlib.sha256(code).hexdigest(),
                "exceptions": exceptions, "trait_count": trait_count, "serialized_size": offset,
                "runtime_body": hex(runtime_body), "runtime_body_hex": runtime_header.hex(),
                "runtime_wordcode": {"pointer": hex(wordcode), "count": words, "capacity": word_capacity,
                                     "unmaterialized": wordcode == words == word_capacity == 0},
                "original_runtime_cursor_verified": True}

    def string(self, index: int, *, maximum=128) -> dict:
        table, count, capacity = self.array(0x100, maximum=8192)
        if type(index) is not int or not 0 < index < count:
            raise OriginalABCError("serialized_string_index_out_of_range")
        slot = table + index * 8
        record = self.q(slot, self.abc + 0x100, table, count * 8)
        length, offset = self.record_u30(record, slot, 0)
        if not 1 <= length <= maximum <= 4096:
            raise OriginalABCError("serialized_string_length_invalid")
        raw = self.serialized(record, slot, offset, length)
        try:
            text = raw.decode("utf-8", "strict")
        except UnicodeDecodeError as error:
            raise OriginalABCError("serialized_string_invalid_utf8") from error
        if "\0" in text:
            raise OriginalABCError("serialized_string_embedded_null")
        return {"index": index, "text": text, "record": hex(record), "owner_slot": hex(slot),
                "byte_length": length, "bytes_hex": raw.hex(), "table_count": count,
                "table_capacity": capacity}

    def multiname(self, index: int) -> dict:
        table, count, capacity = self.array(0x148, maximum=8192)
        if type(index) is not int or not 0 < index < count:
            raise OriginalABCError("multiname_index_out_of_range")
        row = self.read(table + 16 * index, 16, self.abc + 0x148, table, 16 * count)
        namespace_id, auxiliary, string_id, kind = struct.unpack("<4I", row)
        if kind not in (0, 2):
            raise OriginalABCError("multiname_kind_unsupported")
        return {"index": index, "raw_hex": row.hex(), "kind": kind,
                "namespace_id": namespace_id, "auxiliary": auxiliary,
                "string": self.string(string_id), "namespace_resolved": False,
                "semantic_lookup_verified": False}

    def namespace(self, index: int, *, maximum_uri_bytes=128) -> dict:
        """Read the parser's original namespace record, without interning it.

        0x0037dcca..0x0037dce3 consumes A+0x118 as 24-byte records:
        DWORD native kind, pointer to source URI bytes, QWORD byte length.
        This is descriptive evidence, not a namespace-object identity claim.
        """
        table, count, capacity = self.array(0x118, maximum=8192)
        if type(index) is not int or not 0 < index < count:
            raise OriginalABCError("namespace_index_out_of_range")
        if type(maximum_uri_bytes) is not int or not 0 <= maximum_uri_bytes <= 4096:
            raise OriginalABCError("namespace_uri_limit_invalid")
        row_address = table + 24 * index
        row = self.read(row_address, 24, self.abc + 0x118, table, 24 * count)
        kind = struct.unpack_from("<I", row)[0]
        uri, length = struct.unpack_from("<2Q", row, 8)
        if length > maximum_uri_bytes:
            raise OriginalABCError("namespace_uri_length_invalid")
        raw = b""
        if length:
            pointer(uri, "namespace_uri", 1)
            if not self.source_start <= uri < uri + length <= self.source_end:
                raise OriginalABCError("namespace_uri_outside_original_source")
            raw = self.read(uri, length, row_address + 8, uri, length)
        try:
            text = raw.decode("utf-8", "strict")
        except UnicodeDecodeError as error:
            raise OriginalABCError("namespace_uri_invalid_utf8") from error
        if "\0" in text:
            raise OriginalABCError("namespace_uri_embedded_null")
        return {"index": index, "row": hex(row_address), "owner_slot": hex(self.abc + 0x118),
                "table": hex(table), "count": count, "capacity": capacity,
                "raw_hex": row.hex(), "native_kind": kind, "uri_pointer": hex(uri),
                "uri_length": length, "uri_bytes_hex": raw.hex(), "uri_text": text,
                "runtime_namespace_identity_verified": False}

    def evidence(self):
        self.elapsed()
        return {"build_id": BUILD_ID, "abc_file": hex(self.file), "abc": hex(self.abc),
                "file_owner_slot": hex(self.file_slot), "serialized_source": hex(self.source),
                "serialized_source_start": hex(self.source_start), "serialized_source_length": self.source_length,
                "dependencies": [{"address": hex(a), "size": n, "owner_slot": hex(s),
                    "expected_owner": hex(o), "span": span, "bytes_hex": raw.hex()}
                    for (a, n, s, o, span), raw in self.requests.items()],
                "read_count": self.read_count, "elapsed_seconds": self.elapsed(),
                "caller_uncached_recheck_required": True, "caller_packet_end_required": True,
                "product_eligible": False, "atomic_snapshot": False, "aba_excluded": False}


def read_original_method_body(read: Reader, *, build_id, module_base, abc_file,
                              file_owner_slot, method_id, max_reads=512, max_seconds=3.0,
                              max_code_bytes=1024):
    view = OriginalABC(read, build_id=build_id, module_base=module_base, abc_file=abc_file,
                       file_owner_slot=file_owner_slot, max_reads=max_reads, max_seconds=max_seconds)
    method = view.method(method_id, max_code_bytes=max_code_bytes)
    return {"schema": 1, "kind": "original_abc_method_evidence", "method": method, **view.evidence()}
