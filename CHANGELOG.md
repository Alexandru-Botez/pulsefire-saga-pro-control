# Changelog

All notable changes to Pulsefire Saga Pro Control. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions are MAJOR.MINOR: the MINOR
goes up with each release, the MAJOR with a big change. Releases before 2.0 were numbered
1.0.0 to 1.4.1 and are now 1.0 to 1.5 (1.4.1 is 1.5).

## [Unreleased]

## [2.0] - 2026-12-09

### Added
- **Battery page, drain for each lights setting**: under the Average drain value, a row each for lights off, dim and on with a bar (on a fixed 0–30 %/day scale, so one setting known does not fill it) and the %/day, the setting you have now in green. A setting shows its number once it has 10 % used over a day at least (less is mostly chance, say a night asleep): before that "learning", and "not yet" for one you have not used. The tooltip also says how long a charge lasts with each.
- **Battery page, a new level chart**: a smooth line of the level (drawn anti-aliased by the app itself) with the area under it, blue while the mouse is plugged in, over a red band under 20 %, with the levels (100, 50, 20 %) written on the side. Point at it to read the day, time and level there. Under it a calendar: each day's number (every few days on the longer views), today in white, the month when it changes.
- **Battery page, forecast**: past "now" the line goes on, dashed, down to empty (up to full while charging) on the same time scale as the past, with a dot where it gets there and the day or time next to it. When that is further than the chart shows, the line leaves it with "Empty Fri 12 →"; over 90 days, where a few days would be too thin to see, the forecast is zoomed in.
- **Battery page, longer history**: the chart shows 7, 14, 30 or 90 days or a whole year; over the longer views a lighter band shows how far the level went up and down in each day.
- **Battery page, the year folded**: a year on one line would be a day a pixel, every charge a spike. Instead the last 12 months are 4 rows of 3 months (this one last, with the forecast in the rest of it), each row the same line, area and red band on its own scale, each month named over it. Point at a row to read a day; click it to open those 3 months like the 90 days ("← Year", or "1 year" again, goes back).
- **Battery page, Health and last charges**: a card under the chart with a switch (it opens on *Charges*) between *Health* (the charge cycles so far, how long a charge lasts on average, and a line of the drain with the settings you have now, week by week until there are a few months of it, then month by month: rising with the same use means the battery holds less) and *Charges* (the last three: when, from what level, how long they took and lasted).

### Changed
- **Version numbers have two parts** (2.0, 2.1...) instead of three; the releases before are renumbered 1.0 to 1.5.
- **Battery page, new layout**: the read-outs (now, time left, average drain, last full) are in a column on the left, the chart is larger on the right, with the Health / Charges card under it.
- **Battery notifications moved to the Settings page** (they are still in the tray icon's menu): *Low battery notifications* (off, 5, 10, 15 %) and *Also when fully charged*.
- **Settings, shorter**: no line of text under *Start with Windows* and the battery notifications; the double-click filter and the diagnostics log explain themselves when you point at their names. The version is under the card. Room is left for more settings.
- **New fonts**: Inter for words (Inter Display for the big numbers and titles) and JetBrains Mono for numbers that line up, instead of Segoe UI and Consolas. They come with the app (SIL Open Font License, in `saga_pro/fonts`) and are loaded for the app only: nothing is installed in Windows. If they cannot be loaded the app uses Segoe UI and Consolas as before.
- **Battery time left follows your lights**: each battery reading is now stored with the lights (off, dim, on) and polling rate of that moment, and the time left and the average drain count the time spent with the settings you have now 20 times more than the rest, and recent days more than old ones (a week-old day half as much). Switching the lights off (or on) now shows in the estimate within a percent or two instead of up to two weeks later. History recorded before this counts as unknown settings. The Battery page says which settings the drain is for.
- **Battery history is kept for five years** instead of 60 days (one line per percent: about 200 KB a year), so the estimate for settings you use rarely has data to go on, and the years to come can be shown.
- **Lighting, effects with their own colors** (Spectrum, Confetti, Sunrise): instead of a bright color bar that looked editable, the Colors area shows the effect's colors dimmed, under a lock and *Built in*.

### Fixed
- **Lighting**: the speed slider's knob was cut off at the bottom of the panel.
- **Settings**: with the double-click filter on, its count pushed the last row (the version) out of the page.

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

[Unreleased]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v2.0...HEAD
[2.0]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v1.5...v2.0
[1.5]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v1.4...v1.5
[1.4]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v1.3...v1.4
[1.3]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v1.2...v1.3
[1.2]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v1.1...v1.2
[1.1]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v1.0...v1.1
[1.0]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/releases/tag/v1.0
