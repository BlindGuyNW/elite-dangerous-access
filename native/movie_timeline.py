"""Parse one verified MovieClip timeline using only an injected byte reader.

No process, input, VM calls, output transport, cache, or packet management lives
here. The caller owns identity/owner checks, all-read rechecks, and successful
packet completion. Returned label tokens have no focus or product meaning.
"""
from __future__ import annotations

import struct
from typing import Callable

from native.as3_catalog import BUILD_ID, IMAGE_SIZE, USER_LIMIT as _USER_LIMIT, u64 as _u64

DISPLAY_VTABLE_RVA = 0x4E9D4C8
DEFINITION_VTABLE_RVA = 0x4E98658
MAX_BUCKETS = 64
MAX_LABEL_BYTES = 128
_UINT32_MAX = (1 << 32) - 1

ByteReader = Callable[[int, int, int, int, int], bytes]


class TimelineError(ValueError):
    """The complete timeline could not be interpreted under this contract."""


def _address(value: int, name: str, *, alignment: int = 1) -> int:
    if type(value) is not int or not 0 < value < _USER_LIMIT or value % alignment:
        raise TimelineError(f"invalid_{name}")
    return value


def _end(address: int, size: int) -> int:
    if type(size) is not int or size < 1 or address + size > _USER_LIMIT:
        raise TimelineError("read_range_overflow")
    return address + size


def read_movie_timeline(
    read: ByteReader, *, build_id: str, module_base: int,
    display: int, display_owner_slot: int,
    max_buckets: int = MAX_BUCKETS, max_label_bytes: int = MAX_LABEL_BYTES,
) -> dict:
    """Return frame numbers and labels, or fail without returning partial data.

    ``read(address, size, owner_slot, expected_owner, span)`` must return exactly
    ``size`` bytes and enforce the owner pointer/range contract. A tagged string
    Q remains the expected owner; only its character address masks Q's low two
    bits. ``max_label_bytes`` includes the required terminating NUL.

    Result fields are ``frame_zero_based``, one-based ``current_frame``, sorted
    ``labels`` (label/frame_zero_based pairs), ``current_label`` (unique greatest
    label frame <= current frame), and ``current_frame_label`` (exact frame only).
    A verified empty table or a frame before its first label gives None labels.
    Null/unsupported structures are errors, not verified empty tables.

    The caller must not publish a live result until its enclosing read packet
    and cache recheck succeed. This function does not certify snapshot coherence
    or object lifetime and does not turn labels such as "focus" into UI focus.
    """
    if build_id != BUILD_ID:
        raise TimelineError("unsupported_build")
    if not callable(read):
        raise TimelineError("reader_not_callable")
    if type(max_buckets) is not int or not 1 <= max_buckets <= MAX_BUCKETS:
        raise TimelineError("invalid_bucket_limit")
    if type(max_label_bytes) is not int or not 1 <= max_label_bytes <= MAX_LABEL_BYTES:
        raise TimelineError("invalid_label_byte_limit")
    _address(module_base, "module_base", alignment=0x10000)
    _end(module_base, IMAGE_SIZE)
    _address(display, "display", alignment=8)
    _address(display_owner_slot, "display_owner_slot", alignment=8)

    def anchored(address: int, size: int, slot: int, owner: int, span: int) -> bytes:
        _address(address, "read_address")
        _address(slot, "owner_slot", alignment=8)
        _address(owner, "owner")  # String owners can have low tag bits set.
        _end(slot, 8)
        end = _end(address, size)
        owner_end = _end(owner, span)
        if size > 4096 or address < owner or end > owner_end:
            raise TimelineError("forward_owner_span_required")
        raw = read(address, size, slot, owner, span)
        if not isinstance(raw, bytes) or len(raw) != size:
            raise TimelineError("short_or_nonbytes_read")
        return raw

    header = anchored(display, 8, display_owner_slot, display, 0x120)
    if _u64(header) != module_base + DISPLAY_VTABLE_RVA:
        raise TimelineError("display_vtable_mismatch")
    state = anchored(display + 0x110, 16, display_owner_slot, display, 0x120)
    definition = _u64(state)
    _address(definition, "timeline_definition", alignment=8)
    frame = struct.unpack_from("<I", state, 12)[0]
    # Keep the public one-based result within the unsigned 32-bit contract;
    # do not invent a usable frame at the UINT32_MAX conversion boundary.
    if frame == _UINT32_MAX:
        raise TimelineError("current_frame_overflow")

    definition_header = anchored(definition, 0x30, display + 0x110, definition, 0x30)
    if _u64(definition_header) != module_base + DEFINITION_VTABLE_RVA:
        raise TimelineError("definition_vtable_mismatch")
    table = _u64(definition_header, 0x28)
    _address(table, "frame_label_table", alignment=8)
    table_header = anchored(table, 16, definition + 0x28, table, 16)
    count, last_index = struct.unpack("<QQ", table_header)
    if last_index >= max_buckets:
        raise TimelineError("frame_label_bucket_limit")
    capacity = last_index + 1
    if count > capacity:
        raise TimelineError("frame_label_count_exceeds_capacity")
    span = 0x10 + 0x20 * capacity
    buckets = anchored(table, span, definition + 0x28, table, span)
    if buckets[:16] != table_header:
        raise TimelineError("frame_label_header_changed")

    entries = []
    for index in range(capacity):
        offset = 0x10 + 0x20 * index
        # The verified getter skips exactly -2. It does not follow this value
        # as a chain link, so this parser does not invent chain/cycle semantics.
        if struct.unpack_from("<q", buckets, offset)[0] == -2:
            continue
        q = _u64(buckets, offset + 0x10)
        label_frame = struct.unpack_from("<I", buckets, offset + 0x18)[0]
        entries.append((table + offset + 0x10, q, label_frame))
    if len(entries) != count:
        raise TimelineError("frame_label_count_mismatch")

    labels: list[dict] = []
    seen_names: set[str] = set()
    seen_frames: set[int] = set()
    for label_slot, q, label_frame in entries:
        _address(q, "label_pointer")
        storage = q & ~3
        _address(storage, "label_storage", alignment=4)
        if label_frame == _UINT32_MAX:
            raise TimelineError("label_frame_overflow")
        start = storage + 12
        string_span = start - q + max_label_bytes
        _end(start, max_label_bytes)
        name_bytes = bytearray()
        for consumed in range(0, max_label_bytes, 32):
            size = min(32, max_label_bytes - consumed)
            part = anchored(start + consumed, size, label_slot, q, string_span)
            terminator = part.find(b"\0")
            name_bytes.extend(part if terminator < 0 else part[:terminator])
            if terminator >= 0:
                break
        else:
            raise TimelineError("frame_label_unterminated")
        if not name_bytes:
            raise TimelineError("frame_label_empty")
        try:
            name = name_bytes.decode("utf-8", errors="strict")
        except UnicodeDecodeError as error:
            raise TimelineError("frame_label_invalid_utf8") from error
        if name in seen_names:
            raise TimelineError("duplicate_frame_label")
        if label_frame in seen_frames:
            raise TimelineError("duplicate_label_frame")
        seen_names.add(name)
        seen_frames.add(label_frame)
        labels.append({"label": name, "frame_zero_based": label_frame})

    labels.sort(key=lambda item: item["frame_zero_based"])
    eligible = [item for item in labels if item["frame_zero_based"] <= frame]
    current = eligible[-1] if eligible else None
    return {
        "frame_zero_based": frame,
        "current_frame": frame + 1,
        "labels": labels,
        "current_label": current["label"] if current else None,
        "current_frame_label": current["label"] if current and current["frame_zero_based"] == frame else None,
    }
