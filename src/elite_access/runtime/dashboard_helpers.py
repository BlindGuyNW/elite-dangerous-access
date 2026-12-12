"""Dashboard binding, boost-guard, companion-file, and journal ship-bootstrap helpers."""
from __future__ import annotations

import json
import os
from pathlib import Path
import time

from ..dashboard import resolve_dashboard_toggle_binding
from ..dashboard_input import VK_TAB
from ..i18n import pick, t
from ..state_catalog import state_entry_value
from ..ui import UIProvider


class DashboardHelpersMixin:
    """Mixin providing dashboard binding, boost-guard, and companion/dashboard polling helpers."""

    def _read_valid_state(self, state_id: str):
        if self.engine is None:
            return None
        return state_entry_value(self.engine.read_state(state_id))

    def _engine_catalog_revision(self) -> int | None:
        engine = self.engine
        if engine is None:
            return None
        rev = getattr(engine, 'catalog_revision', None)
        if type(rev) is int:
            return rev
        catalog = getattr(engine, '_catalog', None) or getattr(engine, 'catalog', None)
        rev = getattr(catalog, 'revision', None)
        return rev if type(rev) is int else None

    def _bindings_fingerprint(self) -> tuple:
        bindings = self.bindings
        if not isinstance(bindings, dict):
            return (None,)
        files = bindings.get('files')
        file_sigs = (
            tuple(
                (entry.get('path'), entry.get('sha256'))
                for entry in files
                if isinstance(entry, dict)
            )
            if isinstance(files, list)
            else ()
        )
        return (
            id(bindings),
            bindings.get('confirmed'),
            bindings.get('preset_file'),
            bindings.get('preset_file_sha256'),
            file_sigs,
        )

    def _resolve_toggle_binding(self, vehicle_ctx: str | None) -> tuple[int, bool]:
        bindings = self.bindings
        ctx = vehicle_ctx if vehicle_ctx in {'general', 'ship', 'srv', 'on_foot'} else 'ship'
        preset_file = bindings.get('preset_file') if isinstance(bindings, dict) else None
        preset_mtime = None
        if isinstance(preset_file, str) and preset_file:
            try:
                preset_mtime = os.stat(preset_file).st_mtime_ns
            except OSError:
                preset_mtime = None
        cache_key = (
            self._bindings_fingerprint(),
            preset_mtime,
            ctx,
        )
        cached = self._toggle_binding_cache.get(cache_key)
        if cached is not None:
            return cached
        if len(self._toggle_binding_cache) > 16:
            self._toggle_binding_cache.clear()
        resolved = resolve_dashboard_toggle_binding(bindings, ctx)
        self._toggle_binding_cache[cache_key] = resolved
        return resolved

    def _resolve_boost_guard_target(self) -> tuple[int, bool]:
        """Return ``(vk, enabled)`` for unmodified keyboard UseBoostJuice binding (defaults to Tab)."""
        bindings = self.bindings
        if not isinstance(bindings, dict) or not bindings.get('confirmed'):
            return (VK_TAB, True)
        ship_actions = bindings.get('actions_by_context', {}).get('ship', {})
        entries = ship_actions.get('UseBoostJuice')
        if not entries:
            return (VK_TAB, False)
        for entry in entries:
            if not isinstance(entry, dict) or entry.get('modifiers'):
                continue
            key_name = entry.get('key', '')
            if key_name == 'Key_Tab':
                return (VK_TAB, True)
            if key_name == 'Key_Space':
                return (0x20, True)
            if len(key_name) == 5 and key_name.startswith('Key_') and key_name[4].isalnum():
                return (ord(key_name[4].upper()), True)
            if key_name.startswith('Key_F') and key_name[5:].isdigit():
                fnum = int(key_name[5:])
                if 1 <= fnum <= 12:
                    return (0x6F + fnum, True)
        # Bound only with modifiers (e.g., Shift+Tab): do not intercept unmodified Tab.
        return (VK_TAB, False)

    _FLIGHT_AXIS_ACTIONS = (
        'PitchUpButton', 'PitchDownButton',
        'YawLeftButton', 'YawRightButton',
        'RollLeftButton', 'RollRightButton',
        'LeftThrustButton', 'RightThrustButton',
        'UpThrustButton', 'DownThrustButton',
        'ForwardThrustButton', 'BackwardThrustButton',
    )
    _SPECIAL_ELITE_KEY_VKS = {
        'Key_Up': 0x26,
        'Key_UpArrow': 0x26,
        'Key_Down': 0x28,
        'Key_DownArrow': 0x28,
        'Key_Left': 0x25,
        'Key_LeftArrow': 0x25,
        'Key_Right': 0x27,
        'Key_RightArrow': 0x27,
        'Key_Comma': 0xBC,
        'Key_Period': 0xBE,
        'Key_SemiColon': 0xBA,
        'Key_Apostrophe': 0xDE,
        'Key_LeftBracket': 0xDB,
        'Key_RightBracket': 0xDD,
        'Key_Minus': 0xBD,
        'Key_Equals': 0xBB,
        'Key_BackSlash': 0xDC,
        'Key_Grave': 0xC0,
        'Key_Numpad_0': 0x60,
        'Key_Numpad_1': 0x61,
        'Key_Numpad_2': 0x62,
        'Key_Numpad_3': 0x63,
        'Key_Numpad_4': 0x64,
        'Key_Numpad_5': 0x65,
        'Key_Numpad_6': 0x66,
        'Key_Numpad_7': 0x67,
        'Key_Numpad_8': 0x68,
        'Key_Numpad_9': 0x69,
    }

    @classmethod
    def _elite_key_name_to_vk(cls, key_name: str) -> int | None:
        if not isinstance(key_name, str) or not key_name.startswith('Key_'):
            return None
        special = cls._SPECIAL_ELITE_KEY_VKS.get(key_name)
        if special is not None:
            return special
        if len(key_name) == 5 and key_name[4].isalnum():
            return ord(key_name[4].upper())
        return None

    def _resolve_flight_axis_vks(self) -> frozenset[int]:
        """Return unmodified keyboard VKs bound to continuous ship flight-axis controls."""
        bindings = self.bindings
        if not isinstance(bindings, dict) or not bindings.get('confirmed'):
            return frozenset()
        ship_actions = bindings.get('actions_by_context', {}).get('ship', {})
        if not isinstance(ship_actions, dict):
            return frozenset()
        vks: set[int] = set()
        for action in self._FLIGHT_AXIS_ACTIONS:
            entries = ship_actions.get(action)
            if not entries:
                continue
            for entry in entries:
                if not isinstance(entry, dict) or entry.get('modifiers'):
                    continue
                vk = self._elite_key_name_to_vk(entry.get('key', ''))
                if vk is not None:
                    vks.add(vk)
        return frozenset(vks)

    @staticmethod
    def _boost_guard_reason_text(reason: str | None) -> str:
        labels = {
            'docking_pad': ('착륙 패드 정렬 중', 'pad alignment active'),
            'docking': ('도킹 허가 진행 중', 'docking approach active'),
            'landing_gear': ('착륙장치 전개 중', 'landing gear deployed'),
            'proximity': ('근접 충돌 경고 중', 'proximity alert active'),
            'cargo_scoop': ('화물 스쿠프 전개 중', 'cargo scoop deployed'),
        }
        pair = labels.get(reason or '')
        if pair is not None:
            return pick(pair[0], pair[1])
        return pick('안전 보호 구간', 'safety guard zone')

    def _check_odyssey_on_foot_warning(self, vehicle_ctx: str) -> None:
        """Speak an immediate one-shot warning whenever the player is on foot in Odyssey."""
        if vehicle_ctx == 'on_foot':
            if not self._on_foot_warning_spoken:
                self._on_foot_warning_spoken = True
                self.record('system', 'odyssey_on_foot_detected', {'vehicle_context': vehicle_ctx})
                self.notice(pick(
                    '현재 Odyssey 도보 상태입니다. 우주선 플레이를 원하시면 게임을 종료하고 Frontier 런처 VERSIONS에서 Elite Dangerous: Horizons를 선택해 실행하세요.',
                    'You are currently on foot in Odyssey. For ship gameplay, exit the game and select Elite Dangerous: Horizons in the Frontier launcher VERSIONS menu.',
                ))
        elif vehicle_ctx in ('ship', 'srv', 'fighter'):
            self._on_foot_warning_spoken = False

    def _build_dashboard_sync_key(
        self,
        *,
        rev: int | None,
        dash_open: bool,
        is_fg: bool,
        compass_streaming: bool,
        post_jump_active: bool,
        ui_text_input: bool,
        bindings_fp: tuple,
    ) -> tuple:
        sc_mon = getattr(self, 'ship_computer_monitor', None)
        prox_or_impact = bool(
            sc_mon is not None
            and (sc_mon.proximity_active() or sc_mon.recent_impact())
        )
        star_adv_ctx = getattr(self, 'star_avoidance', None)
        star_obscured_armed = bool(
            star_adv_ctx is not None
            and star_adv_ctx.is_obscured_armed()
        )
        provider = getattr(self, 'provider', None)
        ui_live_for_cancel = False
        if provider is not None:
            live_fn = getattr(provider, 'has_live_ui_focus_for_cancel', None)
            if callable(live_fn):
                ui_live_for_cancel = bool(live_fn())
            elif callable(getattr(provider, 'has_active_ui_context', None)):
                ui_live_for_cancel = bool(provider.has_active_ui_context())
        return (
            rev,
            dash_open,
            is_fg,
            self._near_body_for_escape,
            bool(compass_streaming),
            bool(post_jump_active),
            self._prev_fsd_jump_flag,
            bool(getattr(self, '_star_blocks_forward_path', False)),
            bool(getattr(self, '_ship_destroyed', False)),
            prox_or_impact,
            star_obscured_armed,
            self._horizon_beacon_enabled,
            self._orbital_monitor_active,
            self._orbital_hud_live,
            bool(getattr(self, '_docking_granted_active', False)),
            bool(getattr(self, '_docking_pad_live', False)),
            bool(getattr(self, '_docking_monitor_active', False)),
            bool(ui_text_input),
            ui_live_for_cancel,
            bindings_fp,
        )

    def _release_fsd_charge_gap_hold(self, ev_kind: str | None) -> None:
        """Release the transient escape-align gap hold on deterministic journal transitions.

        A completed/aborted FSD charge or a deliberate Status.json invalidation
        (StartJump, FSDJump, Died, LoadGame, Resurrect, Shutdown, ...) must never be
        bridged by the short Status.json gap hold in _sync_dashboard_context.
        """
        if ev_kind not in self._FSD_GAP_HOLD_RELEASE_EVENTS:
            return
        self._fsd_charge_last_true_mono = None
        if ev_kind != 'StartJump':
            self._fsd_charge_started_mono = None

    def _poll_companions(self, now_mono: float):
        if not self.companion_readers or self.engine is None:
            return
        if self._last_companion_poll > 0.0 and now_mono - self._last_companion_poll < self.COMPANION_POLL_INTERVAL_S:
            return
        self._last_companion_poll = now_mono
        for kind, reader in self.companion_readers:
            if self.stop.is_set():
                break
            snap = reader.poll_snapshot()
            if snap is not None:
                self.engine.update_companion_snapshot(kind, snap.payload)
            elif reader.latest() is None:
                self.engine.update_companion_snapshot(kind, None)

    def _bootstrap_ship_from_latest_journal(self, jdir: Path) -> None:
        """Recover active ship name and fuel capacity when launcher restarts mid-game."""
        try:
            jpath = Path(jdir)
            if not jpath.is_dir():
                return
            logs = sorted(
                (p for p in jpath.glob('Journal.*.log') if p.is_file()),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if not logs:
                return
            ship_nm: str | None = None
            fuel_cap: float | None = None
            with logs[0].open('r', encoding='utf-8', errors='replace') as fh:
                for line in fh:
                    if '"Loadout"' not in line and '"LoadGame"' not in line:
                        continue
                    try:
                        ev = json.loads(line)
                    except Exception:
                        continue
                    if not isinstance(ev, dict):
                        continue
                    kind = ev.get('event')
                    if kind in ('Loadout', 'LoadGame'):
                        s = ev.get('Ship')
                        if isinstance(s, str) and s.strip():
                            ship_nm = s.strip()
                        fc = ev.get('FuelCapacity')
                        if isinstance(fc, dict):
                            main_fc = fc.get('Main')
                            if isinstance(main_fc, (int, float)) and main_fc > 0:
                                fuel_cap = float(main_fc)
                        elif isinstance(fc, (int, float)) and fc > 0:
                            fuel_cap = float(fc)
            if ship_nm:
                self._current_ship_name = ship_nm
                if self.post_jump_avoidance is not None:
                    self.post_jump_avoidance.set_ship_name(ship_nm)
            if fuel_cap is not None and self.controller is not None:
                fb = getattr(self.controller, '_ship_feedback', None)
                if fb is not None and getattr(fb, '_fuel_capacity', None) is None:
                    fb._fuel_capacity = fuel_cap
        except Exception:
            pass

    def _format_bound_action_key(self, action_name: str) -> str | None:
        """Return a human-readable bound keyboard shortcut (e.g. 'K' or 'Shift+J') for an action."""
        bindings = self.bindings
        if not isinstance(bindings, dict):
            return None
        by_ctx = bindings.get('actions_by_context')
        ship_actions = by_ctx.get('ship') if isinstance(by_ctx, dict) else None
        actions = ship_actions if isinstance(ship_actions, dict) else bindings.get('actions')
        if not isinstance(actions, dict):
            return None
        cands = actions.get(action_name)
        if not isinstance(cands, list):
            return None
        for cand in cands:
            if not isinstance(cand, dict):
                continue
            dev = cand.get('device')
            key = cand.get('key')
            if dev not in (None, 'Keyboard') or not isinstance(key, str) or not key.strip() or key == '{NoDevice}':
                continue
            clean_key = key.strip()
            if clean_key.startswith('Key_'):
                clean_key = clean_key[4:]
            mods_out: list[str] = []
            for m in (cand.get('modifiers') or ()):
                if isinstance(m, str) and m.strip():
                    cm = m.strip()
                    if cm.startswith('Key_'):
                        cm = cm[4:]
                    cm = cm.replace('Left', '').replace('Right', '').replace('Control', 'Ctrl')
                    mods_out.append(cm)
            return '+'.join([*mods_out, clean_key]) if mods_out else clean_key
        return None

    def _poll_dashboard(self):
        if self.dashboard is None or self.dashboard_gate is None or self.engine is None:
            return
        self.state['dashboard_gate'] = self.dashboard_gate.status()
        while not self.stop.is_set() and not self.dashboard_gate.commands.empty():
            cmd = self.dashboard_gate.commands.get()
            self.engine.bump_dashboard_revision()
            if cmd == 'force_close':
                self.dashboard.close(silent=True)
                self.refresh_speech()
                continue
            if cmd == 'boost_guard_blocked':
                reason = self.state.get('dashboard_gate', {}).get('boost_guard_reason')
                reason_txt = self._boost_guard_reason_text(reason)
                text = t(
                    '부스트 차단: {reason}. 강제 부스트하려면 1.5초 안에 다시 누르세요',
                    'Boost blocked: {reason}. Press again within 1.5 seconds to override',
                    reason=reason_txt,
                )
                msg = self.engine.make_message(text, 85, f'safety:boost_guard:{time.monotonic_ns()}', scope='status')
                self.deliver([msg])
                self.record('system', 'boost_guard_blocked', {'reason': reason, 'text': text})
                continue
            if cmd == 'boost_guard_override':
                reason = self.state.get('dashboard_gate', {}).get('boost_guard_reason')
                self.record('system', 'boost_guard_override', {'reason': reason})
                continue
            if cmd.startswith('hud:'):
                self._handle_hud_hotkey(cmd.split(':', 1)[1])
                continue
            if isinstance(self.provider, UIProvider):
                opening_dash = (cmd == 'toggle' and not self.dashboard.is_open)
                if opening_dash or cmd in {'quick:shields', 'quick:hull_heat', 'quick:navigation'}:
                    hud_snap = self.provider.request_hud_snapshot(timeout=0.45)
                    if not self._refresh_owner_after_blocking_call():
                        break
                    self.dashboard.set_hud_snapshot(hud_snap)
                needs_ui_root = (
                    opening_dash
                    or cmd in {'quick:missions', 'quick:location', 'quick:navigation'}
                )
                if needs_ui_root:
                    try:
                        cached_ui_root = self.provider.latest_ui_root_snapshot(max_age_s=2.0, full_only=True)
                    except TypeError:
                        cached_ui_root = self.provider.latest_ui_root_snapshot(max_age_s=2.0)
                    if cached_ui_root is None:
                        self.provider.request_ui_root_snapshot(timeout=0.35)
                        if not self._refresh_owner_after_blocking_call():
                            break
                needs_ship_state = (
                    opening_dash
                    or cmd in {'up', 'down', 'left', 'right', 'activate'}
                    or (cmd.startswith('quick:') and cmd != 'quick:help')
                )
                if (
                    needs_ship_state
                    and self.provider.latest_ship_state_snapshot(max_age_s=1.5) is None
                    and time.monotonic() >= self._ship_state_req_fail_until
                ):
                    ss_snap = self.provider.request_ship_state_snapshot(timeout=0.30)
                    if not self._refresh_owner_after_blocking_call():
                        break
                    if ss_snap is None:
                        self._ship_state_req_fail_until = time.monotonic() + 3.0
                    else:
                        self._ship_state_req_fail_until = 0.0
            res = self.dashboard.handle_command(cmd)
            if res.opened is False:
                self.dashboard_gate.close_from_worker()
            self.record('system', 'dashboard_command', {
                'command': cmd, 'opened': res.opened, 'message_count': len(res.messages),
                'action': None if res.action is None else res.action.action_name,
            })
            if res.messages:
                self.deliver(list(res.messages))
            if res.action is not None:
                self._dispatch_ship_action(res.action)
