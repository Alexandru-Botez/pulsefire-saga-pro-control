![Pulsefire Saga Pro Control](.github/banner.png)

# Pulsefire Saga Pro Control

[![Tests](https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/actions/workflows/tests.yml/badge.svg)](https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/actions/workflows/tests.yml)
[![Latest release](https://img.shields.io/github/v/release/Alexandru-Botez/pulsefire-saga-pro-control)](https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/releases/latest)

A lightweight Windows replacement for HyperX NGENUITY, made for the **HyperX Pulsefire Saga Pro** (wired and 2.4 GHz). No dependencies beyond Python.

## Features
- **DPI**: up to 5 stages (200–26,000 in steps of 50), each with its own LED color, set on a scale or typed.
- **Polling rate**: 125 to 4000 Hz.
- **Lighting**: 7 effects, brightness, speed and presets, previewed live on the mouse; a color picker with hex codes and recent colors.
- **Save to mouse**: settings stay in the mouse's memory, even with the app closed. Changes not saved yet are shown, and **Reset** puts back what the mouse has.
- **Battery**:
  - Tray icon that fills with the charge; time left and time to full.
  - Level chart from 7 days to a year, with a forecast to empty (or full). Point at it to read a time; in the year view, click a row to open its months.
  - How much each lights setting uses.
  - Health: charge cycles and the drain week by week and month by month.
  - Every recorded charge.
  - Notifications when low or full (Settings page and tray menu).
- **Tray panel**: DPI stage, polling rate and lights in one click, with a line that says when they are saved.
- **On-screen DPI** when you press the mouse's DPI button, on the monitor the pointer is on.
- **Double-click filter** for a worn switch.
- **Keyboard**: the pages' controls work from the keyboard (Tab, arrows, Enter, shortcuts).
- **Follows Windows**: works on two or more monitors and turns its animations off when Windows' animation effects are off.
- **Light**: about 55 MB of memory, no CPU while in the tray.

## Install
Requires Windows 10/11 and [Python 3.12+](https://www.python.org/downloads/windows/) from python.org.

1. Download `PulsefireSagaProControl-<version>.zip` from the [latest release](https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/releases/latest) and extract it.
2. Double-click **`PulsefireSagaPro.pyw`**. It adds a shortcut with the app icon to the Start menu: use that from then on.

Closing the window keeps the app in the tray; right-click the tray icon > **Exit** to quit. **Start with Windows** and the battery notifications are on the Settings page.

## Use
- **Pages**: Performance, Lighting, Battery, Settings (`Ctrl+1`–`Ctrl+4`). The Battery and DPI tiles in the sidebar open their pages too.
- **DPI**: drag a stage's marker on the scale or type the value; click a marker to make that stage active. Right-click a stage for its menu (make active, color, copy DPI, on/off).
- **Apply now** tries the changes; **Save to mouse** stores them on the mouse.
- **Tray icon**: click for a quick panel, double-click for the window, right-click for the menu.

**Battery time** is learned from your own use (time asleep counts too), with the time spent with your current lights and polling rate counting the most, so switching the lights off shows up at once. Until there is enough data it shows HyperX's rating. The history is kept for five years (about 200 KB a year). The low-battery notification (5, 10 or 15 %, or off) comes once per discharge.

**Double-click filter**: drops a press that comes less than 20 ms after a release, too fast for a finger. It hides a worn switch but doesn't fix it: if the mouse is under warranty, ask for a replacement.

**Problems?** Settings > **Open log** opens `%APPDATA%\PulsefireSagaProControl\diagnostics.log`. It stays on your PC; attach it to an issue.

## Development
```
python -m unittest discover -s tests -t .
```
No mouse needed. GitHub Actions runs the tests on every push.

**Release**: bump `saga_pro/version.py`, move the *Unreleased* notes in `CHANGELOG.md` to a dated section, commit, then `git tag vx.y` and `git push origin main vx.y` (versions are MAJOR.MINOR). The Release workflow checks, tests and publishes.

