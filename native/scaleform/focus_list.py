"""Scroll-aware list index resolution for legacy Scaleform scrolling lists."""
from __future__ import annotations

import struct

from elite_access.native_client import NativeReadError
from native.menu_discovery import DiscoveryPacket
from native.menu_watch_probe import PacketAnchorChanged
from native.scaleform.dom import _safe_from_display
from native.scaleform.hud.compass_math import _DISPLAY_GEOM_PTR_OFFSET
from native.scaleform.labels import _short_class_name
from native.scaleform.memory import (
    _cached_class_name,
    _display_node_with_name,
    _read_fields_fast,
    _read_many_chunked,
    _read_references_fast,
)
from native.scaleform.models import UIReadAborted, UISessionCache
from native.scaleform.screens._batch import _batch_from_display


def _resolve_scrolling_list_index(
    graph: DiscoveryPacket,
    node: dict,
    short_cls: str,
    ancestors: tuple[tuple[dict, str | None], ...],
    cache: UISessionCache | None,
) -> int | None:
    """Compute 0-based scroll-aware item index inside legacy VerticleScrollingList / HorizontalScrollingList.

    Legacy Scaleform scrolling lists (CargoListRow, MaterialListRow, PerkListRow, TargetListRow, etc.)
    do not expose a `_focusedIndex` slot, so identical-looking items (e.g. multiple mission canisters of
    the same commodity) would otherwise collide in deduplication and omit their position.
    """
    if not ancestors:
        return None
    list_anc: tuple[dict, str | None] | None = None
    is_horizontal = False
    for anc_node, anc_cls in reversed(ancestors[-3:]):
        anc_short = _short_class_name(anc_cls)
        if anc_short == 'VerticleScrollingList':
            list_anc = (anc_node, anc_cls)
            is_horizontal = False
            break
        if anc_short == 'HorizontalScrollingList':
            list_anc = (anc_node, anc_cls)
            is_horizontal = True
            break
    if list_anc is None:
        return None

    list_node, _ = list_anc
    list_obj = _safe_from_display(graph, list_node)
    first_vis = 0
    if list_obj is not None:
        if is_horizontal:
            hvals = _read_fields_fast(
                graph, list_obj,
                (
                    ('_currentIndex', 'int32'),
                    ('components:HorizontalScrollingList::_firstVisibleColumn', 'int32'),
                    ('_firstVisibleColumn', 'int32'),
                ),
                cache,
            )
            ci = hvals.get('_currentIndex')
            if type(ci) is int and ci >= 0:
                return ci
            for fld in (
                'components:HorizontalScrollingList::_firstVisibleColumn',
                '_firstVisibleColumn',
            ):
                fv = hvals.get(fld)
                if type(fv) is int and fv >= 0:
                    first_vis = fv
                    break
        else:
            vvals = _read_fields_fast(
                graph, list_obj,
                (
                    ('deprecated.elite.components:VerticleScrollingList::_firstVisibleRow', 'int32'),
                    ('_firstVisibleRow', 'int32'),
                ),
                cache,
            )
            for fld in (
                'deprecated.elite.components:VerticleScrollingList::_firstVisibleRow',
                '_firstVisibleRow',
            ):
                fv = vvals.get(fld)
                if type(fv) is int and fv >= 0:
                    first_vis = fv
                    break

    parent_node = ancestors[-1][0]
    if parent_node.get('kind') != 'container':
        return None
    target_addr = node['address']

    def _safe_children(cnode: dict) -> list[dict]:
        try:
            return list(graph.menu.children(cnode))
        except (NativeReadError, UIReadAborted, PacketAnchorChanged):
            raise
        except Exception:
            return []

    sibs = _safe_children(parent_node)
    # Fast path B (_walk_focus_tree -> VerticleScrollingList._focusedChild) jumps straight from
    # VerticleScrollingList to the focused row, skipping its intermediate `_content` Sprite.
    if not any(ch.get('address') == target_addr for ch in sibs[:64]) and parent_node['address'] == list_node['address']:
        found_container: tuple[dict, list[dict]] | None = None
        if list_obj is not None:
            crefs = _read_references_fast(
                graph, list_obj, ('deprecated.core.components:List::_content', '_content'), cache,
            )
            for cfld in ('deprecated.core.components:List::_content', '_content'):
                cref = crefs.get(cfld)
                cdisp = cref.get('display') if cref is not None else None
                if cdisp and cdisp in graph.nodes:
                    cnode = _display_node_with_name(graph, cdisp, path=[])
                    csibs = _safe_children(cnode)
                    if any(ch.get('address') == target_addr for ch in csibs[:64]):
                        found_container = (cnode, csibs)
                        break
        if found_container is None:
            for sub in sibs[:8]:
                if sub.get('kind') != 'container' or sub.get('own_visible') is False:
                    continue
                csibs = _safe_children(sub)
                if any(ch.get('address') == target_addr for ch in csibs[:64]):
                    found_container = (sub, csibs)
                    break
        if found_container is not None:
            parent_node, sibs = found_container

    direct_under_list = parent_node['address'] == list_node['address']
    candidates: list[tuple[int, dict]] = []
    for orig_idx, ch in enumerate(sibs[:64]):
        if ch.get('kind') != 'container' or ch.get('own_visible') is False:
            continue
        ch_addr = ch['address']
        if ch_addr != target_addr:
            ch_name = (ch.get('name') or '').lower()
            if direct_under_list and ch_name in ('scrollbar', 'background', '_background', '_itemrendererpool'):
                continue
        candidates.append((orig_idx, ch))

    vis_rows: list[tuple[int, dict]] = []
    if short_cls:
        need_cls = [(idx, ch) for idx, ch in candidates if ch['address'] != target_addr]
        resolved_objs = _batch_from_display(graph, [ch for _idx, ch in need_cls]) if need_cls else []
        obj_by_addr = {ch['address']: obj for (_idx, ch), obj in zip(need_cls, resolved_objs)}
        for orig_idx, ch in candidates:
            ch_addr = ch['address']
            if ch_addr == target_addr:
                vis_rows.append((orig_idx, ch))
                continue
            ch_obj = obj_by_addr.get(ch_addr)
            if ch_obj is not None:
                try:
                    ch_short = _short_class_name(_cached_class_name(graph, ch_obj, cache))
                except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                    raise
                except Exception:
                    ch_short = ''
                if ch_short and ch_short != short_cls:
                    continue
            vis_rows.append((orig_idx, ch))
    else:
        vis_rows = candidates

    if not any(ch['address'] == target_addr for _, ch in vis_rows):
        return None

    # Sort recycled/pooled rows by live DisplayObject pGeomData (x, y) twips when available.
    io = getattr(graph, 'io', None)
    if len(vis_rows) > 1 and io is not None:
        try:
            gptr_reqs = tuple(
                (ch['address'] + _DISPLAY_GEOM_PTR_OFFSET, 8, ch['owner_slot'], ch['address'], 0xe8)
                for _, ch in vis_rows
            )
            gptr_raws = _read_many_chunked(io, gptr_reqs)
            gptrs = [struct.unpack('<Q', raw)[0] for raw in gptr_raws]
            if all(gp and not (gp & 7) for gp in gptrs):
                xy_reqs = tuple(
                    (gp, 8, ch['address'] + _DISPLAY_GEOM_PTR_OFFSET, gp, 0x18)
                    for (_, ch), gp in zip(vis_rows, gptrs)
                )
                xy_raws = _read_many_chunked(io, xy_reqs)
                coords = [struct.unpack('<2i', raw) for raw in xy_raws]
                axis_vals = {c[0] if is_horizontal else c[1] for c in coords}
                if len(axis_vals) > 1:
                    if is_horizontal:
                        ranked = sorted(
                            zip(vis_rows, coords),
                            key=lambda item: (item[1][0], item[1][1], item[0][0]),
                        )
                    else:
                        ranked = sorted(
                            zip(vis_rows, coords),
                            key=lambda item: (item[1][1], item[1][0], item[0][0]),
                        )
                    vis_rows = [item[0] for item in ranked]
        except (NativeReadError, UIReadAborted, PacketAnchorChanged):
            raise
        except Exception:
            pass

    for pos, (_, ch) in enumerate(vis_rows):
        if ch['address'] == target_addr:
            return first_vis + pos
    return None
