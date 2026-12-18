"""Immutable Scaleform UI/HUD snapshot dataclasses and per-process session cache."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class UIFocusSnapshot:
    screen_kind: str
    root_class: str
    screen_label: str
    section_name: str | None
    section_label: str | None
    popup_label: str | None
    control_name: str | None
    control_class: str | None
    texts: tuple[str, ...]
    description: str | None = None
    focused_index: int | None = None
    enabled: bool | None = None
    toggled: bool | None = None
    expanded: bool | None = None
    gui_focus: int | None = None
    validated: bool = True
    elapsed_ms: float | int = 0
    request_count: int = 0
    is_text_input: bool = False
    input_value: str | None = None
    is_editing: bool = False
    slot_id: int | None = None

    @property
    def signature(self) -> tuple[Any, ...]:
        return (
            self.screen_kind,
            self.root_class,
            self.screen_label,
            self.section_name,
            self.popup_label,
            self.control_name,
            self.control_class,
            self.texts,
            self.description,
            self.focused_index,
            self.enabled,
            self.toggled,
            self.expanded,
            self.is_text_input,
            self.input_value,
            self.is_editing,
            self.slot_id,
        )

    def to_record(self) -> dict[str, Any]:
        return {
            'screen_kind': self.screen_kind,
            'root_class': self.root_class,
            'screen_label': self.screen_label,
            'section_name': self.section_name,
            'section_label': self.section_label,
            'popup_label': self.popup_label,
            'control_name': self.control_name,
            'control_class': self.control_class,
            'texts': list(self.texts),
            'description': self.description,
            'focused_index': self.focused_index,
            'enabled': self.enabled,
            'toggled': self.toggled,
            'expanded': self.expanded,
            'gui_focus': self.gui_focus,
            'validated': self.validated,
            'elapsed_ms': self.elapsed_ms,
            'request_count': self.request_count,
            'is_text_input': self.is_text_input,
            'input_value': self.input_value,
            'is_editing': self.is_editing,
            'slot_id': self.slot_id,
        }


class UIReadAborted(Exception):
    """Raised when a fresher keyboard input epoch supersedes an in-flight UI focus read."""


class UISessionCache:
    """Lightweight per-process slot-offset & class-name cache validated by traits address."""

    MAX_RESOURCE_CLASSES = 512

    def __init__(self, module_base: int = 0) -> None:
        self.module_base = module_base
        self.class_names: dict[int, str] = {}
        # Traits addresses verified to raise ValueError('classname_traits_type_unverified') (e.g. built-in Flash traits).
        self.unqualified_traits: set[int] = set()
        # Maps (traits, field_name, storage_kind) -> offset int or None (known absent).
        self.field_offsets: dict[tuple[int, str, str], int | None] = {}
        # Traits addresses whose full data-slot catalog has been bulk-populated into field_offsets.
        self.cataloged_traits: set[int] = set()
        # Unified hint map: resource address (int) -> last observed root class name (always re-verified live).
        self.resource_classes: dict[int, str] = {}
        # Companion root display address per resource for invalidating recycled resource slots.
        self.resource_roots: dict[int, int] = {}
        # Companion holder address (resource + 0x3a8) per resource for detecting SWF reload / LFH reuse.
        self.resource_holders: dict[int, int] = {}
        # Hint index of the scheduler component that last contained CockpitGaugePanelApp.
        self.gauge_component_index: int | None = None
        # Hint index of the scheduler component that last contained CockpitInfoPanelApp.
        self.info_component_index: int | None = None
        # Hint index of the scheduler component that last contained OrbitalHudApp.
        self.orbital_component_index: int | None = None
        # Hint index of the scheduler component that last contained CockpitHUDRingApp/TargetSightsApp.
        self.combat_component_index: int | None = None
        # Hint index of the scheduler component that last contained survival HUD apps.
        self.survival_component_index: int | None = None
        # Hint index of the scheduler component that last contained GalaxyMapLabelsApp.
        self.galaxy_map_labels_component_index: int | None = None
        # Hint name of the most recently active UI root class (re-verified live every read).
        self.last_active_root_class: str | None = None
        # Verified active-root fast-path snapshot (re-verified in 1 batch every read; fail-closed).
        self.active_root_fast: dict[str, Any] | None = None
        # Resolved core.focus::FocusManager static/instance slot metadata keyed by SWF holder.
        self.focus_managers: dict[int, dict[str, Any] | None] = {}
        # Cached verified parent display chains keyed by (holder, parent_display) (re-verified live).
        self.ancestor_chains: dict[tuple[int, int], dict[str, Any]] = {}

    def get_resource_class(
        self,
        resource: int,
        root_addr: int | None = None,
        holder_addr: int | None = None,
    ) -> str | None:
        cls = self.resource_classes.get(resource)
        if cls is None:
            return None
        if root_addr is not None:
            cached_root = self.resource_roots.get(resource)
            if cached_root is not None and cached_root != root_addr:
                return None
        if holder_addr is not None:
            cached_holder = self.resource_holders.get(resource)
            if cached_holder is not None and cached_holder != holder_addr:
                return None
        return cls

    def set_resource_class(
        self,
        resource: int,
        cls: str,
        root_addr: int | None = None,
        holder_addr: int | None = None,
    ) -> None:
        if not cls:
            return
        if resource not in self.resource_classes and len(self.resource_classes) >= self.MAX_RESOURCE_CLASSES:
            oldest = next(iter(self.resource_classes))
            self.resource_classes.pop(oldest, None)
            self.resource_roots.pop(oldest, None)
            self.resource_holders.pop(oldest, None)
        self.resource_classes[resource] = cls
        if root_addr is not None:
            self.resource_roots[resource] = root_addr
        else:
            self.resource_roots.pop(resource, None)
        if holder_addr is not None:
            self.resource_holders[resource] = holder_addr
        else:
            self.resource_holders.pop(resource, None)

    def invalidate_traits(self) -> None:
        """Clear InstanceTraits-keyed caches after SWF unload/reload or LFH recycling."""
        self.class_names.clear()
        self.unqualified_traits.clear()
        self.field_offsets.clear()
        self.cataloged_traits.clear()
        self.active_root_fast = None
        self.focus_managers.clear()
        self.ancestor_chains.clear()

    def invalidate_resource(self, resource: int, *, clear_traits: bool = False) -> None:
        old_holder = self.resource_holders.get(resource)
        self.resource_classes.pop(resource, None)
        self.resource_roots.pop(resource, None)
        self.resource_holders.pop(resource, None)
        self.active_root_fast = None
        if old_holder is not None:
            self.focus_managers.pop(old_holder, None)
            for key in [k for k in self.ancestor_chains if k[0] == old_holder]:
                self.ancestor_chains.pop(key, None)
        if clear_traits:
            self.invalidate_traits()

    def prune_resources(self, live_resources: set[int]) -> bool:
        """Remove cached entries for resources no longer registered; return True if any removed."""
        stale = [res for res in self.resource_classes if res not in live_resources]
        for res in stale:
            old_holder = self.resource_holders.get(res)
            self.resource_classes.pop(res, None)
            self.resource_roots.pop(res, None)
            self.resource_holders.pop(res, None)
            if old_holder is not None:
                self.focus_managers.pop(old_holder, None)
                for key in [k for k in self.ancestor_chains if k[0] == old_holder]:
                    self.ancestor_chains.pop(key, None)
        for companion in (self.resource_roots, self.resource_holders):
            for res in [r for r in companion if r not in live_resources]:
                companion.pop(res, None)
        if stale:
            self.active_root_fast = None
        return bool(stale)

    def clear(self, module_base: int = 0) -> None:
        self.module_base = module_base
        self.class_names.clear()
        self.unqualified_traits.clear()
        self.field_offsets.clear()
        self.cataloged_traits.clear()
        self.resource_classes.clear()
        self.resource_roots.clear()
        self.resource_holders.clear()
        self.gauge_component_index = None
        self.info_component_index = None
        self.orbital_component_index = None
        self.combat_component_index = None
        self.survival_component_index = None
        self.galaxy_map_labels_component_index = None
        self.last_active_root_class = None
        self.active_root_fast = None
        self.focus_managers.clear()
        self.ancestor_chains.clear()


@dataclass(frozen=True)
class HudTelemetrySnapshot:
    """Verified read-only snapshot of live cockpit HUD telemetry (speed, distance, vitals)."""

    speed_text: str | None = None
    throttle_desired: float | None = None
    heat_text: str | None = None
    shield_text: str | None = None
    hull_text: str | None = None
    target_name: str | None = None
    target_type: str | None = None
    target_distance: str | None = None
    cruise_distance: str | None = None
    cruise_speed: str | None = None
    cruise_alignment: str | None = None
    location_name: str | None = None
    heat_warning: bool = False
    hull_warning: bool = False
    fsd_cooldown_hud: bool = False
    docking_info_text: str | None = None
    docking_speed_text: str | None = None
    docking_speed_correct: bool | None = None
    docking_speed_too_fast: bool | None = None
    target_shield_state: str | None = None
    target_shield_pct: int | None = None
    target_hull_text: str | None = None
    target_info_lines: tuple[str, ...] = ()
    target_module_name: str | None = None
    target_module_health: str | None = None
    legal_plate_text: str | None = None
    validated: bool = False
    elapsed_ms: int = 0
    request_count: int = 0

    def to_record(self) -> dict[str, Any]:
        return {
            'speed_text': self.speed_text,
            'throttle_desired': self.throttle_desired,
            'heat_text': self.heat_text,
            'shield_text': self.shield_text,
            'hull_text': self.hull_text,
            'target_name': self.target_name,
            'target_type': self.target_type,
            'target_distance': self.target_distance,
            'cruise_distance': self.cruise_distance,
            'cruise_speed': self.cruise_speed,
            'cruise_alignment': self.cruise_alignment,
            'location_name': self.location_name,
            'heat_warning': self.heat_warning,
            'hull_warning': self.hull_warning,
            'fsd_cooldown_hud': self.fsd_cooldown_hud,
            'docking_info_text': self.docking_info_text,
            'docking_speed_text': self.docking_speed_text,
            'docking_speed_correct': self.docking_speed_correct,
            'docking_speed_too_fast': self.docking_speed_too_fast,
            'target_shield_state': self.target_shield_state,
            'target_shield_pct': self.target_shield_pct,
            'target_hull_text': self.target_hull_text,
            'target_info_lines': list(self.target_info_lines),
            'target_module_name': self.target_module_name,
            'target_module_health': self.target_module_health,
            'legal_plate_text': self.legal_plate_text,
            'validated': self.validated,
            'elapsed_ms': self.elapsed_ms,
            'request_count': self.request_count,
        }


@dataclass(frozen=True)
class CompassSnapshot:
    """Verified read-only 3D compass (or active Cargo Scoop reticle) snapshot in Z-up ship coords.

    Coordinate axes match Synthizer default listener orientation:
    - +X = Right, -X = Left
    - +Y = Forward, -Y = Behind
    - +Z = Up, -Z = Down
    """

    active: bool = False
    in_front: bool = False
    prev_dir: int = 0
    raw_x: int = 0
    raw_y: int = 0
    vector: tuple[float, float, float] = (0.0, 1.0, 0.0)
    azimuth_deg: float = 0.0
    elevation_deg: float = 0.0
    off_axis_deg: float = 0.0
    aligned: bool = False
    validated: bool = False
    elapsed_ms: int = 0
    request_count: int = 0
    source: str = 'compass'
    scoop_in_range: bool | None = None
    scoop_out_of_cone: bool = False
    scoop_warning: str | None = None
    target_name: str | None = None
    target_distance: str | None = None

    def to_record(self) -> dict[str, Any]:
        rec: dict[str, Any] = {
            'active': self.active,
            'in_front': self.in_front,
            'prev_dir': self.prev_dir,
            'raw_x': self.raw_x,
            'raw_y': self.raw_y,
            'vector': list(self.vector),
            'azimuth_deg': self.azimuth_deg,
            'elevation_deg': self.elevation_deg,
            'off_axis_deg': self.off_axis_deg,
            'aligned': self.aligned,
            'validated': self.validated,
            'elapsed_ms': self.elapsed_ms,
            'request_count': self.request_count,
            'source': self.source,
        }
        if self.scoop_in_range is not None:
            rec['scoop_in_range'] = self.scoop_in_range
        if self.scoop_out_of_cone:
            rec['scoop_out_of_cone'] = True
        if self.scoop_warning is not None:
            rec['scoop_warning'] = self.scoop_warning
        if self.target_name is not None:
            rec['target_name'] = self.target_name
        if self.target_distance is not None:
            rec['target_distance'] = self.target_distance
        return rec


@dataclass(frozen=True)
class ShipComputerSnapshot:
    """Verified read-only snapshot of CockpitInfoPanelApp ship computer feed & alarms."""

    log_last_index: int | None = None
    log_num_added: int | None = None
    log_any_visible: bool = False
    new_log_entries: tuple[str, ...] = ()
    middle_notification: str | None = None
    right_notification: str | None = None
    alarm_text: str | None = None
    flight_alarm_text: str | None = None
    generic_message: str | None = None
    life_support_visible: bool = False
    life_support_time: str | None = None
    danger_visible: bool = False
    navigation_alarm_state: int = 0
    proximity_alarm_state: int = 0
    missile_alarm_state: int = 0
    flight_alarm_state: int = 0
    alarm_active: bool = False
    flight_alarm_active: bool = False
    validated: bool = False
    elapsed_ms: int = 0
    request_count: int = 0
    life_support_label: str | None = None
    objectives: tuple[dict[str, Any], ...] = ()
    headlocked_text: str | None = None
    tutorial_checklist: tuple[str, ...] = ()
    tutorial_control_info: str | None = None

    def to_record(self) -> dict[str, Any]:
        return {
            'log_last_index': self.log_last_index,
            'log_num_added': self.log_num_added,
            'log_any_visible': self.log_any_visible,
            'new_log_entries': list(self.new_log_entries),
            'middle_notification': self.middle_notification,
            'right_notification': self.right_notification,
            'alarm_text': self.alarm_text,
            'flight_alarm_text': self.flight_alarm_text,
            'generic_message': self.generic_message,
            'life_support_visible': self.life_support_visible,
            'life_support_time': self.life_support_time,
            'life_support_label': self.life_support_label,
            'danger_visible': self.danger_visible,
            'navigation_alarm_state': self.navigation_alarm_state,
            'proximity_alarm_state': self.proximity_alarm_state,
            'missile_alarm_state': self.missile_alarm_state,
            'flight_alarm_state': self.flight_alarm_state,
            'alarm_active': self.alarm_active,
            'flight_alarm_active': self.flight_alarm_active,
            'objectives': [dict(item) for item in self.objectives],
            'headlocked_text': self.headlocked_text,
            'tutorial_checklist': list(self.tutorial_checklist),
            'tutorial_control_info': self.tutorial_control_info,
            'validated': self.validated,
            'elapsed_ms': self.elapsed_ms,
            'request_count': self.request_count,
        }


@dataclass(frozen=True)
class OrbitalHudSnapshot:
    """Verified live snapshot of OrbitalHudApp (pitch, roll, heading, altitude, gravity, landing guide)."""
    active: bool
    pitch_deg: float | None = None
    roll_deg: float | None = None
    raw_horizon_rotation_deg: float | None = None
    heading_deg: float | None = None
    pitch_sweet_min: int | None = None
    pitch_sweet_max: int | None = None
    pitch_danger_min: int | None = None
    pitch_danger_max: int | None = None
    altitude_text: str | None = None
    altitude_ratio: float | None = None
    marker_low_text: str | None = None
    marker_high_text: str | None = None
    gravity_g: float | None = None
    landing_guide_shown: bool = False
    landing_guide_state: int = 0
    suitable_terrain: bool = False
    landing_locked: bool = False
    pitch_lock_ratio: float | None = None
    roll_lock_ratio: float | None = None
    landing_feedback: str | None = None
    rate_of_descent_shown: bool = False
    rate_of_descent_danger: bool = False
    validated: bool = False
    elapsed_ms: int = 0
    request_count: int = 0

    def to_record(self) -> dict[str, Any]:
        return {
            'active': self.active,
            'pitch_deg': self.pitch_deg,
            'roll_deg': self.roll_deg,
            'raw_horizon_rotation_deg': self.raw_horizon_rotation_deg,
            'heading_deg': self.heading_deg,
            'pitch_sweet_min': self.pitch_sweet_min,
            'pitch_sweet_max': self.pitch_sweet_max,
            'pitch_danger_min': self.pitch_danger_min,
            'pitch_danger_max': self.pitch_danger_max,
            'altitude_text': self.altitude_text,
            'altitude_ratio': self.altitude_ratio,
            'marker_low_text': self.marker_low_text,
            'marker_high_text': self.marker_high_text,
            'gravity_g': self.gravity_g,
            'landing_guide_shown': self.landing_guide_shown,
            'landing_guide_state': self.landing_guide_state,
            'suitable_terrain': self.suitable_terrain,
            'landing_locked': self.landing_locked,
            'pitch_lock_ratio': self.pitch_lock_ratio,
            'roll_lock_ratio': self.roll_lock_ratio,
            'landing_feedback': self.landing_feedback,
            'rate_of_descent_shown': self.rate_of_descent_shown,
            'rate_of_descent_danger': self.rate_of_descent_danger,
            'validated': self.validated,
            'elapsed_ms': self.elapsed_ms,
            'request_count': self.request_count,
        }


@dataclass(frozen=True)
class WeaponSlotSnapshot:
    """Verified read-only snapshot of one active hardpoint or utility slot on CockpitHUDRingApp."""

    name: str | None = None
    side: str | None = None
    is_utility: bool = False
    status_code: int | None = None
    status_name: str | None = None
    status_text: str | None = None
    blocked_by_ui_mode: bool = False
    analysis_mode: bool | None = None
    tracking: bool = False

    def to_record(self) -> dict[str, Any]:
        return {
            'name': self.name,
            'side': self.side,
            'is_utility': self.is_utility,
            'status_code': self.status_code,
            'status_name': self.status_name,
            'status_text': self.status_text,
            'blocked_by_ui_mode': self.blocked_by_ui_mode,
            'analysis_mode': self.analysis_mode,
            'tracking': self.tracking,
        }


@dataclass(frozen=True)
class TargetSightSnapshot:
    """Verified read-only snapshot of active combat reticles in TargetSightsApp."""

    leading_sight_visible: bool = False
    subtarget_box_visible: bool = False
    gunsight_state: int | None = None
    gunsight_firing: bool = False
    gunsight_lock_text: str | None = None
    missile_locking: bool = False
    missile_locked: bool = False

    def to_record(self) -> dict[str, Any]:
        return {
            'leading_sight_visible': self.leading_sight_visible,
            'subtarget_box_visible': self.subtarget_box_visible,
            'gunsight_state': self.gunsight_state,
            'gunsight_firing': self.gunsight_firing,
            'gunsight_lock_text': self.gunsight_lock_text,
            'missile_locking': self.missile_locking,
            'missile_locked': self.missile_locked,
        }


@dataclass(frozen=True)
class CombatHudSnapshot:
    """Verified read-only snapshot of live CockpitHUDRingApp hardpoints and TargetSightsApp sights."""

    hardpoints: tuple[WeaponSlotSnapshot, ...] = ()
    utility_hardpoints: tuple[WeaponSlotSnapshot, ...] = ()
    analysis_mode: bool | None = None
    show_firegroup_warning: bool = False
    firegroup_lhs: str | None = None
    firegroup_rhs: str | None = None
    target_sights: TargetSightSnapshot = TargetSightSnapshot()
    validated: bool = False
    elapsed_ms: int = 0
    request_count: int = 0

    @property
    def weapons(self) -> tuple[WeaponSlotSnapshot, ...]:
        return self.hardpoints + self.utility_hardpoints

    @property
    def leading_sight_visible(self) -> bool:
        return bool(self.target_sights is not None and self.target_sights.leading_sight_visible)

    @property
    def subtarget_box_visible(self) -> bool:
        return bool(self.target_sights is not None and self.target_sights.subtarget_box_visible)

    @property
    def gunsight_state(self) -> int | None:
        return None if self.target_sights is None else self.target_sights.gunsight_state

    @property
    def gunsight_firing(self) -> bool:
        return bool(self.target_sights is not None and self.target_sights.gunsight_firing)

    @property
    def gunsight_lock_text(self) -> str | None:
        return None if self.target_sights is None else self.target_sights.gunsight_lock_text

    @property
    def missile_locking(self) -> bool:
        return bool(self.target_sights is not None and self.target_sights.missile_locking)

    @property
    def missile_locked(self) -> bool:
        return bool(self.target_sights is not None and self.target_sights.missile_locked)

    def to_record(self) -> dict[str, Any]:
        return {
            'hardpoints': [hp.to_record() for hp in self.hardpoints],
            'utility_hardpoints': [uhp.to_record() for uhp in self.utility_hardpoints],
            'analysis_mode': self.analysis_mode,
            'show_firegroup_warning': self.show_firegroup_warning,
            'firegroup_lhs': self.firegroup_lhs,
            'firegroup_rhs': self.firegroup_rhs,
            'target_sights': self.target_sights.to_record(),
            'validated': self.validated,
            'elapsed_ms': self.elapsed_ms,
            'request_count': self.request_count,
        }


@dataclass(frozen=True)
class ToastNotification:
    """Verified active toast notification from NotificationsApp (components::Notification)."""

    label: str | None = None
    description: str | None = None
    colour: int | None = None
    colour_name: str | None = None
    show_legal_icon: bool = False

    def to_record(self) -> dict[str, Any]:
        return {
            'label': self.label,
            'description': self.description,
            'colour': self.colour,
            'colour_name': self.colour_name,
            'show_legal_icon': self.show_legal_icon,
        }


@dataclass(frozen=True)
class HyperspaceSystemInfo:
    """Verified hyperspace jump timer & destination system info from CockpitInfoPanelApp."""

    timer_type: int | None = None
    timer_type_name: str | None = None
    message: str | None = None
    label: str | None = None
    warning: str | None = None
    abort_label: str | None = None
    destination_system: str | None = None
    region_name: str | None = None
    stats: tuple[str, ...] = ()

    @property
    def security_text(self) -> str | None:
        sec_tokens = ('security', 'anarchy', 'lawless', 'hostile', '보안', '무법', '적대')
        for item in self.stats:
            low = item.casefold()
            if any(tok in low for tok in sec_tokens):
                return item
        return None

    @property
    def allegiance_text(self) -> str | None:
        sec = self.security_text
        alleg_tokens = ('federation', 'empire', 'alliance', 'independent', 'thargoid', 'guardian', '연방', '제국', '동맹', '독립')
        for item in self.stats:
            if item == sec:
                continue
            low = item.casefold()
            if any(tok in low for tok in alleg_tokens):
                return item
        for item in self.stats:
            if item != sec:
                return item
        return None

    def to_record(self) -> dict[str, Any]:
        return {
            'timer_type': self.timer_type,
            'timer_type_name': self.timer_type_name,
            'message': self.message,
            'label': self.label,
            'warning': self.warning,
            'abort_label': self.abort_label,
            'destination_system': self.destination_system,
            'region_name': self.region_name,
            'stats': list(self.stats),
        }


@dataclass(frozen=True)
class SurvivalHudSnapshot:
    """Verified read-only snapshot of Interdiction, Fuel Scoop, Notifications, and Hyperspace HUDs."""

    interdiction_active: bool = False
    interdiction_escape_progress: float | None = None
    interdiction_tether_progress: float | None = None
    fuel_scoop_active: bool = False
    fuel_scoop_active_text: str | None = None
    fuel_scoop_rate_text: str | None = None
    fuel_scoop_heat_text: str | None = None
    fuel_scoop_heat_value: float | None = None
    fuel_scoop_pace: float | None = None
    notifications: tuple[ToastNotification, ...] = ()
    hyperspace_info: HyperspaceSystemInfo | None = None
    validated: bool = False
    elapsed_ms: int = 0
    request_count: int = 0

    def to_record(self) -> dict[str, Any]:
        return {
            'interdiction_active': self.interdiction_active,
            'interdiction_escape_progress': self.interdiction_escape_progress,
            'interdiction_tether_progress': self.interdiction_tether_progress,
            'fuel_scoop_active': self.fuel_scoop_active,
            'fuel_scoop_active_text': self.fuel_scoop_active_text,
            'fuel_scoop_rate_text': self.fuel_scoop_rate_text,
            'fuel_scoop_heat_text': self.fuel_scoop_heat_text,
            'fuel_scoop_heat_value': self.fuel_scoop_heat_value,
            'fuel_scoop_pace': self.fuel_scoop_pace,
            'notifications': [n.to_record() for n in self.notifications],
            'hyperspace_info': self.hyperspace_info.to_record() if self.hyperspace_info is not None else None,
            'validated': self.validated,
            'elapsed_ms': self.elapsed_ms,
            'request_count': self.request_count,
        }
