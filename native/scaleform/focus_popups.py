"""HUDPopup, ModuleManagementPopup, PopUp, and FireGroupRow focus resolution."""
from __future__ import annotations

import struct
from typing import Any

from elite_access.native_client import NativeReadError
from native.current_menu_probe import BUILD_ID
from native.menu_discovery import DiscoveryPacket
from native.menu_watch_probe import PacketAnchorChanged
from native.scaleform._i18n import _pick, _t
from native.scaleform.dom import (
    _collect_named_texts,
    _find_descendant_visible,
    _read_ref_or_child_text,
)
from native.scaleform.focus_extract import _extract_focused_node_hit
from native.scaleform.focus_format import _order_and_clean_texts
from native.scaleform.labels import POPUP_LABELS, _short_class_name
from native.scaleform.memory import (
    _bulk_cache_catalog,
    _cached_class_name,
    _read_field_fast,
    _read_fields_fast,
    _read_plain_ref_ptr,
)
from native.scaleform.models import UIReadAborted, UISessionCache
from native.scaleform.screens.cockpit_panels import _read_fire_group_column_labels


def _read_hud_popup_focused_as3(
    graph: DiscoveryPacket,
    popup_obj: dict,
    cache: UISessionCache | None,
    *,
    handler_field: str = 'inputHandler',
) -> int | None:
    """Resolve inputHandler/_focusInputHandler._focusedItem AS3 pointer (ListLinearFocusInputHandler)."""
    if not hasattr(graph, 'ensure_catalog'):
        try:
            ih = graph.reference(popup_obj, handler_field)
            fi = graph.reference(ih, '_focusedItem')
            return fi.get('as3') if isinstance(fi, dict) else None
        except (NativeReadError, UIReadAborted, PacketAnchorChanged):
            raise
        except Exception:
            return None
    ih_res = _read_plain_ref_ptr(
        graph, popup_obj['as3'], popup_obj['owner_slot'], popup_obj['traits'], handler_field, cache,
    )
    if ih_res is None:
        return None
    ih_ptr, ih_slot = ih_res
    try:
        from native.as3_catalog import catalog_slots
        ih_traits = struct.unpack('<Q', graph.io.read(ih_ptr + 0x28, 8, ih_slot, ih_ptr, 0x100))[0]
        fi_key = (ih_traits, '_focusedItem', 'reference_wrapper')
        fi_off: int | None = None
        if cache is not None and fi_key in cache.field_offsets:
            fi_off = cache.field_offsets[fi_key]
        elif cache is not None and ih_traits in cache.cataloged_traits:
            fi_off = None
        else:
            cat = catalog_slots(
                graph.io.read, build_id=BUILD_ID, instance=ih_ptr,
                instance_owner_slot=ih_slot, traits=ih_traits,
                max_depth=12, max_slots=256, read_values=False,
            )
            if cache is not None:
                _bulk_cache_catalog(ih_traits, cat, cache)
                fi_off = cache.field_offsets.get(fi_key)
            else:
                for cont in cat.get('containers', ()):
                    for slot in cont.get('slots', ()):
                        if slot.get('name') == '_focusedItem' and slot.get('storage') == 'reference_wrapper':
                            fi_off = slot.get('offset_or_index')
                            break
                    if fi_off is not None:
                        break
        if fi_off is None:
            return None
        raw = graph.io.read(ih_ptr + fi_off, 8, ih_slot, ih_ptr, fi_off + 8)
        fi_ptr = struct.unpack('<Q', raw)[0] & ~3
        return fi_ptr if fi_ptr else None
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except Exception:
        return None



_LINEAR_FOCUS_HANDLER_FIELDS: dict[str, str] = {
    'HUDPopup': 'inputHandler',
    'PopUp': 'inputHandler',
    'ModuleManagementPopup': '_inputHandler',
    'RefineryBinsPanel': '_focusInputHandler',
    'HorizontalScrollingList': '_ListLinearFocusInputHandler',
}


def _read_module_management_popup_title(
    graph: DiscoveryPacket,
    node: dict,
    popup_obj: dict | None,
    cache: UISessionCache | None,
) -> str | None:
    """Read ModuleManagementPopup moduleLabel + moduleSubLabel as a concise popup title."""
    mlbl = _read_ref_or_child_text(graph, popup_obj, node, 'moduleLabel', cache, max_depth=2)
    mslbl = _read_ref_or_child_text(graph, popup_obj, node, 'moduleSubLabel', cache, max_depth=2)
    if mlbl and mslbl and mslbl.casefold() != mlbl.casefold():
        return f'{mlbl}, {mslbl}'
    return mlbl or mslbl


def _check_hud_popup_focus(
    graph: DiscoveryPacket,
    node: dict,
    popup_obj: dict,
    *,
    cache: UISessionCache | None,
    section_name: str | None,
    section_label: str | None,
    popup_label: str | None,
    is_generic_popup: bool = False,
    handler_field: str = 'inputHandler',
    short_cls: str = 'HUDPopup',
    root_class: str | None = None,
    ancestors: tuple[tuple[dict, str | None], ...] = (),
    focused_index: int | None = None,
    hud_popup_seen: list[dict[str, Any]] | None = None,
    _nest_depth: int = 0,
) -> dict[str, Any] | None:
    """Resolve focused item inside ListLinearFocusInputHandler containers.

    Handles deprecated.elite.components::HUDPopup (inputHandler), PopUp (inputHandler),
    ModuleManagementPopup (_inputHandler), RefineryBinsPanel (_focusInputHandler), and
    HorizontalScrollingList (_ListLinearFocusInputHandler).
    """
    focused_as3 = _read_hud_popup_focused_as3(
        graph, popup_obj, cache, handler_field=handler_field,
    )

    if short_cls != 'HUDPopup':
        if focused_as3 is None:
            return None
        next_popup_label = popup_label
        if short_cls == 'ModuleManagementPopup':
            mm_title = _read_module_management_popup_title(graph, node, popup_obj, cache)
            if mm_title:
                next_popup_label = mm_title
        elif short_cls == 'PopUp':
            p_title = (
                _read_ref_or_child_text(graph, popup_obj, node, 'title', cache, max_depth=2)
                or _read_ref_or_child_text(graph, popup_obj, node, 'category', cache, max_depth=2)
            )
            if p_title:
                next_popup_label = p_title

        node_cls = _cached_class_name(graph, popup_obj, cache)
        root_anc = ancestors + ((node, node_cls),)
        queue: list[tuple[dict, tuple[tuple[dict, str | None], ...], int | None]] = [(node, ancestors, None)]
        seen: set[int] = set()
        matched_entry: tuple[int | None, dict, dict, str | None, tuple[tuple[dict, str | None], ...]] | None = None
        while queue and len(seen) < 160:
            cur, cur_anc, peer_idx = queue.pop(0)
            addr = cur['address']
            if addr in seen or cur.get('own_visible') is False:
                continue
            seen.add(addr)
            cur_cls: str | None = node_cls if addr == node['address'] else None
            if addr != node['address'] and cur.get('kind') == 'container':
                try:
                    co = graph.from_display(addr, cur['owner_slot'])
                    cur_cls = _cached_class_name(graph, co, cache)
                except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                    raise
                except Exception:
                    co, cur_cls = None, None
                if co is not None and co.get('as3') == focused_as3:
                    matched_entry = (peer_idx, cur, co, cur_cls, cur_anc)
                    break
            if cur.get('kind') == 'container':
                next_anc = root_anc if addr == node['address'] else (cur_anc + ((cur, cur_cls),))
                try:
                    children = graph.menu.children(cur)[:32]
                except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                    raise
                except Exception:
                    children = ()
                vis_cont_idx = 0
                for ch in children:
                    if ch['address'] in seen or ch.get('own_visible') is False:
                        continue
                    ch_idx: int | None = None
                    if ch.get('kind') == 'container':
                        ch_idx = vis_cont_idx
                        vis_cont_idx += 1
                    queue.append((ch, next_anc, ch_idx))

        if matched_entry is None:
            return None

        idx, inode, iobj, icls, ianc = matched_entry
        short_icls = _short_class_name(icls)
        eff_idx = idx if idx is not None else focused_index
        if _nest_depth < 3:
            if short_icls in _LINEAR_FOCUS_HANDLER_FIELDS:
                nested_hit = _check_hud_popup_focus(
                    graph, inode, iobj, cache=cache,
                    section_name=section_name, section_label=section_label,
                    popup_label=next_popup_label, is_generic_popup=is_generic_popup,
                    handler_field=_LINEAR_FOCUS_HANDLER_FIELDS[short_icls],
                    short_cls=short_icls, root_class=root_class,
                    ancestors=ianc, focused_index=eff_idx, _nest_depth=_nest_depth + 1,
                )
                if nested_hit is not None:
                    return nested_hit
            elif short_icls == 'ModuleManagementPopupOptions':
                from native.scaleform.focus_walk import _walk_focus_tree
                nested_hit = _walk_focus_tree(
                    graph, inode, cache=cache, root_class=root_class,
                    in_focus_scope=True,
                    section_name=section_name, section_label=section_label,
                    popup_label=next_popup_label, focused_index=eff_idx,
                    ancestors=ianc,
                )
                if nested_hit is not None:
                    return nested_hit

        hit = _extract_focused_node_hit(
            graph, inode, iobj, icls,
            cache=cache, root_class=root_class,
            section_name=section_name, section_label=section_label,
            popup_label=next_popup_label, focused_index=eff_idx,
            ancestors=ianc,
        )
        if hit is not None:
            texts = hit['texts']
            toggled = hit.get('toggled')
            if short_icls == 'HUDPopupRadioButton':
                checked = _find_descendant_visible(graph, inode, 'check')
                if checked is not None:
                    chk_tok = _pick('선택됨', 'checked') if checked else _pick('선택 안 됨', 'unchecked')
                    if chk_tok not in texts:
                        texts = texts + (chk_tok,)
            if toggled is None and short_icls in ('ModulePopUpButton', 'HUDPopupModuleBoost'):
                sel = _read_field_fast(graph, iobj, '_selected', 'boolean', cache)
                if sel is True:
                    toggled = True
            if texts or hit.get('is_text_input'):
                if texts is not hit['texts'] or toggled is not hit.get('toggled'):
                    hit = {**hit, 'texts': texts, 'toggled': toggled}
                return hit
        texts, description = _order_and_clean_texts(_collect_named_texts(graph, inode, max_nodes=24))
        if short_icls == 'HUDPopupRadioButton':
            checked = _find_descendant_visible(graph, inode, 'check')
            if checked is not None:
                texts = texts + (_pick('선택됨', 'checked') if checked else _pick('선택 안 됨', 'unchecked'),)
        if not texts:
            return None
        return {
            'section_name': section_name,
            'section_label': section_label,
            'popup_label': next_popup_label,
            'control_name': inode.get('name'),
            'control_class': icls,
            'texts': texts,
            'description': description,
            'focused_index': eff_idx,
            'enabled': True,
            'toggled': None,
            'expanded': None,
        }

    # Collect visible popup button items in display order (HUDPopup).
    items: list[tuple[dict, dict, str]] = []
    direct_focused_match: tuple[dict, dict, str] | None = None
    queue_hp = [node]
    seen_hp: set[int] = set()
    title_label = POPUP_LABELS['HUDPopup'] if (popup_label is None or is_generic_popup) else popup_label
    while queue_hp and len(seen_hp) < 160:
        cur = queue_hp.pop(0)
        addr = cur['address']
        if addr in seen_hp or cur.get('own_visible') is False:
            continue
        seen_hp.add(addr)
        if addr != node['address']:
            if cur.get('name') == 'title':
                t_texts, _ = _order_and_clean_texts(_collect_named_texts(graph, cur, max_nodes=8))
                if t_texts:
                    title_label = t_texts[0]
            if cur.get('kind') == 'container':
                try:
                    co = graph.from_display(addr, cur['owner_slot'])
                    ccls = _cached_class_name(graph, co, cache)
                except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                    raise
                except Exception:
                    co, ccls = None, None
                if co is not None and _short_class_name(ccls) in ('HUDPopupRadioButton', 'HUDPopupButtonBase', 'HUDPopupButtonLarge'):
                    items.append((cur, co, ccls))
                    continue
                if co is not None and focused_as3 is not None and co.get('as3') == focused_as3 and direct_focused_match is None:
                    direct_focused_match = (cur, co, ccls or '')
        if cur.get('kind') == 'container':
            try:
                for ch in graph.menu.children(cur)[:32]:
                    if ch['address'] not in seen_hp:
                        queue_hp.append(ch)
            except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                raise
            except Exception:
                pass

    def _build_hp_hit(idx: int | None, inode: dict, icls: str) -> dict[str, Any] | None:
        texts, description = _order_and_clean_texts(_collect_named_texts(graph, inode, max_nodes=24))
        short_icls = _short_class_name(icls)
        if short_icls == 'HUDPopupRadioButton':
            checked = _find_descendant_visible(graph, inode, 'check')
            if checked is not None:
                texts = texts + (_pick('선택됨', 'checked') if checked else _pick('선택 안 됨', 'unchecked'),)
        if not texts:
            return None
        return {
            'section_name': section_name,
            'section_label': section_label,
            'popup_label': title_label,
            'control_name': inode.get('name'),
            'control_class': icls,
            'texts': texts,
            'description': description,
            'focused_index': idx,
            'enabled': True,
            'toggled': None,
            'expanded': None,
        }

    matched: tuple[int | None, dict, dict, str] | None = None
    for idx, (inode, iobj, icls) in enumerate(items):
        if focused_as3 is not None and iobj.get('as3') == focused_as3:
            matched = (idx, inode, iobj, icls)
            break
    if matched is None:
        highlighted_match: tuple[int, dict, dict, str] | None = None
        focus_specs = (
            ('_focused', 'boolean'),
            ('_isFocused', 'boolean'),
            ('_isCurrentFocus', 'boolean'),
            ('_infocus', 'boolean'),
            ('_inFocus', 'boolean'),
            ('_highlighted', 'boolean'),
        )
        for idx, (inode, iobj, icls) in enumerate(items):
            fvals = _read_fields_fast(graph, iobj, focus_specs, cache)
            if any(fvals.get(k) is True for k in ('_focused', '_isFocused', '_isCurrentFocus', '_infocus', '_inFocus')):
                matched = (idx, inode, iobj, icls)
                break
            if highlighted_match is None and fvals.get('_highlighted') is True:
                highlighted_match = (idx, inode, iobj, icls)
        if matched is None and highlighted_match is not None:
            matched = highlighted_match
    if matched is None and direct_focused_match is not None:
        dnode, dobj, dcls = direct_focused_match
        matched = (None, dnode, dobj, dcls)
    if matched is None:
        if hud_popup_seen is not None:
            fb_hit = _build_hp_hit(0, items[0][0], items[0][2]) if items else None
            hud_popup_seen.append({'popup_label': title_label, 'fallback_hit': fb_hit})
        return None

    idx, inode, _iobj, icls = matched
    return _build_hp_hit(idx, inode, icls)


def _check_fire_group_row_focus(
    graph: DiscoveryPacket,
    node: dict,
    *,
    cache: UISessionCache | None,
    ancestors: tuple[tuple[dict, str | None], ...],
    section_name: str | None,
    section_label: str | None,
    popup_label: str | None,
    focused_index: int | None,
) -> dict[str, Any] | None:
    """Detect focused FireGroupSelector via its visible focusIndicator child."""
    try:
        children = graph.menu.children(node)
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except Exception:
        return None
    selectors: list[dict] = []
    for ch in children[:24]:
        if ch.get('own_visible') is False or ch.get('kind') != 'container':
            continue
        try:
            cobj = graph.from_display(ch['address'], ch['owner_slot'])
            ccls = _short_class_name(_cached_class_name(graph, cobj, cache))
        except (NativeReadError, UIReadAborted, PacketAnchorChanged):
            raise
        except Exception:
            continue
        if ccls == 'FireGroupSelector':
            selectors.append(ch)
    for col_idx, sel_node in enumerate(selectors):
        try:
            sel_children = graph.menu.children(sel_node)
        except (NativeReadError, UIReadAborted, PacketAnchorChanged):
            raise
        except Exception:
            continue
        has_indicator = any(
            sc.get('name') == 'focusIndicator' and sc.get('own_visible') is not False
            for sc in sel_children[:12]
        )
        if not has_indicator:
            continue
        row_texts, _ = _order_and_clean_texts(_collect_named_texts(graph, node, max_nodes=24))
        sel_texts, _ = _order_and_clean_texts(_collect_named_texts(graph, sel_node, max_nodes=12))
        col_labels = _read_fire_group_column_labels(graph, ancestors, cache)
        if col_idx < len(col_labels):
            col_tag = (
                _pick('새 그룹', 'New group')
                if col_labels[col_idx] == '+'
                else _t('그룹 {}', 'Group {}', col_labels[col_idx])
            )
        else:
            col_tag = _t('그룹 {}', 'Group {}', chr(ord('A') + col_idx))
        merged = list(row_texts)
        merged.append(col_tag)
        for st in sel_texts:
            if st not in merged:
                merged.append(st)
        return {
            'section_name': section_name,
            'section_label': section_label,
            'popup_label': popup_label,
            'control_name': f'fire_group_col_{col_idx}',
            'control_class': 'components.fireGroups::FireGroupSelector',
            'texts': tuple(merged),
            'description': None,
            'focused_index': focused_index,
            'enabled': True,
            'toggled': None,
            'expanded': None,
        }
    return None
