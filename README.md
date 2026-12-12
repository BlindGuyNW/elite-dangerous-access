# EliteDangerousAccess

> **Language / 언어:** English (default) | [한국어 (README-kr.md)](README-kr.md)

**EliteDangerousAccess** is a Windows x64 accessibility mod for **Elite Dangerous** (Live 4.x) combining NVDA speech/braille output (via Prism) and 3D spatial HRTF audio (via Synthizer) so players can navigate menus, fly, dock, trade, run missions, fight, and handle emergencies using standard keyboard controls.

All announcements come strictly from verified game data—official `Journal.*.log`, `Status.json`, `Cargo.json`, `NavRoute.json`, and `ModulesInfo.json` files alongside pure read-only process memory inspection (Scaleform AS3 UI and native 3D telemetry). No DLL injection, no hooks, no game memory writes, no autopilot bots, and no OCR or visual classifiers are used.

---

## Documentation Map

Every document in this repository is maintained in matching English (default) and Korean (`-kr.md`) editions:

1. **Player Tutorial:** [tutorial.md (EN)](tutorial.md) | [tutorial-kr.md (KR)](tutorial-kr.md) — Learn live in Solo Play (starter district) with the full keyboard layout, mission walkthroughs, and emergency recovery.
2. **Roadmap & Planned Features:** [docs/ROADMAP.md (EN)](docs/ROADMAP.md) | [docs/ROADMAP-kr.md (KR)](docs/ROADMAP-kr.md) — Shipped capabilities, upcoming work (including Odyssey On-Foot on a separate branch), and planned mid-term activities.
3. **Known Issues & Limitations:** [docs/KNOWN-ISSUES.md (EN)](docs/KNOWN-ISSUES.md) | [docs/KNOWN-ISSUES-kr.md (KR)](docs/KNOWN-ISSUES-kr.md) — Current caveats, fail-closed patch behavior, and practical workarounds.
4. **Developer Guide:** [developer-guide.md (EN)](developer-guide.md) | [developer-guide-kr.md (KR)](developer-guide-kr.md) — Architecture, local build setup, offline testing, and build-offset table updates.
5. **Agent & Contribution Guidelines:** [AGENTS.md (EN)](AGENTS.md) | [AGENTS-kr.md (KR)](AGENTS-kr.md) — Engineering principles, read-only safety boundaries, PR/Issue templates, and bilingual sync rules.
6. **Code Quality Baseline:** [CODE-QA.md (EN)](CODE-QA.md) | [CODE-QA-kr.md (KR)](CODE-QA-kr.md) — Verification layers, PR pass gates, and regression testing rules.
7. **Changelog:** [CHANGELOG.md (EN)](CHANGELOG.md) | [CHANGELOG-kr.md (KR)](CHANGELOG-kr.md) — Release history and notable milestones.

---

## Current Capabilities (`main` Baseline)

Verified against Live 4.x ship gameplay (including Odyssey 4.5 / `Law & Disorder`, build `acfbf3b2...`). Odyssey On-Foot support is being developed separately and is not yet merged into `main`.

1. **Low-Latency Menu & Cockpit UI Reading (`native/scaleform/`, `native/ui_root/`):**
   - O(1) `FocusManager` lookup, unified read-only `UIRootHub`, recursive fail-closed Frontier localization token resolution (multi-OVL), and native in-game wording preservation.
   - Covers Main Menu, Options (including key-binding capture modals), New Commander / Avatar Editor, Cockpit External/Internal/Comms/Role panels, Station Services (`Mission Board`, `Commodities Market`, `Outfitting`, `Shipyard`, `Contacts`, `Livery`, `Codex`), Galaxy Map & System Map (`Search`, `Plot Route`, `Map Mode`, 3D star cards), and Redeploy/Insurance.
2. **Unified Native Telemetry & Official Data Resilience (`native/ship_state/`, `native/data_flow/`):**
   - Always-on 1-hop RAM readers (`ShipStateHub`, `DataFlowHub`, `DataStore`, `StatusManager`) paired with resilient official `Journal` / `Status.json` / `Cargo.json` / `NavRoute.json` / `ModulesInfo.json` ingestion and UTC clock-skew calibration.
3. **Enhanced 3D Spatial Audio & Flight Coaching (`src/elite_access/enhanced_beacon/`):**
   - Shared Synthizer HRTF audio engine providing 3D compass, cargo-scoop, obstacle/hazard soundscape beacons (with live 3D radar/sensor tracking), Supercruise 7-second ETA deceleration coaching, `SAFE DISENGAGE READY` callouts, automatic post-jump star avoidance, planetary Orbital Cruise / Glide / GPWS / horizon audio, manual docking pad alignment (`Left Alt + L`), and OS key-repeat suppression for flight axes.
4. **Pure-Audio Manual Combat & Survival (Phase 2A):**
   - 1 kHz stereo auditory crosshair with rising/flat/falling two-note elevation pulses, solid firing-cone lock tone, swappable WAV SFX bank (`ELITE_ACCESS_COMBAT_SFX_DIR`), 3D hostile soundscape, true-meter `SensorSystem` contact distances, deterministic Navigation-vs-Combat beacon arbiter, verified-module survival & target-vital callouts with dynamic active-binding hints, `PROX` obstacle avoidance, and accidental `Tab` boost safety guard.
5. **`/` Modal Dashboard, Zero-Conflict Keyboard Preset & Non-Destructive Launcher:**
   - `/` modal dashboard with quick-read keys and 22 ship system controls, `EliteAccessKeyboard` v2 preset (eliminates NVDA `Insert`/Numpad conflicts, disables mouse drift, unbinds `EjectAllCargo`), window-only `wxPython` GUI launcher (`EliteDangerousAccess.bat`) that attaches read-only, auto-switches Frontier Launcher to Live Horizons when Odyssey is installed, never closes Elite Dangerous on exit/restart, and supports automatic Windows EN/KO language detection.

---

## Quick Start

### Option 1: Portable Release (Recommended for Players)
No Python, `uv`, Git, or Visual Studio installation is required:

1. Download `EliteDangerousAccess-v<version>-win64-portable.zip` from [GitHub Releases](https://github.com/sheldon-im/elite-dangerous-access/releases).
2. Extract the archive to any folder on Windows 10/11 x64.
3. Start NVDA and run `EliteDangerousAccess.bat`.

### Option 2: Run or Build from Source
#### Requirements
- Windows 10/11 x64
- Python 3.11 managed via `uv`
- Visual Studio C++ x64 Build Tools (or an active x64 `cl.exe` environment)
- NVDA (for live speech/braille output)

#### Setup & Launch
Run from the repository root in PowerShell:

```powershell
# 1. Sync the Python 3.11 environment
uv sync --python 3.11

# 2. Build the pure read-only native helpers
./native/build.ps1 -Test
./runner/build.ps1

# 3. Launch the accessible GUI launcher (attaches to a running Elite Dangerous instance)
./EliteDangerousAccess.bat
```

To build a self-contained portable ZIP locally (matching GitHub Actions):

```powershell
./scripts/build_portable.ps1
```

CLI alternative:

```powershell
uv run python access.py start
uv run python access.py status
uv run python access.py stop
```

Stopping the launcher (`Ctrl+Alt+F12`, `access.py stop`, or closing the launcher window with `Alt+F4`) stops assistive output cleanly while leaving Elite Dangerous running.

---

## Essential Hotkeys Summary

- **`/`** (`Alt+/` on foot): Open/close the modal dashboard (`F` Fuel, `S` Shields, `H` Hull/Heat, `P` Pips, `G` Systems, `T` Target, `N` Nav/FSD, `L` Location/Docking, `C` Cargo, `M` Missions, `W` Warnings, `R` Comms, `A` Coordinates, `I`/`K` Help).
- **`Left Alt` Flight Quick-Reads:** `S` speed/throttle/`PROX`, `D` target distance & ETA, `H` shields/hull/heat, `V` summary, `C` 3D compass/scoop beacon, `G` target clock/angle, `R` route & FSD readiness, `M` ship messages & damaged modules, `O` objectives, `P` planetary attitude/altitude, `A` horizon audio beacon, `L` docking pad alignment, `T` combat/survival status, `B` 3D radar contacts.
- **Global Controls:** `Ctrl+Alt+F9` help, `Ctrl+Alt+F10` repeat last verified state, `Ctrl+Alt+F11` verbosity, `Ctrl+Alt+F12` stop mod (keep game running).

See [Player Tutorial](tutorial.md) for the full keyboard layout and step-by-step live-game walkthrough.

---

## Offline Testing & Verification

All unit tests run offline with zero game installation required, in both Korean and English locales:

```powershell
uv run python -m compileall -q native src tests access.py access_gui.py

$env:ELITE_ACCESS_LANG='en'
uv run python -m unittest discover -s tests -q
uv run python -m unittest native/test_scaleform_ui_handler.py native/test_radar_bridge.py native/test_stage2_scaleform_ui.py native/test_docking_bridge.py native/test_collision_bridge.py native/test_native_root_hub.py native/test_ship_state_hub.py native/test_frontier_tokens.py -q
```

Repeat with `$env:ELITE_ACCESS_LANG='ko'`. See [Developer Guide](developer-guide.md) and [AGENTS.md](AGENTS.md) for full contribution rules.

---

## License

- **Source Code:** Licensed under the **GNU General Public License v3.0 or later (`GPL-3.0-or-later`)** — see [LICENSE](LICENSE). This keeps the project permanently open source and prevents closed-source commercial appropriation while welcoming community PRs without a CLA.
- **Bundled Soundscape Audio Assets:** The `.wav` files in `src/elite_access/assets/soundscape/` are excluded from the GPL-3.0-or-later source license and carry separate non-commercial attribution terms — see [ATTRIBUTION.md](src/elite_access/assets/soundscape/ATTRIBUTION.md). Players may swap in their own `.wav` assets at any time.
- **Third-Party Libraries:** `vendor/nvda-controller` is licensed under **LGPL 2.1** — see [NOTICE.md](vendor/nvda-controller/NOTICE.md).
