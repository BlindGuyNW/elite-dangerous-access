"""Read a Home row's current named TextField using its cold typed layout."""
from dataclasses import dataclass
import struct

from native.as3_catalog import decode_slot_rows
from native.current_menu_content import _Project
from native.current_menu_probe import BUILD_ID, VT, number, u64
from native.current_read_fence import CurrentReadFence
from native.current_root_name_counter_fence import _same_cold_candidate
from native.home_discovery import HOME_LABEL_SKIN, HomeDiscoveryPacket, MAX_ROWS, ROW_CLASSES
from native.late_text_probe import read_late_text_batch
from native.module_watch import ModuleWatchReads


def _require(condition, reason):
    if not condition:
        raise ValueError('current_home_fast_label_' + reason)


def _pointer(value):
    _require(0 < value < 1 << 47 and not value & 7, 'pointer_invalid')
    return value


@dataclass(frozen=True)
class _Instance:
    as3: int
    traits: int
    display: int
    owner_slot: int
    class_name: str | None

    @classmethod
    def from_item(cls, item, *, text=False):
        current = _Project.item(item, text=text)
        return cls(*(_pointer(current[key]) for key in ('as3', 'traits', 'display', 'owner_slot')),
                   current.get('class'))

    def as_item(self):
        item = {'as3': self.as3, 'traits': self.traits, 'display': self.display, 'owner_slot': self.owner_slot}
        if self.class_name is not None:
            item['class'] = self.class_name
        return item


@dataclass(frozen=True)
class HomeLabelPlan:
    session: object
    baseline_packet_id: int
    row: _Instance
    skin: _Instance
    text: _Instance
    bindings: tuple
    path: tuple[int, ...]


@dataclass(frozen=True)
class HomeLabelRead:
    row: dict
    skin: dict
    text_item: dict
    text: str


class _ColdLabelReads:
    def __init__(self, io):
        self.saved = io.saved
        self.limits = io.limits
        self.base = io.session.module_base
        self.trait_headers = {}
        for key, raw in io.saved.items():
            at, size, slot, owner, span = key
            if at == owner + 0x28 and size == 32 and span == 0x48:
                self.trait_headers.setdefault(owner, []).append((slot, raw))

    def read(self, *key):
        raw = self.saved.get(key)
        _require(type(raw) is bytes and len(raw) == key[1], 'cold_read_missing')
        return raw

    def binding(self, owner, field, name, destination):
        proof = field['binding']
        offset, row_address = (number(proof[key]) for key in ('offset', 'row_address'))
        pointer = owner.as3 + offset
        _require(field['via'] == name and proof['type'] == 'reference_wrapper'
                 and 0x90 <= offset <= 65528 and not offset & 7
                 and number(proof['value']) == destination.as3 and pointer == destination.owner_slot,
                 'cold_field_disagrees')
        field_key = pointer, 8, owner.owner_slot, owner.as3, offset + 8
        _require(u64(self.read(*field_key)) == destination.as3, 'cold_named_reference_disagrees')

        # Discovery can use another row's Traits alias for a shared class.
        # Keep that exact owned declaration path. The selected instance
        # independently proves it is still bound to these same Traits.
        trait_type = struct.pack('<Q', self.base + 0x04dfc0b0)
        headers = {slot: raw for slot, raw in self.trait_headers[owner.traits]
                   if self.saved.get((owner.traits, 8, slot, owner.traits, 0x48)) == trait_type}
        first, = set(headers.values())
        _require(type(first) is bytes and len(first) == 32, 'cold_traits_header_width')
        slot = owner.as3 + 0x28 if owner.as3 + 0x28 in headers else next(iter(headers))
        container, expected, span = owner.traits + 0x28, owner.traits, 0x48
        checks = [((owner.traits, 8, slot, owner.traits, 0x48), trait_type)]
        seen = set()
        raw = first
        while container and container not in seen and len(seen) < self.limits.max_trait_depth:
            seen.add(container)
            checks.append(((container, 32, slot, expected, span), raw))
            _, parent, array, count = struct.unpack('<4Q', raw)
            _require(0 <= count <= 1024, 'cold_traits_slot_count')
            if array <= row_address < array + count * 64:
                _require((row_address - array) % 64 == 0, 'cold_traits_slot_alignment')
                row_key = row_address, 64, container + 16, array, count * 64
                row = self.read(*row_key)
                decoded, = decode_slot_rows(row, 0)
                name_node = _pointer(decoded['name_node'])
                _require(decoded['storage_kind'] == 3 and decoded['offset_or_index'] == offset,
                         'cold_field_layout_disagrees')
                header = self.read(name_node, 40, row_address, name_node, 40)
                body, length = u64(header), struct.unpack_from('<I', header, 32)[0]
                _require(length == len(name) and self.read(body, length, name_node, body, length) == name.encode(),
                         'cold_field_name_disagrees')
                return (*checks, (row_key, row), (field_key, struct.pack('<Q', destination.as3)))
            if not parent:
                break
            container, slot, expected, span = parent, container + 8, parent, 32
            raw = self.read(container, 32, slot, expected, span)
        raise ValueError('current_home_fast_label_cold_declaration_missing')


def _display_node(read_many, display, owner_slot, base, kind):
    owner = owner_slot, display, 0xe8
    vtable, parent, flags = read_many(((display, 8, *owner), (display + 0x38, 8, *owner),
                                       (display + 0x6a, 4, *owner)))
    _require(u64(vtable) == base + VT[kind], 'display_type_changed')
    _require(int.from_bytes(flags[:2], 'little') & 0x4000, 'display_hidden')
    return u64(parent), flags[3]


def _path(read, path, owner_slot, base, *, read_many=None):
    """Join each current child to its current owned parent array."""
    if read_many is None:
        def read_many(keys):
            return tuple(read(*key) for key in keys)

    for index, (child, parent) in enumerate(zip(path, path[1:])):
        kind = 'text' if index == 0 else 'container'
        actual, bridge = _display_node(read_many, child, owner_slot, base, kind)
        _require(actual == parent, 'display_parent_changed')
        child_parent = child + 0x38
        header = parent + 0xd8
        array, count = struct.unpack('<2Q', read(header, 16, child_parent, parent, 0xe8))
        _require(1 <= count <= 256, 'display_members_count')
        size = count * 16
        raw = read(_pointer(array), size, header, array, size)
        children = tuple(_pointer(u64(raw, start)) for start in range(0, size, 16))
        _require(len(set(children)) == count and child in children
                 and not set(children).intersection(path[index + 1:]), 'display_membership_changed')
        member = array + 16 * children.index(child)
        _require(_display_node(read_many, child, member, base, kind) == (parent, bridge), 'display_member_owner_changed')
        owner_slot = child_parent
    _display_node(read_many, path[-1], owner_slot, base, 'container')


def _compile_row(cold, row, root, session, packet):
    skin = _Instance.from_item(row['skin'])
    text = _Instance.from_item(row['label_instance'], text=True)
    control = _Instance.from_item(row)
    source = row['label_source']
    named_skin, named_label = source['named_path']
    path = tuple(_pointer(number(value)) for value in source['display_path_to_root'])
    _require(control.class_name in ROW_CLASSES and skin.class_name == HOME_LABEL_SKIN
             and source['source'] == 'current_named_text_field_pending_late_body_read'
             and named_label['native_text_instance_verified'] is True
             and _Instance.from_item(named_skin['instance']) == skin
             and _Instance.from_item(named_label['instance'], text=True) == text
             and _Instance.from_item(source['text_field'], text=True) == text
             and len(path) <= cold.limits.max_depth and len(set(path)) == len(path)
             and path[0] == text.display and path[-1] == root
             and 0 < path.index(skin.display) < path.index(control.display), 'cold_path_disagrees')
    label_path = path[:path.index(control.display) + 1]
    graph = HomeDiscoveryPacket(cold, cold.base)
    for item in (control, skin, text):
        graph.instance(item.as3, item.owner_slot, expected=item.as_item(), text=item is text)
    _path(cold.read, label_path, text.as3 + 0x88, cold.base)
    bindings = (*cold.binding(control, named_skin, '_skin', skin),
                *cold.binding(skin, named_label, 'labelField', text))
    return HomeLabelPlan(session, packet, control, skin, text, tuple(dict(bindings).items()), label_path)


def _compile(io, report, fence):
    candidate = _same_cold_candidate(io, report)
    session, packet = io.session, io.module_packet_id
    _require(candidate is not None and type(fence) is CurrentReadFence and not fence.retired
             and fence.session is session and fence.baseline_packet_id == packet and session.packet_id is None
             and report['complete'] is True and report['build_id'] == session.build_id == BUILD_ID
             and report['packet_end']['validated'] is True and report['packet_end']['pending'] is False,
             'cold_packet_unverified')
    details = candidate['details']
    home = details['artifacts']['home-summary.json']
    rows = home['controls']
    _require(candidate['root_class'] == 'MainMenuApp' and candidate['target_mask_and_gate_pass'] is True
             and details['menu_state'] == 'supported_home' and details['named_and_content_focus_agree'] is True
             and details['menu']['current_root_view_links_verified'] is True
             and 1 <= len(rows) <= MAX_ROWS and len(rows) == details['menu']['current_renderer_count'],
             'cold_scope_unverified')
    root = _pointer(number(candidate['chain']['root']))
    cold = _ColdLabelReads(io)
    plans = []
    for row in rows:
        try:
            plan = _compile_row(cold, row, root, session, packet)
        except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError, struct.error):
            plan = None
        plans.append(plan)
    return tuple(plans) if any(plan is not None for plan in plans) else None


def compile_home_labels(io, report, fence):
    """Enroll row-aligned identities and declarations with no cached text."""
    try:
        return _compile(io, report, fence)
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError, struct.error):
        return None


def read_home_label(io, plan, *, focus_owner_slots=(), guard=lambda: None):
    """Read a joined current label provisionally in the caller's open packet."""
    session, packet = io.session, io.session.packet_id
    _require(type(io) is ModuleWatchReads and type(plan) is HomeLabelPlan and session is plan.session
             and session.build_id == BUILD_ID and type(packet) is int and packet > plan.baseline_packet_id
             and not session.closed and not session.connection_failed, 'fresh_reader_required')

    def path_read(*key):
        # Membership is re-derived in each pass. Only the documented path
        # and typed owners are compared, even when siblings or storage move.
        raw = io.call('read', list(key), lambda: session.read(*key))
        _require(type(raw) is bytes and len(raw) == key[1], 'path_read_width')
        return raw

    def path_reads(keys):
        return io.read_heap_values(keys, guard=guard, read=path_read)

    def check_bindings(bindings, reason):
        _require(bool(bindings), reason)
        keys, expected = zip(*bindings)
        _require(io.read_heap_values(keys, guard=guard) == expected, reason)

    original_phase = io.phase
    try:
        io.phase = 'home_fast_label_structure'
        graph = HomeDiscoveryPacket(io, session.module_base)
        graph.instance(plan.row.as3, plan.row.owner_slot, expected=plan.row.as_item())
        for owner in focus_owner_slots:
            graph.instance(plan.row.as3, _pointer(owner), expected=plan.row.as_item())
        check_bindings(plan.bindings, 'current_binding_changed')
        graph.instance(plan.skin.as3, plan.skin.owner_slot, expected=plan.skin.as_item())
        text_item = graph.instance(plan.text.as3, plan.text.owner_slot, expected=plan.text.as_item(), text=True)
        _path(path_read, plan.path, plan.text.as3 + 0x88, session.module_base, read_many=path_reads)

        # The joined owned declaration, instance and display checks above
        # are this reader's structural precheck before reading the late text.
        io.phase = 'end_recheck'
        label, = read_late_text_batch([(graph, text_item)], io=io)
        value = label['text']
        _require(label['dependency_rechecks_complete'] is True and label['native_packet_id'] == packet
                 and type(value) is str and 0 < len(value) <= 4096 and '\0' not in value, 'text_unverified')

        io.phase = 'home_fast_label_late_structure'
        _path(path_read, plan.path, plan.text.as3 + 0x88, session.module_base, read_many=path_reads)
        check_bindings(tuple(reversed(plan.bindings)), 'late_binding_changed')
        _require(io.session is session and session.packet_id == packet, 'native_packet_changed')
        return HomeLabelRead(plan.row.as_item(), plan.skin.as_item(), plan.text.as_item(), value)
    finally:
        io.phase = original_phase
