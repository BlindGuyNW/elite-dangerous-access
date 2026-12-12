# Changelog

> **Language / 언어:** English (default) | [한국어 (CHANGELOG-kr.md)](CHANGELOG-kr.md)

All notable changes to **EliteDangerousAccess** are documented in this file.

---

## [1.0.0-beta.1] - 2026-12-12

### Highlights

- **Live 4.x Core Ship Gameplay Loop Milestone:** Validated end-to-end across starter-district graduation, multi-hop trading, ship progression, mission running, and pure-audio manual combat.
- **Odyssey 4.5 (`Law & Disorder`) Build Support (`acfbf3b2...`):** Verified build-bound vtable, pool, localization, sensor, and Scaleform tables for the latest Live 4.x patch alongside prior Odyssey 4.4.2.1 (`ed5a8f8c...`).
- **Native In-Game Wording & Recursive Multi-OVL Token Resolution:** Added fail-closed Frontier token localization across multiple OVL string tables, aligned `Status.json` `GUI_FOCUS` panel names and Scaleform labels with native in-game wording, and stopped overlaying DataStore mission templates onto live Scaleform focus.
- **Unified 1-Hop RAM Telemetry (`ShipStateHub` & `DataFlowHub`):** Added always-on read-only 1-hop RAM readers with clock-sync/fail-closed guards, zero-Journal fallback resilience, and clean `LoadGame` session state resets.
- **Enhanced 3D Spatial Audio & Combat Phase 2A:** Added shared Synthizer HRTF obstacle/hazard soundscape beacons, pure-audio manual combat aiming (1 kHz stereo two-note crosshair, solid lock tone, swappable WAV SFX bank, 3D hostile soundscape, deterministic Navigation-vs-Combat arbiter), `SensorSystem` true-meter normal-space contacts, seamless combat handoff, `DefenceSystem` fallback, flight-axis OS key-repeat suppression, and dynamic active-binding hints in obstacle/combat alerts.
- **Clean Public Runtime Repository & Open-Source Licensing:** Separated static build-bound vtable tables into `native/singleton_recipes.py` (matching `native/sensor_recipes.py`), excluded offline reverse-engineering scanners from the public runtime tree, adopted `GNU GPL-3.0-or-later` (`LICENSE`) for source code, and documented separate non-commercial attribution terms for bundled `src/elite_access/assets/soundscape/*.wav` (`ATTRIBUTION.md`) and LGPL 2.1 for `vendor/nvda-controller` (`NOTICE.md`).

---

## [0.1.0-beta.1] - 2026-12-06

### Highlights

- **Self-Contained Windows x64 Portable Release:** Bundles a relocatable CPython 3.11 runtime, locked dependencies (`wxPython`, `synthizer`, `prismatoid` including `prism.dll`), and static-CRT (`/MT`) native C++ helpers so players can extract and run `EliteDangerousAccess.bat` without installing Python, `uv`, or Visual Studio Build Tools.
- **Reproducible Multi-Machine Builds:** `scripts/build_portable.ps1` and `.github/workflows/release.yml` build and smoke-test identical portable packages from `uv.lock` locally and in GitHub Actions (`windows-latest`).
- **Official Data Resilience & Collector Discovery:** Bounded UTC clock-skew calibration (`OfficialClockSync`), progressive 0-byte `Status.json` retries, danger-alert deduplication across transient invalidations, bounded FSD escape-align gap hold, Supercruise dashboard continuity, bounded cockpit empty-section deferral, and automatic `native/build/elite-native-collector.exe` discovery (thanks `@jsy9180`).
- **Outfitting UI Clarity:** Restored `ShopBrowserScreen` slot-size compatibility and `INCOMPATIBLE SLOT` warnings, surfaced stored module location/transfer time and pricing, rejected stale sibling detail panels during rapid scrolling, labeled `ShopGroupButton` and `ShopCategoryItem` badge counts clearly in KO/EN, and gated verbose stat walls by `verbosity`.
- **Menus, Planetary Flight, Docking & Combat QA Wave:** Fixed Options/Controls nested keybind rows, System Map HTML/token leaks, open `HUDPopup` focus precedence, Main Menu submenu teardown transients, `OrbitalHudApp` Supercruise/Glide reads, combat/docking hotkeys, and launcher heartbeat/stop receipt continuity.
