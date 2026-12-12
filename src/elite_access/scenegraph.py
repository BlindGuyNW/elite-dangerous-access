"""Build-specific, read-only research parser. Never emits product speech.

The supplied reader must verify process/build identity, owner-slot equality
before and after a bounded read, and two equal reads. It returns bytes or
raises. This module never opens a process or calls an in-game getter.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Mapping


BUILD_ID = "ed5a8f8cd10f9a80d3bda5badd7ba1d4fcfc15996c8c7e018852cb170e264b63"
LAYOUT = {
    "as3_display": 0x88,
    "display_parent": 0x38,
    "display_visible_flags": 0x6A,
    "display_extra": 0x70,
    "extra_name_node": 0x10,
    "string_data": 0,
    "string_byte_count": 0x20,
    "container_children": 0xD8,
    "container_count": 0xE0,
    "child_stride": 0x10,
    "textfield_view": 0xE0,
    "view_document": 0x10,
    "document_paragraphs": 0x18,
    "document_count": 0x20,
    "paragraph_stride": 8,
    "paragraph_data": 0,
    "paragraph_units": 8,
}
KINDS = frozenset({"unknown", "container", "text_field"})
USER_MAX = 0x00007FFFFFFFFFFF
MAX_READ = 4096
VISIBILITY_VTABLES = {0x04DEF008: "container", 0x05800B60: "text_field"}
BoundedReader = Callable[[int, int, int, int, int], bytes]


class ResearchReadError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class OwnerChangedError(ResearchReadError):
    def __init__(self):
        super().__init__("owner_changed")


class MissingObservationError(ResearchReadError):
    """Offline reader explicitly has no observation of an optional field.

Live read failures and owner mismatches must not use this exception.
"""
    def __init__(self):
        super().__init__("observation_unavailable")


@dataclass(frozen=True)
class Limits:
    nodes: int = 128
    depth: int = 8
    children: int = 128
    paragraphs: int = 128
    name_bytes: int = 4096
    text_units: int = 32768
    total_bytes: int = 262144
    reads: int = 4096

    def __post_init__(self):
        for value in vars(self).values():
            if type(value) is not int or value <= 0 or value > 1048576:
                raise ValueError("invalid research limit")


class ScenegraphParser:
    """Return candidates under explicit type hints, with a final reread.

type_by_vtable maps build-relative vtable RVAs to container/text_field.
Such caller-supplied classification remains a research hint, never a role.
Unknown types are not guessed from the overlapping +0xe0 field.
"""

    def __init__(self, reader: BoundedReader, *, build_id: str,
                 module_base: int = 0, type_by_vtable: Mapping[int, str] | None = None,
                 limits: Limits | None = None):
        if build_id != BUILD_ID:
            raise ValueError("unsupported build")
        self.reader = reader
        self.module_base = module_base
        self.types = dict(type_by_vtable or {})
        if any(type(key) is not int or key < 0 or value not in KINDS
               for key, value in self.types.items()):
            raise ValueError("invalid vtable type hint")
        self.limits = limits or Limits()

    @staticmethod
    def _range(address: int, size: int):
        if (type(address) is not int or type(size) is not int or address < 0x10000
                or size <= 0 or address > USER_MAX or size > USER_MAX - address + 1):
            raise ResearchReadError("invalid_pointer_or_size")

    def _read(self, address: int, size: int, owner_slot: int,
              expected_owner: int, span: int) -> bytes:
        self._range(address, size)
        self._range(owner_slot, 8)
        self._range(expected_owner, span)
        if span > 1048576 or address < expected_owner or address + size > expected_owner + span:
            raise ResearchReadError("outside_owner_span")
        if size > MAX_READ:
            return b"".join(self._read(address + offset, min(MAX_READ, size - offset),
                                      owner_slot, expected_owner, span)
                            for offset in range(0, size, MAX_READ))
        self._calls += 1
        self._bytes += size
        if self._calls > self.limits.reads or self._bytes > self.limits.total_bytes:
            raise ResearchReadError("read_budget_exceeded")
        try:
            result = self.reader(address, size, owner_slot, expected_owner, span)
        except ResearchReadError:
            raise
        except Exception as error:
            raise ResearchReadError("reader_rejected") from error
        if not isinstance(result, (bytes, bytearray)) or len(result) != size:
            raise ResearchReadError("incomplete_read")
        value = bytes(result)
        key = (address, size, owner_slot, expected_owner, span)
        previous = self._observed.get(key)
        if previous is not None and previous != value:
            raise OwnerChangedError()
        self._observed[key] = value
        return value

    def _u(self, address: int, size: int, slot: int, owner: int, span: int) -> int:
        return int.from_bytes(self._read(address, size, slot, owner, span), "little")

    def _name(self, display: int, slot: int, span: int) -> dict:
        extra_slot = display + LAYOUT["display_extra"]
        extra = self._u(extra_slot, 8, slot, display, span)
        if not extra:
            return {"state": "unknown", "value": None, "reason": "extra_absent"}
        node_slot = extra + LAYOUT["extra_name_node"]
        node = self._u(node_slot, 8, extra_slot, extra, 0x18)
        if not node:
            return {"state": "unknown", "value": None, "reason": "name_node_absent"}
        data = self._u(node, 8, node_slot, node, 0x24)
        length = self._u(node + LAYOUT["string_byte_count"], 4, node_slot, node, 0x24)
        if length > self.limits.name_bytes:
            raise ResearchReadError("name_count_limit")
        if not length:
            return {"state": "empty", "value": "", "encoding": "utf-8"}
        try:
            value = self._read(data, length, node, data, length).decode("utf-8", "strict")
        except UnicodeDecodeError as error:
            raise ResearchReadError("invalid_name_encoding") from error
        if "\0" in value:
            raise ResearchReadError("embedded_name_nul")
        return {"state": "candidate", "value": value, "encoding": "utf-8"}

    def _text(self, display: int, slot: int, span: int) -> dict:
        view_slot = display + LAYOUT["textfield_view"]
        view = self._u(view_slot, 8, slot, display, span)
        if not view:
            return {"state": "unknown", "value": None, "reason": "view_absent"}
        doc_slot = view + LAYOUT["view_document"]
        doc = self._u(doc_slot, 8, view_slot, view, 0x18)
        if not doc:
            return {"state": "unknown", "value": None, "reason": "document_absent"}
        array_slot = doc + LAYOUT["document_paragraphs"]
        array = self._u(array_slot, 8, doc_slot, doc, 0x28)
        count = self._u(doc + LAYOUT["document_count"], 8, doc_slot, doc, 0x28)
        # The game first bounds the loop using signed low 32 bits, then also
        # compares the same storage as 64 bits. Only small positive values
        # that agree in both interpretations are accepted here.
        if count > self.limits.paragraphs:
            raise ResearchReadError("paragraph_count_limit")
        if not count:
            return {"state": "empty", "value": "", "encoding": "utf-16-le"}
        entries = self._read(array, count * 8, array_slot, array, count * 8)
        parts, total_units = [], 0
        for index in range(count):
            paragraph = int.from_bytes(entries[index * 8:index * 8 + 8], "little")
            paragraph_slot = array + index * 8
            data = self._u(paragraph, 8, paragraph_slot, paragraph, 16)
            units = self._u(paragraph + 8, 8, paragraph_slot, paragraph, 16)
            total_units += units
            if total_units > self.limits.text_units:
                raise ResearchReadError("text_count_limit")
            if not units:
                parts.append("")
                continue
            if data & 1:
                raise ResearchReadError("unaligned_utf16_buffer")
            raw = self._read(data, units * 2, paragraph, data, units * 2)
            if raw.endswith(b"\0\0"):
                raw = raw[:-2]
            try:
                value = raw.decode("utf-16-le", "strict")
            except UnicodeDecodeError as error:
                raise ResearchReadError("invalid_utf16") from error
            if "\0" in value:
                raise ResearchReadError("embedded_text_nul")
            parts.append(value)
        value = "".join(parts)
        return {"state": "candidate" if value else "empty", "value": value,
                "encoding": "utf-16-le", "paragraph_count": count}

    def _visibility(self, display: int, slot: int, span: int,
                    kind: str, vtable_rva: int) -> tuple[bool | None, dict | None]:
        if kind == "unknown" or VISIBILITY_VTABLES.get(vtable_rva) != kind:
            return None, None
        provenance = {"source": "native", "build_id": BUILD_ID,
                      "display_address": hex(display),
                      "field_address": hex(display + LAYOUT["display_visible_flags"]),
                      "read_bytes": 2, "mask": 0x4000,
                      "as3_getter_rva": "0x00471ca0", "native_getter_rva": "0x002a1d50",
                      "vtable_rva": hex(vtable_rva), "observed": False,
                      "scope": "own DisplayObject.visible only"}
        try:
            flags = self._u(display + LAYOUT["display_visible_flags"], 2, slot, display, span)
        except MissingObservationError:
            provenance["reason"] = "not_observed"
            return None, provenance
        provenance.update(observed=True, raw_word=flags)
        return bool(flags & 0x4000), provenance

    def _node(self, display: int, slot: int, span: int, hint: str,
              expected_parent: int | None, depth: int,
              parent_visibility: bool | None = True) -> dict:
        if display in self._seen:
            raise ResearchReadError("display_cycle_or_alias")
        self._seen.add(display)
        vtable = self._u(display, 8, slot, display, span)
        vtable_rva = vtable - self.module_base
        kind = hint if hint != "unknown" else self.types.get(vtable_rva, "unknown")
        known_kind = VISIBILITY_VTABLES.get(vtable_rva)
        if kind != "unknown" and known_kind is not None and kind != known_kind:
            raise ResearchReadError("type_hint_conflict")
        if kind == "unknown":
            self._truncations.append({"code": "unknown_display_type", "display_address": hex(display),
                                      "vtable_address": hex(vtable)})
        parent = self._u(display + LAYOUT["display_parent"], 8, slot, display, span)
        if expected_parent is not None and parent != expected_parent:
            raise ResearchReadError("parent_mismatch")
        own_visible, visible_provenance = self._visibility(display, slot, span, kind, vtable_rva)
        within = (False if own_visible is False or parent_visibility is False
                  else True if own_visible is True and parent_visibility is True else None)
        node = {"display_address": hex(display), "vtable_address": hex(vtable),
                "parent_address": hex(parent) if parent else None,
                "type_hint": kind, "type_verified": False,
                "name": self._name(display, slot, span),
                "text": {"state": "unknown", "value": None}, "children": None,
                "children_complete": None,
                "role": None, "focused": None, "selected": None,
                "enabled": None, "visible": None, "generation": None,
                "own_visible": own_visible, "own_visible_provenance": visible_provenance,
                "visible_within_snapshot": within,
                "lifetime": "unproven", "product_eligible": False}
        if kind == "text_field":
            node["text"] = self._text(display, slot, span)
        elif kind == "container":
            array_slot = display + LAYOUT["container_children"]
            array = self._u(array_slot, 8, slot, display, span)
            count = self._u(display + LAYOUT["container_count"], 8, slot, display, span)
            if count > self.limits.children:
                raise ResearchReadError("child_count_limit")
            node["children"] = []
            node["children_complete"] = True
            node["child_count"] = count
            if count:
                size = count * LAYOUT["child_stride"]
                entries = self._read(array, size, array_slot, array, size)
                for index in range(count):
                    if depth >= self.limits.depth or len(self._seen) >= self.limits.nodes:
                        reason = "depth_limit" if depth >= self.limits.depth else "node_limit"
                        self._truncations.append({"code": reason, "display_address": hex(display)})
                        node["children_complete"] = False
                        node["unread_child_addresses"] = [
                            hex(int.from_bytes(entries[i * 16:i * 16 + 8], "little"))
                            for i in range(index, count)]
                        break
                    child_slot = array + index * LAYOUT["child_stride"]
                    child = int.from_bytes(entries[index * 16:index * 16 + 8], "little")
                    node["children"].append(self._node(child, child_slot, 0xE8, "unknown",
                                                       display, depth + 1, within))
        return node

    def snapshot(self, display: int, *, owner_slot: int, expected_owner: int,
                 span: int = 0xE8, root_kind: str = "unknown") -> dict:
        self._calls, self._bytes = 0, 0
        self._observed, self._seen = {}, set()
        self._truncations = []
        result = {"schema": 1, "source": "native", "kind": "scenegraph_candidate",
                  "build_id": BUILD_ID, "product_eligible": False,
                  "runtime_semantics": None, "lifetime": "unproven",
                  "visibility_scope": {"root_display": hex(display),
                                       "outside_snapshot_ancestors": "unknown",
                                       "active_movie": "unknown", "lifetime": "unproven",
                                       "meaning": "conjunction of observed own_visible within this root"},
                  "status": "unknown", "complete": False,
                  "root": None, "diagnostics": []}
        try:
            if root_kind not in KINDS:
                raise ResearchReadError("invalid_type_hint")
            if display != expected_owner:
                raise OwnerChangedError()
            root = self._node(display, owner_slot, span, root_kind, None, 0)
            # Each reread also asks the external reader to revalidate its owner.
            for key in tuple(self._observed):
                self._read(*key)
            self._read(display, 8, owner_slot, expected_owner, span)
            result.update(status="partial" if self._truncations else "candidate",
                          complete=not self._truncations, root=root,
                          diagnostics=self._truncations.copy())
        except ResearchReadError as error:
            result["diagnostics"].append({"code": error.code})
        result["reads"] = self._calls
        result["bytes_read"] = self._bytes
        return result
