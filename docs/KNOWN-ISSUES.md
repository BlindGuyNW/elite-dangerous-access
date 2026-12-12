# EliteDangerousAccess — Known Issues & Current Limitations

> **Language / 언어:** English (default) | [한국어 (KNOWN-ISSUES-kr.md)](KNOWN-ISSUES-kr.md)  
> **Related Docs:** [README](../README.md) | [Roadmap](ROADMAP.md) | [Player Tutorial](../tutorial.md) | [Code QA](../CODE-QA.md)  
> **Last Updated:** 2026-12-12 (KST)

This document tracks known limitations, intentional fail-closed behaviors, and practical workarounds in the current `main` baseline.

---

## 1. Gameplay & Feature Scope Limitations

1. **Odyssey On-Foot Mode Is Not Yet Supported on `main`:**
   - On-foot navigation and HUD support are being developed on a separate branch and are not yet merged.
   - **Workaround:** If your account owns Odyssey, run **Live `Elite Dangerous: Horizons`** (the accessibility launcher switches Frontier Launcher to Live Horizons automatically when running). If Odyssey accidentally launches on foot, the mod warns immediately—exit to desktop and select **Elite Dangerous: Horizons** under **VERSIONS**.
2. **In-Game Training / Pilot Assessment Telemetry Gaps:**
   - Elite Dangerous's built-in tutorial omits live `Journal.*.log` events (`LoadGame`, `Undocked`, `CollectCargo`, `ReceiveText`, etc.) and uses non-targetable scripted obstacle rings and canisters.
   - **Workaround:** Skip Pilot Assessment / Training Simulations and start directly in **Solo Play** inside the starter district (`Matet`, `Sharur`, `Dromi`), as detailed in [Player Tutorial](../tutorial.md).
3. **Outer Mail-Slot Manual Entry Not Yet Implemented:**
   - Manual docking guidance (`Left Alt + L`) currently assists with **landing pad alignment** inside the station rather than exterior mail-slot approach and corridor alignment.
   - **Workaround:** Keep an **Advanced Docking Computer** and **Supercruise Assist** equipped while flying station loops.
4. **Activities Not Yet Fully Implemented:**
   - **FSS / DSS deep exploration**, **SRV surface driving**, **asteroid mining / refinery workflows**, **GalNet news reader**, and **Powerplay 2.0** full-screen UI are planned on the [Roadmap](ROADMAP.md) and are not yet supported.
5. **Combat Phase 2A Live-Galaxy Verification Scope:**
   - Pure-audio manual combat aiming has been live-verified through Combat Training Wave 1 (`Solar Fluke`) and offline regression tests, while multi-ship live-galaxy engagements, subsystem targeting workflows, and rare utility/damage edge cases remain under active refinement for Phase 2B.
6. **Unprepared Planetary Terrain Landings:**
   - Planetary **surface starport** approaches (`Orbital Cruise` -> `Glide` -> `Docking Computer`) are live-verified, whereas manual touchdowns on rough open terrain (`landingGuide`) still require further live tuning.

---

## 2. Game Patch & Runtime Limitations

1. **Memory Bridges Fail Closed After Frontier Game Patches:**
   - All read-only memory bridges are strictly keyed by `EliteDangerous64.exe` SHA-256 (`ed5a8f8c...` and `acfbf3b2...`). When Frontier releases a new patch, Scaleform UI and 3D memory readers intentionally disable themselves until offsets are re-verified for the new executable—preventing corrupted reads or false callouts.
   - Official `Journal.*.log`, `Status.json`, `Cargo.json`, `NavRoute.json`, and `ModulesInfo.json` announcements continue working immediately even before a patch update is released.
2. **Key-Binding Capture Modal + `Alt+Tab` Hazard:**
   - If you switch windows (`Alt+Tab`) while the in-game key-binding capture modal is waiting for a key, Elite Dangerous can bind `Alt` temporarily. Always cancel (`Escape`) or verify the binding before pressing **Apply**.
3. **Worker Restart Does Not Hot-Reload Python Code (Developers):**
   - Clicking restart inside `access-gui` restarts the worker thread inside the same Python process and does not reload modified `.py` modules. Close only the launcher window (`Alt+F4`) and relaunch `EliteDangerousAccess.bat` (Elite Dangerous stays running).
4. **Occasional Unresolved Frontier Localization Tokens:**
   - Newly added Frontier mission or station text tokens that are not present in currently mapped OVL tables fall back safely to sanitized text without crashing. If you hear a raw `$Token_Name;` string or unexpected silence, please file an issue with the verbatim utterance.
5. **Platform & Screen-Reader Scope:**
   - Currently built and verified for **Windows 10/11 x64** with **NVDA** (via Prism) on **Elite Dangerous Live 4.x**. Legacy 3.8, Linux/Proton, and other screen readers (JAWS/Narrator) are not officially verified yet.

---

## 3. Reporting New Issues

If you encounter silence, wrong focus announcements, garbled tokens, latency spikes, or audio cue bugs, please open an issue using the repository's [Issue Template](../.github/ISSUE_TEMPLATE/issue.yml) with the exact screen/situation, key pressed, and verbatim NVDA/audio output.
