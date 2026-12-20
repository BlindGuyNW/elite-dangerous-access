"""Read-only Scaleform Interdiction, Fuel Scoop, Notifications, and Hyperspace HUD reader."""
from __future__ import annotations

import math
from typing import Any

from elite_access.native_client import NativeReadError
from native.current_menu_probe import BUILD_ID, Limits, identity_key, number
from native.menu_discovery import DiscoveryPacket
from native.menu_watch_probe import PacketAnchorChanged
from native.module_watch import ModuleWatchReads
from native.scaleform.dom import (
    _clean_hud_text,
    _clean_percent_text,
    _collect_named_texts,
    _display_node_for_ref,
    _read_text_ref,
    _safe_from_display,
)
from native.scaleform.hud._fast_root import (
    _batch_fields,
    _batch_refs,
    capture_hud_fast_entry,
    validate_hud_roots_fast,
)
from native.scaleform.memory import (
    _cached_class_name,
    _read_field_fast,
    _read_number_field,
    _read_reference_fast,
    _read_string_field_fast,
)
from native.scaleform.models import (
    HyperspaceSystemInfo,
    SurvivalHudSnapshot,
    ToastNotification,
    UIReadAborted,
    UISessionCache,
)
from native.scaleform.resources import (
    _finish_packet,
    _read_registered_resources_fast,
    _read_resource_chain_fast,
    _resolve_game_arg,
    _sort_resources_for_classes,
    _validate_group_non_target_holders,
)
from native.ui_scheduler_discovery import read_ui_scheduler_components


_SURVIVAL_HUD_APP_CLASSES = frozenset({
    'InterdictionApp',
    'CockpitFuelScoopGaugeApp',
    'NotificationsApp',
    'CockpitInfoPanelApp',
})

_NOTIFICATION_COLOURS: dict[int, str] = {
    0: 'ORANGE',
    1: 'RED',
    2: 'YELLOW',
    3: 'BLUE',
    4: 'GREEN',
    5: 'WHITE',
}
_HYPERSPACE_TIMER_TYPES: dict[int, str] = {
    0: 'TYPE_OFF',
    1: 'TYPE_CHARGEBAR',
    2: 'TYPE_MESSAGE',
    3: 'TYPE_COUNTDOWN',
    4: 'TYPE_TIMER',
    5: 'TYPE_ENGINE_SPOOL_UP',
    6: 'TYPE_BLUE_MESSAGE',
}


def _read_interdiction_app(
    graph: DiscoveryPacket,
    root: dict,
    cache: UISessionCache | None,
) -> tuple[bool, float | None, float | None]:
    """Read InterdictionApp.interdictionRing visibility and (_progress0, _progress1)."""
    if root.get('own_visible') is False:
        return False, None, None
    ring = _read_reference_fast(graph, root, 'interdictionRing', cache)
    if ring is None or ring.get('own_visible') is not True:
        return False, None, None
    pvals = _batch_fields(
        graph, ring, (('_progress0', 'number'), ('_progress1', 'number')), cache,
        single_fn=_read_field_fast, number_fn=_read_number_field,
    )
    p0 = pvals.get('_progress0')
    p1 = pvals.get('_progress1')
    escape = round(float(p0), 4) if isinstance(p0, (int, float)) and math.isfinite(p0) else None
    tether = round(float(p1), 4) if isinstance(p1, (int, float)) and math.isfinite(p1) else None
    return True, escape, tether


def _read_fuel_scoop_gauge_app(
    graph: DiscoveryPacket,
    root: dict,
    cache: UISessionCache | None,
) -> tuple[bool, str | None, str | None, str | None, float | None, float | None]:
    """Read CockpitFuelScoopGaugeApp.content active state, rate, heat, and pace."""
    if root.get('own_visible') is False:
        return False, None, None, None, None, None
    crefs = _batch_refs(graph, root, ('content', '_content'), cache, single_fn=_read_reference_fast)
    content = crefs.get('content') or crefs.get('_content')
    if content is None or content.get('own_visible') is False:
        return False, None, None, None, None, None

    active_txt = _read_text_ref(graph, content, 'fuelScoopActiveField', cache)
    rate_txt = _read_text_ref(graph, content, 'fuelAmountField', cache)
    heat_txt = _clean_percent_text(_read_text_ref(graph, content, 'heatValueField', cache))
    hv = _read_number_field(graph, content, '_heatValue', cache)
    heat_val = round(hv, 4) if hv is not None else None

    pace_val: float | None = None
    pace_ref = _read_reference_fast(graph, content, 'fuelScoopPace', cache)
    if pace_ref is not None and pace_ref.get('own_visible') is not False:
        pv = _read_number_field(graph, pace_ref, '_pace', cache)
        if pv is not None:
            pace_val = round(pv, 4)

    is_active = bool(
        content.get('own_visible') is True
        and (active_txt or rate_txt or (pace_val is not None and pace_val > 0.0))
    )
    return is_active, active_txt, rate_txt, heat_txt, heat_val, pace_val


def _read_notifications_app(
    graph: DiscoveryPacket,
    root: dict,
    cache: UISessionCache | None,
) -> tuple[ToastNotification, ...]:
    """Read active ToastNotification items from NotificationsApp.content (notificationContainer / _pool)."""
    if root.get('own_visible') is False:
        return ()
    crefs = _batch_refs(graph, root, ('content', '_content'), cache, single_fn=_read_reference_fast)
    content = crefs.get('content') or crefs.get('_content')
    if content is None or content.get('own_visible') is False:
        return ()

    items: list[ToastNotification] = []
    seen_addrs: set[int] = set()
    pool_refs = _batch_refs(
        graph, content, ('notificationContainer', '_pool'), cache, single_fn=_read_reference_fast,
    )
    for cont_fld in ('notificationContainer', '_pool'):
        cont_ref = pool_refs.get(cont_fld)
        if cont_ref is None or cont_ref.get('own_visible') is False:
            continue
        cont_node = _display_node_for_ref(graph, cont_ref)
        if cont_node is None:
            continue
        try:
            children = graph.menu.children(cont_node)
        except (NativeReadError, UIReadAborted, PacketAnchorChanged):
            raise
        except Exception:
            continue
        for ch in children[:24]:
            addr = ch.get('address')
            if not addr or addr in seen_addrs or ch.get('own_visible') is False:
                continue
            seen_addrs.add(addr)
            nobj = _safe_from_display(graph, ch)
            if nobj is None:
                continue
            lbl = _clean_hud_text(_read_string_field_fast(graph, nobj, '_label', cache))
            if lbl is None:
                lbl = _read_text_ref(graph, nobj, 'label', cache)
            desc = _clean_hud_text(_read_string_field_fast(graph, nobj, '_description', cache))
            if desc is None:
                desc = _read_text_ref(graph, nobj, 'description', cache)
            if lbl is None and desc is None:
                continue
            nvals = _batch_fields(
                graph, nobj, (('_colour', 'int32'), ('_showLegalIcon', 'boolean')),
                cache, single_fn=_read_field_fast, number_fn=_read_number_field,
            )
            col_raw = nvals.get('_colour')
            colour = int(col_raw) if type(col_raw) is int else None
            colour_name = _NOTIFICATION_COLOURS.get(colour) if colour is not None else None
            show_legal = nvals.get('_showLegalIcon') is True
            items.append(ToastNotification(
                label=lbl,
                description=desc,
                colour=colour,
                colour_name=colour_name,
                show_legal_icon=show_legal,
            ))
    return tuple(items)


def _read_hyperspace_timer_info(
    graph: DiscoveryPacket,
    content: dict,
    cache: UISessionCache | None,
) -> HyperspaceSystemInfo | None:
    """Read active HyperspaceTimer & SystemInfo from CockpitInfoPanelApp.content.hyperspaceTimer."""
    ht_ref = _read_reference_fast(graph, content, 'hyperspaceTimer', cache)
    if ht_ref is None or ht_ref.get('own_visible') is False:
        return None

    t_raw = _read_field_fast(graph, ht_ref, '_type', 'int32', cache)
    timer_type = int(t_raw) if type(t_raw) is int else None
    timer_type_name = _HYPERSPACE_TIMER_TYPES.get(timer_type) if timer_type is not None else None
    message = _clean_hud_text(_read_string_field_fast(graph, ht_ref, '_message', cache))
    label = _read_text_ref(graph, ht_ref, 'label', cache)
    warning = _read_text_ref(graph, ht_ref, 'warning', cache)
    abort_label = _read_text_ref(graph, ht_ref, 'abortLabel', cache)

    dest_sys: str | None = None
    region_name: str | None = None
    stats: list[str] = []

    si_ref = _read_reference_fast(graph, ht_ref, 'systemInfo', cache)
    if si_ref is not None and si_ref.get('own_visible') is not False:
        dest_sys = _read_text_ref(graph, si_ref, 'destinationSystem', cache)
        region_name = _read_text_ref(graph, si_ref, 'regionNameLabel', cache)
        sm_ref = _read_reference_fast(graph, si_ref, 'statsMenu', cache)
        if sm_ref is not None and sm_ref.get('own_visible') is not False:
            sm_node = _display_node_for_ref(graph, sm_ref)
            if sm_node is not None:
                try:
                    sm_children = graph.menu.children(sm_node)
                except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                    raise
                except Exception:
                    sm_children = ()
                for ch in sm_children[:16]:
                    if ch.get('own_visible') is False:
                        continue
                    ch_obj = _safe_from_display(graph, ch)
                    heading = _read_text_ref(graph, ch_obj, 'headingLabel', cache) if ch_obj is not None else None
                    val = _read_text_ref(graph, ch_obj, 'valueLabel', cache) if ch_obj is not None else None
                    if heading and val:
                        entry = f'{heading}: {val}'
                    elif heading or val:
                        entry = heading or val
                    else:
                        txts = _collect_named_texts(graph, ch, max_nodes=8)
                        cleaned = [_clean_hud_text(v) for _n, v in txts if _clean_hud_text(v)]
                        entry = ': '.join(cleaned[:2]) if len(cleaned) >= 2 else (cleaned[0] if cleaned else None)
                    if entry and entry not in stats:
                        stats.append(entry)

    has_any = any((message, label, warning, abort_label, dest_sys, region_name, stats))
    if timer_type == 0 and not has_any:
        return None
    if timer_type is None and not has_any:
        return None

    return HyperspaceSystemInfo(
        timer_type=timer_type,
        timer_type_name=timer_type_name,
        message=message,
        label=label,
        warning=warning,
        abort_label=abort_label,
        destination_system=dest_sys,
        region_name=region_name,
        stats=tuple(stats),
    )


def read_survival_hud(
    session,
    context: Any = None,
    cache: UISessionCache | None = None,
    *,
    game: dict | None = None,
    limits: Limits | None = None,
) -> SurvivalHudSnapshot | None:
    """Read live Interdiction, Fuel Scoop, Toast Notifications, and Hyperspace SystemInfo in one packet."""
    resolved_game = _resolve_game_arg(session, context, game)
    if identity_key(session.game) != identity_key(resolved_game) or session.build_id != BUILD_ID:
        raise ValueError('scaleform_survival_hud_identity_mismatch')

    if cache is not None and cache.module_base != session.module_base:
        cache.clear(session.module_base)

    limits = limits or Limits(max_requests=3500, max_seconds=1.5, max_nodes=384, max_depth=16, max_children=128)
    io = ModuleWatchReads(session, limits, emit=None)
    io.pending_late_texts = []
    io.pending_text_validators = []

    if getattr(session, 'supports_fast_packet', False) is True:
        session.begin(limits.max_requests, math.ceil(limits.max_seconds * 1000), fast=True)
    else:
        session.begin(limits.max_requests, math.ceil(limits.max_seconds * 1000))

    found_interdiction = False
    found_scoop = False
    found_notifs = False
    found_info = False
    interdiction_active = False
    interdiction_escape_progress: float | None = None
    interdiction_tether_progress: float | None = None
    fuel_scoop_active = False
    fuel_scoop_active_text: str | None = None
    fuel_scoop_rate_text: str | None = None
    fuel_scoop_heat_text: str | None = None
    fuel_scoop_heat_value: float | None = None
    fuel_scoop_pace: float | None = None
    notifications: tuple[ToastNotification, ...] = ()
    hyperspace_info: HyperspaceSystemInfo | None = None
    packet_end = None
    failed = False

    def _apply_survival_root(cls_t: str, graph_t: DiscoveryPacket, root_t: dict) -> bool:
        nonlocal found_interdiction, found_scoop, found_notifs, found_info
        nonlocal interdiction_active, interdiction_escape_progress, interdiction_tether_progress
        nonlocal fuel_scoop_active, fuel_scoop_active_text, fuel_scoop_rate_text
        nonlocal fuel_scoop_heat_text, fuel_scoop_heat_value, fuel_scoop_pace
        nonlocal notifications, hyperspace_info

        if cls_t == 'InterdictionApp' and not found_interdiction:
            found_interdiction = True
            (
                interdiction_active,
                interdiction_escape_progress,
                interdiction_tether_progress,
            ) = _read_interdiction_app(graph_t, root_t, cache)
            return True
        if cls_t == 'CockpitFuelScoopGaugeApp' and not found_scoop:
            found_scoop = True
            (
                fuel_scoop_active,
                fuel_scoop_active_text,
                fuel_scoop_rate_text,
                fuel_scoop_heat_text,
                fuel_scoop_heat_value,
                fuel_scoop_pace,
            ) = _read_fuel_scoop_gauge_app(graph_t, root_t, cache)
            return True
        if cls_t == 'NotificationsApp' and not found_notifs:
            found_notifs = True
            notifications = _read_notifications_app(graph_t, root_t, cache)
            return True
        if cls_t == 'CockpitInfoPanelApp' and not found_info:
            found_info = True
            crefs = _batch_refs(graph_t, root_t, ('content', '_content'), cache, single_fn=_read_reference_fast)
            content = crefs.get('content') or crefs.get('_content')
            if content is not None and content.get('own_visible') is not False:
                hyperspace_info = _read_hyperspace_timer_info(graph_t, content, cache)
            return True
        return False

    try:
        fast_hit = validate_hud_roots_fast(
            io, session.module_base, cache, 'survival',
            read_chain_fn=_read_resource_chain_fast,
            class_name_fn=_cached_class_name,
            packet_cls=DiscoveryPacket,
        )
        if fast_hit is not None:
            for tgt in fast_hit['targets']:
                _apply_survival_root(tgt['cls'], tgt['graph'], tgt['root'])
        else:
            registry = read_ui_scheduler_components(
                io.read, io.module_read, build_id=BUILD_ID, module_base=session.module_base,
                recheck=False,
            )
            seen: set[int] = set()
            all_settled = True
            scan_clean = True
            fast_targets: list[dict[str, Any]] = []
            try:
                io._button_group_meta = {}
            except Exception:
                pass
            comps = registry['components']
            order = list(range(len(comps)))
            if (cache is not None and cache.survival_component_index is not None
                    and 0 <= cache.survival_component_index < len(comps)):
                idx0 = cache.survival_component_index
                order = [idx0] + [i for i in order if i != idx0]
            for comp_idx in order:
                if found_interdiction and found_scoop and found_notifs and found_info:
                    break
                comp = comps[comp_idx]
                group = _read_registered_resources_fast(io, session.module_base, comp)
                if not group['settled']:
                    all_settled = False
                    continue
                mgr = number(group['manager'])
                verified_holders = _validate_group_non_target_holders(
                    io, cache, group['resources'], _SURVIVAL_HUD_APP_CLASSES, seen,
                )
                for row in _sort_resources_for_classes(group['resources'], cache, _SURVIVAL_HUD_APP_CLASSES):
                    if found_interdiction and found_scoop and found_notifs and found_info:
                        break
                    res = number(row['resource'])
                    if res in seen:
                        continue
                    seen.add(res)
                    if cache is not None and verified_holders and res in verified_holders:
                        pre_cls = cache.get_resource_class(res)
                        if pre_cls is not None and pre_cls not in _SURVIVAL_HUD_APP_CLASSES:
                            continue
                    graph = DiscoveryPacket(io, session.module_base)
                    try:
                        chain = _read_resource_chain_fast(io, session.module_base, res, number(row['node']) + 16, mgr)
                        root_addr = number(chain['root'])
                        holder_addr = number(chain['holder']) if 'holder' in chain else None
                        if cache is not None:
                            prev_root = cache.resource_roots.get(res)
                            prev_holder = cache.resource_holders.get(res)
                            if ((prev_root is not None and prev_root != root_addr)
                                    or (prev_holder is not None and holder_addr is not None and prev_holder != holder_addr)):
                                cache.invalidate_resource(res, clear_traits=True)
                            cached_cls = cache.get_resource_class(res, root_addr, holder_addr=holder_addr)
                            if cached_cls is not None and cached_cls not in _SURVIVAL_HUD_APP_CLASSES:
                                continue
                        root = graph.from_display(root_addr, number(chain['root_owner_slot']))
                        cls = _cached_class_name(graph, root, cache)
                        if cache is not None:
                            cache.set_resource_class(res, cls, root_addr, holder_addr=holder_addr)
                    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                        raise
                    except Exception:
                        scan_clean = False
                        continue

                    if _apply_survival_root(cls, graph, root):
                        fast_targets.append({
                            'comp_idx': comp_idx, 'res': res, 'node_addr': number(row['node']),
                            'mgr': mgr, 'expected_root': root_addr, 'expected_holder': holder_addr,
                            'expected_cls': cls,
                        })
                        if cache is not None:
                            if cls == 'CockpitInfoPanelApp' or cache.survival_component_index is None:
                                cache.survival_component_index = comp_idx
            if cache is not None and all_settled and scan_clean and fast_targets:
                missing_opt = not (found_interdiction and found_scoop and found_notifs and found_info)
                entry = capture_hud_fast_entry(
                    io, session.module_base, registry, fast_targets,
                    all_settled=all_settled, missing_optional=missing_opt,
                )
                if entry is not None:
                    cache.hud_roots_fast['survival'] = entry
    except BaseException:
        failed = True
        raise
    finally:
        packet_end = _finish_packet(session, discard_only=failed)

    if (not isinstance(packet_end, dict)
            or packet_end.get('validated') is not True
            or packet_end.get('identity_and_file_verified_at_end') is not True
            or not (found_interdiction or found_scoop or found_notifs or found_info)):
        return None

    return SurvivalHudSnapshot(
        interdiction_active=interdiction_active,
        interdiction_escape_progress=interdiction_escape_progress,
        interdiction_tether_progress=interdiction_tether_progress,
        fuel_scoop_active=fuel_scoop_active,
        fuel_scoop_active_text=fuel_scoop_active_text,
        fuel_scoop_rate_text=fuel_scoop_rate_text,
        fuel_scoop_heat_text=fuel_scoop_heat_text,
        fuel_scoop_heat_value=fuel_scoop_heat_value,
        fuel_scoop_pace=fuel_scoop_pace,
        notifications=notifications,
        hyperspace_info=hyperspace_info,
        validated=True,
        elapsed_ms=packet_end.get('elapsed_ms', 0),
        request_count=io.count,
    )
