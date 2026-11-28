# Pulsefire Saga Pro Control

A lightweight, zero-dependency Windows replacement for HyperX NGENUITY built for the **HyperX Pulsefire Saga Pro** (`VID 0x03F0`, wired `0x04BF` & 2.4 GHz wireless `0x06BF`).

## Features
- **Live Windows System Tray Battery Icon**: Color-coded percentage badge (green/amber/red, cyan when charging) with hover tooltip showing battery %, charging status, voltage, active DPI, and polling rate.
- **DPI Control**: Up to 5 customizable stages (200–26,000 DPI in steps of 50) with indicator LED colors and quick presets.
- **Polling Rate Control**: 125 / 250 / 500 / 1000 / 2000 / 4000 Hz.
- **Onboard Memory Save**: Apply live or save directly to the mouse's onboard memory so settings persist even without the app running.
- **Quick Tray Menu**: Right-click the tray icon to switch DPI stage or polling rate without opening the window.
- **Zero third-party native DLLs**: Uses only signed Python 3.12 stdlib + Windows built-in `hid.dll`, `setupapi.dll`, `user32.dll`, `gdi32.dll`, and `shell32.dll`.

## How to Run
Double-click **`PulsefireSagaPro.pyw`** (opens the settings window and adds the battery icon to your system tray).

Closing the settings window (`X`) keeps the battery icon running in the system tray. Right-click the tray icon and choose **Exit** to close completely.

To start minimized in the tray when Windows boots, check **Start minimized with Windows** at the bottom of the window (or right-click the tray icon -> **Start with Windows**).
