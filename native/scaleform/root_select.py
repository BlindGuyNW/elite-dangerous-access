"""Active Scaleform UI root selection (fast cached path + full scheduler scan)."""
from __future__ import annotations

import struct
from typing import Any

from elite_access.native_client import NativeReadError
from native.current_menu_probe import BUILD_ID, VT, number
from native.menu_discovery import DiscoveryPacket
from native.menu_watch_probe import PacketAnchorChanged
from native.module_watch import ModuleWatchReads
from native.scaleform.focus_manager import _read_focus_via_focus_manager
from native.scaleform.focus_walk import _walk_focus_tree
from native.scaleform.labels import (
    GUI_FOCUS_TO_ROOT,
    NON_UI_HUD_APPS,
    ROOT_PRIORITY,
    _FRONTEND_SECONDARY_KINDS,
    _humanize_app_name,
)
from native.scaleform.memory import (
    _cached_class_name,
    _display_node_with_name,
    _io_read_many,
    _read_field_fast,
    _read_fields_fast,
    _read_reference_fast,
    _resolve_slot_offset,
)
from native.scaleform.models import UIReadAborted, UISessionCache
from native.scaleform.resources import (
    _read_registered_resources_fast,
    _read_resource_chain_fast,
)
from native.ui_button_ownership import BUTTON_GROUP_VTABLE_RVA
from native.ui_scheduler_discovery import read_ui_scheduler_components
from native.ui_scheduler_registry import REGISTRY_RVA as _SCHEDULER_REGISTRY_RVA


def _is_chat_overlay_active(
    graph: DiscoveryPacket,
    root: dict,
    cache: UISessionCache | None,
) -> bool:
    """Return True iff ChatWindow2App is expanded or actively focused (fail-closed when collapsed)."""
    content = None
    for fld in ('_content', 'content'):
        content = _read_reference_fast(graph, root, fld, cache)
        if content is not None:
            break
    if content is None or content.get('own_visible') is False:
        return False
    if (_read_field_fast(graph, content, '_isChildFocused', 'boolean', cache) is True
            or _read_field_fast(graph, content, '_isFocused', 'boolean', cache) is True):
        return True
    tcp = _read_reference_fast(graph, content, 'textChatPanel', cache)
    if tcp is None or tcp.get('own_visible') is False:
        return False
    return (
        _read_field_fast(graph, tcp, '_isExpanded', 'boolean', cache) is True
        or _read_field_fast(graph, tcp, '_inFocus', 'boolean', cache) is True
        or _read_field_fast(graph, tcp, '_isChildFocused', 'boolean', cache) is True
        or _read_field_fast(graph, tcp, '_isFocused', 'boolean', cache) is True
    )


def _try_select_active_root_fast(
    io: ModuleWatchReads,
    module_base: int,
    *,
    gui_focus: int | None,
    cache: UISessionCache | None,
):
    """Fail-closed 1-batch re-verification of the previously selected active UI root.

    Verifies the scheduler table header, dispatch/pending vectors, button-group
    doubly-linked list nodes (catching any newly added/removed dialog or sub-app),
    active root chain + isOpen/isClosing, and every resident higher-priority closed
    root in ONE read_batch. Any mismatch immediately falls back to full discovery.
    """
    if (cache is None
            or cache.active_root_fast is None
            or not callable(getattr(io, 'read_many', None))
            or not callable(getattr(io, 'module_read', None))
            or getattr(getattr(io, 'session', None), 'supports_read_batch', False) is not True):
        return None
    fast = cache.active_root_fast
    if fast.get('gui_focus') != gui_focus or fast.get('module_base') != module_base:
        return None
    try:
        io.phase = 'registry_collection'
        hdr = io.module_read(_SCHEDULER_REGISTRY_RVA + 0x30, 16)
        g_count, g_array = struct.unpack('<2Q', hdr)
        if g_count != fast['group_count'] or g_array != fast['group_array']:
            cache.active_root_fast = None
            return None

        io.phase = 'discovery'
        keys: list[tuple[int, int, int, int, int]] = []
        # 1. Scheduler records (pending + dispatch vectors)
        records = fast['records']
        for rec in records:
            keys.append((rec['record'] + 0x18, 0x30, rec['record_slot'], rec['record'], 0x50))

        # 2. Button-group headers + all doubly-linked list nodes (+ per-resource target_mask_set flags)
        groups = fast['groups']
        for grp in groups:
            keys.append((grp['manager'] + 0x5b0, 0x60, grp['manager_slot'], grp['manager'], 0x798))
            tmasks = grp.get('list_node_tmasks')
            has_tmasks = isinstance(tmasks, tuple) and len(tmasks) == len(grp['list_nodes'])
            for node_addr, node_slot, _f, _p, item in grp['list_nodes']:
                keys.append((node_addr, 24, node_slot, node_addr, 24))
                if has_tmasks:
                    keys.append((item + 0xE0, 8, node_addr + 16, item, 0x3b0))

        # 3. Active root chain + root DisplayObject + root AS3 + isOpen / isClosing
        ch = fast['chosen']
        res, res_slot = ch['resource'], ch['resource_slot']
        holder, movie, sr, stage = ch['holder'], ch['movie'], ch['script_root'], ch['stage']
        root_disp, root_as3, root_as3_slot = ch['root'], ch['root_as3'], ch['root_as3_slot']
        is_open_off, is_closing_off = ch['is_open_off'], ch['is_closing_off']
        keys.extend((
            (res + 0x3a8, 8, res_slot, res, 0x3b0),
            (holder + 0x18, 8, res + 0x3a8, holder, 0x20),
            (movie + 0x18, 8, holder + 0x18, movie, 0x20),
            (sr + 0x198, 8, movie + 0x18, sr, 0x1a0),
            (stage + 0x110, 8, sr + 0x198, stage, 0x118),
            (root_disp, 0x70, stage + 0x110, root_disp, 0xe8),
            (root_as3_slot, 8, stage + 0x110, root_disp, 0x500),
            (root_as3, 0x90, root_as3_slot, root_as3, 0x90),
            (root_as3 + is_open_off, 1, root_as3_slot, root_as3, is_open_off + 1),
            (root_as3 + is_closing_off, 1, root_as3_slot, root_as3, is_closing_off + 1),
        ))

        # 4. Resident higher/peer-priority closed roots (holder + isOpen == 0)
        higher_checks = fast['higher_prio_checks']
        for hc in higher_checks:
            keys.append((hc['resource'] + 0x3a8, 8, hc['resource_slot'], hc['resource'], 0x3b0))
            keys.append((hc['root_as3'] + hc['is_open_off'], 1, hc['root_as3_slot'],
                         hc['root_as3'], hc['is_open_off'] + 1))

        raws = _io_read_many(io, tuple(keys))
        idx = 0

        for rec in records:
            vec_raw = raws[idx]
            idx += 1
            if vec_raw != rec['vectors_raw']:
                cache.active_root_fast = None
                return None

        expected_group_head = (module_base + BUTTON_GROUP_VTABLE_RVA, 1, 2, 4, 8)
        for grp in groups:
            graw = raws[idx]
            idx += 1
            if (struct.unpack_from('<5Q', graw, 0) != expected_group_head
                    or struct.unpack_from('<2Q', graw, 0x28) != (grp['first'], grp['last'])
                    or graw[0x38] != 0
                    or struct.unpack_from('<I', graw, 0x3c)[0] != grp['stored_target_count']):
                cache.active_root_fast = None
                return None
            tmasks = grp.get('list_node_tmasks')
            has_tmasks = isinstance(tmasks, tuple) and len(tmasks) == len(grp['list_nodes'])
            for n_idx, (_node_addr, _node_slot, exp_f, exp_p, exp_item) in enumerate(grp['list_nodes']):
                nraw = raws[idx]
                idx += 1
                if struct.unpack_from('<3Q', nraw, 0) != (exp_f, exp_p, exp_item):
                    cache.active_root_fast = None
                    return None
                if has_tmasks:
                    fraw = raws[idx]
                    idx += 1
                    if bool(struct.unpack('<Q', fraw)[0] & 0x08) != tmasks[n_idx]:
                        cache.active_root_fast = None
                        return None

        obs_holder = struct.unpack('<Q', raws[idx])[0]
        obs_movie = struct.unpack('<Q', raws[idx + 1])[0]
        obs_sr = struct.unpack('<Q', raws[idx + 2])[0]
        obs_stage = struct.unpack('<Q', raws[idx + 3])[0]
        obs_root_disp = struct.unpack('<Q', raws[idx + 4])[0]
        root_disp_raw = raws[idx + 5]
        obs_root_as3 = struct.unpack('<Q', raws[idx + 6])[0]
        root_as3_raw = raws[idx + 7]
        open_raw = raws[idx + 8]
        closing_raw = raws[idx + 9]
        idx += 10

        if (obs_holder != holder or obs_movie != movie or obs_sr != sr
                or obs_stage != stage or obs_root_disp != root_disp
                or obs_root_as3 != root_as3
                or open_raw[0] != 1 or closing_raw[0] != 0):
            cache.active_root_fast = None
            return None

        rd_vt = struct.unpack_from('<Q', root_disp_raw, 0)[0] - module_base
        rd_par = struct.unpack_from('<Q', root_disp_raw, 0x38)[0]
        rd_flags = root_disp_raw[0x6a:0x6e]
        rd_vis = bool(int.from_bytes(rd_flags[:2], 'little') & 0x4000)
        rd_bidx = rd_flags[3]
        if rd_vt != VT['container'] or rd_par != stage or rd_bidx != ch['root_bridge_index']:
            cache.active_root_fast = None
            return None

        ra_vt = struct.unpack_from('<Q', root_as3_raw, 0)[0] - module_base
        ra_traits = struct.unpack_from('<Q', root_as3_raw, 0x28)[0]
        ra_disp = struct.unpack_from('<Q', root_as3_raw, 0x88)[0]
        if (ra_vt != ch['root_instance_vtable_rva']
                or ra_traits != ch['root_traits']
                or ra_disp != root_disp):
            cache.active_root_fast = None
            return None

        for hc in higher_checks:
            h_obs_holder = struct.unpack('<Q', raws[idx])[0]
            h_open = raws[idx + 1][0]
            idx += 2
            if h_obs_holder != hc['holder'] or h_open != 0:
                cache.active_root_fast = None
                return None

        graph = DiscoveryPacket(io, module_base)
        graph.nodes[root_disp] = {
            'address': root_disp,
            'owner_slot': stage + 0x110,
            'vtable_rva': VT['container'],
            'parent': stage,
            'own_visible': rd_vis,
            'bridge_index': rd_bidx,
            'kind': 'container',
        }
        root_item = {
            'as3': root_as3,
            'owner_slot': root_as3_slot,
            'traits': ra_traits,
            'display': root_disp,
            'instance_vtable_rva': ra_vt,
            'own_visible': rd_vis,
        }
        graph.instances[root_as3] = root_item
        cache.last_active_root_class = ch['cls']
        live_spec = ROOT_PRIORITY.get(ch['cls'])
        live_label = live_spec[2] if live_spec is not None else ch['screen_label']
        return (ch['prio'], ch['cls'], ch['screen_kind'], live_label, graph, ch['chain'], root_item)
    except UIReadAborted:
        raise
    except (PacketAnchorChanged, NativeReadError):
        cache.active_root_fast = None
        raise
    except Exception:
        cache.active_root_fast = None
        return None


def _select_active_root(io: ModuleWatchReads, module_base: int, *,
                        gui_focus: int | None, cache: UISessionCache | None):
    """Discover registered UI roots and pick the highest-priority open root."""
    fast_chosen = _try_select_active_root_fast(io, module_base, gui_focus=gui_focus, cache=cache)
    if fast_chosen is not None:
        return fast_chosen

    io.phase = 'registry_collection'
    registry = read_ui_scheduler_components(
        io.read, io.module_read, build_id=BUILD_ID, module_base=module_base,
        recheck=False,
    )
    io.phase = 'discovery'
    target_cockpit = GUI_FOCUS_TO_ROOT.get(gui_focus)[0] if gui_focus in GUI_FOCUS_TO_ROOT else None

    primary_rows: list[tuple[int, int, int]] = []
    secondary_rows: list[tuple[int, int, int]] = []
    seen_resources: set[int] = set()
    all_settled = True
    try:
        io._button_group_meta = {}
    except Exception:
        pass
    for component in registry['components']:
        group = _read_registered_resources_fast(io, module_base, component)
        if not group['settled']:
            all_settled = False
            continue
        manager = number(group['manager'])
        for row in group['resources']:
            resource = number(row['resource'])
            if resource in seen_resources:
                continue
            seen_resources.add(resource)
            entry = (resource, number(row['node']) + 16, manager)
            if row.get('target_mask_set') is True:
                primary_rows.append(entry)
            else:
                secondary_rows.append(entry)

    if cache is not None:
        if all_settled and cache.prune_resources(seen_resources):
            cache.invalidate_traits()
        # Validate cached primary_rows holders in ONE batched IPC before trusting
        # cached resource_classes for pre-skip, break, or station early-return.
        cached_primary = [
            (res, slot)
            for res, slot, _mgr in primary_rows
            if res in cache.resource_classes
        ]
        if cached_primary and callable(getattr(io, 'read', None)):
            holder_keys = tuple(
                (res + 0x3a8, 8, slot, res, 0x3b0)
                for res, slot in cached_primary
            )
            try:
                holder_raws = _io_read_many(io, holder_keys)
            except UIReadAborted:
                raise
            except (PacketAnchorChanged, NativeReadError):
                for res, _slot in cached_primary:
                    cache.invalidate_resource(res, clear_traits=False)
                raise
            except Exception:
                for res, _slot in cached_primary:
                    cache.invalidate_resource(res, clear_traits=False)
            else:
                any_holder_changed = False
                for (res, _slot), raw in zip(cached_primary, holder_raws):
                    observed_holder = struct.unpack('<Q', raw)[0]
                    cached_holder = cache.resource_holders.get(res)
                    if not observed_holder or (observed_holder & 7):
                        cache.invalidate_resource(res, clear_traits=False)
                        if cached_holder is not None:
                            any_holder_changed = True
                    elif cached_holder is None:
                        cache.invalidate_resource(res, clear_traits=False)
                    elif observed_holder != cached_holder:
                        cache.invalidate_resource(res, clear_traits=False)
                        any_holder_changed = True
                if any_holder_changed:
                    cache.invalidate_traits()

    checked_closed_roots: dict[int, dict[str, Any]] = {}

    def _generic_root_has_live_focus(
        graph: DiscoveryPacket,
        chain: dict[str, Any],
        root: dict,
        cls: str,
    ) -> bool:
        """Fail-closed live focus probe for an unregistered generic_ui Scaleform root."""
        fm_hit = _read_focus_via_focus_manager(
            graph, chain=chain, root=root, root_class=cls, cache=cache,
        )
        if fm_hit is not None:
            return True
        start_node = None
        for fld in ('_content', 'content'):
            content = _read_reference_fast(graph, root, fld, cache)
            if content is not None and content.get('display') in graph.nodes:
                start_node = _display_node_with_name(graph, content['display'], path=[])
                break
        if start_node is None:
            rdisp = number(chain['root'])
            if rdisp in graph.nodes:
                start_node = _display_node_with_name(graph, rdisp, path=[])
        if start_node is None:
            return False
        return _walk_focus_tree(graph, start_node, cache=cache, root_class=cls) is not None

    def _scan(
        rows: list[tuple[int, int, int]],
        *,
        stop_on_cockpit: bool = False,
        fallback_frontend: bool = False,
    ):
        allow_generic_ui = (not stop_on_cockpit) and (gui_focus in (None, 0))
        if cache is not None and len(rows) > 1:
            if stop_on_cockpit and target_cockpit is not None:
                # Check resources previously seen as target_cockpit first, then unseen,
                # so we skip ~24 unrelated cockpit apps on repeated W/S/A/D polls.
                def _cockpit_rank(item: tuple[int, int, int]) -> int:
                    cached = cache.get_resource_class(item[0])
                    if cached == target_cockpit:
                        return 0
                    if cached is None:
                        return 1
                    return 2
                rows = sorted(rows, key=_cockpit_rank)
            else:
                last_cls = cache.last_active_root_class
                def _row_rank(item: tuple[int, int, int]) -> int:
                    cached = cache.get_resource_class(item[0])
                    if cached is None:
                        return 3  # Unseen resource: check before non-UI HUD apps.
                    spec0 = ROOT_PRIORITY.get(cached)
                    if spec0 is None:
                        if allow_generic_ui and cached not in NON_UI_HUD_APPS:
                            return 4  # Unknown non-HUD app: check before ambient HUDs when gui_focus in (None, 0).
                        return 5  # Known non-UI app (HUD/radar/reticle): check last.
                    if spec0[0] <= 1:
                        return 0  # DialogBoxApp / MainMenuApp always checked first.
                    if spec0[1] in ('options', 'insurance_menu', 'dialog_overlay', 'commander_creation', 'avatar_editor'):
                        return 1  # Modal/options/rebuy/creation/avatar screens ahead of station sub-apps.
                    if cached == target_cockpit and gui_focus in (6, 7, 8, 11):
                        return 2  # Active MapUIApp / CodexApp ahead of unrelated cached apps.
                    if cached == last_cls:
                        return 2  # Previously active root (e.g. MissionBoardApp / Outfitting3App).
                    return 4
                rows = sorted(rows, key=_row_rank)

        def _can_skip_remaining_in_station(rem_res: int) -> bool:
            if cache is None:
                return False
            rem_cls = cache.get_resource_class(rem_res)
            if rem_cls is None:
                return False
            rem_spec = ROOT_PRIORITY.get(rem_cls)
            if rem_spec is None:
                return True
            return rem_spec[0] > 1 and rem_spec[1] not in (
                'options', 'insurance_menu', 'dialog_overlay', 'overlay_panel',
                'commander_creation', 'avatar_editor',
            )

        candidates = []
        for idx, (resource, resource_slot, manager) in enumerate(rows):
            if cache is not None and not stop_on_cockpit:
                cached_pre = cache.get_resource_class(resource)
                if cached_pre is not None:
                    spec_pre = ROOT_PRIORITY.get(cached_pre)
                    if fallback_frontend:
                        if cached_pre in NON_UI_HUD_APPS:
                            continue
                        if spec_pre is not None and spec_pre[1] not in _FRONTEND_SECONDARY_KINDS:
                            continue
                    elif spec_pre is None:
                        # Known non-UI HUD app (rank == 5): stop once a valid open root is found,
                        # and skip in primary_rows when a cockpit panel (gui_focus 1..4) is active.
                        if cached_pre in NON_UI_HUD_APPS or not allow_generic_ui:
                            if candidates:
                                break
                            if gui_focus in (1, 2, 3, 4):
                                continue
                    elif gui_focus in (1, 2, 3, 4):
                        if spec_pre[1] in ('station_menu', 'station_service', 'map_ui', 'codex'):
                            continue
                        if spec_pre[1] == 'cockpit_panel' and cached_pre != target_cockpit:
                            continue
                    elif gui_focus in (6, 7, 8):
                        if spec_pre[1] in ('cockpit_panel', 'station_menu', 'station_service', 'codex'):
                            continue
                    elif gui_focus == 11:
                        if spec_pre[1] in ('cockpit_panel', 'station_menu', 'station_service', 'map_ui'):
                            continue
                    elif gui_focus == 5 and spec_pre[1] in ('map_ui', 'codex'):
                        continue
            graph = DiscoveryPacket(io, module_base)
            try:
                chain = _read_resource_chain_fast(io, module_base, resource, resource_slot, manager)
                root_addr = number(chain['root'])
                holder_addr = number(chain['holder']) if 'holder' in chain else None
                if cache is not None:
                    prev_root = cache.resource_roots.get(resource)
                    prev_holder = cache.resource_holders.get(resource)
                    if ((prev_root is not None and prev_root != root_addr)
                            or (prev_holder is not None and holder_addr is not None and prev_holder != holder_addr)):
                        cache.invalidate_resource(resource, clear_traits=True)
                root = graph.from_display(root_addr, number(chain['root_owner_slot']))
                cls = _cached_class_name(graph, root, cache)
            except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                raise
            except Exception:
                continue
            if cache is not None and cls:
                cache.set_resource_class(resource, cls, root_addr, holder_addr=holder_addr)
            spec = ROOT_PRIORITY.get(cls)
            if spec is None:
                if not allow_generic_ui or not cls or cls in NON_UI_HUD_APPS:
                    continue
                prio, screen_kind, screen_label = 5, 'generic_ui', _humanize_app_name(cls)
            else:
                prio, screen_kind, screen_label = spec
                if fallback_frontend and screen_kind not in _FRONTEND_SECONDARY_KINDS:
                    continue
            if screen_kind == 'cockpit_panel' and cls != target_cockpit:
                continue
            if screen_kind == 'map_ui' and gui_focus is not None and gui_focus not in (6, 7, 8):
                continue
            if screen_kind == 'codex' and gui_focus in (1, 2, 3, 4, 6, 7, 8):
                continue
            if screen_kind in ('station_menu', 'station_service') and gui_focus in (1, 2, 3, 4, 6, 7, 8, 11):
                continue
            fvals = _read_fields_fast(graph, root, (('isOpen', 'boolean'), ('isClosing', 'boolean')), cache)
            is_open = fvals['isOpen']
            is_closing = fvals['isClosing']
            implicit_open = (
                is_open is None
                and is_closing is not True
                and root.get('own_visible') is True
                and screen_kind in ('commander_creation', 'avatar_editor', 'generic_ui')
                and _generic_root_has_live_focus(graph, chain, root, cls)
            )
            if (is_open is not True and not implicit_open) or is_closing is True:
                if is_open is False and holder_addr is not None and cache is not None and screen_kind != 'generic_ui':
                    open_off = _resolve_slot_offset(graph, root, 'isOpen', 'boolean', cache)
                    if open_off is not None:
                        checked_closed_roots[resource] = {
                            'resource': resource,
                            'resource_slot': resource_slot,
                            'holder': holder_addr,
                            'prio': prio,
                            'screen_kind': screen_kind,
                            'root_as3': root['as3'],
                            'root_as3_slot': root['owner_slot'],
                            'is_open_off': open_off,
                        }
                continue
            if screen_kind == 'chat_overlay' and not _is_chat_overlay_active(graph, root, cache):
                continue
            entry = (prio, cls, screen_kind, screen_label, graph, chain, root)
            if stop_on_cockpit and cls == target_cockpit:
                return entry
            if prio == 0:
                return entry
            # When gui_focus in (5, 6, 7, 8, 11) and no higher/modal root
            # (DialogBoxApp, MainMenuApp, OptionScreen2App, DeathInsuranceMenu2App, overlays) or
            # unseen resource remains unchecked, stop immediately upon hitting an open prio==2 app.
            if (not stop_on_cockpit and gui_focus in (5, 6, 7, 8, 11) and prio == 2 and cache is not None
                    and all(_can_skip_remaining_in_station(r[0]) for r in rows[idx + 1:])):
                return entry
            candidates.append(entry)
        if not candidates:
            return None
        candidates.sort(key=lambda item: (item[0], 0 if item[2] != 'station_service' else 1))
        if candidates[0][2] != 'generic_ui':
            return candidates[0]
        # Fail-closed probe for unregistered generic_ui roots: only accept a root with live focus.
        for cand in candidates:
            _cp, c_cls, _ck, _cl, c_graph, c_chain, c_root = cand
            if _generic_root_has_live_focus(c_graph, c_chain, c_root, c_cls):
                return cand
        return None

    chosen = _scan(primary_rows)
    if chosen is None and target_cockpit is not None:
        chosen = _scan(secondary_rows, stop_on_cockpit=True)
    elif chosen is None and gui_focus in (None, 0) and secondary_rows:
        chosen = _scan(secondary_rows, fallback_frontend=True)
    if chosen is not None and cache is not None:
        cache.last_active_root_class = chosen[1]
        bg_meta = getattr(io, '_button_group_meta', None)
        if (all_settled
                and isinstance(bg_meta, dict)
                and len(bg_meta) == len(registry.get('components', ()))
                and len(bg_meta) > 0
                and callable(getattr(io, 'read_many', None))
                and getattr(getattr(io, 'session', None), 'supports_read_batch', False) is True):
            c_prio, c_cls, c_kind, c_label, c_graph, c_chain, c_root = chosen
            if all(k in c_chain for k in ('resource', 'resource_owner_slot', 'manager', 'holder',
                                          'movie', 'script_root', 'stage', 'root')):
                c_res = number(c_chain['resource'])
                open_off = _resolve_slot_offset(c_graph, c_root, 'isOpen', 'boolean', cache)
                close_off = _resolve_slot_offset(c_graph, c_root, 'isClosing', 'boolean', cache)
                rnode = c_graph.nodes.get(number(c_chain['root']))
                # Ensure every resident primary_row resource has a known class and every
                # non-filtered higher/equal-prio resident root is accounted for in higher_prio_checks.
                higher_checks: list[dict[str, Any]] = []
                can_cache = (
                    open_off is not None
                    and close_off is not None
                    and isinstance(rnode, dict)
                    and c_kind not in ('chat_overlay', 'generic_ui')
                )
                if can_cache:
                    for p_res, _p_slot, _p_mgr in primary_rows:
                        if p_res == c_res:
                            continue
                        p_cls = cache.get_resource_class(p_res)
                        if p_cls is None:
                            can_cache = False
                            break
                        p_spec = ROOT_PRIORITY.get(p_cls)
                        if p_spec is None:
                            continue
                        p_prio, p_kind, _p_lbl = p_spec
                        if p_kind == 'cockpit_panel' and p_cls != target_cockpit:
                            continue
                        if p_kind == 'map_ui' and gui_focus is not None and gui_focus not in (6, 7, 8):
                            continue
                        if p_kind == 'codex' and gui_focus in (1, 2, 3, 4, 6, 7, 8):
                            continue
                        if p_kind in ('station_menu', 'station_service') and gui_focus in (1, 2, 3, 4, 6, 7, 8, 11):
                            continue
                        if p_prio <= c_prio:
                            if p_kind == 'chat_overlay':
                                if gui_focus in (1, 2, 4, 5, 6, 7, 8, 11):
                                    continue
                                can_cache = False
                                break
                            hc = checked_closed_roots.get(p_res)
                            if hc is None:
                                can_cache = False
                                break
                            higher_checks.append(hc)
                if can_cache and registry.get('records'):
                    rec_snapshots: list[dict[str, Any]] = []
                    for rrow in registry['records']:
                        vecs = rrow.get('vectors', {})
                        pv, dv = vecs.get('pending'), vecs.get('dispatch')
                        if not isinstance(pv, dict) or not isinstance(dv, dict):
                            can_cache = False
                            break
                        vec_raw = struct.pack(
                            '<6Q',
                            pv['capacity'], pv['count'], number(pv['address']),
                            dv['capacity'], dv['count'], number(dv['address']),
                        )
                        rec_snapshots.append({
                            'record': number(rrow['record']),
                            'record_slot': number(rrow['record_owner_slot']),
                            'vectors_raw': vec_raw,
                        })
                    if can_cache:
                        # Need top-level group_array from registry['groups'][0]['row_address'].
                        reg_groups = registry.get('groups') or ()
                        if reg_groups and reg_groups[0].get('row_address'):
                            cache.active_root_fast = {
                                'gui_focus': gui_focus,
                                'module_base': module_base,
                                'group_count': registry['group_count'],
                                'group_array': number(reg_groups[0]['row_address']),
                                'records': tuple(rec_snapshots),
                                'groups': tuple(bg_meta.values()),
                                'higher_prio_checks': tuple(higher_checks),
                                'chosen': {
                                    'prio': c_prio,
                                    'cls': c_cls,
                                    'screen_kind': c_kind,
                                    'screen_label': c_label,
                                    'resource': c_res,
                                    'resource_slot': number(c_chain['resource_owner_slot']),
                                    'manager': number(c_chain['manager']),
                                    'holder': number(c_chain['holder']),
                                    'movie': number(c_chain['movie']),
                                    'script_root': number(c_chain['script_root']),
                                    'stage': number(c_chain['stage']),
                                    'root': number(c_chain['root']),
                                    'root_bridge_index': rnode['bridge_index'],
                                    'root_as3': c_root['as3'],
                                    'root_as3_slot': c_root['owner_slot'],
                                    'root_traits': c_root['traits'],
                                    'root_instance_vtable_rva': c_root['instance_vtable_rva'],
                                    'is_open_off': open_off,
                                    'is_closing_off': close_off,
                                    'chain': c_chain,
                                },
                            }
    return chosen
