"""Research Help HMenu references, membership, focus and current primary labels.

Only a coordinator may open the owned read-only collector. This module sends no
input, invokes no VM method and produces no NVDA/product event. The display walk
follows parent links and verifies membership; decorative children are not visited.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import struct
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT))
from native.as3_catalog import qualified_class_name
from native.current_menu_probe import (BUILD_ID, Limits, MenuPacket, VT,
    identity_key, number, require_current_state, state_key, u64, utc)
from native.menu_watch_probe import (BatchWatchSession, NarrowMenu, SavedReads,
    WatchPlan, WatchReads, catalogs_in, parse_time)

TEXT_INSTANCE_VTABLE = 0x04eca5e0
TEXT_BRIDGE_VTABLE = 0x04ea30c8
VECTOR_OBJECT_VTABLE = 0x04eb0f40
VECTOR_STORAGE_VTABLE = 0x04eb0638


@dataclass
class HelpPlan:
    panel: dict
    renderers: dict
    skins: dict
    supplemental: list
    game: dict
    session_id: str
    module_base: int
    max_age: float = 300
    provenance: dict | None = None

    # The shared method checks catalog ambiguity and bounds, without a process.
    catalog = WatchPlan.catalog
    check_age = WatchPlan.check_age

    def __post_init__(self):
        for source in (self.panel, self.renderers, self.skins):
            if (source.get('complete') is not True or source.get('product_eligible') is not False or
                    source.get('session_id') != self.session_id or
                    identity_key(source.get('game')) != identity_key(self.game) or
                    source.get('build_id', BUILD_ID) != BUILD_ID):
                raise ValueError('help_plan_source_identity_or_completion_invalid')
        if (not math.isfinite(self.max_age) or not 1 <= self.max_age <= 3600 or
                not 0 < self.module_base < 2**64 or len(self.panel.get('panels', [])) != 1 or
                not 1 <= len(self.renderers.get('controls', [])) <= 32 or
                self.skins.get('chain') != self.panel.get('chain')):
            raise ValueError('help_plan_shape_or_age_invalid')
        self.all_catalogs = [catalog for source in (self.renderers, self.skins, *self.supplemental)
                             for catalog in catalogs_in(source)]
        panels = self.panel['panels']
        if panels[0].get('class', {}).get('qualified_name') != 'components.panels::HMenuPanel':
            raise ValueError('help_plan_does_not_describe_hmenu_panel')
        nodes = self.renderers.get('nodes', [])
        if (len(nodes) != 2 or number(nodes[0]['as3']) != number(panels[0]['as3']) or
                nodes[1].get('class', {}).get('qualified_name') != 'core.components::HMenu'):
            raise ValueError('help_plan_menu_reference_missing')
        self.menu = nodes[1]
        discovered = self.renderers.get('discovered_nodes', [])
        roots = [item for item in discovered if item.get('path') == []]
        if len(roots) != 1 or number(roots[0]['owner_slot']) <= 0x88:
            raise ValueError('help_plan_renderer_container_missing')
        self.renderer_container = {'as3': number(roots[0]['owner_slot']) - 0x88,
                                   'display': number(roots[0]['address'])}
        self.row_traits = {number(item['traits']) for item in self.renderers['controls']}
        self.skin_traits = {number(item['skin_traits']) for item in self.skins.get('controls', [])}
        if not self.skin_traits:
            raise ValueError('help_plan_skin_metadata_missing')
        for item in self.renderers['controls']:
            if item.get('class', {}).get('qualified_name') != 'components::HMenuGlowButton':
                raise ValueError('help_plan_renderer_class_unknown')
        # The count above bounds a source artifact. Runtime count is read afresh
        # and need not equal it; no four-row product assumption is encoded.
        self.finished = min(parse_time(source['finished_at']) for source in (self.panel, self.renderers, self.skins))
        self.monotonic_origin = time.monotonic()
        self.age_at_origin = (datetime.now(timezone.utc) - self.finished).total_seconds()
        self.provenance = self.provenance or {}
        self.check_age()


class HelpPacket:
    # Reuse the exact current Traits/container/row/name/type verifier from watch.
    binding = NarrowMenu.binding

    def __init__(self, plan, io, base):
        self.plan, self.io, self.base = plan, io, base
        self.menu = MenuPacket(io, base, [])
        self.bindings, self.classes, self.nodes, self.parent_paths = {}, {}, {}, {}

    def _can_batch(self):
        return (
            callable(getattr(self.io, 'read_many', None))
            and getattr(getattr(self.io, 'session', None), 'supports_read_batch', False) is True
        )

    def display(self, address, owner_slot, *, expected_type=None):
        if not address or address & 7:
            raise ValueError('display_reference_null_or_tagged')
        vt = u64(self.io.read(address, 8, owner_slot, address, 0xe8)) - self.base
        if vt not in (VT['container'], VT['text']) or expected_type is not None and vt != expected_type:
            raise ValueError('display_type_unverified')
        if self._can_batch():
            parent_raw, flags = self.io.read_many((
                (address + 0x38, 8, owner_slot, address, 0xe8),
                (address + 0x6a, 4, owner_slot, address, 0xe8),
            ))
            parent = u64(parent_raw)
        else:
            parent = u64(self.io.read(address + 0x38, 8, owner_slot, address, 0xe8))
            flags = self.io.read(address + 0x6a, 4, owner_slot, address, 0xe8)
        node = {'address': address, 'owner_slot': owner_slot, 'vtable_rva': vt,
                'parent': parent, 'own_visible': bool(int.from_bytes(flags[:2], 'little') & 0x4000),
                'bridge_index': flags[3], 'kind': 'text' if vt == VT['text'] else 'container'}
        if address in self.nodes:
            old = self.nodes[address]
            if any(old[key] != node[key] for key in ('vtable_rva', 'parent', 'own_visible', 'bridge_index')):
                raise ValueError('display_changed_between_owner_paths')
        else:
            self.nodes[address] = node
        return node

    def from_display(self, address, owner_slot, *, expected=None, wanted_class=None):
        node = self.display(address, owner_slot, expected_type=VT['container'])
        index = node['bridge_index']
        if not index:
            raise ValueError('display_has_no_as3_bridge')
        interface = address + index * 4
        raw = self.io.read(interface, 32, owner_slot, address, 0x500)
        s = u64(raw, 16) or u64(raw, 8)
        slot = interface + (16 if u64(raw, 16) else 8)
        if (u64(raw) != self.base + VT['movieclip_bridge'] or u64(raw, 24) != address or not s or s & 7):
            raise ValueError('display_as3_bridge_unverified')
        return self.instance(s, slot, expected=expected, wanted_class=wanted_class,
                             expected_display=address, _verified_node=node)

    def instance(self, s, owner_slot, *, expected=None, wanted_class=None, expected_display=None, text=False,
                 _verified_node=None):
        if not s or s & 7:
            raise ValueError('as3_reference_null_or_tagged')
        permitted = (TEXT_INSTANCE_VTABLE,) if text else (0x04ec3fe0, 0x04ec3e78)
        vt = u64(self.io.read(s, 8, owner_slot, s, 0x90)) - self.base
        if vt not in permitted:
            raise ValueError('as3_instance_type_unverified')
        if self._can_batch():
            traits_raw, d_raw = self.io.read_many((
                (s + 0x28, 8, owner_slot, s, 0x90),
                (s + 0x88, 8, owner_slot, s, 0x90),
            ))
            traits = u64(traits_raw)
            d = u64(d_raw)
        else:
            traits = u64(self.io.read(s + 0x28, 8, owner_slot, s, 0x90))
            d = u64(self.io.read(s + 0x88, 8, owner_slot, s, 0x90))
        if not traits or traits & 7:
            raise ValueError('as3_traits_reference_invalid')
        if expected is not None and any(number(expected[key]) != actual for key, actual in
                (('as3', s), ('traits', traits), ('display', d))):
            raise ValueError('current_as3_identity_differs_from_plan')
        if expected_display is not None and d != expected_display:
            raise ValueError('as3_display_backlink_changed')
        if _verified_node is not None and not text and d == _verified_node['address']:
            # from_display already verified d's container vtable, flags, and movieclip_bridge
            # pointing to s and back to d, and we just verified s + 0x88 == d.
            node = _verified_node
        else:
            node = self.display(d, s + 0x88, expected_type=VT['text'] if text else VT['container'])
            index = node['bridge_index']
            if not index:
                raise ValueError('as3_display_bridge_absent')
            bridge = self.io.read(d + index * 4, 32, s + 0x88, d, 0x500)
            wanted_bridge = TEXT_BRIDGE_VTABLE if text else VT['movieclip_bridge']
            if (u64(bridge) != self.base + wanted_bridge or u64(bridge, 24) != d or
                    (u64(bridge, 16) or u64(bridge, 8)) != s):
                raise ValueError('as3_display_bridge_backlink_mismatch')
        item = {'as3': s, 'owner_slot': owner_slot, 'traits': traits, 'display': d,
                'instance_vtable_rva': vt, 'own_visible': node['own_visible']}
        if wanted_class:
            if traits not in self.classes:
                self.classes[traits] = qualified_class_name(self.io.read, build_id=BUILD_ID,
                    module_base=self.base, traits=traits, traits_owner_slot=s + 0x28)
            if self.classes[traits]['qualified_name'] != wanted_class:
                raise ValueError('current_class_not_expected_help_type')
            item['class'] = self.classes[traits]['qualified_name']
        return item

    def value(self, item, name, kind):
        s, slot, traits = item['as3'], item['owner_slot'], item['traits']
        offset = self.binding(traits, s, name, kind)
        size = {'boolean': 1, 'int32': 4, 'reference_wrapper': 8}[kind]
        raw = self.io.read(s + offset, size, slot, s, offset + size)
        value = int.from_bytes(raw, 'little', signed=kind == 'int32')
        if kind == 'boolean':
            if value not in (0, 1):
                raise ValueError('help_noncanonical_boolean')
            return bool(value)
        if kind == 'reference_wrapper' and (not value or value & 3):
            raise ValueError('help_reference_absent_or_tagged')
        return value

    def reference(self, item, name, *, expected=None, wanted_class=None, text=False):
        child = self.value(item, name, 'reference_wrapper')
        slot = item['as3'] + self.binding(item['traits'], item['as3'], name, 'reference_wrapper')
        return self.instance(child, slot, expected=expected, wanted_class=wanted_class, text=text)

    def children(self, node, *, maximum=256):
        if node['vtable_rva'] != VT['container']:
            raise ValueError('child_membership_owner_not_container')
        d, slot = node['address'], node['owner_slot']
        array, count = struct.unpack('<2Q', self.io.read(d + 0xd8, 16, slot, d, 0xe8))
        if count > maximum or count and (not array or array & 7):
            raise ValueError('current_child_array_invalid_or_too_large')
        raw = self.io.read(array, count * 16, d + 0xd8, array, count * 16) if count else b''
        values = [u64(raw, i * 16) for i in range(count)]
        if any(not child or child & 7 for child in values) or len(set(values)) != len(values):
            raise ValueError('current_child_array_null_tagged_or_duplicate')
        return [(child, array + i * 16) for i, child in enumerate(values)]

    def logical_renderers(self, menu, renderer, *, wanted_class='components::HMenuGlowButton'):
        """Join the current logical Vector to independent display membership.

        Build-locked native getter 0x00437e00 bounds index by P+0x60 and
        copies the 32-byte Value at [P+0x58] + index*32. It is never called.
        Display child order is rendering order and is not a logical index.
        """
        pointer = self.value(menu, '_visibleItemRenderers', 'reference_wrapper')
        owner_slot = menu['as3'] + self.binding(menu['traits'], menu['as3'],
                                               '_visibleItemRenderers', 'reference_wrapper')
        if pointer & 7:
            raise ValueError('hmenu_renderer_vector_pointer_unaligned')
        vt = u64(self.io.read(pointer, 8, owner_slot, pointer, 0x78)) - self.base
        storage_vt = u64(self.io.read(pointer + 0x40, 8, owner_slot, pointer, 0x78)) - self.base
        if vt != VECTOR_OBJECT_VTABLE or storage_vt != VECTOR_STORAGE_VTABLE:
            raise ValueError('hmenu_renderer_vector_type_unverified')
        # Other consumers use the full qword length; reject a nonzero upper
        # dword rather than silently truncating an unsupported representation.
        data, count = struct.unpack('<2Q', self.io.read(pointer + 0x58, 16, owner_slot, pointer, 0x78))
        if not 1 <= count <= 32 or not data or data & 7:
            raise ValueError('hmenu_renderer_vector_data_or_count_invalid')
        raw = self.io.read(data, count * 32, pointer + 0x58, data, count * 32)
        children = self.children(self.nodes[renderer['display']], maximum=32)
        if len(children) < count:
            raise ValueError('hmenu_logical_and_display_renderer_count_disagree')
        members = {d: (slot, index) for index, (d, slot) in enumerate(children)}
        if len(members) != len(children):
            raise ValueError('hmenu_display_renderer_membership_duplicated')
        rows, seen_instances, seen_displays, elements = [], set(), set(), []
        for index in range(count):
            value = raw[index * 32:(index + 1) * 32]
            flags, s = int.from_bytes(value[:4], 'little'), u64(value, 0x10)
            # Value kind 0xc has an AS3 instance payload at +0x10. A weak
            # Value (bit 0x200) requires a different lifetime path, unsupported.
            if flags & 0x1f != 0xc or flags & 0x200 or not s or s & 7:
                raise ValueError('hmenu_renderer_vector_value_not_strong_instance')
            if s in seen_instances:
                raise ValueError('hmenu_renderer_vector_duplicate_instance')
            seen_instances.add(s)
            row = self.instance(s, data + index * 32 + 0x10,
                                wanted_class=wanted_class)
            d = row['display']
            if d not in members or d in seen_displays:
                raise ValueError('hmenu_logical_renderer_not_unique_current_display_member')
            seen_displays.add(d)
            slot, display_index = members[d]
            node = self.display(d, slot, expected_type=VT['container'])
            if node['parent'] != renderer['display']:
                raise ValueError('renderer_parent_backlink_changed')
            rows.append((row, slot, display_index))
            elements.append({'index_zero_based': index, 'value_address': hex(data + index * 32),
                'flags': hex(flags), 'as3': hex(s), 'display': hex(d),
                'display_child_index': display_index, 'display_owner_slot': hex(slot)})
        # The current Controls page retains hidden display children which
        # are absent from the logical visible-renderer Vector. Only explicitly
        # hidden, same-parent leftovers are excluded; a visible unlisted child
        # makes the relationship ambiguous and is never silently discarded.
        excluded = []
        for d, (slot, display_index) in members.items():
            if d in seen_displays:
                continue
            node = self.display(d, slot, expected_type=VT['container'])
            if node['parent'] != renderer['display'] or node['own_visible'] is not False:
                raise ValueError('hmenu_unlisted_child_not_verified_hidden')
            excluded.append({'display': hex(d), 'owner_slot': hex(slot),
                             'display_child_index': display_index, 'own_visible': False,
                             'reason': 'absent_from_visible_vector_and_explicitly_hidden'})
        return rows, {'address': hex(pointer), 'owner_slot': hex(owner_slot),
            'vtable_rva': hex(vt), 'storage_vtable_rva': hex(storage_vt), 'data': hex(data),
            'count': count, 'order_source': 'current_visible_item_renderers_vector',
            'current_display_membership_verified': True, 'elements': elements,
            'excluded_hidden_display_children': excluded}

    def ascend(self, child, ancestor, *, required=None):
        """Read parent pointers and child-array membership, never child objects."""
        if (child, ancestor) in self.parent_paths:
            path = self.parent_paths[child, ancestor]
        else:
            path, seen, current = [], set(), self.nodes[child]
            while True:
                d = current['address']
                if d in seen or len(path) >= self.io.limits.max_depth:
                    raise ValueError('display_parent_cycle_or_depth_exceeded')
                seen.add(d)
                path.append(current)
                if d == ancestor:
                    break
                parent = current['parent']
                if not parent or parent == d:
                    raise ValueError('display_not_under_expected_current_owner')
                parent_node = self.display(parent, d + 0x38, expected_type=VT['container'])
                membership = [(value, slot) for value, slot in self.children(parent_node) if value == d]
                if len(membership) != 1:
                    raise ValueError('current_parent_child_membership_missing')
                # Authenticate the child through the actual current parent slot too.
                self.display(d, membership[0][1], expected_type=current['vtable_rva'])
                current = parent_node
            self.parent_paths[child, ancestor] = path
        if required is not None and required not in {node['address'] for node in path}:
            raise ValueError('label_is_not_under_its_current_skin')
        if not all(node['own_visible'] for node in path):
            raise ValueError('help_ancestor_hidden')
        return path

    @staticmethod
    def report_instance(item):
        return {key: hex(item[key]) for key in ('as3', 'owner_slot', 'traits', 'display')} | {
            'class': item.get('class'), 'own_visible': item['own_visible']}

    def collect(self):
        prior = self.plan.panel
        chain = self.menu.chain(number(prior['chain']['activity']))
        if chain != prior['chain'] or chain['activation_latch_candidate'] is not True:
            raise ValueError('current_activity_root_chain_changed_or_inactive')
        root = self.from_display(number(chain['root']), number(chain['root_owner_slot']),
                                 expected=prior['root_app'], wanted_class='MainMenuApp')
        if not self.value(root, 'isOpen', 'boolean') or self.value(root, 'isClosing', 'boolean'):
            raise ValueError('current_root_app_closed_or_closing')
        content = self.reference(root, 'content', expected=prior['content'], wanted_class='components::Content')
        view = self.reference(content, 'viewContainer', expected=prior['view_container'], wanted_class='core.components::VBox')
        inner = self.reference(view, '_content', expected=prior['inner'])
        root_paths = []
        for child, ancestor in ((content, root), (view, content), (inner, view)):
            root_paths.extend(self.ascend(child['display'], ancestor['display']))
        # A second current panel requires new scope research. Do not choose one.
        panel_children = self.children(self.nodes[inner['display']], maximum=32)
        if len(panel_children) != 1 or panel_children[0][0] != number(prior['panels'][0]['display']):
            raise ValueError('current_view_panel_changed_or_ambiguous')
        panel = self.from_display(*panel_children[0], expected=prior['panels'][0],
                                  wanted_class='components.panels::HMenuPanel')
        root_paths.extend(self.ascend(panel['display'], inner['display']))
        menu = self.reference(panel, 'menu', expected=self.plan.menu, wanted_class='core.components::HMenu')
        root_paths.extend(self.ascend(menu['display'], panel['display']))
        if self.value(menu, '_isFocused', 'boolean') or not self.value(menu, '_isChildFocused', 'boolean'):
            raise ValueError('hmenu_child_focus_not_current')
        focus_index = self.value(menu, '_focusedIndex', 'int32')
        menu_enabled = self.value(menu, '_enabled', 'boolean')
        renderer = self.reference(menu, '_itemRendererContainer')
        if any(renderer[key] != expected for key, expected in self.plan.renderer_container.items()):
            raise ValueError('current_renderer_container_changed')
        root_paths.extend(self.ascend(renderer['display'], menu['display']))
        rows, logical_vector = self.logical_renderers(menu, renderer)
        count = len(rows)
        if not 0 <= focus_index < count:
            raise ValueError('hmenu_focused_index_outside_current_count')
        controls, seen_s = [], set()
        for index, (row, slot, display_index) in enumerate(rows):
            d = row['display']
            if row['traits'] not in self.plan.row_traits or row['as3'] in seen_s:
                raise ValueError('renderer_traits_unknown_or_instance_duplicated')
            seen_s.add(row['as3'])
            if self.nodes[d]['parent'] != renderer['display']:
                raise ValueError('renderer_parent_backlink_changed')
            row_path = self.ascend(d, renderer['display'])
            values = {name: self.value(row, name, 'boolean') for name in ('_isFocused', '_enabled', '_selectable')}
            skin = self.reference(row, '_skin', wanted_class='skins::HMenuGlowButtonSkin')
            if skin['traits'] not in self.plan.skin_traits:
                raise ValueError('skin_traits_not_in_current_build_plan')
            self.ascend(skin['display'], d)
            label = self.reference(skin, 'labelField', text=True)
            path = self.ascend(label['display'], d, required=skin['display'])
            text = self.menu.text(self.nodes[label['display']])
            if not text or '\0' in text:
                raise ValueError('help_primary_label_empty_or_embedded_nul')
            controls.append({'index_zero_based': index, 'display_child_index': display_index,
                'display_owner_slot': hex(slot), **self.report_instance(row), 'fields': values,
                'skin': self.report_instance(skin), 'label_as3': hex(label['as3']),
                'label_display': hex(label['display']), 'label': text, 'visible_within_root': True,
                'visible_in_game': None, 'activation_available': None,
                'label_to_renderer': [hex(node['address']) for node in path],
                'renderer_to_container': [hex(node['address']) for node in row_path]})
        focused = [row for row in controls if row['fields']['_isFocused']]
        if len(focused) != 1 or focused[0]['index_zero_based'] != focus_index:
            raise ValueError('hmenu_index_and_unique_renderer_focus_disagree')
        return {'chain': chain, 'current_root_view_links_verified': True,
                'root_app': self.report_instance(root), 'content': self.report_instance(content),
                'view_container': self.report_instance(view), 'inner': self.report_instance(inner),
                'panel': self.report_instance(panel), 'menu': self.report_instance(menu),
                'renderer_container': self.report_instance(renderer), 'current_renderer_count': count,
                'logical_renderer_vector': logical_vector,
                'focused_index_zero_based': focus_index, 'menu_enabled': menu_enabled,
                'controls': controls, 'focused_candidate': focused[0],
                'root_visibility_path_nodes': sorted({hex(node['address']) for node in root_paths})}


def probe(session, plan, *, limits=Limits(max_requests=2400, max_seconds=15), emit=lambda item: None):
    limits.validate()
    result = {'schema': 1, 'kind': 'help_menu_packet', 'source': 'native_research', 'build_id': BUILD_ID,
        'capture_epoch': uuid.uuid4().hex, 'started_at': utc(), 'product_eligible': False,
        'runtime_semantics': None, 'packet_consistent': False, 'focused_candidate': None,
        'generation': None, 'object_lifetime': 'unproven', 'atomic_snapshot': False,
        'aba_excluded': False, 'active_view_verified': False, 'modal_order_verified': False,
        'current_root_view_links_verified': False, 'frame_verified': False, 'controls_usable': False,
        'unknown_reasons': ['global_foreground_and_modal_order_unproven', 'frame_and_lifetime_unproven',
                            'hmenu_scope_does_not_certify_game_activity_manager_ownership']}
    io = WatchReads(session, limits, emit)
    try:
        result['source_age_seconds'] = plan.check_age()
        if (identity_key(session.game) != identity_key(plan.game) or session.build_id != BUILD_ID or
                session.module_base != plan.module_base):
            raise ValueError('collector_identity_build_or_base_differs_from_help_plan')
        result['packet_start'] = session.begin(limits.max_requests, math.ceil(limits.max_seconds * 1000))
        packet = HelpPacket(plan, io, session.module_base)
        current = packet.collect()
        io.recheck()
        io.phase = 'final_owner_chain'
        if packet.menu.chain(number(plan.panel['chain']['activity'])) != current['chain']:
            raise ValueError('current_owner_chain_changed_at_help_packet_end')
        result['packet_end'] = session.end()
        if time.monotonic() - io.started > limits.max_seconds:
            raise ValueError('help_deadline_exceeded_after_packet_end')
        plan.check_age()
        result.update(current)
        result['packet_consistent'] = True
    except Exception as error:
        result.update({'packet_consistent': False, 'focused_candidate': None,
                       'error': {'type': type(error).__name__, 'message': str(error)}})
    result.update({'request_count': io.count, 'unique_read_count': len(io.saved),
                   'elapsed_seconds': time.monotonic() - io.started, 'finished_at': utc()})
    return result


def load_plan(panel_path, renderer_path, skin_path, catalog_paths, state, *, max_age):
    session = Path(state['session_directory']).resolve(strict=True)
    provenance = {'scope': 'same_session_metadata_and_paths_are_plans_not_current_values', 'artifacts': []}
    bases = set()
    def artifact(path, *, required_raw=False):
        path = Path(path).resolve(strict=True)
        if not path.is_relative_to(session) or path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError('help_source_artifact_outside_session_or_too_large')
        raw = path.read_bytes()
        value = json.loads(raw.decode('utf-8-sig'))
        provenance['artifacts'].append({'path': str(path), 'sha256': hashlib.sha256(raw).hexdigest()})
        if (value.get('complete') is not True or value.get('product_eligible') is not False or
                value.get('session_id', state['session_id']) != state['session_id'] or
                value.get('build_id', BUILD_ID) != BUILD_ID or identity_key(value.get('game')) != identity_key(state['game'])):
            raise ValueError('help_source_artifact_not_complete_same_session')
        for gate_name in ('coordinator_before', 'coordinator_after'):
            if gate_name in value and value[gate_name].get('launch_token') != state['launch_token']:
                raise ValueError('help_source_coordinator_nonce_changed')
        if required_raw:
            trace_path = (path.parent / 'reads.jsonl').resolve(strict=True)
            if not trace_path.is_relative_to(session) or trace_path.stat().st_size > 128 * 1024 * 1024:
                raise ValueError('help_source_native_artifact_invalid')
            trace = trace_path.read_bytes()
            records = [json.loads(line) for line in trace.decode('utf-8-sig').splitlines() if line]
            SavedReads(records, state['game'], BUILD_ID)
            identities = [item['payload'] for item in records if item.get('kind') == 'native_identity']
            if len(identities) != 1:
                raise ValueError('help_source_native_identity_missing')
            bases.add(number(identities[0]['module_base']))
            provenance['artifacts'].append({'path': str(trace_path), 'sha256': hashlib.sha256(trace).hexdigest()})
        return value
    panel, renderers, skins = (artifact(path, required_raw=True) for path in (panel_path, renderer_path, skin_path))
    supplemental = [artifact(path) for path in catalog_paths]
    if len(bases) != 1:
        raise ValueError('help_source_module_base_mismatch')
    provenance['launch_token'] = state['launch_token']
    return HelpPlan(panel, renderers, skins, supplemental, state['game'], state['session_id'],
                    bases.pop(), max_age, provenance)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--state', type=Path, required=True)
    p.add_argument('--panel-summary', type=Path, required=True)
    p.add_argument('--renderer-summary', type=Path, required=True)
    p.add_argument('--skin-summary', type=Path, required=True)
    p.add_argument('--catalog', type=Path, action='append', default=[])
    p.add_argument('--collector', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--max-plan-age', type=float, default=300)
    p.add_argument('--max-requests', type=int, default=2400)
    p.add_argument('--max-seconds', type=float, default=15)
    args = p.parse_args(argv)
    limits = Limits(max_requests=args.max_requests, max_seconds=args.max_seconds)
    limits.validate()
    state, _, before = require_current_state(ROOT, args.state)
    plan = load_plan(args.panel_summary, args.renderer_summary, args.skin_summary, args.catalog,
                     state, max_age=args.max_plan_age)
    args.output.mkdir(parents=True, exist_ok=False)
    result = {'schema': 1, 'kind': 'help_menu_packet', 'packet_consistent': False,
              'product_eligible': False, 'focused_candidate': None}
    provenance = {**plan.provenance, 'coordinator_before': before, 'session_id': state['session_id'],
                  'game': state['game'], 'state_path': str(args.state.resolve()),
                  'coordinator_gate_scope': 'before_and_after_not_a_continuous_worker_lease'}
    with (args.output / 'requests.jsonl').open('w', encoding='utf-8', newline='\n') as log:
        def emit(item):
            log.write(json.dumps(item) + '\n')
            log.flush()
        try:
            latest, _, provenance['coordinator_before_open'] = require_current_state(ROOT, args.state)
            if state_key(latest) != state_key(state):
                raise ValueError('coordinator_changed_before_help_probe')
            with BatchWatchSession(args.collector, state['game'], BUILD_ID,
                                   output=args.output / 'reads.jsonl') as session:
                provenance['collector'] = str(args.collector.resolve())
                provenance['collector_sha256'] = session.digest
                result = probe(session, plan, limits=limits, emit=emit)
                latest, _, provenance['coordinator_after'] = require_current_state(ROOT, args.state)
                if state_key(latest) != state_key(state):
                    raise ValueError('coordinator_changed_during_help_probe')
        except Exception as error:
            result.update({'packet_consistent': False, 'focused_candidate': None,
                           'error': {'type': type(error).__name__, 'message': str(error)}})
    result['provenance'] = provenance
    (args.output / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'output': str(args.output.resolve()), 'packet_consistent': result['packet_consistent'],
                      'product_eligible': False, 'error': result.get('error')}))
    return 0 if result['packet_consistent'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
