"""Recorded native menu research; this module has no product/output side effects.

The validator checks byte-level relationships in collector recordings. It does
not authenticate arbitrary JSON, establish an atomic snapshot, or prove object
lifetime. All results remain candidates, including a successful replay match.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
import hashlib
import json
import ntpath
from pathlib import Path
import struct
from typing import Any, Mapping

from .scenegraph import BUILD_ID, MissingObservationError, ScenegraphParser


class CandidateError(ValueError):
    pass


def _number(value: Any) -> int:
    if type(value) is int:
        return value
    if isinstance(value, str):
        return int(value, 16 if value.lower().startswith("0x") else 10)
    raise CandidateError("invalid_integer")


def _time(value: str) -> datetime:
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError) as error:
        raise CandidateError("invalid_observation_time") from error
    if result.utcoffset() is None:
        raise CandidateError("observation_time_without_zone")
    return result


def _path(value: str) -> str:
    value = value.replace("/", "\\")
    if value.startswith("\\\\?\\"):
        value = value[4:]
    return ntpath.normpath(value).casefold()


@dataclass(frozen=True)
class ProcessIdentity:
    build_id: str
    pid: int
    creation: int
    path: str

    @classmethod
    def from_game(cls, build_id: str, game: Mapping) -> "ProcessIdentity":
        return cls(build_id, _number(game["pid"]),
                   _number(game.get("creation", game.get("creation_filetime"))),
                   _path(game.get("path", game.get("image_path", ""))))


@dataclass(frozen=True)
class EvidenceRef:
    artifact: str
    sha256: str
    lines: tuple[int, ...]
    observed_at: tuple[str, ...]


class NativeRecording:
    """A read-only, owner-sensitive index over one recorded collector session.

    Overlapping reads must agree. A new object at the same address cannot be
    distinguished by that fact alone, so lifetime always remains unproven.
    """

    def __init__(self, records: list[dict], *, artifact: str, sha256: str):
        identities = [row for row in records if row.get("kind") == "native_identity"]
        if len(identities) != 1 or identities[0].get("source") != "native":
            raise CandidateError("one_native_identity_required")
        payload = identities[0]["payload"]
        self.identity = ProcessIdentity.from_game(payload["image_sha256"], payload)
        if self.identity.build_id != BUILD_ID:
            raise CandidateError("unsupported_build")
        if self.identity.pid <= 0 or self.identity.creation <= 0 or not self.identity.path:
            raise CandidateError("invalid_process_identity")
        self.module_base = _number(payload["module_base"])
        self.artifact, self.sha256 = artifact, sha256
        self._samples: dict[tuple[int, int], list[tuple]] = {}
        self._used: set[int] = set()
        self._times: dict[int, str] = {}
        last = _time(identities[0]["observed_at"])
        for line, row in enumerate(records, 1):
            if row.get("kind") != "native_sample":
                continue
            sample = row["payload"]
            stamp = _time(row["observed_at"])
            if stamp < last:
                raise CandidateError("recording_time_reordered")
            last = stamp
            if (row.get("source") != "native" or sample.get("build_id") != self.identity.build_id
                    or _number(sample.get("pid")) != self.identity.pid
                    or _number(sample.get("creation_filetime")) != self.identity.creation):
                raise CandidateError("sample_process_mismatch")
            if sample.get("double_read_equal") is not True or sample.get("owner_anchor_checked") is not True:
                raise CandidateError("sample_not_owner_checked")
            if sample.get("runtime_semantics") is not None:
                raise CandidateError("research_record_claims_semantics")
            # Older one-shot records omit the anchor addresses. Retain no proof
            # from those records; a caller must provide a fully linked recording.
            if "owner_address" not in sample or "expected_owner" not in sample:
                continue
            address, size = _number(sample["address"]), _number(sample["size"])
            raw = bytes.fromhex(sample["bytes_hex"])
            if not 0 < size <= 4096 or len(raw) != size:
                raise CandidateError("sample_size_invalid")
            key = (_number(sample["owner_address"]), _number(sample["expected_owner"]))
            self._samples.setdefault(key, []).append((address, raw, line))
            self._times[line] = row["observed_at"]
        if not self._times:
            raise CandidateError("no_owner_linked_samples")
        self.time_span = (min(self._times.values(), key=_time), max(self._times.values(), key=_time))

    @classmethod
    def load(cls, path: str | Path) -> "NativeRecording":
        path = Path(path)
        raw = path.read_bytes()
        return cls([json.loads(line) for line in raw.decode("utf-8-sig").splitlines() if line.strip()],
                   artifact=str(path), sha256=hashlib.sha256(raw).hexdigest())

    def read(self, address: int, size: int, owner_slot: int, expected_owner: int,
             span: int, *, repeats: int = 1) -> bytes:
        if address < expected_owner or size < 1 or address + size > expected_owner + span:
            raise CandidateError("outside_owner_span")
        matches = []
        for start, raw, line in self._samples.get((owner_slot, expected_owner), ()):
            if start <= address and address + size <= start + len(raw):
                matches.append((raw[address - start:address - start + size], line))
        if not matches:
            raise MissingObservationError()
        if len(matches) < repeats:
            raise CandidateError("separate_reread_missing")
        if any(raw != matches[0][0] for raw, _ in matches[1:]):
            raise CandidateError("recorded_bytes_changed")
        self._used.update(line for _, line in matches)
        return matches[0][0]

    def reference(self) -> EvidenceRef:
        lines = tuple(sorted(self._used))
        return EvidenceRef(self.artifact, self.sha256, lines, tuple(self._times[line] for line in lines))


def _u(recording: NativeRecording, address: int, size: int, slot: int, owner: int,
       span: int, *, repeats: int = 1) -> int:
    return int.from_bytes(recording.read(address, size, slot, owner, span, repeats=repeats), "little")


def _string(recording: NativeRecording, node: int, slot: int) -> str:
    pointer = _u(recording, node, 8, slot, node, 40)
    count = _u(recording, node + 32, 4, slot, node, 40)
    if count > 4096:
        raise CandidateError("name_size_limit")
    value = recording.read(pointer, count, node, pointer, count).decode("utf-8", "strict") if count else ""
    if "\0" in value:
        raise CandidateError("name_contains_nul")
    return value


@dataclass(frozen=True)
class NamedField:
    name: str
    offset: int
    storage: str
    value: bool | int
    slot_row: int
    name_node: int
    provenance: EvidenceRef


@dataclass(frozen=True)
class LabelBinding:
    identity: ProcessIdentity
    time_span: tuple[str, str]
    control: int
    owner_slot: int
    text_display: int
    text: str
    path: tuple[int, ...]
    visible_within_snapshot: bool | None
    provenance: EvidenceRef
    root_display: int


@dataclass(frozen=True)
class ClassBinding:
    identity: ProcessIdentity
    time_span: tuple[str, str]
    traits: int
    qualified_name: str
    provenance: EvidenceRef


@dataclass(frozen=True)
class Precondition:
    name: str
    state: str
    detail: str


@dataclass(frozen=True)
class MenuCandidate:
    identity: ProcessIdentity
    session_id: str
    time_span: tuple[str, str]
    display: int
    owner_slot: int
    as3: int
    traits: int
    fields: tuple[NamedField, ...]
    label: LabelBinding | None
    qualified_class: ClassBinding | None
    own_visible: bool | None
    preconditions: tuple[Precondition, ...]
    provenance: EvidenceRef
    product_eligible: bool = field(default=False, init=False)
    runtime_semantics: None = field(default=None, init=False)
    lifetime: str = field(default="unproven", init=False)
    generation: None = field(default=None, init=False)
    role: None = field(default=None, init=False)
    selected: None = field(default=None, init=False)

    def value(self, name: str) -> bool | int | None:
        return next((item.value for item in self.fields if item.name == name), None)

    def to_dict(self) -> dict:
        result = asdict(self)
        result.update(schema=1, source="native_research", kind="menu_candidate",
                      focused=self.value("_isFocused"), enabled=self.value("_enabled"),
                      selectable=self.value("_selectable"), focusable=self.value("_focusable"),
                      label_text=self.label.text if self.label else None,
                      current_screen=None, atomic_snapshot=False, support_registered=False)
        return result


class MenuCandidateValidator:
    """Validate one captured control against its byte-backed named slot catalog."""

    NAMES = frozenset({"_enabled", "_focusable", "_isFocused", "_selectable",
                       "_toggleable", "_toggled", "_disabledState"})

    def __init__(self, recording: NativeRecording, *, session_id: str):
        if not isinstance(session_id, str) or not session_id.strip():
            raise CandidateError("session_id_missing")
        self.recording, self.session_id = recording, session_id

    def validate(self, control: Mapping, catalog: Mapping, *, label: LabelBinding | None = None,
                 qualified_class: ClassBinding | None = None) -> MenuCandidate:
        r = self.recording
        d, owner = _number(control["display"]), _number(control["owner_slot"])
        s, s_owner, traits = (_number(control[key]) for key in ("as3", "as3_owner_slot", "traits"))
        if control.get("product_eligible") is not False:
            raise CandidateError("control_claims_product_support")
        index = _u(r, d + 0x6D, 1, owner, d, 512)
        bridge = r.read(d + 4 * index, 32, owner, d, 512)
        vtable, weak, strong, back = struct.unpack("<4Q", bridge)
        if vtable - r.module_base not in {0x04DF30E0, 0x04DF2D48, 0x04DF4BE8} or back != d:
            raise CandidateError("bridge_type_or_backlink_mismatch")
        if (strong or weak) != s or s_owner != d + 4 * index + (16 if strong else 8) or s & 1:
            raise CandidateError("as3_owner_mismatch")
        prefix = r.read(s, 0x90, s_owner, s, 0x90)
        if int.from_bytes(prefix[0x88:0x90], "little") != d:
            raise CandidateError("as3_display_mismatch")
        if int.from_bytes(prefix[0x28:0x30], "little") != traits:
            raise CandidateError("traits_mismatch")
        _u(r, s + 0x28, 8, s_owner, s, 0x90, repeats=2)
        if (catalog.get("build_id") != r.identity.build_id or _number(catalog["traits"]) != traits
                or catalog.get("source") != "native_research" or catalog.get("product_eligible") is not False):
            raise CandidateError("catalog_identity_mismatch")

        # Catalogs may be shared by controls of identical Traits. Verify the
        # current instance's Traits pointer and every inherited container link.
        catalog_instance = _number(catalog["instance"])
        if catalog_instance != s:
            catalog_owners = [slot for (slot, expected), samples in r._samples.items()
                              if expected == catalog_instance and any(start <= catalog_instance + 0x28
                                  and catalog_instance + 0x30 <= start + len(raw)
                                  for start, raw, _ in samples)]
            if len(catalog_owners) != 1 or _u(r, catalog_instance + 0x28, 8, catalog_owners[0],
                                            catalog_instance, 0x90) != traits:
                raise CandidateError("shared_catalog_instance_mismatch")
        expected, anchor, expected_owner = traits + 0x28, catalog_instance + 0x28, traits
        decoded: dict[str, NamedField] = {}
        seen = set()
        for container in catalog["containers"]:
            address = _number(container["address"])
            if address != expected or address in seen:
                raise CandidateError("catalog_parent_chain_mismatch")
            seen.add(address)
            base, parent, array, count = struct.unpack("<4Q", r.read(address, 32, anchor,
                expected_owner, max(0x48, address + 32 - expected_owner)))
            if (base != container["base_index"] or parent != _number(container["parent_container"])
                    or array != _number(container["slot_array"]) or count != container["own_count"]
                    or count > 4096):
                raise CandidateError("catalog_header_mismatch")
            for row in container["slots"]:
                name = row.get("name")
                if name not in self.NAMES:
                    continue
                relative, row_address = _number(row["relative_index"]), _number(row["row_address"])
                if not 0 <= relative < count or row_address != array + relative * 64:
                    raise CandidateError("slot_row_outside_array")
                raw = r.read(row_address, 64, address + 16, array, count * 64, repeats=2)
                flags, offset = struct.unpack_from("<Ii", raw, 16)
                kind = (flags >> 6) & 31
                storage = {5: "boolean", 6: "int32"}.get(kind)
                if (storage is None or storage != row["storage"] or kind != row["storage_kind"]
                        or offset != row["offset_or_index"] or raw.hex() != row["raw_hex"]
                        or not 0x90 <= offset <= 65532):
                    raise CandidateError("slot_storage_mismatch")
                name_node = int.from_bytes(raw[:8], "little")
                if name_node != _number(row["name_node"]) or _string(r, name_node, row_address) != name:
                    raise CandidateError("slot_name_mismatch")
                if name in decoded:
                    raise CandidateError("ambiguous_named_slot")
                size = 1 if storage == "boolean" else 4
                value_bytes = r.read(s + offset, size, s_owner, s, offset + size, repeats=2)
                if storage == "boolean" and value_bytes[0] not in (0, 1):
                    raise CandidateError("noncanonical_boolean")
                value = bool(value_bytes[0]) if size == 1 else int.from_bytes(value_bytes, "little", signed=True)
                claimed = control["fields"].get(name)
                if (not claimed or claimed.get("type") != storage or _number(claimed.get("offset")) != offset
                        or type(claimed.get("value")) is not type(value) or claimed["value"] != value):
                    raise CandidateError("field_value_mismatch")
                decoded[name] = NamedField(name, offset, storage, value, row_address, name_node, r.reference())
            expected, anchor, expected_owner = parent, address + 8, parent
        if expected != 0:
            raise CandidateError("catalog_inheritance_incomplete")
        if set(control["fields"]) != set(decoded):
            raise CandidateError("unbacked_named_field")
        visible = bool(_u(r, d + 0x6A, 2, owner, d, 512) & 0x4000)
        if type(control.get("own_visible")) is not bool or control["own_visible"] != visible:
            raise CandidateError("visibility_value_mismatch")

        conditions = [Precondition("build_and_process", "observed", "Exact EXE hash, PID, creation and image path"),
                      Precondition("display_as3_owner", "observed", "Bridge type and both backlinks; not a lifetime guarantee"),
                      Precondition("named_fields", "observed" if decoded else "unknown",
                                   "Catalog names, storage, owner and separate equal field reads"),
                      Precondition("focused_field", "observed" if "_isFocused" in decoded else "unknown",
                                   "Named AS3 field only; independent state-change comparison is separate"),
                      Precondition("current_screen_chain", "unknown", "Active movie/screen-to-control chain has no approved research contract"),
                      Precondition("lifecycle", "unknown", "Address/owner stability does not establish generation or lifetime"),
                      Precondition("atomic_snapshot", "unknown", "Controls and fields were collected sequentially")]
        if label:
            if label.identity != r.identity or label.control != d or label.owner_slot != owner:
                raise CandidateError("label_owner_or_process_mismatch")
            # A time interval overlap is not enough to turn separate captures
            # into a single snapshot. Preserve their artifact identity too.
            same_capture = label.provenance.sha256 == r.sha256 and label.provenance.artifact == r.artifact
            conditions.append(Precondition("parent_type_text_binding", "observed" if same_capture else "historical",
                "Owner-linked parent path and UTF-16 text; separate capture cannot prove current label"))
            conditions.append(Precondition("ancestor_visibility", "observed" if same_capture and
                label.visible_within_snapshot is not None else "unknown", "Conjunction within captured root only"))
        else:
            conditions.extend([Precondition("parent_type_text_binding", "unknown", "No owner-linked label evidence"),
                               Precondition("ancestor_visibility", "unknown", "No ancestor visibility evidence")])
        if qualified_class and (qualified_class.identity != r.identity or qualified_class.traits != traits):
            raise CandidateError("class_traits_or_process_mismatch")
        class_state = "unknown"
        if qualified_class:
            class_state = "observed" if (qualified_class.provenance.artifact == r.artifact and
                                         qualified_class.provenance.sha256 == r.sha256) else "historical"
        conditions.append(Precondition("qualified_class", class_state,
            "Traits namespace/name producer-consumer binding; class name does not prove role"))
        return MenuCandidate(r.identity, self.session_id, r.time_span, d, owner, s, traits,
                             tuple(decoded.values()), label, qualified_class, visible, tuple(conditions), r.reference())


def bind_scenegraph_label(tree: Mapping, recording: NativeRecording, control: int,
                         owner_slot: int) -> LabelBinding:
    """Recheck one uniquely named label path against the original native bytes."""
    if (tree.get("build_id") != recording.identity.build_id or tree.get("source") != "native"
            or tree.get("status") not in {"partial", "candidate"} or not tree.get("root")
            or ProcessIdentity.from_game(tree["build_id"], tree["provenance"]["game"]) != recording.identity):
        raise CandidateError("scenegraph_identity_or_status_mismatch")
    paths: dict[int, tuple[dict, ...]] = {}

    def walk(node, path=()):
        address = _number(node["display_address"])
        if address in paths:
            raise CandidateError("scenegraph_address_alias")
        paths[address] = (*path, node)
        for child in node.get("children") or ():
            walk(child, paths[address])

    walk(tree["root"])
    if control not in paths:
        raise CandidateError("control_absent_from_scenegraph")
    labels = [path for path in paths.values() if any(_number(n["display_address"]) == control for n in path)
              and path[-1].get("name", {}).get("value") == "labelField"
              and len(path) > 1 and path[-2].get("name", {}).get("value") == "labelFieldContainer"]
    if len(labels) != 1:
        raise CandidateError("label_missing_or_ambiguous")
    path = labels[0]
    own_values: list[bool | None] = []
    slots: dict[int, int] = {}
    for index, node in enumerate(path):
        address = _number(node["display_address"])
        if not index:
            possible = [slot for (slot, owner), samples in recording._samples.items() if owner == address
                        and any(start == address and len(raw) == 8 for start, raw, _ in samples)]
            if len(possible) != 1:
                raise CandidateError("root_owner_ambiguous")
            slot = possible[0]
        else:
            parent = _number(path[index - 1]["display_address"])
            parent_slot = slots[parent]
            array = _u(recording, parent + 0xD8, 8, parent_slot, parent, 0xE8, repeats=2)
            count = _u(recording, parent + 0xE0, 8, parent_slot, parent, 0xE8, repeats=2)
            if count > 128:
                raise CandidateError("child_count_limit")
            entries = recording.read(array, count * 16, parent + 0xD8, array, count * 16, repeats=2)
            indices = [i for i in range(count) if int.from_bytes(entries[16*i:16*i+8], "little") == address]
            if len(indices) != 1:
                raise CandidateError("child_owner_missing_or_ambiguous")
            slot = array + indices[0] * 16
            if _u(recording, address + 0x38, 8, slot, address, 0xE8, repeats=2) != parent:
                raise CandidateError("parent_backlink_mismatch")
        slots[address] = slot
        if address == control and slot != owner_slot:
            raise CandidateError("control_owner_slot_mismatch")
        vtable = _u(recording, address, 8, slot, address, 0xE8, repeats=2) - recording.module_base
        if vtable != (0x05800B60 if index == len(path) - 1 else 0x04DEF008):
            raise CandidateError("label_path_type_mismatch")
        try:
            own_values.append(bool(_u(recording, address + 0x6A, 2, slot, address, 0xE8) & 0x4000))
        except MissingObservationError:
            own_values.append(None)
    # Reparse the label's name/text with the same build-specific parser, using
    # only recorded reads. This does not contact or open the game process.
    label_address = _number(path[-1]["display_address"])
    def rerecorded(address, size, slot, owner, span):
        return recording.read(address, size, slot, owner, span, repeats=2)

    parser = ScenegraphParser(rerecorded, build_id=BUILD_ID, module_base=recording.module_base,
                             type_by_vtable={0x05800B60: "text_field"})
    parsed = parser.snapshot(label_address, owner_slot=slots[label_address], expected_owner=label_address,
                             root_kind="text_field")
    if parsed["status"] != "candidate" or parsed["root"]["name"].get("value") != "labelField":
        raise CandidateError("label_text_replay_failed")
    container = _number(path[-2]["display_address"])
    extra = _u(recording, container + 0x70, 8, slots[container], container, 0xE8)
    name_node = _u(recording, extra + 0x10, 8, container + 0x70, extra, 0x18)
    if _string(recording, name_node, extra + 0x10) != "labelFieldContainer":
        raise CandidateError("label_container_name_mismatch")
    value = parsed["root"]["text"].get("value")
    if not isinstance(value, str) or not value.strip() or value != path[-1]["text"].get("value"):
        raise CandidateError("label_text_missing_or_mismatch")
    within = False if False in own_values else True if all(x is True for x in own_values) else None
    return LabelBinding(recording.identity, recording.time_span, control, owner_slot, label_address,
                        value, tuple(_number(n["display_address"]) for n in path), within,
                        recording.reference(), _number(path[0]["display_address"]))


def bind_qualified_class(recording: NativeRecording, *, traits: int, traits_owner_slot: int) -> ClassBinding:
    """Full custom Traits name+namespace evidence; a leaf string alone fails."""
    if _u(recording, traits, 8, traits_owner_slot, traits, 0xE8) - recording.module_base != 0x04DFC0B0:
        raise CandidateError("class_traits_type_mismatch")
    namespace = _u(recording, traits + 0xD8, 8, traits_owner_slot, traits, 0xE8)
    name_node = _u(recording, traits + 0xE0, 8, traits_owner_slot, traits, 0xE8)
    name = _string(recording, name_node, traits + 0xE0)
    uri_node = _u(recording, namespace + 0x38, 8, traits + 0xD8, namespace, 0x40)
    uri = _string(recording, uri_node, namespace + 0x38)
    if not name:
        raise CandidateError("class_name_empty")
    return ClassBinding(recording.identity, recording.time_span, traits,
                        f"{uri}::{name}" if uri else name, recording.reference())


def replay_menu_probe(probe_directory: str | Path, *, tree_path: str | Path,
                      tree_reads_path: str | Path) -> dict:
    """Offline regression with independent agent-view expectations, if recorded.

    This comparison is evidence about the particular recordings, not live menu
    support. Labels may come from an older capture and retain that limitation.
    """
    directory = Path(probe_directory)
    artifact_path = directory / "controls.json"
    artifact_bytes = artifact_path.read_bytes()
    artifact = json.loads(artifact_bytes)
    recording = NativeRecording.load(directory / "reads.jsonl")
    if (artifact.get("source") != "native_research" or artifact.get("kind") != "named_control_fields"
            or artifact.get("runtime_semantics") is not None
            or ProcessIdentity.from_game(artifact["build_id"], artifact["game"]) != recording.identity):
        raise CandidateError("probe_identity_mismatch")
    tree = json.loads(Path(tree_path).read_text(encoding="utf-8-sig"))
    tree_recording = NativeRecording.load(tree_reads_path)
    validator = MenuCandidateValidator(recording, session_id=artifact["session_id"])
    candidates = []
    for control in artifact["controls"]:
        label = bind_scenegraph_label(tree, tree_recording, _number(control["display"]), _number(control["owner_slot"]))
        catalog = artifact["catalogs"].get(str(_number(control["traits"])))
        if catalog is None:
            raise CandidateError("catalog_missing")
        candidates.append(validator.validate(control, catalog, label=label))
    if len({c.display for c in candidates}) != len(candidates):
        raise CandidateError("duplicate_control")
    focused = [c.label.text for c in candidates if c.value("_isFocused") is True and c.label]
    comparison = {"state": "unknown", "reason": "independent_expectation_not_recorded"}
    expected_path = directory / "agent-observation.json"
    if expected_path.is_file():
        expected_raw = expected_path.read_bytes()
        expected = json.loads(expected_raw)
        explicitly_research = expected.get("product_source") is False or expected.get("product_eligible") is False
        if (expected.get("source") != "visual" or expected.get("observer") != "root-agent-direct-view"
                or expected.get("independent_of_native_output") is not True or not explicitly_research
                or expected.get("product_source") is True or expected.get("product_eligible") is True
                or not isinstance(expected.get("observed_focus"), str)):
            raise CandidateError("independent_expectation_invalid")
        _time(expected["recorded_at"])
        comparison = {"state": "match" if len(focused) == 1 and focused[0].casefold() == expected["observed_focus"].casefold()
                      else "mismatch", "expected_focus": expected["observed_focus"],
                      "screen_reported_by_agent": expected.get("screen", expected.get("observed_screen")),
                      "artifact": str(expected_path), "sha256": hashlib.sha256(expected_raw).hexdigest(),
                      "scope": "independent direct-view record compared with historical native candidates"}
    return {"schema": 1, "source": "native_research", "kind": "menu_candidate_replay",
            "artifact": str(artifact_path), "artifact_sha256": hashlib.sha256(artifact_bytes).hexdigest(),
            "candidates": [candidate.to_dict() for candidate in candidates], "focused_labels": focused,
            "comparison": comparison, "product_eligible": False, "runtime_semantics": None,
            "lifetime": "unproven", "support_registered": False}
