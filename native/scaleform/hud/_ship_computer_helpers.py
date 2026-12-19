"""Cohesive helper readers for CockpitInfoPanelApp, Objectives, HeadlockedText, and TutorialApp."""
from __future__ import annotations

import re
from typing import Any

from elite_access.native_client import NativeReadError
from native.menu_discovery import DiscoveryPacket
from native.menu_watch_probe import PacketAnchorChanged
from native.scaleform._i18n import _pick
from native.scaleform.dom import (
    _clean_hud_text,
    _collect_named_texts,
    _display_node_for_ref,
    _read_text_ref,
)
from native.scaleform.hud._fast_root import _batch_fields, _batch_refs
from native.scaleform.labels import _short_class_name
from native.scaleform.memory import (
    _cached_class_name,
    _read_field_fast,
    _read_reference_fast,
    _read_string_field_fast,
)
from native.scaleform.models import UIReadAborted, UISessionCache


_DUP_BRACKET_RE = re.compile(r'(\[[^\[\]]+\])(?:\s+\1)+', re.IGNORECASE)
_CHECK_ITEM_DONE_NAMES = frozenset({
    'check', 'checkmark', 'checked', 'tick', 'tickicon',
    'complete', 'completed', 'completeicon', 'completedicon', 'done', 'successicon',
})
_CHECK_ITEM_DONE_CLASS_TOKENS = ('tick', 'checkmark', 'completeicon', 'completedicon', 'successicon')


_UNSET = object()


def _dedup_adjacent_brackets(text: str) -> str:
    return _DUP_BRACKET_RE.sub(r'\1', text)


def _read_notification_queue_text(
    graph: DiscoveryPacket,
    content: dict,
    field_name: str,
    cache: UISessionCache | None,
    *,
    q_ref: Any = _UNSET,
    read_field_fn=_read_field_fast,
    read_ref_fn=_read_reference_fast,
    display_node_for_ref_fn=_display_node_for_ref,
) -> str | None:
    """Read active text from a NotificationQueue ONLY while visibly showing a message."""
    if q_ref is _UNSET:
        q_ref = read_ref_fn(graph, content, field_name, cache)
    if q_ref is None or q_ref.get('own_visible') is not True:
        return None
    showing = read_field_fn(graph, q_ref, '_showingMessage', 'boolean', cache)
    if showing is not True:
        return None
    cur_ref = read_ref_fn(graph, q_ref, '_currentNotification', cache)
    if cur_ref is None or cur_ref.get('own_visible') is not True:
        return None
    cur_node = display_node_for_ref_fn(graph, cur_ref)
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
    *,
    read_string_fn=_read_string_field_fast,
) -> str | None:
    """Read the complete raw text of a components::LogEntry (preferring _entryText)."""
    try:
        entry_obj = graph.from_display(child_node['address'], child_node['owner_slot'])
        raw = read_string_fn(graph, entry_obj, '_entryText', cache)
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


def _read_objectives_panel(
    graph: DiscoveryPacket,
    content: dict,
    cache: UISessionCache | None,
    *,
    nps_ref: Any = _UNSET,
    read_ref_fn=_read_reference_fast,
    read_text_fn=_read_text_ref,
    class_name_fn=_cached_class_name,
    display_node_for_ref_fn=_display_node_for_ref,
) -> tuple[dict[str, Any], ...]:
    """Read live tutorial/scenario objectives from CockpitInfoPanelApp.notificationPanelStack.objectivesPanel."""
    try:
        if nps_ref is _UNSET:
            nps_ref = read_ref_fn(graph, content, 'notificationPanelStack', cache)
        if nps_ref is None or nps_ref.get('own_visible') is not True:
            return ()
        op_ref = read_ref_fn(graph, nps_ref, 'objectivesPanel', cache)
        if op_ref is None or op_ref.get('own_visible') is not True:
            return ()
        dp_ref = read_ref_fn(graph, op_ref, '_dataPane', cache)
        if dp_ref is not None and dp_ref.get('own_visible') is False:
            return ()
        start_node = (
            display_node_for_ref_fn(graph, dp_ref)
            if dp_ref is not None
            else display_node_for_ref_fn(graph, op_ref)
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
                cls_n = class_name_fn(graph, obj, cache)
            except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                raise
            except Exception:
                obj = None
                cls_n = None

            if cls_n == 'elite.skins::ScrollPaneSkin':
                continue
            if cls_n == 'components.notificationPanels::ObjectiveItemRenderer' and obj is not None:
                label = read_text_fn(graph, obj, 'labelField', cache)
                if not label or label.startswith('&'):
                    continue
                orefs = _batch_refs(
                    graph, obj, ('childIcon', 'successIcon', 'failureIcon', 'progressCounter'),
                    cache, single_fn=read_ref_fn,
                )
                child_ref = orefs.get('childIcon')
                is_child = bool(child_ref is not None and child_ref.get('own_visible') is True)
                succ_ref = orefs.get('successIcon')
                succeeded = bool(succ_ref is not None and succ_ref.get('own_visible') is True)
                fail_ref = orefs.get('failureIcon')
                failed = bool(fail_ref is not None and fail_ref.get('own_visible') is True)
                outcome = read_text_fn(graph, obj, 'outcomeField', cache)
                if outcome and outcome.startswith('&'):
                    outcome = None
                time_rem = read_text_fn(graph, obj, 'timeRemainingField', cache)
                if time_rem and time_rem.startswith('&'):
                    time_rem = None
                progress: str | None = None
                pc_ref = orefs.get('progressCounter')
                if pc_ref is not None and pc_ref.get('own_visible') is True:
                    pc_node = display_node_for_ref_fn(graph, pc_ref)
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
    *,
    read_ref_fn=_read_reference_fast,
    read_text_fn=_read_text_ref,
    display_node_for_ref_fn=_display_node_for_ref,
) -> str | None:
    """Read center-screen prompt from HeadlockedTextApp.content.displayBox ONLY when visibly shown."""
    try:
        root_node = graph.nodes.get(root_addr, {})
        if root_node.get('own_visible') is not True:
            return None
        content = read_ref_fn(graph, root, 'content', cache)
        if content is None or content.get('own_visible') is not True:
            return None
        db = read_ref_fn(graph, content, 'displayBox', cache)
        if db is None or db.get('own_visible') is not True:
            return None
        intr = read_ref_fn(graph, db, 'interior', cache)
        if intr is None or intr.get('own_visible') is False:
            return None
        txt = read_text_fn(graph, intr, 'textField', cache)
        if not txt:
            intr_node = display_node_for_ref_fn(graph, intr)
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


def _check_bool_int_flags(
    graph: DiscoveryPacket,
    obj: dict,
    fields: tuple[str, ...],
    cache: UISessionCache | None,
    *,
    read_field_fn=_read_field_fast,
) -> bool | None:
    bvals = _batch_fields(
        graph, obj, tuple((f, 'boolean') for f in fields), cache, single_fn=read_field_fn,
    )
    for f in fields:
        bv = bvals.get(f)
        if bv is True:
            return True
        if bv is False:
            return False
    ivals = _batch_fields(
        graph, obj, tuple((f, 'int32') for f in fields), cache, single_fn=read_field_fn,
    )
    for f in fields:
        iv = ivals.get(f)
        if type(iv) is int:
            if iv == 1:
                return True
            if iv == 0:
                return False
    return None


def _is_check_item_completed(
    graph: DiscoveryPacket,
    node: dict,
    obj: dict,
    cache: UISessionCache | None,
    *,
    read_field_fn=_read_field_fast,
    read_ref_fn=_read_reference_fast,
    class_name_fn=_cached_class_name,
) -> bool:
    """Fail-closed check for an explicitly verified completed/checked indicator on CheckItemRenderer."""
    direct = _check_bool_int_flags(
        graph, obj, ('_checked', 'checked', '_completed', 'completed'), cache,
        read_field_fn=read_field_fn,
    )
    if direct is not None:
        return direct

    data_ref = read_ref_fn(graph, obj, '_data', cache)
    if isinstance(data_ref, dict):
        nested = _check_bool_int_flags(
            graph, data_ref, ('checked', 'completed', '_checked', '_completed'), cache,
            read_field_fn=read_field_fn,
        )
        if nested is not None:
            return nested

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
                    ccls = _short_class_name(class_name_fn(graph, cobj, cache)).lower()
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
    *,
    read_field_fn=_read_field_fast,
    read_ref_fn=_read_reference_fast,
    read_text_fn=_read_text_ref,
    class_name_fn=_cached_class_name,
    display_node_for_ref_fn=_display_node_for_ref,
) -> tuple[tuple[str, ...], str | None]:
    """Read Training Simulation TutorialApp._content (checklistPanel + controlInfoPanel) when visible."""
    try:
        root_node = graph.nodes.get(root_addr, {})
        if root_node.get('own_visible') is not True:
            return (), None
        crefs = _batch_refs(graph, root, ('_content', 'content'), cache, single_fn=read_ref_fn)
        content = crefs.get('_content') or crefs.get('content')
        if content is None or content.get('own_visible') is not True:
            return (), None

        panel_refs = _batch_refs(
            graph, content, ('checklistPanel', 'controlInfoPanel'), cache, single_fn=read_ref_fn,
        )
        checklist: list[str] = []
        cp_ref = panel_refs.get('checklistPanel')
        if cp_ref is not None and cp_ref.get('own_visible') is True:
            title = read_text_fn(graph, cp_ref, 'titleField', cache)
            if title and not title.startswith('&'):
                checklist.append(title)
            cp_node = display_node_for_ref_fn(graph, cp_ref)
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
                        cls_n = class_name_fn(graph, obj, cache)
                    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                        raise
                    except Exception:
                        obj = None
                        cls_n = None
                    if cls_n == 'components::HeaderItemRenderer' and obj is not None:
                        lbl = read_text_fn(graph, obj, 'labelField', cache)
                        if lbl and not lbl.startswith('&') and lbl not in checklist:
                            checklist.append(lbl)
                        continue
                    if cls_n == 'components::CheckItemRenderer' and obj is not None:
                        lbl = read_text_fn(graph, obj, 'labelField', cache)
                        bind = read_text_fn(graph, obj, 'bindingField', cache)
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
                            if _is_check_item_completed(
                                graph, node, obj, cache,
                                read_field_fn=read_field_fn,
                                read_ref_fn=read_ref_fn,
                                class_name_fn=class_name_fn,
                            ):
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
        cip_ref = panel_refs.get('controlInfoPanel')
        if cip_ref is not None and cip_ref.get('own_visible') is True:
            parts: list[str] = []
            for fld in ('titleField', 'buttonPressedField', 'boundToField', 'descriptionField'):
                val = read_text_fn(graph, cip_ref, fld, cache)
                if val and not val.startswith('&') and val not in parts:
                    parts.append(val)
            if parts:
                control_info = ', '.join(parts)

        return tuple(checklist), control_info
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except Exception:
        return (), None
