# EliteDangerousAccess — Roadmap & Planned Features

> **Language / 언어:** English (default) | [한국어 (ROADMAP-kr.md)](ROADMAP-kr.md)  
> **Related Docs:** [README](../README.md) | [Known Issues](KNOWN-ISSUES.md) | [Player Tutorial](../tutorial.md) | [Developer Guide](../developer-guide.md)  
> **Last Updated:** 2026-12-12 (KST)

---

## 1. Guiding Principles

Every milestone follows four core commitments:

1. **Ultra-Low Latency:** Menu focus, `Status.json` discrete toggles, `/` dashboard actions, and flight alerts respond immediately without polling bloat.
2. **Native UI Fidelity:** Preserve game-authored labels, HUD alerts, and localized Frontier tokens directly from verified official files and read-only process memory—never OCR or guessed states.
3. **Pure Read-Only Operation:** Zero DLL injection, hooks, memory writes, game file modifications, or autopilot bots. Players always stay in direct manual keyboard control.
4. **Bilingual Parity (EN / KO):** Maintain matching English and Korean mod chrome (`i18n.py`) and synchronized English/Korean documentation across the entire repository.

---

## 2. Available Now (Current `main` Baseline)

Verified for Live 4.x ship gameplay (including Odyssey 4.5 / `Law & Disorder`, build `acfbf3b2...`):

1. **Full Menu, Cockpit & Station UI Accessibility (`native/scaleform/`, `native/ui_root/`):**
   - Low-latency O(1) `FocusManager` lookup, unified `UIRootHub`, recursive fail-closed Frontier localization token resolution (multi-OVL), and native in-game wording alignment.
   - Main Menu, Options & key-binding modals, New Commander / Avatar Editor, External/Internal/Comms/Role cockpit panels, Station Services (`Mission Board`, `Commodities Market`, `Outfitting`, `Shipyard`, `Contacts`, `Livery`, `Codex`), Galaxy & System Map (`Search`, `Plot Route`, `Map Mode`, 3D star cards), and Redeploy/Insurance.
2. **Unified 1-Hop Native Telemetry & Official Data Resilience (`native/ship_state/`, `native/data_flow/`):**
   - Always-on read-only RAM hubs (`ShipStateHub`, `DataFlowHub`, `DataStore`, `StatusManager`) combined with resilient `Journal`, `Status.json`, `Cargo.json`, `NavRoute.json`, and `ModulesInfo.json` readers.
3. **Flight, Supercruise, Trading, Missions & Planetary Ports:**
   - Enhanced 3D HRTF compass, cargo-scoop, and obstacle/hazard soundscape beacons (with live 3D radar & `SensorSystem` tracking), Supercruise 7-second ETA deceleration coaching, `SAFE DISENGAGE READY`, automatic post-jump star avoidance, planetary Orbital Cruise / Glide / GPWS / horizon audio, manual docking pad alignment (`Left Alt + L`), `PROX` obstacle avoidance, flight-axis OS key-repeat suppression, and accidental `Tab` boost guard.
4. **Pure-Audio Manual Combat (Phase 2A):**
   - 1 kHz stereo auditory crosshair with rising/flat/falling two-note elevation pulses, solid firing-cone lock tone, swappable WAV SFX bank, 3D hostile soundscape, deterministic Navigation-vs-Combat beacon arbiter, verified-module survival & target-vital alerts with dynamic active-binding hints, and Combat Training Wave 1 live verification.
5. **Controls, Launcher & Packaging:**
   - `/` modal dashboard (22 ship controls), `EliteAccessKeyboard` v2 zero-conflict keyboard preset, window-only `wxPython` GUI launcher (`EliteDangerousAccess.bat`, auto-switches Frontier Launcher to Live Horizons when Odyssey is owned, never closes the game), EN/KO i18n, and reproducible Windows x64 portable ZIP releases.

---

## 3. Before 1.0 Final Release — Voluntary Community Contribution

Before reaching `v1.0.0` final, we plan to add one lightweight, strictly opt-in way for players to give back to the wider **Elite Dangerous** community:

1. **Opt-In EDDN (Elite Dangerous Data Network) Data Sharing (Disabled by Default):**
   - A single accessible checkbox in the launcher (`Contribute anonymized market and system data to EDDN`), **strictly off by default** so players who do not opt in send zero network traffic.
   - Reuses the official `Journal.*.log`, `Market.json`, `Outfitting.json`, and `Shipyard.json` files the mod already reads—helping keep shared community tools such as **Inara**, **Spansh**, and **EDSM** fresh simply by docking and flying, without installing or configuring a separate third-party uploader.
   - Privacy-first and schema-validated: never sends commander names or personal logs, uses an anonymized uploader hash, and validates strictly against official EDDN schemas.

---

## 4. Upcoming & In-Progress Features (Not Yet Merged to `main`)

1. **Odyssey On-Foot Accessibility (In Separate Active Development):**
   - Developed on a dedicated branch and **not yet merged into `main`**.
   - Planned scope: concourse and station hangar spatial navigation, obstacle grid & pathfinding cues, elevator/terminal/NPC markers, on-foot suit HUD/vitals, and clean handoff between ship cockpit and on-foot modes.
2. **Combat Phase 2B — Live Galaxy Multi-Hostile & Subsystems:**
   - Hardening pure-audio combat for multi-ship live-galaxy engagements, dedicated subsystem targeting (power plant, drives, FSD) speech/audio workflow, and refined shield-cell/heatsink/chaff tactical cues.
3. **Full Manual Docking (Mail-Slot Approach & Corridor Entry):**
   - Extending inside-station pad alignment (`Left Alt + L`) to full exterior station alignment and mail-slot corridor entry without requiring a Docking Computer.
4. **Planetary Unprepared Surface Landing Verification:**
   - Completing live verification and tuning of `OrbitalHudApp` `landingGuide` cues for rough planetary terrain landings away from starports.

---

## 5. Planned Mid-Term Activities

1. **Deep Exploration (FSS & DSS):**
   - Full Spectrum System Scanner (`FSS`) frequency tuning, signal source audio cues, body classification, and Detailed Surface Scanner (`DSS`) probe aiming and coverage feedback.
2. **Surface Recon Vehicle (SRV):**
   - SRV cockpit HUD, Wave Scanner audio/speech interpretation, terrain pitch/roll warnings, turret aiming, and surface cargo scooping.
3. **Mining & Refining:**
   - Prospector and collector limpet lifecycle feedback, asteroid composition summaries, refinery bin management, and laser/core mining cues.
4. **Additional Full-Screen Interfaces:**
   - GalNet news viewer, Powerplay 2.0 interfaces, Fleet Carrier management refinements, Squadrons polish, and Engineers workshop details.

---

## 6. Long-Term & Community Goals

1. **Faster Patch-Day Turnaround:** Streamlined build-SHA-256 verification and clearer in-app notifications when a new Frontier update puts memory bridges in fail-closed mode.
2. **Audio Customization & Community Sound Packs:** Expanded customization for combat SFX (`ELITE_ACCESS_COMBAT_SFX_DIR`) and spatial beacon timbre/volume profiles.
3. **Additional Mod-Chrome Languages:** Community translations beyond English and Korean via `src/elite_access/i18n.py`.
