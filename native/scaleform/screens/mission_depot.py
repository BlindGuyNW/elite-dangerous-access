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
    _read_fields_fast,
    _read_number_field,
    _read_string_field_fast,
)
from native.scaleform.models import UISessionCache
from native.scaleform.screens._batch import _read_string_fields_fast
from native.scaleform.screens.widgets import _read_numeric_stepper_texts


_DEPOT_RAW_RATIO_RE = re.compile(r'^\d+(?:\.\d+)?\s*/\s*\d+(?:\.\d+)?$')


def _fmt_depot_int(val: object) -> str | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
        return None
    return str(int(round(float(val))))


def _as_depot_float(val: object) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
        return None
    return float(val)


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
    if val is None:
        val = _read_field_fast(graph, obj, name, 'uint32', cache)
    return _as_depot_float(val)


def _read_depot_nums_batch(
    graph: DiscoveryPacket,
    obj: dict | None,
    names: tuple[str, ...],
    cache: UISessionCache | None,
    *,
    extra_specs: tuple[tuple[str, str], ...] = (),
) -> tuple[dict[str, float | None], dict[str, object]]:
    """Batch-read AS3 numeric slots (number -> int32 -> uint32 fallback) plus optional extra scalar slots."""
    nums: dict[str, float | None] = {n: None for n in names}
    extras: dict[str, object] = {n: None for n, _k in extra_specs}
    if obj is None:
        return nums, extras
    raw = _read_fields_fast(graph, obj, extra_specs + tuple((n, 'number') for n in names), cache)
    for n, _k in extra_specs:
        extras[n] = raw.get(n)
    missing: list[str] = []
    for n in names:
        val = _as_depot_float(raw.get(n))
        if val is not None:
            nums[n] = val
        else:
            missing.append(n)
    for fallback_kind in ('int32', 'uint32'):
        if not missing:
            break
        fb = _read_fields_fast(graph, obj, tuple((n, fallback_kind) for n in missing), cache)
        still_missing: list[str] = []
        for n in missing:
            val = _as_depot_float(fb.get(n))
            if val is not None:
                nums[n] = val
            else:
                still_missing.append(n)
        missing = still_missing
    return nums, extras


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
    nums, extras = _read_depot_nums_batch(
        graph,
        mdb_obj,
        ('_itemsInDepot', '_itemsInCargo', '_cargoSpace', '_maxDeliveryItems'),
        cache,
        extra_specs=(('_pickUp', 'boolean'),),
    )
    pick_up = extras['_pickUp']
    if not isinstance(pick_up, bool):
        return texts, description

    str_vals = _read_string_fields_fast(
        graph, mdb_obj, ('_baseTitle', '_baseButtonLabel', '_baseDescription'), cache,
    )
    base_title = _clean_text_token(str_vals.get('_baseTitle'))
    base_btn_lbl = _clean_text_token(str_vals.get('_baseButtonLabel'))
    base_desc = _clean_text_token(str_vals.get('_baseDescription'))

    items_in_depot = nums['_itemsInDepot']
    items_in_cargo = nums['_itemsInCargo']
    cargo_space = nums['_cargoSpace']
    max_delivery = nums['_maxDeliveryItems']

    st_obj, _st_node = _read_ref_or_child_node(graph, mdb_obj, mdb_node, '_stepper', cache, max_depth=2)
    step_nums, _ = _read_depot_nums_batch(graph, st_obj, ('_currValue', '_maxValue'), cache)
    step_curr = step_nums['_currValue']
    step_max = step_nums['_maxValue']

    if all(v is None for v in (items_in_depot, items_in_cargo, cargo_space, max_delivery, step_curr, step_max)):
        return texts, description

    curr_s = _fmt_depot_int(step_curr)
    step_max_s = _fmt_depot_int(step_max) if (step_max is not None and step_max > 0) else None
    counts: list[str] = []
    if pick_up is True:
        if curr_s is not None:
            amt = f'{curr_s} / {step_max_s}' if step_max_s is not None else curr_s
            counts.append(f"{_pick('수령 수량', 'Items Collecting')} {amt}")
        depot_s = _fmt_depot_int(items_in_depot)
        if depot_s is not None:
            counts.append(f"{_pick('창고 잔여', 'Items in Depot')} {depot_s}")
        space_s = _fmt_depot_int(cargo_space)
        if space_s is not None:
            counts.append(f"{_pick('남은 화물칸', 'Cargo Space')} {space_s}")
    elif pick_up is False:
        max_d_s = _fmt_depot_int(max_delivery) if (max_delivery is not None and max_delivery > 0) else step_max_s
        if curr_s is not None:
            amt = f'{curr_s} / {max_d_s}' if max_d_s is not None else curr_s
            counts.append(f"{_pick('납품 수량', 'Items Delivering')} {amt}")
        cargo_s = _fmt_depot_int(items_in_cargo)
        if cargo_s is not None:
            counts.append(f"{_pick('화물칸 잔여', 'Items Remaining in Cargo')} {cargo_s}")

    if not counts:
        return texts, description

    title = base_title or base_btn_lbl
    if not title:
        for t0 in texts:
            if t0 and not t0.replace('/', '').replace('.', '').isdigit():
                title = t0
                break
    out: list[str] = ([title] if title else []) + counts
    if base_desc:
        description = _merge_desc(description, [base_desc])
    return tuple(out), description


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
    st_obj, st_node = _read_ref_or_child_node(graph, mdb_obj, mdb_node, '_stepper', cache, max_depth=2)
    step_txts = _read_numeric_stepper_texts(graph, st_node, st_obj, cache) if st_node is not None else ()
    merged = [t0 for t0 in texts if not _DEPOT_RAW_RATIO_RE.match(t0.strip())] if step_txts else list(texts)
    if not merged and mdb_obj:
        base_title = _clean_text_token(_read_string_field_fast(graph, mdb_obj, '_baseTitle', cache))
        if base_title:
            merged.append(base_title)
    for st in step_txts:
        if st not in merged:
            merged.append(st)
    return True, tuple(merged), description
