# Pulsefire Saga Pro Control

[![Tests](https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/actions/workflows/tests.yml/badge.svg)](https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/actions/workflows/tests.yml)
[![Latest release](https://img.shields.io/github/v/release/Alexandru-Botez/pulsefire-saga-pro-control)](https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/releases/latest)

A lightweight, zero-dependency Windows replacement for HyperX NGENUITY built for the **HyperX Pulsefire Saga Pro** (`VID 0x03F0`, wired `0x04BF` & 2.4 GHz wireless `0x06BF`).

## Features
- **One window, four pages** in a sidebar: Performance, Lighting, Battery and Settings, with the battery, the DPI and the connection always in view.
- **DPI**: up to 5 stages (200–26,000), each with its own LED color, set by dragging markers on one DPI scale or by typing.
- **Polling rate**: 125 to 4000 Hz.
- **Lighting**: 7 scroll-wheel effects, brightness and presets, previewed live on the mouse.
- **Save to mouse**: settings stay in the mouse's own memory, even with the app closed.
- **Tray battery icon**: a small mouse that fills up with its charge (red when low, blue while charging), the exact % in its tooltip. Click it for a quick panel (battery, DPI stage, polling rate, lights), right-click for the menu.
- **Battery page**: time left and time to full charge, learned from how you use the mouse, with the level of the last 7 to 30 days and your last charges.
- **On-screen DPI**: the new DPI pops up for a moment when you press the DPI button on the mouse.
- **Battery notifications**: when the battery drops to 5, 10 or 15 % (your choice, or off) and when it is fully charged.
- **Double-click filter**: hides the extra clicks of a worn switch that sometimes clicks twice.
- **Sleep-aware**: shows when the mouse sleeps, without waking it or draining its battery.
- **Lightweight**: nothing to install but Python, about 55 MB of memory, no CPU while in the tray.

## How to Run
Requires Windows 10/11 and [Python 3.12 or newer](https://www.python.org/downloads/windows/) (the python.org installer, which includes Tk). Nothing else to install.

1. Download `PulsefireSagaProControl-<version>.zip` from the [latest release](https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/releases/latest) and extract it (or clone this repository).
2. Double-click **`PulsefireSagaPro.pyw`** (opens the settings window and adds the battery icon to your system tray).

The first launch adds a **Pulsefire Saga Pro Control** shortcut with the app icon next to `PulsefireSagaPro.pyw` and in the Start menu (the `.pyw` file itself always shows the Python icon). Use the shortcut from then on; copy it to the desktop if you like.

The version is shown at the bottom left of the window; what changed in each version is in [CHANGELOG.md](CHANGELOG.md).

Closing the settings window (`X`) keeps the battery icon running in the system tray. Right-click the tray icon and choose **Exit** to close completely.

To start minimized in the tray when Windows boots, switch on **Start with Windows** on the Settings page (or in the tray panel, or right-click the tray icon -> **Start with Windows**).

### The window
The sidebar on the left shows the mouse, its connection, the battery (▼ on battery, ▲ while charging, with the time left or to full) and the current DPI and stage, and switches between the pages (also with `Ctrl+1` to `Ctrl+4`):
- **Performance**: the DPI stages and the polling rate. Drag a stage's marker along the DPI scale (or click it and use the arrow keys: `←` `→` 50 DPI, `PgUp` `PgDn` 500), or type the value in its box; click a stage to make it the active one, and its switch turns it on or off. Right-click a stage (or `Shift+F10` on it) for its menu: make it active (`Enter`), change its color (`C`), copy its DPI (`Ctrl+C`), turn it off or on (`Del`). **Apply now** tries the changes, **Save to mouse** keeps them in the mouse's memory.
- **Lighting**: effects, colors, brightness and presets, previewed live on the mouse.
- **Battery**: the level now, time left (or to full while charging), average drain per day, the last full charge, a chart of the level over 7, 14 or 30 days, the last charges, and the battery notifications.
- **Settings**: start with Windows, on-screen DPI, the double-click filter and the diagnostics log.

### Tray panel
Click the tray icon for a small panel above it: battery and time left, the DPI stages, the polling rate and switches for the double-click filter, on-screen DPI, the lights and *Start with Windows*. A DPI stage or polling rate picked there is saved to the mouse right away, like from the tray menu. The arrow at the top right (or a double click on the tray icon) opens the window; `Esc` or a click elsewhere closes the panel.

### Battery estimates
The Battery page, the tray panel and the tray tooltip show how long the battery lasts and, while charging, when it will be full. The mouse only reports its percentage, so the app learns from the history of readings (kept in `%APPDATA%\PulsefireSagaProControl\battery_history.json`):
- **Time left** is the average speed the battery went down over the last two weeks, on the clock: time asleep counts too, so "~3 days" means three days of your normal use. Until there is enough data (a few percent) it shows HyperX's rating, marked *(rated)*: up to 90 h at 1000 Hz, 30 h at 4000 Hz.
- **Time to full** follows the speed of the charge going on now, slower above 80 % like every lithium battery, and gets more precise with each full charge.

### Battery notifications
A Windows notification tells you when the battery drops to the level you chose, and when the mouse is fully charged. Choose under **Low battery alert** on the Battery page (or right-click the tray icon -> **Battery alerts**): 5, 10 or 15 %, or no low-battery alert, and switch the fully-charged one on or off. The low-battery one comes once per discharge: again only after a charge, or after the battery went back up a few percent. The choice is kept in `%APPDATA%\PulsefireSagaProControl\settings.json`. Notifications follow Windows' own settings, so *Do not disturb* silences them too.

### Double-click filter
If the mouse sometimes clicks twice when you press once, its switch is wearing out: the contact closes twice within a fraction of a millisecond. Switch on **Double-click filter** on the Settings page or in the tray panel (or right-click the tray icon -> **Double-click filter**). A press that comes less than 20 ms after the same button was released, faster than any finger, is then dropped. It works for every mouse on the PC and runs in a small helper process of its own while it is on, using a little CPU only while the mouse moves. The Settings page and the tray panel show how many double clicks it blocked.

The filter hides the problem but does not fix the switch, which usually gets worse: if the mouse is under warranty, ask for a replacement.

### If something goes wrong
Click **Open log** on the Settings page (or right-click the tray icon -> **Open log**). The diagnostics log (`%APPDATA%\PulsefireSagaProControl\diagnostics.log`) records starts and exits, connection changes, errors talking to the mouse, crashes of background threads and what the app did to recover. It stays on your PC: nothing is sent anywhere. Attach it to an issue if you report a bug.

Some problems are also fixed on the spot, and written to the log: a window that comes up smaller than its content gets its size back, a stuck read of the mouse is restarted, and a battery reading that could not be saved is saved with the next one.

### Animations
The large DPI rolls to a new value, the DPI scale lights up to the active stage, the polling rate's selection slides, **Save to mouse** shows **✓ Saved** once done, and the active stage's LED breathes. They are short, run only while the window is shown, and follow Windows' *Animation effects* setting (Settings > Accessibility > Visual effects): switched off there, the app jumps straight to the end.

## Project Layout
| Path | Purpose |
| --- | --- |
| `PulsefireSagaPro.pyw` | Starts the app (double-click) |
| `saga_pro/app.py` | Settings window and app logic |
| `saga_pro/battery_alerts.py` | When to notify about a low or fully charged battery |
| `saga_pro/battery_estimate.py` | Battery time left and time to full, from the history of readings |
| `saga_pro/click_filter.py` | Double-click filter (a mouse hook in a small helper process) |
| `saga_pro/diagnostics.py` | Diagnostics log (tray menu > Open log) |
| `saga_pro/lighting.py` | Lighting effects, presets and their storage |
| `saga_pro/mouse_memory.py` | Remembers what was last sent to / saved on the mouse |
| `saga_pro/settings.py` | App preferences (battery notifications, on-screen DPI, double-click filter) |
| `saga_pro/shortcut.py` | Shortcuts with the app icon (app folder and Start menu) |
| `saga_pro/version.py` | App version number |
| `saga_pro/device/` | Talking to the mouse: Windows HID driver (`hid_win32.py`) and Saga Pro protocol (`protocol.py`) |
| `saga_pro/ui/` | The look: sidebar and the four pages, DPI scale, tray panel, widgets, theme, color picker, tray icon, on-screen DPI, line icons, animations (`motion.py`) and the pure-Python rasterizer (`gfx.py`) |
| `assets/` | App icon and the mouse pictures (one per display scale) |
| `tests/` | Unit and performance tests (no mouse needed) |
| `tools/` | Icon generator, release-notes check, live check against a connected mouse |
| `.github/workflows/` | GitHub Actions: tests on every push, release on every version tag |

## Design credits
The animations and the line icons take cues from examples collected in [ui-catalogue](https://github.com/Danil0v3s/ui-catalogue): the rolling counter (Noman), the ruler that lights up (Peter Piekarczyk, Drawsgood), the springy segmented control (xavier), the morphing button text (lochie), micro-animations (Ali Grids), animated line icons (rauno, Shiv) and the context menu with shortcuts (Sebastiano Guerriero). Everything here is redrawn from scratch for Tk.

## Development
Run the tests from the repository root (no mouse needed; a few windows flash up briefly):

```
python -m unittest discover -s tests -t .
```

GitHub Actions runs them on Windows with Python 3.12 and 3.13 for every push and pull request.
`tests/test_performance.py` measures start-up time, memory and leaks, drawing speed, CPU while idle
and how often the app talks to the mouse; each run's summary on GitHub shows the numbers as a table.

**Releasing a new version**
1. Set the new number in `saga_pro/version.py` ([semantic versioning](https://semver.org/): fixes bump the last number, new features the middle one).
2. In `CHANGELOG.md`, move the notes from *Unreleased* into a new `## [x.y.z] - YYYY-MM-DD` section and update the links at the bottom.
3. Commit, then tag and push: `git tag vx.y.z` and `git push origin main vx.y.z`.

The Release workflow checks that the tag, `saga_pro/version.py` and the changelog agree, runs the tests, and publishes the GitHub release with the notes and a `PulsefireSagaProControl-x.y.z.zip` of the app files.
