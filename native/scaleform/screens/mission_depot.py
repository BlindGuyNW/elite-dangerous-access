"""MissionDepotButton paired AS3 count reader and slider deduplication helper."""
from __future__ import annotations

import math
import re

from native.menu_discovery import DiscoveryPacket
from native.scaleform._i18n import _pick
from native.scaleform.dom import (
    _find_ancestor,
    _merge_desc,
    _read_ref_or_child_node,
    _safe_from_display,
)
from native.scaleform.focus_format import _clean_text_token
from native.scaleform.memory import (
    _read_field_fast,
    _read_number_field,
    _read_string_field_fast,
)
from native.scaleform.models import UISessionCache
from native.scaleform.screens.widgets import _read_numeric_stepper_texts


_DEPOT_RAW_RATIO_RE = re.compile(r'^\d+(?:\.\d+)?\s*/\s*\d+(?:\.\d+)?$')


def _fmt_depot_int(val: object) -> str | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
        return None
    return str(int(round(float(val))))


def _read_depot_num(
    graph: DiscoveryPacket,
    obj: dict | None,
    name: str,
    cache: UISessionCache | None,
) -> float | None:
    if obj is None:
        return None
    val = _read_number_field(graph, obj, name, cache)
    if val is None:
        val = _read_field_fast(graph, obj, name, 'int32', cache)
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
        return None
    return float(val)


def _format_mission_depot_button(
    graph: DiscoveryPacket,
    mdb_node: dict,
    mdb_obj: dict | None,
    texts: tuple[str, ...],
    description: str | None,
    cache: UISessionCache | None,
) -> tuple[tuple[str, ...], str | None]:
    """Build paired Mission Depot counts from authoritative AS3 slots on MissionDepotButton."""
    if mdb_obj is None:
        return texts, description
    base_title = _clean_text_token(_read_string_field_fast(graph, mdb_obj, '_baseTitle', cache))
    base_btn_lbl = _clean_text_token(_read_string_field_fast(graph, mdb_obj, '_baseButtonLabel', cache))
    base_desc = _clean_text_token(_read_string_field_fast(graph, mdb_obj, '_baseDescription', cache))
    pick_up = _read_field_fast(graph, mdb_obj, '_pickUp', 'boolean', cache)
    items_in_depot = _read_depot_num(graph, mdb_obj, '_itemsInDepot', cache)
    items_in_cargo = _read_depot_num(graph, mdb_obj, '_itemsInCargo', cache)
    cargo_space = _read_depot_num(graph, mdb_obj, '_cargoSpace', cache)
    max_delivery = _read_depot_num(graph, mdb_obj, '_maxDeliveryItems', cache)
    st_obj, _st_node = _read_ref_or_child_node(graph, mdb_obj, mdb_node, '_stepper', cache, max_depth=2)
    step_curr = _read_depot_num(graph, st_obj, '_currValue', cache)
    step_max = _read_depot_num(graph, st_obj, '_maxValue', cache)

    if all(v is None for v in (items_in_depot, items_in_cargo, cargo_space, max_delivery, step_curr, step_max)):
        return texts, description

    title = base_title or base_btn_lbl
    if not title:
        for t0 in texts:
            if t0 and not t0.replace('/', '').replace('.', '').isdigit():
                title = t0
                break
    out: list[str] = []
    if title:
        out.append(title)

    curr_s = _fmt_depot_int(step_curr)
    step_max_s = _fmt_depot_int(step_max) if (step_max is not None and step_max > 0) else None
    if pick_up is True:
        if curr_s is not None:
            amt = f'{curr_s} / {step_max_s}' if step_max_s is not None else curr_s
            out.append(f"{_pick('수령 수량', 'Items Collecting')} {amt}")
        depot_s = _fmt_depot_int(items_in_depot)
        if depot_s is not None:
            out.append(f"{_pick('창고 잔여', 'Items in Depot')} {depot_s}")
        space_s = _fmt_depot_int(cargo_space)
        if space_s is not None:
            out.append(f"{_pick('남은 화물칸', 'Cargo Space')} {space_s}")
    else:
        max_d_s = _fmt_depot_int(max_delivery) if (max_delivery is not None and max_delivery > 0) else step_max_s
        if curr_s is not None or max_d_s is not None or items_in_cargo is not None:
            deliv_cur = curr_s if curr_s is not None else '0'
            amt = f'{deliv_cur} / {max_d_s}' if max_d_s is not None else deliv_cur
            out.append(f"{_pick('납품 수량', 'Items Delivering')} {amt}")
        cargo_s = _fmt_depot_int(items_in_cargo)
        if cargo_s is not None:
            out.append(f"{_pick('화물칸 잔여', 'Items Remaining in Cargo')} {cargo_s}")

    if base_desc:
        description = _merge_desc(description, [base_desc])
    return tuple(out) if out else texts, description


def _peek_mission_depot_context(
    graph: DiscoveryPacket,
    node: dict,
    short_cls: str,
    ancestors: tuple[tuple[dict, str | None], ...],
    texts: tuple[str, ...],
    description: str | None,
    cache: UISessionCache | None,
) -> tuple[bool, tuple[str, ...], str | None]:
    """Handle MissionDepotButton and its Confirm/Cancel children; returns (handled, texts, description)."""
    mdb = (node, short_cls) if short_cls == 'MissionDepotButton' else _find_ancestor(ancestors, classes=('MissionDepotButton',))
    if mdb is None:
        return False, texts, description
    mdb_node, _ = mdb
    mdb_obj = _safe_from_display(graph, mdb_node)
    if short_cls == 'MissionDepotButton':
        out_texts, out_desc = _format_mission_depot_button(graph, mdb_node, mdb_obj, texts, description, cache)
        return True, out_texts, out_desc
    if (node.get('name') or '') == 'cancel':
        return True, texts, description
    base_title = _clean_text_token(_read_string_field_fast(graph, mdb_obj, '_baseTitle', cache)) if mdb_obj else None
    st_obj, st_node = _read_ref_or_child_node(graph, mdb_obj, mdb_node, '_stepper', cache, max_depth=2)
    step_txts = _read_numeric_stepper_texts(graph, st_node, st_obj, cache) if st_node is not None else ()
    merged = [t0 for t0 in texts if not _DEPOT_RAW_RATIO_RE.match(t0.strip())] if step_txts else list(texts)
    if not merged and base_title:
        merged.append(base_title)
    for st in step_txts:
        if st not in merged:
            merged.append(st)
    return True, tuple(merged), description
