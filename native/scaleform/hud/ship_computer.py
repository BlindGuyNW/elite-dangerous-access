"""Read-only Scaleform CockpitInfoPanelApp, Objectives, HeadlockedText, and TutorialApp reader."""
from __future__ import annotations

import math
import re
from typing import Any

from elite_access.native_client import NativeReadError
from native.current_menu_probe import BUILD_ID, Limits, identity_key, number
from native.menu_discovery import DiscoveryPacket
from native.menu_watch_probe import PacketAnchorChanged
from native.module_watch import ModuleWatchReads
from native.scaleform._i18n import _pick
from native.scaleform.dom import (
    _clean_hud_text,
    _collect_named_texts,
    _display_node_for_ref,
    _pick_first_text,
    _read_text_ref,
)
from native.scaleform.labels import _short_class_name
from native.scaleform.memory import (
    _cached_class_name,
    _display_node_with_name,
    _read_field_fast,
    _read_reference_fast,
    _read_string_field_fast,
)
from native.scaleform.models import ShipComputerSnapshot, UIReadAborted, UISessionCache
from native.scaleform.resources import (
    _finish_packet,
    _read_registered_resources_fast,
    _read_resource_chain_fast,
    _sort_resources_for_classes,
    _validate_group_non_target_holders,
)
from native.ui_scheduler_discovery import read_ui_scheduler_components


def _read_notification_queue_text(
    graph: DiscoveryPacket,
    content: dict,
    field_name: str,
    cache: UISessionCache | None,
) -> str | None:
    """Read active text from a NotificationQueue ONLY while visibly showing a message."""
    q_ref = _read_reference_fast(graph, content, field_name, cache)
    if q_ref is None or q_ref.get('own_visible') is not True:
        return None
    showing = _read_field_fast(graph, q_ref, '_showingMessage', 'boolean', cache)
    if showing is not True:
        return None
    cur_ref = _read_reference_fast(graph, q_ref, '_currentNotification', cache)
    if cur_ref is None or cur_ref.get('own_visible') is not True:
        return None
    cur_node = _display_node_for_ref(graph, cur_ref)
    if cur_node is None:
        return None
    pairs = _collect_named_texts(graph, cur_node, max_nodes=24)
    seen_vals: list[str] = []
    for _fname, raw in pairs:
        cleaned = _clean_hud_text(raw)
        if cleaned and not cleaned.startswith('&') and cleaned not in seen_vals:
            seen_vals.append(cleaned)
    return ' '.join(seen_vals) if seen_vals else None


def _read_log_entry_text(
    graph: DiscoveryPacket,
    child_node: dict,
    cache: UISessionCache | None,
) -> str | None:
    """Read the complete raw text of a components::LogEntry (preferring _entryText)."""
    try:
        entry_obj = graph.from_display(child_node['address'], child_node['owner_slot'])
        raw = _read_string_field_fast(graph, entry_obj, '_entryText', cache)
        cleaned = _clean_hud_text(raw)
        if cleaned:
            return cleaned
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except Exception:
        pass
    try:
        for _fname, txt in _collect_named_texts(graph, child_node, max_nodes=6):
            cleaned = _clean_hud_text(txt)
            if cleaned:
                return cleaned
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except Exception:
        pass
    return None


_SHIP_COMPUTER_APP_CLASSES = frozenset({
    'CockpitInfoPanelApp',
    'HeadlockedTextApp',
    'TutorialApp',
})



def _read_objectives_panel(
    graph: DiscoveryPacket,
    content: dict,
    cache: UISessionCache | None,
) -> tuple[dict[str, Any], ...]:
    """Read live tutorial/scenario objectives from CockpitInfoPanelApp.notificationPanelStack.objectivesPanel."""
    try:
        nps_ref = _read_reference_fast(graph, content, 'notificationPanelStack', cache)
        if nps_ref is None or nps_ref.get('own_visible') is not True:
            return ()
        op_ref = _read_reference_fast(graph, nps_ref, 'objectivesPanel', cache)
        if op_ref is None or op_ref.get('own_visible') is not True:
            return ()
        dp_ref = _read_reference_fast(graph, op_ref, '_dataPane', cache)
        if dp_ref is not None and dp_ref.get('own_visible') is False:
            return ()
        start_node = (
            _display_node_for_ref(graph, dp_ref)
            if dp_ref is not None
            else _display_node_for_ref(graph, op_ref)
        )
        if start_node is None:
            return ()

        items: list[dict[str, Any]] = []
        stack: list[tuple[dict, int]] = [(start_node, 0)]
        seen_addrs: set[int] = set()
        visited = 0
        while stack and visited < 96 and len(items) < 16:
            node, depth = stack.pop()
            addr = node.get('address')
            if not addr or addr in seen_addrs:
                continue
            seen_addrs.add(addr)
            if node.get('own_visible') is False or node.get('kind') != 'container':
                continue
            visited += 1

            obj = None
            cls_n: str | None = None
            try:
                obj = graph.from_display(addr, node['owner_slot'])
                cls_n = _cached_class_name(graph, obj, cache)
            except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                raise
            except Exception:
                obj = None
                cls_n = None

            if cls_n == 'elite.skins::ScrollPaneSkin':
                continue
            if cls_n == 'components.notificationPanels::ObjectiveItemRenderer' and obj is not None:
                label = _read_text_ref(graph, obj, 'labelField', cache)
                if not label or label.startswith('&'):
                    continue
                child_ref = _read_reference_fast(graph, obj, 'childIcon', cache)
                is_child = bool(child_ref is not None and child_ref.get('own_visible') is True)
                succ_ref = _read_reference_fast(graph, obj, 'successIcon', cache)
                succeeded = bool(succ_ref is not None and succ_ref.get('own_visible') is True)
                fail_ref = _read_reference_fast(graph, obj, 'failureIcon', cache)
                failed = bool(fail_ref is not None and fail_ref.get('own_visible') is True)
                outcome = _read_text_ref(graph, obj, 'outcomeField', cache)
                if outcome and outcome.startswith('&'):
                    outcome = None
                time_rem = _read_text_ref(graph, obj, 'timeRemainingField', cache)
                if time_rem and time_rem.startswith('&'):
                    time_rem = None
                progress: str | None = None
                pc_ref = _read_reference_fast(graph, obj, 'progressCounter', cache)
                if pc_ref is not None and pc_ref.get('own_visible') is True:
                    pc_node = _display_node_for_ref(graph, pc_ref)
                    if pc_node is not None:
                        pc_vals: list[str] = []
                        for _fn, raw_pc in _collect_named_texts(graph, pc_node, max_nodes=8):
                            c_pc = _clean_hud_text(raw_pc)
                            if c_pc and not c_pc.startswith('&') and c_pc not in pc_vals:
                                pc_vals.append(c_pc)
                        if pc_vals:
                            progress = ' '.join(pc_vals)
                items.append({
                    'label': label,
                    'is_child': is_child,
                    'progress': progress,
                    'time_remaining': time_rem,
                    'outcome': outcome,
                    'succeeded': succeeded,
                    'failed': failed,
                })
                continue

            if depth < 6:
                try:
                    children = graph.menu.children(node)
                except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                    raise
                except Exception:
                    children = []
                for ch in reversed(children):
                    stack.append((ch, depth + 1))

        return tuple(items)
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except Exception:
        return ()


def _read_headlocked_text_app(
    graph: DiscoveryPacket,
    root: dict,
    root_addr: int,
    cache: UISessionCache | None,
) -> str | None:
    """Read center-screen prompt from HeadlockedTextApp.content.displayBox ONLY when visibly shown."""
    try:
        root_node = graph.nodes.get(root_addr, {})
        if root_node.get('own_visible') is not True:
            return None
        content = _read_reference_fast(graph, root, 'content', cache)
        if content is None or content.get('own_visible') is not True:
            return None
        db = _read_reference_fast(graph, content, 'displayBox', cache)
        if db is None or db.get('own_visible') is not True:
            return None
        intr = _read_reference_fast(graph, db, 'interior', cache)
        if intr is None or intr.get('own_visible') is False:
            return None
        txt = _read_text_ref(graph, intr, 'textField', cache)
        if not txt:
            intr_node = _display_node_for_ref(graph, intr)
            if intr_node is not None:
                for _fn, raw in _collect_named_texts(graph, intr_node, max_nodes=8):
                    cleaned = _clean_hud_text(raw)
                    if cleaned and not cleaned.startswith('&'):
                        txt = cleaned
                        break
        if txt and not txt.startswith('&'):
            return txt
        return None
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except Exception:
        return None


_DUP_BRACKET_RE = re.compile(r'(\[[^\[\]]+\])(?:\s+\1)+', re.IGNORECASE)
_CHECK_ITEM_DONE_NAMES = frozenset({
    'check', 'checkmark', 'checked', 'tick', 'tickicon',
    'complete', 'completed', 'completeicon', 'completedicon', 'done', 'successicon',
})
_CHECK_ITEM_DONE_CLASS_TOKENS = ('tick', 'checkmark', 'completeicon', 'completedicon', 'successicon')


def _dedup_adjacent_brackets(text: str) -> str:
    return _DUP_BRACKET_RE.sub(r'\1', text)


def _is_check_item_completed(
    graph: DiscoveryPacket,
    node: dict,
    obj: dict,
    cache: UISessionCache | None,
) -> bool:
    """Fail-closed check for an explicitly verified completed/checked indicator on CheckItemRenderer."""
    for fld in ('_checked', 'checked', '_completed', 'completed'):
        bval = _read_field_fast(graph, obj, fld, 'boolean', cache)
        if bval is True:
            return True
        if bval is False:
            return False
        ival = _read_field_fast(graph, obj, fld, 'int32', cache)
        if type(ival) is int:
            if ival == 1:
                return True
            if ival == 0:
                return False

    data_ref = _read_reference_fast(graph, obj, '_data', cache)
    if isinstance(data_ref, dict):
        for fld in ('checked', 'completed', '_checked', '_completed'):
            bval = _read_field_fast(graph, data_ref, fld, 'boolean', cache)
            if bval is True:
                return True
            if bval is False:
                return False
            ival = _read_field_fast(graph, data_ref, fld, 'int32', cache)
            if type(ival) is int:
                if ival == 1:
                    return True
                if ival == 0:
                    return False

    queue: list[tuple[dict, int]] = [(node, 0)]
    seen: set[int] = set()
    while queue and len(seen) < 16:
        cur, depth = queue.pop(0)
        addr = cur.get('address')
        if not addr or addr in seen:
            continue
        seen.add(addr)
        if cur.get('own_visible') is False:
            continue
        if addr != node.get('address'):
            cname = (cur.get('name') or '').strip().lower()
            if cname in _CHECK_ITEM_DONE_NAMES and cur.get('own_visible') is True:
                return True
            if cur.get('kind') == 'container' and cur.get('own_visible') is True:
                try:
                    cobj = graph.from_display(addr, cur['owner_slot'])
                    ccls = _short_class_name(_cached_class_name(graph, cobj, cache)).lower()
                except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                    raise
                except Exception:
                    ccls = ''
                if ccls and any(tok in ccls for tok in _CHECK_ITEM_DONE_CLASS_TOKENS):
                    return True
        if depth < 3 and cur.get('kind') == 'container':
            try:
                children = graph.menu.children(cur)
            except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                raise
            except Exception:
                children = ()
            for ch in children[:16]:
                ch_addr = ch.get('address')
                if ch_addr and ch_addr not in seen:
                    queue.append((ch, depth + 1))
    return False


def _read_tutorial_app(
    graph: DiscoveryPacket,
    root: dict,
    root_addr: int,
    cache: UISessionCache | None,
) -> tuple[tuple[str, ...], str | None]:
    """Read Training Simulation TutorialApp._content (checklistPanel + controlInfoPanel) when visible."""
    try:
        root_node = graph.nodes.get(root_addr, {})
        if root_node.get('own_visible') is not True:
            return (), None
        content = None
        for fld in ('_content', 'content'):
            content = _read_reference_fast(graph, root, fld, cache)
            if content is not None:
                break
        if content is None or content.get('own_visible') is not True:
            return (), None

        checklist: list[str] = []
        cp_ref = _read_reference_fast(graph, content, 'checklistPanel', cache)
        if cp_ref is not None and cp_ref.get('own_visible') is True:
            title = _read_text_ref(graph, cp_ref, 'titleField', cache)
            if title and not title.startswith('&'):
                checklist.append(title)
            cp_node = _display_node_for_ref(graph, cp_ref)
            if cp_node is not None:
                stack: list[tuple[dict, int]] = [(cp_node, 0)]
                seen_addrs: set[int] = set()
                visited = 0
                while stack and visited < 96 and len(checklist) < 20:
                    node, depth = stack.pop()
                    addr = node.get('address')
                    if not addr or addr in seen_addrs:
                        continue
                    seen_addrs.add(addr)
                    if node.get('own_visible') is False or node.get('kind') != 'container':
                        continue
                    visited += 1
                    obj = None
                    cls_n: str | None = None
                    try:
                        obj = graph.from_display(addr, node['owner_slot'])
                        cls_n = _cached_class_name(graph, obj, cache)
                    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                        raise
                    except Exception:
                        obj = None
                        cls_n = None
                    if cls_n == 'components::HeaderItemRenderer' and obj is not None:
                        lbl = _read_text_ref(graph, obj, 'labelField', cache)
                        if lbl and not lbl.startswith('&') and lbl not in checklist:
                            checklist.append(lbl)
                        continue
                    if cls_n == 'components::CheckItemRenderer' and obj is not None:
                        lbl = _read_text_ref(graph, obj, 'labelField', cache)
                        bind = _read_text_ref(graph, obj, 'bindingField', cache)
                        if lbl and lbl.startswith('&'):
                            lbl = None
                        if bind and bind.startswith('&'):
                            bind = None
                        if lbl:
                            lbl = _dedup_adjacent_brackets(lbl)
                        if bind:
                            bind = _dedup_adjacent_brackets(bind)
                        entry = None
                        if lbl and bind and bind.casefold() not in lbl.casefold():
                            entry = f'{lbl}: {bind}'
                        elif lbl:
                            entry = lbl
                        elif bind:
                            entry = bind
                        if entry:
                            entry = _dedup_adjacent_brackets(entry)
                            if _is_check_item_completed(graph, node, obj, cache):
                                entry = f"{entry}, {_pick('완료', 'completed')}"
                            if entry not in checklist:
                                checklist.append(entry)
                        continue
                    if depth < 6:
                        try:
                            children = graph.menu.children(node)
                        except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                            raise
                        except Exception:
                            children = []
                        for ch in reversed(children):
                            stack.append((ch, depth + 1))

        control_info: str | None = None
        cip_ref = _read_reference_fast(graph, content, 'controlInfoPanel', cache)
        if cip_ref is not None and cip_ref.get('own_visible') is True:
            parts: list[str] = []
            for fld in ('titleField', 'buttonPressedField', 'boundToField', 'descriptionField'):
                val = _read_text_ref(graph, cip_ref, fld, cache)
                if val and not val.startswith('&') and val not in parts:
                    parts.append(val)
            if parts:
                control_info = ', '.join(parts)

        return tuple(checklist), control_info
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except Exception:
        return (), None


def read_ship_computer_hud(
    session,
    *,
    game: dict,
    cache: UISessionCache | None = None,
    last_log_index: int | None = None,
    limits: Limits | None = None,
    direct_info_res: tuple[int, int] | None = None,
    skip_overlay_scan: bool = False,
) -> ShipComputerSnapshot | None:
    """Read live CockpitInfoPanelApp ship computer logs, objectives, alarms, and tutorial overlays.

    Deliberately skips ``timeField`` (1 Hz clock tick) so ``end_retry`` passes cleanly,
    reads only delta ``LogStack`` ring-buffer slots when ``last_log_index`` is supplied,
    gates notification/alarm/headlocked/tutorial reads on visibility so hidden placeholder
    strings are never surfaced, and scans only ``CockpitInfoPanelApp``, ``HeadlockedTextApp``,
    and ``TutorialApp`` on steady-state cached polls.
    """
    if identity_key(session.game) != identity_key(game) or session.build_id != BUILD_ID:
        raise ValueError('scaleform_ship_computer_identity_mismatch')

    if cache is not None and cache.module_base != session.module_base:
        cache.clear(session.module_base)

    limits = limits or Limits(max_requests=3500, max_seconds=1.5, max_nodes=256, max_depth=16, max_children=64)
    io = ModuleWatchReads(session, limits, emit=None)
    io.pending_late_texts = []
    io.pending_text_validators = []

    if getattr(session, 'supports_fast_packet', False) is True:
        session.begin(limits.max_requests, math.ceil(limits.max_seconds * 1000), fast=True)
    else:
        session.begin(limits.max_requests, math.ceil(limits.max_seconds * 1000))
    found_info = False
    found_overlay = False
    log_last_index: int | None = None
    log_num_added: int | None = None
    log_any_visible = False
    new_log_entries: list[str] = []
    middle_notif: str | None = None
    right_notif: str | None = None
    alarm_text: str | None = None
    flight_alarm_text: str | None = None
    generic_message: str | None = None
    life_support_visible = False
    life_support_time: str | None = None
    life_support_label: str | None = None
    danger_visible = False
    nav_alarm_state = 0
    prox_alarm_state = 0
    missile_alarm_state = 0
    flight_alarm_state = 0
    alarm_active = False
    flight_alarm_active = False
    objectives: tuple[dict[str, Any], ...] = ()
    headlocked_text: str | None = None
    tutorial_checklist: tuple[str, ...] = ()
    tutorial_control_info: str | None = None
    packet_end = None
    failed = False

    def _read_info_panel_root(graph: DiscoveryPacket, root: dict) -> None:
        nonlocal log_last_index, log_num_added, log_any_visible
        nonlocal middle_notif, right_notif, alarm_text, flight_alarm_text, generic_message
        nonlocal life_support_visible, life_support_time, life_support_label, danger_visible
        nonlocal nav_alarm_state, prox_alarm_state, missile_alarm_state, flight_alarm_state
        nonlocal alarm_active, flight_alarm_active, objectives

        content = None
        for fld in ('content', '_content'):
            content = _read_reference_fast(graph, root, fld, cache)
            if content is not None:
                break
        if content is None:
            return

        # Scalar alarm flags on CockpitInfoPanelApp._content.
        nav_v = _read_field_fast(graph, content, 'navigationAlarmState', 'int32', cache)
        prox_v = _read_field_fast(graph, content, 'proximityAlarmState', 'int32', cache)
        mis_v = _read_field_fast(graph, content, 'missileAlarmState', 'int32', cache)
        flt_v = _read_field_fast(graph, content, 'flightAlarmState', 'int32', cache)
        nav_alarm_state = int(nav_v) if type(nav_v) is int else 0
        prox_alarm_state = int(prox_v) if type(prox_v) is int else 0
        missile_alarm_state = int(mis_v) if type(mis_v) is int else 0
        flight_alarm_state = int(flt_v) if type(flt_v) is int else 0
        alarm_active = _read_field_fast(graph, content, '_alarmActive', 'boolean', cache) is True
        flight_alarm_active = _read_field_fast(graph, content, '_flightAlarmActive', 'boolean', cache) is True

        # Visible-only text alarms & genericMessage.
        alarm_text = _read_text_ref(graph, content, 'alarmField', cache)
        flight_alarm_text = _read_text_ref(graph, content, 'flightAlarmField', cache)
        generic_message = _read_text_ref(graph, content, 'genericMessage', cache)

        # Visible-only dangerIndicator & lifeSupportAlarm.
        danger_ref = _read_reference_fast(graph, content, 'dangerIndicator', cache)
        danger_visible = bool(danger_ref is not None and danger_ref.get('own_visible') is True)
        ls_ref = _read_reference_fast(graph, content, 'lifeSupportAlarm', cache)
        if ls_ref is not None and ls_ref.get('own_visible') is True:
            life_support_visible = True
            life_support_label = _read_text_ref(graph, ls_ref, 'oxygenDepletedLabel', cache)
            ls_node = _display_node_for_ref(graph, ls_ref)
            if ls_node is not None:
                ls_texts = _collect_named_texts(graph, ls_node, max_nodes=8)
                if life_support_label is None:
                    life_support_label = _pick_first_text(ls_texts, 'oxygenDepletedLabel')
                life_support_time = (
                    _pick_first_text(ls_texts, 'timeAlert', 'time')
                    or next((_clean_hud_text(v) for _n, v in ls_texts if ':' in (v or '')), None)
                )

        # Active NotificationQueue banners (strictly gated on vis + _showingMessage).
        middle_notif = _read_notification_queue_text(graph, content, 'middleNotification', cache)
        right_notif = _read_notification_queue_text(graph, content, 'rightNotification', cache)

        # Active tutorial / scenario ObjectivesPanel items (strictly visibility-gated).
        objectives = _read_objectives_panel(graph, content, cache)

        # Incremental LogPanel._logStack ring-buffer reader.
        lp_ref = _read_reference_fast(graph, content, 'logPanel', cache)
        if lp_ref is not None:
            ls_stack = _read_reference_fast(graph, lp_ref, '_logStack', cache)
            if ls_stack is not None:
                idx_v = _read_field_fast(graph, ls_stack, '_lastEntryIndex', 'int32', cache)
                num_v = _read_field_fast(graph, ls_stack, '_numAddMessages', 'int32', cache)
                vis_v = _read_field_fast(graph, ls_stack, '_anyEntriesVisible', 'boolean', cache)
                log_last_index = int(idx_v) if type(idx_v) is int else None
                log_num_added = int(num_v) if type(num_v) is int else None
                log_any_visible = vis_v is True

                need_log_read = (
                    log_last_index is not None
                    and log_last_index >= 0
                    and (last_log_index is None or last_log_index != log_last_index)
                )
                if need_log_read:
                    mc_ref = _read_reference_fast(graph, ls_stack, '_messageContainer', cache)
                    mc_disp = mc_ref.get('display') if mc_ref is not None else None
                    if mc_disp and mc_disp in graph.nodes:
                        mc_node = _display_node_with_name(graph, mc_disp, path=[])
                        children = graph.menu.children(mc_node)
                        ring_len = len(children)
                        if ring_len > 0 and log_last_index < ring_len:
                            if last_log_index is None or not (0 <= last_log_index < ring_len):
                                # Initial seed: read up to 5 most recent entries for Alt+M history.
                                avail = min(5, ring_len, (log_num_added + 1) if isinstance(log_num_added, int) and log_num_added >= 0 else 5)
                                indices = [(log_last_index - k) % ring_len for k in range(avail - 1, -1, -1)]
                            else:
                                delta = (log_last_index - last_log_index) % ring_len
                                delta = min(delta, 16)
                                indices = [(log_last_index - k) % ring_len for k in range(delta - 1, -1, -1)]
                            for ridx in indices:
                                txt = _read_log_entry_text(graph, children[ridx], cache)
                                if txt:
                                    new_log_entries.append(txt)

    try:
        # 1-hop fast path: jump directly to CockpitInfoPanelApp from CockpitInfoPanelController (+0x158 -> +0x08).
        direct_res_addr = 0
        if (
            isinstance(direct_info_res, tuple)
            and len(direct_info_res) == 2
            and isinstance(direct_info_res[0], int)
            and isinstance(direct_info_res[1], int)
            and direct_info_res[0] > 0
            and direct_info_res[1] > 0
        ):
            d_res, d_slot = direct_info_res
            graph_d = DiscoveryPacket(io, session.module_base)
            try:
                chain_d = _read_resource_chain_fast(io, session.module_base, d_res, d_slot, None)
                root_addr_d = number(chain_d['root'])
                holder_addr_d = number(chain_d['holder']) if 'holder' in chain_d else None
                if cache is not None:
                    prev_root_d = cache.resource_roots.get(d_res)
                    prev_holder_d = cache.resource_holders.get(d_res)
                    if (
                        (prev_root_d is not None and prev_root_d != root_addr_d)
                        or (prev_holder_d is not None and holder_addr_d is not None and prev_holder_d != holder_addr_d)
                    ):
                        cache.invalidate_resource(d_res, clear_traits=True)
                root_d = graph_d.from_display(root_addr_d, number(chain_d['root_owner_slot']))
                cls_d = _cached_class_name(graph_d, root_d, cache)
                if cache is not None:
                    cache.set_resource_class(d_res, cls_d, root_addr_d, holder_addr=holder_addr_d)
                if cls_d == 'CockpitInfoPanelApp':
                    found_info = True
                    direct_res_addr = d_res
                    _read_info_panel_root(graph_d, root_d)
            except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                raise
            except Exception:
                pass

        if not (found_info and skip_overlay_scan):
            registry = read_ui_scheduler_components(
                io.read, io.module_read, build_id=BUILD_ID, module_base=session.module_base,
                recheck=False,
            )
            seen: set[int] = set()
            if direct_res_addr:
                seen.add(direct_res_addr)
            comps = registry['components']
            order = list(range(len(comps)))
            info_comp_verified = (
                cache is not None
                and cache.info_component_index is not None
                and 0 <= cache.info_component_index < len(comps)
            )
            if info_comp_verified:
                idx0 = cache.info_component_index
                order = [idx0] + [i for i in order if i != idx0]
            target_classes = (
                frozenset(('HeadlockedTextApp', 'TutorialApp'))
                if found_info
                else _SHIP_COMPUTER_APP_CLASSES
            )
            if found_info and info_comp_verified and order:
                order = order[:1]
            for comp_idx in order:
                comp = comps[comp_idx]
                if found_info and target_classes is _SHIP_COMPUTER_APP_CLASSES:
                    break
                group = _read_registered_resources_fast(io, session.module_base, comp)
                if not group['settled']:
                    continue
                mgr = number(group['manager'])
                verified_holders = _validate_group_non_target_holders(
                    io, cache, group['resources'], target_classes, seen,
                )
                for row in _sort_resources_for_classes(group['resources'], cache, target_classes):
                    res = number(row['resource'])
                    if res in seen:
                        continue
                    seen.add(res)
                    if cache is not None and verified_holders and res in verified_holders:
                        pre_cls = cache.get_resource_class(res)
                        if pre_cls is not None and pre_cls not in target_classes:
                            if found_info:
                                break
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
                            if cached_cls is not None and cached_cls not in target_classes:
                                continue
                        root = graph.from_display(root_addr, number(chain['root_owner_slot']))
                        cls = _cached_class_name(graph, root, cache)
                        if cache is not None:
                            cache.set_resource_class(res, cls, root_addr, holder_addr=holder_addr)
                    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                        raise
                    except Exception:
                        continue

                    if cls == 'HeadlockedTextApp':
                        hl = _read_headlocked_text_app(graph, root, root_addr, cache)
                        if hl:
                            headlocked_text = hl
                            found_overlay = True
                        continue

                    if cls == 'TutorialApp':
                        chk, cinfo = _read_tutorial_app(graph, root, root_addr, cache)
                        if chk:
                            tutorial_checklist = chk
                            found_overlay = True
                        if cinfo:
                            tutorial_control_info = cinfo
                            found_overlay = True
                        continue

                    if cls != 'CockpitInfoPanelApp' or found_info:
                        continue

                    found_info = True
                    if cache is not None:
                        cache.info_component_index = comp_idx
                    _read_info_panel_root(graph, root)
    except BaseException:
        failed = True
        raise
    finally:
        packet_end = _finish_packet(session, discard_only=failed)

    if (not isinstance(packet_end, dict)
            or packet_end.get('validated') is not True
            or packet_end.get('identity_and_file_verified_at_end') is not True
            or not (found_info or found_overlay)):
        return None

    return ShipComputerSnapshot(
        log_last_index=log_last_index,
        log_num_added=log_num_added,
        log_any_visible=log_any_visible,
        new_log_entries=tuple(new_log_entries),
        middle_notification=middle_notif,
        right_notification=right_notif,
        alarm_text=alarm_text,
        flight_alarm_text=flight_alarm_text,
        generic_message=generic_message,
        life_support_visible=life_support_visible,
        life_support_time=life_support_time,
        life_support_label=life_support_label,
        danger_visible=danger_visible,
        navigation_alarm_state=nav_alarm_state,
        proximity_alarm_state=prox_alarm_state,
        missile_alarm_state=missile_alarm_state,
        flight_alarm_state=flight_alarm_state,
        alarm_active=alarm_active,
        flight_alarm_active=flight_alarm_active,
        objectives=objectives,
        headlocked_text=headlocked_text,
        tutorial_checklist=tutorial_checklist,
        tutorial_control_info=tutorial_control_info,
        validated=True,
        elapsed_ms=packet_end.get('elapsed_ms', 0),
        request_count=io.count,
    )
