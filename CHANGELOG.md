# Changelog

> **Language / 언어:** English (default) | [한국어 (CHANGELOG-kr.md)](CHANGELOG-kr.md)

Notable player-facing updates and milestones for **EliteDangerousAccess**.

---

## [1.0.0-beta.5] - 2026-12-21

### Highlights

Thank you to `@blindndangerous` (PR `#14`, `#18`), `@oasis1701` (issues `#39`, `#40`, `#41`), and `@BlindGuyNW` (issue `#45`) for their contributions and detailed reports in this release.

- **Odyssey 4.5.0.2 Telemetry, Altitude, Route & Cargo Fixes (PR `#42`, `#43`, `#51`, `#52`):** Fixed live altitude reading on `4.5.0.2` (`b1e9c86c...`) to read the verified `+0x110` `f32` offset (meters, rounded half-to-even to match `Status.json`) instead of the `+0x134` previous-heading debounce slot—eliminating false heading-driven climb-hold, GPWS, and pull-up warnings near planets, omitting altitude on foot, and failing closed on builds without a verified altitude offset; updated the `PlayerRouteManager` sentinel offset to `+0x180` on `4.5.0.2` (keyed per build) so `Left Alt+R` reads plotted routes reliably; rejected `GalaxyMap.RouteTracker` summary dictionaries in the route fallback path; and moved `4.5.0.2` `CargoBay` (`+0x50`) and `LocationTargetingSystem` (`+0x20`) struct offsets into the verified `BuildProfile` JSON.
- **Flight & Combat Awareness, Safe-Heat Fuel Scooping, and Travel Clarity (PR `#14`, `#18`, `#36`, `#37`, `#44`):** Separated current pitch readouts from steering instructions and added a roll-upright-first guard whenever the ship is inverted; added `Left Alt+F` (nearest star bearing and distance) and `Left Alt+E` (nearest hostile contact bearing and distance) hotkeys with bilingual guide updates; relaxed star-evasion speech and beacon detour during safe-heat fuel scooping while preserving overheating alerts; clarified route, arrival, and quick-read wording; and announced which memory-backed features are active or unavailable on a new game build.
- **Menu, Station & Patch-Resilience Foundations (PR `#29`, `#30`, `#31`, `#50`):** Stripped raw `[StoreNew]` and Scaleform icon tokens from menu announcements; announced the Mission Board "Stand by" wait state instead of empty `0 / 0`; paired Mission Depot delivery counts from the correct slots and deduplicated slider announcements; and added versioned, checksum-verified `BuildProfile` JSON profiles bundled in portable Windows releases (`native/profiles/`).

---

## [1.0.0-beta.4] - 2026-12-20

### Highlights

Thank you to `@blindndangerous` (PR `#4`, `#5`) and `@BlindGuyNW` (PR `#16`, issues `#9`, `#11`) for their contributions and reports in this release.

- **Broader Menu, Cockpit, and Background Speed Improvements (PR `#15`):** Scoped menu cache invalidation so transient popups and spinners no longer reset cached screens; batched memory reads across Starport Services, markets, maps, cockpit HUDs, radar, sensors, gunsight, and datastore; added lazy node unpacking and larger IPC buffers; parked idle 60 Hz spatial, combat, and soundscape audio workers; and spoke hotkey feedback before writing trace logs.
- **Reliable Hyperspace Arrival, Continuous Star Detour, and Odyssey 4.5.0.2 Radar Fix (PR `#21`, `#22`, `#27`):** Post-jump auto-dethrottle now holds through post-jump `Flags=0` windows and triggers from live RAM status; the 3D star detour and soundscape stay continuous across rear turns, extended fuel scooping past 35 seconds, and overheating while keeping hazard soundscapes balanced under directional guide cues; updated the Odyssey `4.5.0.2` (`b1e9c86c...`) radar visibility offset (`+0x2F0`) so stars and planets are no longer missed after jumps (~1 in 16 jumps previously), and added sequential fallback plus post-scan cooldowns to prevent 25-second radar stalls.
- **New Commander Wizard Accessibility & Clearer Startup Feedback (PR `#4`, `#5`, `#16`):** Reads New Commander starting-package cards, starting locations, step progress, and final licence summaries; speaks clearly when another program (such as Intel `igfxEM.exe`) holds required hotkeys at startup instead of failing silently; and speaks a clearer startup confirmation naming the `Ctrl+Alt+F9` help shortcut.

---

## [1.0.0-beta.3] - 2026-12-18

### Highlights

- **Built-In Verified Auto-Updater:** Portable Windows builds can now check for and install updates directly from the `Latest` release on GitHub—including newer hotfix uploads that reuse the same version tag—without ever downgrading. The launcher checks automatically in the background on startup (configurable on the **Mod** tab, enabled by default) and never steals focus while you are playing, launching the game, or using another window. You can also check manually anytime with **Check for Updates** or the read-only command `python access.py --check-update` (exit codes: `0` up to date, `10` update available, `1` error). Before replacing any files, downloads are verified over Windows HTTPS/TLS (OS root certificates and revocation checks, restricted to official GitHub hosts) and SHA-256 checksums. Your `runtime/` folder (saved settings and logs) is preserved, failed updates roll back automatically, read-only install folders (such as `Program Files`) prompt for Windows administrator approval (UAC) and restart the launcher at standard permissions, and only the launcher restarts while Elite Dangerous stays running. Source/Git checkouts remain check-only (`git pull`). *(Existing `v1.0.0-beta.2` users should download `v1.0.0-beta.3` manually once; automatic in-place updates activate starting from this release, which now ships with `RELEASE-MANIFEST.json` alongside the ZIP and `SHA256SUMS.txt`.)*
- **Faster, Smoother Menu & Cockpit Response:**
  - **Steadier Reading While Menus Stay Open:** Reduced sudden pauses and retries when browsing menus, keeping game-screen updates flowing smoothly between keypresses.
  - **Quicker Busy Screens:** Starport Services, maps, and cockpit flight displays respond faster because the mod now skips hidden or off-screen elements instead of scanning them every time.
  - **Faster Menu & Mission Text:** Required in-game labels are now fetched together in one batch, and labels that will not be spoken are skipped, so menus and mission lists appear sooner.
  - **Keyboard Input Comes First:** Background refreshes now step aside while you are actively moving through a menu, and screens you are not currently using are no longer refreshed in advance.
  - **Lighter Background CPU & Disk Use:** Routine log entries are saved in small groups instead of one at a time, your detected Windows language is remembered instead of checked repeatedly, and unnecessary keyboard checks are skipped while nothing is being pressed.

---

## [1.0.0-beta.2] - 2026-12-17

### Hotfix Highlights

Thank you to the AudioGames.net testers (`@Thistles`, `@riknagaru`, `@hadi.gsf`, `@GrannyCheeseWheel`, and `@seanslayer1187`) whose detailed beta reports pinpointed these issues.

- **Much Steadier, Faster Menu Navigation:** Fixed several bottlenecks that caused long menu silence, sluggish 1st-panel (`External Panel`) and Mission Board browsing, or repeated full-cache resets on the portable Windows build. Background game-data reads are now batched into a single pass instead of repeating up to eight times per poll, unused synchronous pre-refreshes are skipped on the Main Menu and External Panel, remaining pre-refreshes are tightly time-bounded so menu announcements do not silently expire while waiting, and transient fast-packet timeouts now recover cleanly without restarting the helper or wiping cached menu data.
- **No More Self-Interrupted or Stuck-Silent Menu Items:** Added a keypress sequence watermark so a newly spoken menu item can no longer be silenced by the same keypress that moved focus to it, and rolled back the "already announced" marker when speech is cancelled or interrupted immediately before being heard—so items no longer stay silent until you move away and back.
- **Improved Menu Caching, Lower Disk Overhead & Clearer Error Feedback:** Fixed menu-root caching edge cases when empty button groups or the resident chat window are present alongside another open panel, stopped writing synchronous status-file flushes on every keypress, narrowed neutral-key detection to standard keyboard keys (so held mouse buttons or virtual gamepad/HID devices cannot block menu reading), and replaced silent 125 Hz retries on unsupported game builds or administrator-permission mismatches with a single spoken warning and slow backoff.
- **Text Input Safety, Explicit UI Preset Keys & Flight Cue Fixes:** Fixed an unhandled error when scanning nearby labels around text input fields (such as ship name and ID boxes). Added explicit `Space` / `Enter` (`UI_Select`) and `W/A/S/D` + arrow (`UI_Up/Down/Left/Right`) bindings to `EliteAccessKeyboard` while preserving any existing non-keyboard/HOTAS secondary bindings. Updated two outdated `J` key prompts to `Ctrl+J` (post-interdiction escape) and `Ctrl+H` (Orbital Cruise), paused `Left Alt + C` auto-alignment while Supercruise Assist is active, updated `Left Alt + R` to report deployed landing gear, cargo scoop, or hardpoints, and bundled `docs/` and `vendor/nvda-controller/` inside the portable ZIP.
- **Epic Games & Standalone Auto-Detection + Localized Attach Errors (2026-12-17 refresh):** Automatically detects an already-running Live `EliteDangerous64.exe` (or running `EDLaunch.exe` beside a Live install) so Epic Games, Standalone, and dual-store setups attach without `--install-root`. When the game is not running yet, also checks Epic Games manifests and standard Epic/Standalone folders alongside Steam, normalizes explicit `Products`, `elite-dangerous-odyssey-64`, `EDLaunch.exe`, and `EliteDangerous64.exe` paths, clearly flags non-Live/Legacy builds, and translates install/attach errors into English and Korean so English NVDA voices no longer read skipped Korean text (such as `live.0`).
- **Odyssey 4.5.0.2 Compatibility Update (2026-12-18 refresh):** Updated verified build tables and live status/UI offsets for Elite Dangerous Odyssey `4.5.0.2` (`b1e9c86c...`) so menus, cockpit panels (`1`–`4`), the `/` dashboard, and live status telemetry stay aligned with the updated game build.

---

## [1.0.0-beta.1] - 2026-12-15

### Highlights

- **Integrated Accessible Elite Launcher Tabs:** Manage Frontier Launcher directly inside the accessibility launcher window—open via Steam, choose your game version directly (such as Live `Elite Dangerous: Horizons` or `Odyssey`), check updates, validate game files, adjust launcher settings, and read launcher GalNet news with NVDA.
- **Optional Community Data Sharing (EDDN — Off by Default):** Added an accessible checkbox in the launcher (`Share anonymized market and system data with EDDN`, shortcut `Alt + E`) so players who opt in can share anonymized Live system, station, market, outfitting, and shipyard updates with community tools like **Inara**, **Spansh**, and **EDSM** while flying—never sending Commander names or personal logs.
- **Full Live Ship Gameplay Milestone:** Validated end-to-end across starter-district graduation, multi-hop trading, ship buying and outfitting, data/commodity/salvage missions, planetary surface-port landings, and manual space combat.
- **Latest Live Patch Support (`Odyssey 4.5 / Law & Disorder`):** Updated full menu reading, HUD alerts, and 3D spatial audio support for the latest Elite Dangerous Live update.
- **Cleaner Native In-Game Labels & Stability Polish:** Expanded localization coverage so station, mission, and cockpit labels match the game's actual wording reliably, stopped unnecessary repeated distance callouts during flight, improved shortcut reliability, and refined launcher/audio responsiveness across menus and combat.
- **3D Obstacle Soundscapes & Manual Audio Combat:** Added 3D obstacle and hazard soundscape cues, manual stereo combat crosshair with elevation pitch cues and a steady firing-cone lock tone, replaceable combat sound effects, 3D nearby-ship cues, active defense key hints in survival warnings, and smoother flight-key handling.
- **Open-Source Public Release & Licensing:** Published the clean public repository under **GNU GPL-3.0-or-later** (`LICENSE`), with separate non-commercial attribution terms for bundled soundscape audio (`ATTRIBUTION.md`) so players can swap in their own `.wav` files anytime, and LGPL 2.1 attribution for the NVDA controller library (`NOTICE.md`).

---

## [0.1.0-beta.1] - 2026-12-06

### Highlights

- **Zero-Install Windows Portable Release:** Packaged a self-contained Windows 64-bit ZIP so players can simply extract and run `EliteDangerousAccess.bat` without installing Python or build tools (including automatic helper discovery — thanks `@jsy9180`).
- **Clearer Outfitting Shopping:** Restored slot-size compatibility and `INCOMPATIBLE SLOT` warnings, added stored-module location, transfer time, and pricing details, prevented stale details from speaking during rapid scrolling, and scaled detailed stats with speech verbosity.
- **Menu, Map, Planetary & Combat Polish:** Fixed Options key-binding navigation, System Map garbled text, popup dialog focus, Main Menu submenu transitions, planetary Supercruise/Glide readouts, and combat/docking shortcuts.
- **Steadier Flight Alerts:** Improved clock handling and recovery during rapid game-state updates so danger alerts do not repeat unnecessarily and Supercruise/FSD announcements stay uninterrupted.
