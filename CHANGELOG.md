# Changelog

> **Language / 언어:** English (default) | [한국어 (CHANGELOG-kr.md)](CHANGELOG-kr.md)

Notable player-facing updates and milestones for **EliteDangerousAccess**.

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
