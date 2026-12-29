# Changelog

All notable changes to Pulsefire Saga Pro Control. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions are MAJOR.MINOR: the MINOR
goes up with each release, the MAJOR with a big change. Releases before 2.0 were numbered
1.0.0 to 1.4.1 and are now 1.0 to 1.5 (1.4.1 is 1.5).

## [Unreleased]

## [2.3] - 2026-12-29

### Added
- **Days without readings on the battery chart**:
  - A day or more with the PC off is hatched and named ("PC off · 3 d 11 h"), with the line cut there. It was drawn as a slow charge when the mouse was found charged afterwards.
  - "Mouse off" when the PC was on but the mouse didn't answer.
  - Point at it to see from when to when.
- **Tags in the last charges**: "Charged" in blue for a charge the app saw, "PC off" (or "Mouse off") in gray with a dashed border for one made meanwhile.

### Changed
- **Double-click filter**: the count of blocked clicks is kept across restarts, with when it started counting and the last one ("Double clicks blocked since 11 Dec: 4 · last today 14:32"), and each blocked click is written in the diagnostics log. It started from 0 at every start before, and was saved only when the app was closed normally.
- **Battery forecast**: the day the battery should be empty (or full) is in the calendar under the chart, in the forecast's color, and under the time left ("Empty Sun 13"), instead of on a tag over the chart.
- **README banner**: replaced with a high-contrast Bento layout highlighting the mouse, memory footprint, DPI scale, polling rate, lighting, and battery telemetry.

### Fixed
- **Battery chart**:
  - A charge of a few hours is blue all the way up (the first part of the rise was green on the 30-day and longer views).
  - A charge just begun shows at once, and the forecast starts where the line ends (the line could stop at 9 % with the forecast starting at 33 %).
- **Time to full** counts the slow last percents (99 to 100 % alone takes over an hour): from 33 % it said 2 h for a charge of 4 h 30.
- **A false "0 %"** that the mouse can give right after the cable is plugged in is ignored and asked again: it sent a low battery notification and cut the charge in two. One already in the history is dropped.
- **Last full** shows how long the charge that filled the battery took, not the latest charge.
- **Battery health**:
  - "A full battery lasts" is worked out from how much of each charge was used. It was the average of all charges, however short: a top-up of 1 % brought it down.
  - No amber warning about a rising drain in the first 8 weeks: it says "Too early to tell wear" and how many weeks there are.
  - The last line of text is no longer cut off at the bottom.
- **A charge made with the PC off** is in the last charges, counts in the charge cycles, and is the one **Last full** talks about. It was missing.
- **A charge that ends with the PC off** says "full by 14:19" instead of a duration that counted all the time the PC was off.

## [2.2] - 2026-12-10

### Changed
- **Battery chart**:
  - **New forecast**: the line fades out towards the day the battery should be empty (or full), marked by a dotted line and named on a tag ("Empty Sun 13").
  - Under 20 % is a red dashed line instead of a red band; the area turns red only where the level was under 20 %.
  - The time before the history starts is hatched, so it doesn't look like an empty battery.
- The sidebar's pages no longer show a hint when pointed at.

### Fixed
- **Battery chart**:
  - The line between two months no longer touches the day numbers.
  - The hours on battery before a charge no longer show as charging.
- **Battery and Settings pages** update at once when the window is restored from minimized (they could lag up to 30 seconds behind the sidebar).

## [2.1] - 2026-12-09

### Added
- **Unsaved changes**: when Performance or Lighting has changes the mouse doesn't have yet, the status bar says so, a **Reset** button puts back what the mouse has, and the page's tab gets an amber dot.
- **Tray panel status**: after a change, its last line says *Saving...*, then *Saved to the mouse* or what went wrong. While the mouse can't be reached, its controls are dimmed.
- **Click a marker on the DPI scale** to make that stage active (dragging still changes its DPI).
- **Color picker**: the swatch shows the color before next to the new one; click the one before to go back to it. The hex field turns red while what you type can't be a color.
- **Battery**: point at the Health line to read each week's drain; its color says where it is going (green down, blue level, amber up). Charges shows every charge, three at a time (wheel or ‹ ›).
- **Sidebar**: click the Battery or DPI tile to open its page; point at a page to see its shortcut (Ctrl+1 to Ctrl+4).
- **DPI indicator preview**: switching "Show DPI on screen" on shows it at once for a moment.
- **A typed DPI that had to change says so** (825 → 850): a short amber outline and a note with the range, 200 to 26,000 in steps of 50.
- **Keyboard**: Tab reaches the effect tiles and the preset list; arrows pick, F2 renames, Delete deletes. Switches also turn with Enter.
- A scrollbar on the preset list when it is longer than the box.

### Changed
- **Deleting a preset** asks in its row instead of a Windows dialog.
- **Easier to read**: dim texts are brighter (at least 4.5:1), the keyboard focus ring is the same on every control, and a dark LED color (like pure blue) is drawn lighter where it marks the active stage.
- **Settings**: an icon for each option; "Notify when fully charged" is a row of its own; an (i) marks titles that explain themselves when pointed at. The on-screen DPI switch is called "Show DPI on screen" everywhere, and is no longer repeated on the Performance page.
- **Two or more monitors**: tooltips, menus and the window open on the right monitor.
- **DPI indicator**: wider, so 26,000 DPI and five stages fit.
- **Windows animations off**: switches and the DPI indicator no longer animate.
- **One icon family**: Lighting's pencil, cross and plus and the status icons match the rest of the app.
- **Two colors**: one click on color 1 or 2 opens its picker.
- A typed DPI half way between two steps goes up (825 → 850).

### Fixed
- The color picker's ring was cut off in the corners for pure colors.
- Choosing the first or last option of a row of choices made the frame's edge disappear for a moment.

## [2.0] - 2026-12-09

### Added
- **Level chart**: a smooth line of the battery level (blue while charging, red band under 20 %) with a day calendar under it. Point at it to read the day, time and level.
- **Forecast**: the line goes on, dashed, to the day it should be empty (or full while charging).
- **Longer history**: views of 7, 14, 30 or 90 days, or a whole year shown as 4 rows of 3 months. Click a row to open those months.
- **Drain for each lights setting**: under Average drain, a row with the %/day for lights off, dim and on. A row shows "learning" until it has enough data (10 % used over a day).
- **Health and Charges**: a card under the chart with the charge cycles, how long a charge lasts, and the last three charges.

### Changed
- **Version numbers have two parts** (2.0, 2.1...). Older releases are renumbered 1.0 to 1.5.
- **Battery page layout**: read-outs on the left, a larger chart on the right.
- **Time left follows your lights**: each reading stores the lights and polling rate, and the estimate counts time with your current settings, and recent days, the most. Readings from before this update count as unknown settings.
- **Battery history is kept for five years** instead of 60 days (about 200 KB a year).
- **Battery notifications are in Settings** (still in the tray menu too).
- **Settings, shorter**: descriptions now show when you point at a setting's name.
- **New fonts**: Inter and JetBrains Mono, bundled and loaded for the app only (Segoe UI and Consolas if they fail to load).
- **Lighting**: effects with their own colors (Spectrum, Confetti, Sunrise) show them dimmed under a lock, as they cannot be edited.

### Fixed
- **Lighting**: the speed slider's knob was cut off.
- **Settings**: with the double-click filter on, the last row was pushed off the page.

## [1.5] - 2026-12-03

### Changed
- **Tray panel**: the bar under the DPI stages is gone; the stages above it already show which one is active and its DPI. Only the stages switched on are shown, sharing the panel's width: a stage that is off could be clicked there and was switched on behind your back. Switch stages on or off in the window.
- **DPI scale**: when the stage changes, the lit part of the ticks now runs from the last stage to the new one (growing to a higher one, shrinking back to a lower one) instead of starting again from the left each time.
- **Battery arrow** in the sidebar: it fades in and out instead of bobbing, which looked jerky. The stage LEDs breathe in finer steps, and the page icons move in more frames when you point at them.

### Fixed
- **Smoother motion**: animations stuttered because Windows let each frame come anywhere from 6 to 33 ms late; frames now come every 16 ms (60 fps), all animations step together, and an animation no longer loses its first frames to the redraw of the change that started it. A finer system timer is used only while something moves.
- **The large DPI**: its digits could end up unevenly spaced after a change (a gap in "3, 200", "1,600" cut off at the end) because the digits that stayed did not move to their new place. Every digit now has a cell of the same width, and picking another stage while the number rolls carries on from where it is instead of jumping. The text next to it now slides over when the number gets wider too, not only when it gets narrower.
- The low-battery notification came again each time the app was restarted (or Windows started it) during the same discharge. The app now reads its battery history at start: if the battery already reached your level since the last charge, the notification was shown then and stays quiet.
- Picking DPI stages quickly in the tray panel could lag and end with "DPI save failed: No ACK for command 32 01": each click saved the whole table to the mouse's memory, one after the other, and the busy mouse stopped answering. Now quick clicks collapse into one save of the last choice, and a write the mouse misses is sent again (up to 3 times).

## [1.4] - 2026-12-02

### Added
- **Motion**: the large DPI rolls to its new value like an odometer, digit by digit; the DPI scale's ticks light up in a wave up to the active stage when it changes (and stay brighter near it); the polling rate's selection slides over with a small spring; **Save to mouse** turns into **✓ Saved** for a moment once the mouse has it (**Apply now** into **✓ Applied**); the active stage's LED breathes softly and the battery arrow in the sidebar bobs. Everything is short, plays only when something changes or the window is shown, and stops while the app waits in the tray. Animations follow Windows' *Animation effects* setting: off there, off here.
- **Stage menu**: right-click a stage (or press `Shift+F10` / the Menu key on it) for *Make active* (`Enter`), *Change color…* (`C`), *Copy DPI* (`Ctrl+C`) and *Turn this stage off/on* (`Del`). The shortcuts work on a stage that has the keyboard focus (`Tab` to it).

### Changed
- **New app icon**: a red heartbeat running through a white mouse outline, on the app's near-black tile (Start menu, taskbar, title bar and shortcuts). The 16 and 20 px versions are drawn on whole pixels with a single beat, so they stay sharp. The tray icon is unchanged.
- **New icons**: one family of line icons, drawn with the same stroke and round ends: a gauge, a bulb, a battery and sliders for the pages (the selected one gets a small red dot), plus icons for the battery and DPI read-outs, the connection (radio waves or a plug), on-screen DPI, the polling rate, **Apply now** and **Save to mouse**. The page icons and **Refresh** move when you point at them: the sliders slide, the bulb lights up, the battery fills, the refresh arrow turns once.
- **Words instead of capitals**: labels and buttons are in Segoe UI and in sentence case ("Save to mouse", "Polling rate", "Stage 2 of 5", "~3.4 d left", "1 report every 1 ms"); Consolas stays for numbers and shortcuts. **Apply live** is now **Apply now**, and **Refresh** has its name next to its icon.

## [1.3] - 2026-12-01

### Added
- **Double-click filter** for a worn switch that sometimes clicks twice when pressed once: a second press less than 20 ms after the release, faster than any finger, is dropped. Off by default; switch it on on the Settings page, in the tray panel or in the tray menu. Works for every mouse on the PC; the Settings page and the tray panel count the double clicks it blocked.
- **Battery page**: the level now, time left (or to full), average drain per day and the last full charge; a chart of the level over the last 7, 14 or 30 days (charging shown in blue); the last charges, how long each took and how long it lasted; and the battery notifications.
- **Tray panel**: a click on the tray icon opens a small panel with the battery and time left, the DPI stages, the polling rate and switches for the double-click filter, on-screen DPI, the lights and *Start with Windows*. A double click still opens the window, right-click the menu.
- **DPI scale**: all the stages are markers on one scale (200–26,000) in their LED colors; drag them, or use the arrow and Page keys. Quick-set buttons (400, 800, 1600, 3200) for the active stage.
- `Ctrl+1` to `Ctrl+4` switch the pages.

### Changed
- **New look and layout**: a darker, flatter "telemetry" style with monospaced labels and colored LEDs for the stages. The window now has a sidebar (mouse, connection, battery with ▼ on battery or ▲ while charging and the time left or to full, DPI and stage, pages) and four pages: **Performance** (DPI and polling rate), **Lighting**, **Battery** and **Settings**.
- The battery alerts moved to the Battery page; *Start with Windows*, on-screen DPI, the double-click filter and the diagnostics log to the Settings page.

## [1.2] - 2026-11-29

### Added
- **Battery estimates** in the window, the tray tooltip and the tray menu: time left ("~3 days left") and, while charging, time to full ("Full in ~25 min"). They are learned from your own use (time asleep included) and get more precise over time; until there is enough data, time left shows HyperX's rating (up to 90 h at 1000 Hz, 30 h at 4000 Hz). No extra requests to the mouse.
- **On-screen DPI**: the new DPI, stage and LED color show for a moment at the bottom of the screen when you press the DPI button on the mouse or pick a stage in the tray menu. It never takes the focus from a game and clicks go through it. **Show on screen** at the top of the DPI stages (or in the tray menu) switches it off.
- **Battery notifications**: a Windows notification when the battery drops to 5, 10 or 15 % (10 % by default, or off) and when the mouse is fully charged (can be switched off). Chosen with the new **Alert at 10%** button under the battery or in the tray menu (**Battery alerts**); the low-battery one comes once per discharge.
- **Diagnostics log** (tray menu > **Open log**): starts and exits, connection changes, errors talking to the mouse, crashes of background threads and what the app did to recover, in `%APPDATA%\PulsefireSagaProControl\diagnostics.log` (kept on your PC, 512 KB at most). It replaces `error.log`.
- **Self-repairs**, each written to the log: a window smaller than its content gets its size back, a read of the mouse stuck for a minute is restarted, the regular battery read stays scheduled whatever happens, and a battery reading that could not be saved is saved with the next one. Errors in the tray icon no longer go unnoticed.
- A **Pulsefire Saga Pro Control** shortcut with the app icon, next to `PulsefireSagaPro.pyw` and in the Start menu, created on launch (Windows always shows a `.pyw` file with the Python icon).

### Changed
- **New tray icon**: a mouse seen from above that fills up with its charge, the charged part solid and the rest faint (red when low, blue while charging, grey when asleep). It replaces the percentage digits; the exact percentage is in the tooltip and at the top of the tray menu.
- Lighting colors: the rainbow **+** button is gone; the color box (color, hex code and pencil) opens the color picker.
- The code moved into a `saga_pro` folder (`device/` for the mouse, `ui/` for the look); the main folder keeps only the launcher, the docs and the assets. *Start with Windows* is updated to the new location on the next launch.
- Shorter feature list in the README.

## [1.1] - 2026-11-28

### Added
- **New color picker**: a dark panel inside the app (shade square, hue bar, hex code, recent colors) replaces the white Windows dialog. On the Lighting page it opens from the color box (color, hex code and pencil) or from the rainbow **+** button; it is also used for the DPI stage colors. Changes show on the preview and on the mouse while you drag; **Esc** puts the old color back, **Enter**, **Done** or a click outside keeps the new one.
- **Apply live** and **Save to mouse** look disabled when they would change nothing, on both pages, with a tooltip saying why. The app remembers what it last sent and saved, also after a restart.
- **Chip icon on Save to mouse**: saved settings stay in the mouse's own memory, with the app closed and after the mouse is switched off.
- The app listens to the 2.4 GHz dongle: the mouse shows as *Asleep* as soon as it falls asleep, and everything is read again the moment it wakes up, without extra requests to the mouse.
- Pressing the DPI button on the mouse updates the window.
- **Performance tests**, run on GitHub for every push and shown as a table in each run's summary: start-up time, memory, leaks, drawing speed, CPU in the tray and while minimized, threads, and how often the app talks to the mouse (battery).

### Changed
- The lighting animation and the live preview on the mouse pause while the window is minimized or hidden, so they use no CPU and send nothing to the mouse.
- The app's background threads only wake up when there is work, never on a timer.

### Fixed
- "No reply for command 50 02" in the status bar: when the wireless link drops for a moment, the app now asks again quietly and, if the mouse still does not answer, shows it as asleep instead of an error.
- Colors picked with the new picker no longer pile up in memory (the image cache has a limit).

## [1.0] - 2026-11-28

First numbered release.

### Added
- **DPI control**: up to 5 stages (200–26,000 DPI in steps of 50) with LED colors and quick presets; sliders, mouse wheel and arrow keys.
- **Polling rate**: 125 / 250 / 500 / 1000 / 2000 / 4000 Hz.
- **Apply live or save to the mouse's onboard memory**, so settings stay without the app running.
- **Scroll-wheel lighting** (header switch *Performance / Lighting*): lights on/off, brightness and 7 effects (Solid, Breathing, Alternating, Wave, Spectrum, Confetti, Sunrise) with color pickers, a gradient editor and speed; named presets; animated preview that also plays live on the mouse while editing; *Apply live* and *Save to mouse*.
- **System tray battery percentage** that follows the Windows light/dark theme, with a tooltip (battery, charging, DPI, polling rate, connection) and a quick menu to switch DPI stage or polling rate.
- **"Crimson Core" dark interface**: two-column dashboard that fits on one screen, mouse picture in the header, sharp at 100–300 % display scaling, own taskbar icon.
- Automatic refresh when the cable or the 2.4 GHz dongle is plugged in or out.
- Start minimized with Windows.
- Version number in the window (bottom right) and `--version` on the command line.
- Unexpected errors are logged to `%APPDATA%\PulsefireSagaProControl\error.log` and shown in the status bar instead of closing the app.
- Automated tests (protocol, lighting effects, graphics, the windows driven against a fake mouse) running on GitHub Actions for every push.

[Unreleased]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v2.3...HEAD
[2.3]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v2.2...v2.3
[2.2]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v2.1...v2.2
[2.1]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v2.0...v2.1
[2.0]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v1.5...v2.0
[1.5]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v1.4...v1.5
[1.4]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v1.3...v1.4
[1.3]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v1.2...v1.3
[1.2]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v1.1...v1.2
[1.1]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v1.0...v1.1
[1.0]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/releases/tag/v1.0
