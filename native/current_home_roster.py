"""Retain the owned Home graph from one completed cold packet."""
from copy import deepcopy
from dataclasses import dataclass
import struct
from types import SimpleNamespace

from native.current_menu_probe import number, u64
from native.current_read_fence import CurrentReadFence, _home_focus_read
from native.current_root_name_counter_fence import _same_cold_candidate
from native.help_menu_probe import VT
from native.home_discovery import HomeDiscoveryPacket, MAX_ROWS, ROW_CLASSES


def _require(condition, reason):
    if not condition:
        raise ValueError('current_home_roster_' + reason)


def _word(value, size=8):
    return number(value).to_bytes(size, 'little')


def _identity(item):
    return tuple(number(item[key]) for key in ('as3', 'traits', 'display'))


def _retained_row(item):
    return {key: deepcopy(item[key]) for key in ('as3', 'traits', 'display', 'owner_slot', 'display_owner_slot', 'class')}


@dataclass(frozen=True)
class HomeRosterSample:
    index: int
    values: tuple[bytes, ...]


@dataclass(frozen=True)
class HomeRoster:
    session: object
    baseline_packet_id: int
    chain: dict
    rows: tuple[dict, ...]
    _addresses: tuple[int, ...]
    _fixed: tuple[tuple[tuple[int, ...], bytes], ...]
    _selection: tuple[tuple[int, ...], ...]
    _flags: tuple[tuple[int, ...], ...]
    _short_fixed: tuple[tuple[tuple[int, ...], bytes], ...] = ()

    @property
    def focus_owner_slots(self):
        return tuple(key[0] for key in self._selection)

    def sample(self, read_many, *, reverse=False, short=False):
        """Sample the current owned graph. The caller owns the reader and packet."""
        fixed = self._short_fixed if short else self._fixed
        _require(not short or bool(fixed), 'short_scope_unavailable')
        keys = tuple(key for key, _ in fixed) + self._selection + self._flags
        raw = read_many(keys[::-1] if reverse else keys)
        _require(type(raw) is tuple and len(raw) == len(keys), 'sample_shape')
        if reverse:
            raw = raw[::-1]
        _require(all(type(value) is bytes and len(value) == key[1]
                     for value, key in zip(raw, keys)), 'sample_width')
        fixed_count = len(fixed)
        _require(all(current == expected for current, (_, expected) in
                     zip(raw[:fixed_count], fixed)), 'scope_changed')
        manager, renderer = raw[fixed_count:fixed_count + 2]
        flags = raw[fixed_count + 2:]
        _require(all(value in (b'\0', b'\1') for value in flags) and flags.count(b'\1') == 1,
                 'selection_not_unique')
        index = flags.index(b'\1')
        _require(manager == renderer == _word(self._addresses[index]), 'selection_disagrees')
        return HomeRosterSample(index, raw)


class _ColdSource:
    def __init__(self, io):
        self.io = io
        self.fixed = {}
        self.short = {}

    def read(self, *key):
        raw = self.io.saved.get(key)
        _require(type(raw) is bytes and len(raw) == key[1], 'cold_owned_read_missing')
        return raw

    def fix(self, key, expected=None):
        raw = self.read(*key)
        _require(expected is None or raw == expected, 'cold_owned_value_disagrees')
        self.fixed[key] = raw
        return raw

    def typed_field(self, graph, item, name, kind, value, *, fixed=True):
        owner, traits, _ = _identity(item)
        owner_slot = number(item['owner_slot'])
        proof = graph.used_bindings[traits, name, kind]
        _require(hex(owner) in proof['instances'], 'cold_field_owner_missing')
        row_address, offset = number(proof['row_address']), number(proof['offset'])
        declaration_owner = number(proof['instances'][0])
        self.fix((traits, 8, declaration_owner + 0x28, traits, 0x48))
        anchor, expected_owner, span = declaration_owner + 0x28, traits, 0x48
        for container in graph.current_catalogs[traits]['containers']:
            address, array = (number(container[key]) for key in ('address', 'slot_array'))
            count = container['own_count']
            self.fix((address, 32, anchor, expected_owner, span))
            if array <= row_address < array + count * 64:
                self.fix((row_address, 64, address + 16, array, count * 64),
                         bytes.fromhex(proof['raw_hex']))
                break
            anchor, expected_owner, span = address + 8, number(container['parent_container']), 32
        else:
            raise ValueError('current_home_roster_cold_binding_missing')
        size = 1 if kind == 'boolean' else 8
        key = owner + offset, size, owner_slot, owner, offset + size
        encoded = _word(value, size) if type(value) is not bool else bytes([value])
        _require(self.read(*key) == encoded, 'cold_typed_field_disagrees')
        if fixed:
            self.short[key] = self.fix(key)
        return key

    def children(self, graph, node, child, canonical_slot, *, short=False):
        display = node['address']
        possible = ((display + 0xd8, 16, slot, display, 0xe8)
                    for slot in (canonical_slot, child + 0x38, node['owner_slot']) if slot is not None)
        key = next((key for key in possible if key in self.io.saved), None)
        _require(key is not None, 'cold_child_header_owner_missing')
        array, count = struct.unpack('<2Q', self.fix(key))
        _require(1 <= count <= graph.io.limits.max_children, 'cold_child_count')
        size = count * 16
        array_key = array, size, display + 0xd8, array, size
        raw = self.fix(array_key)
        if short:
            self.short[key], self.short[array_key] = self.fixed[key], raw
        return {u64(raw, offset): array + offset for offset in range(0, size, 16)}

    def topology(self, graph, chain, items, *, short_parents):
        root = number(chain['root'])
        self.fix((root, 8, number(chain['root_owner_slot']), root, 0xe8), _word(graph.base + VT['container']))
        arrays = {}
        canonical = {number(item['display']): number(item['as3']) + 0x88 for item in items}
        for item in items:
            owner, traits, display = _identity(item)
            slot = number(item['owner_slot'])
            vtable = self.fix((owner, 8, slot, owner, 0x90))
            _require(u64(vtable) - graph.base in (0x04e15b00, 0x04e15998), 'cold_instance_type')
            self.fix((owner + 0x28, 8, slot, owner, 0x90), _word(traits))
            self.fix((owner + 0x88, 8, slot, owner, 0x90), _word(display))
            node = graph.nodes[display]
            index = node['bridge_index']
            bridge = self.fix((display + index * 4, 32, owner + 0x88, display, 0x500))
            _require(index and u64(bridge) == graph.base + VT['movieclip_bridge'] and
                     (u64(bridge, 16) or u64(bridge, 8)) == owner and u64(bridge, 24) == display,
                     'cold_display_backlink')
            while display != root:
                current = graph.nodes[display]
                parent = current['parent']
                if parent not in arrays:
                    arrays[parent] = self.children(graph, graph.nodes[parent], display, canonical.get(parent),
                                                   short=parent in short_parents)
                slot = arrays[parent][display]
                self.fix((display, 8, slot, display, 0xe8), _word(graph.base + VT['container']))
                self.fix((display + 0x38, 8, slot, display, 0xe8), _word(parent))
                display = parent


def _compile(io, report, fence):
    candidate = _same_cold_candidate(io, report)
    _require(candidate is not None and type(fence) is CurrentReadFence and not fence.retired and
             fence.session is io.session and io.session.packet_id is None and
             fence.baseline_packet_id == io.module_packet_id and report['complete'] is True and
             report['candidate_count'] == 1 and report['request_count'] == io.count and
             report['packet_end']['pending'] is False and report['packet_end']['validated'] is True,
             'cold_packet_unverified')
    details = candidate['details']
    chain = candidate['chain']
    menu = details['menu']
    home = details['artifacts']['home-summary.json']
    _require(candidate['root_class'] == 'MainMenuApp' and candidate['target_mask_and_gate_pass'] is True and
             details['menu_state'] == menu['status'] == 'supported_home' and
             menu['view_class'] == 'components.panels::Home' and details['named_and_content_focus_agree'] is True and
             menu['current_root_view_links_verified'] is True and menu['chain'] == home['chain'] == chain,
             'cold_scope_unverified')

    # Replay the existing typed discovery over the completed cold ledger. It
    # derives the exact declarations for navigation scope fields whose role
    # and owner cannot be taken from the focus-chain display description alone.
    cold = _ColdSource(io)
    replay = SimpleNamespace(read=cold.read, limits=io.limits,
                             pending_late_texts=[], pending_text_validators=[])
    graph = HomeDiscoveryPacket(replay, io.session.module_base)
    method_groups = details['input_route']['root_methods']['catalog']['containers']
    full_nodes = frozenset(number(row['name_node']) for group in method_groups for row in group['slots']
                           if row['storage_kind'] == 11) - {0}
    rows = tuple(home['controls'])
    focused_as3 = menu['focused_candidate']['as3']
    labels_enrolled = any(row['as3'] != focused_as3 and 'label_source' in row for row in rows)
    recollected = graph.collect_current_chain(chain, defer_text=True, focused_text_only=True,
                                             _slot_name_full_header_nodes=full_nodes,
                                             _enroll_label_fields=labels_enrolled)
    reread = graph.artifacts['home-summary.json']
    _require(recollected['status'] == 'supported_home' and 1 <= len(rows) <= MAX_ROWS and
             len(rows) == menu['current_renderer_count'] == home['current_renderer_count'] and
             tuple(map(_retained_row, reread['controls'])) == tuple(map(_retained_row, rows)),
             'cold_roster_disagrees')

    graph_items = ('root_app', 'content', 'view_container', 'inner', 'panel', 'navigation',
                   'renderer_container', 'renderer_inner')
    _require(_identity(candidate['root']) == _identity(reread['root_app']) and
             all(_identity(home[key]) == _identity(reread[key]) for key in graph_items), 'cold_graph_disagrees')
    short_parents = {number(reread[key]['display']) for key in ('inner', 'renderer_inner')}
    cold.topology(graph, chain, tuple(reread[key] for key in graph_items) + tuple(reread['controls']),
                  short_parents=short_parents)
    for parent, field, child in (
            ('root_app', 'content', 'content'), ('content', 'viewContainer', 'view_container'),
            ('view_container', '_content', 'inner'), ('panel', 'navigation', 'navigation'),
            ('navigation', '_rendererContainer', 'renderer_container'),
            ('renderer_container', '_content', 'renderer_inner'),
            ('navigation', '_mostRecentlyFocusedChild', 'renderer_container')):
        cold.typed_field(graph, reread[parent], field, 'reference_wrapper', reread[child]['as3'])
    for owner, name, value in (
            ('root_app', 'isOpen', True), ('root_app', 'isClosing', False),
            ('navigation', '_isFocused', False), ('navigation', '_isChildFocused', True),
            ('renderer_container', '_isFocused', False), ('renderer_container', '_isChildFocused', True)):
        cold.typed_field(graph, reread[owner], name, 'boolean', value)

    manager_focus = _home_focus_read(io, report)
    _require(manager_focus is not None and manager_focus == fence._home_focus_read, 'cold_focus_disagrees')
    manager_key, selected = manager_focus
    _require(_word(recollected['focused_candidate']['as3']) == selected, 'cold_selected_row_disagrees')
    for name, size in (('_focusLockedGlobally', 1), ('_focusLockedAbove', 8)):
        field = details['focus_input_scope']['current_fields'][name]
        _require(field['current_qname_pointer_identity_verified'] is True and
                 field['binding']['name'] == name and field['binding']['storage_kind'] == (5 if size == 1 else 3),
                 'cold_focus_lock_binding')
        address, slot, owner = (number(field[key]) for key in ('address', 'owner_slot', 'owner'))
        _require((slot, owner, field['span']) == manager_key[2:] and
                 address == owner + field['binding']['offset_or_index'] and bytes.fromhex(field['raw_hex']) == bytes(size),
                 'cold_focus_lock_owner')
        key = address, size, slot, owner, field['span']
        cold.short[key] = cold.fix(key, bytes(size))

    renderer_key = cold.typed_field(graph, reread['renderer_container'], '_mostRecentlyFocusedChild',
                                   'reference_wrapper', recollected['focused_candidate']['as3'], fixed=False)
    flags = tuple(cold.typed_field(graph, row, '_isFocused', 'boolean', row['values']['_isFocused'], fixed=False)
                  for row in reread['controls'])
    addresses = tuple(_identity(row)[0] for row in rows)
    _require(len(set(addresses)) == len(rows) and all(row['class']['qualified_name'] in ROW_CLASSES for row in rows),
             'cold_rows_ambiguous')
    roster = HomeRoster(io.session, fence.baseline_packet_id, deepcopy(chain), tuple(map(_retained_row, rows)), addresses,
                        tuple(cold.fixed.items()), (manager_key, renderer_key), flags, tuple(cold.short.items()))
    roster.sample(lambda keys: tuple(cold.read(*key) for key in keys))
    return roster


def compile_home_roster(io, report, fence):
    """Compile on the cold reader only. Missing or unclassified evidence falls back."""
    try:
        return _compile(io, report, fence)
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError, struct.error):
        return None
