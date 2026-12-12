# EliteDangerousAccess — Live-Game Player Tutorial

> **Language / 언어:** English (default) | [한국어 (tutorial-kr.md)](tutorial-kr.md)  
> **Related Docs:** [README](README.md) | [Roadmap](docs/ROADMAP.md) | [Known Issues](docs/KNOWN-ISSUES.md) | [Developer Guide](developer-guide.md) | [Agent & Contribution Guidelines](AGENTS.md)

This guide walks you through learning **Elite Dangerous** with NVDA and 3D spatial audio by flying directly in the live game (**Solo Play**, Pilots' Federation starter district) rather than relying on the in-game Training mode. Every workflow below comes from real starter-district play sessions.

---

## 1. Why Learn in the Live Game Instead of In-Game Training?

You can skip the built-in Pilot Assessment / Training Simulations and start directly in **Solo Play** inside the Pilots' Federation starter systems (`Matet`, `Sharur`, `Dromi`). Learning in live Solo mode is faster, clearer, and far more reliable because of specific technical limitations in Elite Dangerous's training instance:

1. **No Official Journal Telemetry in Training:** During the in-game tutorial, Elite Dangerous writes only a header line to `Journal.*.log` and emits none of the normal live events (`LoadGame`, `Undocked`, `CollectCargo`, `MissionRedirected`, `ReceiveText`, etc.). Many of the mod's clearest confirmations depend on those official events.
2. **Scripted Objects Behave Differently from Live Space:** The training obstacle course uses invisible, non-targetable checkpoint rings that do not appear in Navigation or Contacts, and its on-screen `LocationPointer` clears whenever a ring enters a wide ~25–35° front window rather than dead center. The target-practice canisters are also omitted from Contacts, and straying past invisible perimeter lines triggers forced control locks.
3. **Live Solo Play Is Safe for Beginners:** Your starter Sidewinder comes with an **Advanced Docking Computer**, **Supercruise Assist**, and a free replacement safety net on the Redeploy screen. You earn real credits while practicing the exact systems you will use throughout the game.

---

## 2. First Launch & Recommended Keyboard Preset

1. **Start NVDA** and launch Elite Dangerous via Steam as usual.
   - **If your account owns Odyssey:** Frontier Launcher defaults to `Elite Dangerous: Odyssey`, where a brand-new Commander starts in an on-foot tutorial instead of a ship cockpit. When the accessibility launcher is running (or when starting via `access.py start`), it automatically switches Frontier Launcher from Odyssey to **Live `Elite Dangerous: Horizons`** (`FORC-FDEV-DO-38-IN-40`, never `Legacy Horizons`). If you ever launch Odyssey manually and hear footsteps on foot, the mod warns you immediately—exit to desktop and select **`Elite Dangerous: Horizons`** in the launcher's **VERSIONS** menu.
2. **Start the Accessibility Launcher** by running `EliteDangerousAccess.bat` (or `uv run python access_gui.py`).
   - The launcher attaches read-only to the running game—you can start, pause, or close the launcher at any time without closing Elite Dangerous.
   - To reload updated mod code while playing, close only the launcher window (`Alt+F4`) and run `EliteDangerousAccess.bat` again.
3. **Set Your Mod Language:** The launcher automatically matches your Windows UI language (English or Korean), and you can override it anytime in the launcher window.
4. **Apply the `EliteAccessKeyboard` v2 Preset (Strongly Recommended):**
   - From the launcher (or CLI), apply the `EliteAccessKeyboard` preset. It backs up your existing `StartPreset.4.start` and configures `general`, `ship`, and `srv` bindings without modifying game installation files:
     - **Right-Hand 3-Axis Rotation (no mouse drift):** `I` Pitch Up, `K` Pitch Down, `J` Yaw Left, `L` Yaw Right, `U` Roll Left, `O` Roll Right.
     - **Left-Hand 3-Axis Thrust & Throttle:** `W`/`S` throttle up/down, `A`/`D` lateral thrust left/right, `R`/`F` vertical thrust up/down, `X` 0% Stop, `Tab` Engine Boost; throttle presets on `Shift+1` (25%), `Shift+2` (50% blue zone — best turn rate), `Shift+3` (75% Supercruise 7-second deceleration), `Shift+4` (100%).
     - **Weapons, Targeting & Defense:** `Space` Primary Fire / Scan, `B` Secondary Fire, `T` Target Ahead, `H` Highest Threat, `,` / `.` Cycle Hostiles, `G` / `Shift+G` Cycle Ships, `Y` / `Shift+Y` Subsystems, `N` / `Shift+N` Fire Groups; defense row on `Shift+X` Heat Sink, `Shift+C` Chaff, `Shift+V` Shield Cell, `Shift+B` ECM, `Ctrl+B` Scan Neutraliser.
     - **Navigation & Ship Toggles (Right-hand on `Left Ctrl` to avoid mid-combat `Shift` collisions):** `Ctrl+J` Frame Shift Drive (Jump / Supercruise), `Ctrl+H` Supercruise only (and SRV Recall/Dismiss Ship), `Ctrl+K` Target Next System in Route, `Ctrl+L` Landing Gear, `Ctrl+U` Hardpoints (and SRV Turret), `Ctrl+O` Codex; left-hand toggles `Shift+;` Cargo Scoop, `Shift+M` Combat/Analysis HUD Mode, `Shift+Z` Flight/Drive Assist, `Shift+Delete` Silent Running; maps `` ` `` (grave) Galaxy Map, `\` System Map.
     - **Safety & NVDA Protection:** Unbinds `EjectAllCargo`, bare `Left Shift` (`UIFocus`), and visual-only lights/night vision (`Insert` / SRV `L` conflicts removed), disables mouse-axis drift, aligns SRV driving to `W`/`S`/`A`/`D` with `I`/`K`/`J`/`L` air pitch and turret, and moves fighter orders off the Numpad onto `Ctrl+5` through `Ctrl+-`.

---

## 3. Entering Solo Play & Understanding Ship Physics

1. On the Main Menu, use Arrow keys and `Enter`/`Space` to choose **Continue** -> **Solo Play**. (If you are creating a brand-new Commander, the mod reads the `AvatarEditorApp` name field and confirmation dialogs; you may skip the starter tutorial when prompted or exit it from the pause menu into Solo Play.)
2. Once inside the cockpit, learn two crucial flight habits early:
   - **Rotation Axis Speeds:** On a Sidewinder, **Roll** (`U` / `O`) is very fast (~120°/s—tap briefly), **Pitch** (`I` / `K`) is medium (~45°/s), and **Yaw** (`J` / `L`) is slow (~15°/s). For large turns, **roll so the target is at 12 o'clock or 6 o'clock, then pitch** rather than holding yaw for 10 seconds.
   - **`Tab` Boost Safety Guard:** In default bindings, Engine Boost (`Tab`) sits right next to `Q`/`W`/`A`. Near stations, obstacles, or with landing gear/scoop active, the mod's boost guard blocks an accidental single tap and warns you (double-tap within 1.5 seconds only if you truly want to boost).

---

## 4. Essential Mod Hotkeys & Cockpit Panels

### Cockpit Panels (Standard Game Keys)
- `1`: **External Panel** (Navigation, Transactions/Missions, Contacts).
- `2`: **Comms Panel** (Chat, Inbox, Social).
- `3`: **Role Panel** (Helm, SRV, Fighters).
- `4`: **Internal Panel** (Home, Modules, Fire Groups, Ship, Inventory/Cargo, Status).
- Inside panels: `Q`/`E` switch top tabs, Arrow keys move focus, `Space`/`Enter` selects, `Backspace`/`Escape` goes back.

### `/` Modal Dashboard (Read-Only Browsing + 22 Ship Controls)
- Press `/` (or `Alt+/` on foot) to open the dashboard; press `Escape` or `/` to close.
- Use Left/Right arrows for categories, Up/Down arrows for items, and `Enter`/`Space` to read details or trigger a controllable ship toggle (landing gear, cargo scoop, hardpoints, FSD, pips, lights, panel shortcuts, etc.).
- Single-letter quick-read keys inside the dashboard: `F` Fuel, `S` Shields, `H` Hull & Heat, `P` Power Pips, `G` Ship Systems, `T` Target, `N` Navigation & FSD, `L` Location & Docking, `C` Cargo, `M` Missions, `W` Warnings, `R` Recent Comms, `A` Coordinates, `I` or `K` Help.

### One-Stroke Flight Hotkeys (`Left Alt` + Letter — Outside Dashboard)
Strictly **Left Alt** so Right Alt (IME language toggle) is never intercepted:

1. `Left Alt + S`: Speed, throttle gauge, and proximity status.
2. `Left Alt + D`: Targeted destination distance and Supercruise ETA.
3. `Left Alt + H`: Shields, hull, and heat.
4. `Left Alt + V`: One-line flight summary.
5. `Left Alt + C`: Toggle 3D HRTF compass / cargo-scoop audio beacon.
6. `Left Alt + G`: Spoken clock direction and pitch/yaw angle to target.
7. `Left Alt + R`: Current system, fuel %, next `NavRoute` jump (scoopable star check), and FSD readiness blockers (gear, scoop, hardpoints, mass-lock, cooldown).
8. `Left Alt + M`: Recent ship computer messages and live damaged/offline module alerts.
9. `Left Alt + O`: Active objectives and tutorial prompts.
10. `Left Alt + P`: Planetary attitude, altitude, gravity, and landing guide.
11. `Left Alt + A`: Toggle planetary horizon audio beacon.
12. `Left Alt + L`: Manual docking pad alignment status.
13. `Left Alt + T`: Combat status (active target, hardpoints, heat/oxygen/interdiction).
14. `Left Alt + B`: 3D radar contact summary (nearest ships, hostiles, canisters, hazards).

### Global Accessibility Controls
- `Ctrl + Alt + F9`: Accessibility help.
- `Ctrl + Alt + F10`: Repeat last verified state / focus.
- `Ctrl + Alt + F11`: Cycle speech verbosity.
- `Ctrl + Alt + F12`: Stop accessibility worker while keeping Elite Dangerous running.

---

## 5. Your First Real Flight Loop (Undock -> Jump -> Supercruise -> Dock)

Practice this loop between `Matet` (`Coelho Station`) and `Sharur` (`Archias Port`):

1. **Undock:** In the docked station menu, select **Auto Launch** (or **Launch**). Wait until the mod announces undocking complete and mass-lock clears.
2. **Plot a Route:** Press `` ` `` to open the Galaxy Map (see Section 6 below) and plot a route to `Sharur`, or select a nearby system directly from `1` External Panel -> Navigation.
3. **Check FSD Readiness & Jump:** Press `Left Alt + R` to verify landing gear, cargo scoop, and hardpoints are stowed and mass-lock is clear. Press `Ctrl+J` to charge the Frame Shift Drive.
   - If the target system is behind you or off-center, the mod's 3D alignment beacon (and FSD alignment cue) helps you center on the blue compass target.
4. **Post-Jump Star Avoidance (Hands Off!):** Right after arriving at the destination star, **do not touch steering keys for ~6 seconds** while the automatic star-avoidance maneuver steers safely clear of the star's exclusion zone and announces completion.
5. **Select Station & Fly Supercruise:**
   - Open `1` External Panel -> Navigation, pick your destination station (for example, `Archias Port`), and select **Lock Destination** (or **Lock and Supercruise Assist** if equipped).
   - Turn on `Left Alt + C` (3D compass beacon). A steady low 3D tone pans toward the destination and fades out with a rising two-tone chime when you are aligned within ~5.5° dead ahead.
   - Accelerate to 100% (`Shift+4`). Watch the automatic ETA callouts: at **10 seconds**, prepare to decelerate; at **7 seconds**, press **`Shift+3` (75% throttle)** so you never overshoot the "loop of shame."
   - When the mod announces **`SAFE DISENGAGE READY`** (within 1 Mm and under 1 Mm/s), press `Ctrl+J` to drop into normal space near the station.
6. **Approach & Dock:**
   - Fly toward the station (keep `Left Alt + C` or `Left Alt + D` handy). As soon as you pass within **7.5 km**, the mod announces docking request range.
   - Open `1` External Panel -> `E` twice to **Contacts** -> select the station -> **Request Docking**.
   - Once docking is granted, cut throttle to **0% (`X`)** to let the **Advanced Docking Computer** land automatically, or use `Left Alt + L` for live pad-alignment coordinates if landing manually.

---

## 6. Using the Galaxy Map & System Map

- Press `` ` `` for the **Galaxy Map** (`MapUIApp`) or `\` for the **System Map**.
- **Searching and Plotting Routes:**
  1. Move to the **Search** icon on the left bar and activate it (`searchField`). While typing, the `/` dashboard is automatically blocked so keystrokes go straight to the search box.
  2. Type a system name (such as `Sharur` or `Matet`), press `Enter`, then navigate down to the search result and choose **Plot Route** (hold/activate the route button on the right-hand bar).
- **Browsing Map Modes & Filters:**
  - Open **Map Mode** on the left bar to filter by **Pilots' Federation**, **Allegiance**, **Economy**, **Star Type**, **User Data**, etc. Every mode button reads its live label and active filter value.
  - Moving the 3D cursor across stars announces nearby system cards via `GalaxyMapLabelsApp`.
- Press `Escape` or `` ` `` to return to the cockpit.

---

## 7. Learning Missions Step by Step (Recommended Progression)

Inside any starter station, open **Starport Services** -> **Mission Board** and progress through these four mission types in order:

### Stage 1: Data Courier Missions (Best First Mission)
- Pick **Courier Job Available** missions between `Matet`, `Sharur`, and `Dromi`.
- They require **0 cargo space** and zero combat. Accept 1–3 missions heading to the same station, jump there, dock, open **Mission Board** -> **Completed Missions**, and turn them in for credits.

### Stage 2: Source & Return / Commodity Missions
- Example: missions asking you to buy and deliver a commodity such as `Basic Medicines`.
- Open **Commodities Market**, locate the item (or check which neighboring station exports it), buy the required tons, verify your hold in `4` Internal Panel -> **Inventory** -> **Cargo**, fly back, and deliver through the Mission Board.

### Stage 3: Salvage & Cargo Scoop Missions (e.g., `Encrypted Data Storage`)
This is a great way to practice normal-space maneuvering and 3D radar audio:
1. Accept 1–3 legal **Encrypted Data Storage Salvage Operation** missions (usually in a neighboring starter system such as `Sharur`).
2. Jump to the target system. Open `1` External Panel -> **Navigation** and look for a blue **Mission Signal Source** (or drop at the **Nav Beacon**, target the physical Nav Beacon in Contacts, and point at it for a few seconds to reveal the signal sources).
3. Supercruise to the **Mission Signal Source** using the 7-second rule and drop with `Ctrl+J` when `SAFE DISENGAGE READY` sounds.
4. Once in normal space, open `1` External Panel -> **Contacts**. Select the **`Canister (Encrypted Data Storage)`** (ignore unrelated floating canisters such as `Grain` unless you want them—mission items are clearly marked legal when collected).
5. Deploy the **Cargo Scoop** (`Shift+;`) and keep your speed low (`Shift+1` 25% throttle, **under 40 m/s** so you do not destroy the canister on impact).
6. Use the **live 3D radar/scoop audio beacon** (`Left Alt + C`):
   - Even when the canister is behind you or outside the scoop's front cone, the mod automatically switches to the live 3D radar target bracket so the beacon smoothly tracks the canister in full 360°.
   - As the canister enters the front scoop cone, follow the fine alignment cues and distance callouts (`100m`, `50m`, `25m`) straight into the scoop.
7. When you hear **`Encrypted Data Storage` collected, mission cargo** and **`Mission Redirected`** (back to `Matet / Coelho Station`), retract the Cargo Scoop (`Shift+;`).
8. You can double-check your hold in `4` Internal Panel -> **Inventory** -> **Cargo** (each row reads item name, tons, average price, row number, and `Mission` tag—identical mission items are numbered `1st`, `2nd`, `3rd`). Return to the station and turn in all completed missions.

### Stage 4: Planetary Surface Ports (e.g., `Dromi 3 a / Aitkins Hub`)
1. Lock the surface settlement from Navigation and approach in Supercruise.
2. Enter **Orbital Cruise** while keeping your pitch between **32° and 48° below the horizon** using `Left Alt + P` (attitude/altitude/gravity) and `Left Alt + A` (horizon audio beacon).
3. Follow the **Glide** callouts down to normal space, approach within 7.5 km, request docking in `1` Contacts, and let the Docking Computer land you on the surface pad.

---

## 8. Emergencies, Recovery & Safe Habits

- **`PROX` & Obstacle Recovery:** If you hear `PROX` or speed drops to `0` while throttle is up, stop forward throttle (`X`), reverse briefly, pitch or roll away from the structure using the obstacle avoidance callout, then resume forward thrust.
- **Interdiction:** If an NPC interdicts you in Supercruise, either follow the automatic 3D escape-vector beacon or immediately throttle to **0% (`X`)** to submit (giving a much shorter FSD cooldown), put pips to Systems/Engines, boost away, and jump (`Ctrl+J`) as soon as the mod announces cooldown clear.
- **Combat & Survival Status:** Press `Left Alt + T` for active combat/target/hardpoint/heat/oxygen status and `Left Alt + B` for nearby 3D radar contacts. When engaged in normal-space ship combat, the pure-audio manual crosshair automatically guides your aim with two-note stereo elevation pulses and a solid 1 kHz firing-cone lock tone.
- **Ship Destruction (Redeploy Screen):** If your ship is destroyed, the mod reads the full `DeathInsuranceMenu2App` screen—review your rebuy cost and select **Redeploy** to respawn at the last station with your insured ship.
- **Exiting Cleanly:** Press `Escape` -> **Exit to Main Menu** (or **Exit to Desktop**). Closing the accessibility launcher (`Alt+F4`) always leaves the game running safely.
