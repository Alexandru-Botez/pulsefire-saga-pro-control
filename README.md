# Pulsefire Saga Pro Control

A lightweight, zero-dependency Windows replacement for HyperX NGENUITY built for the **HyperX Pulsefire Saga Pro** (`VID 0x03F0`, wired `0x04BF` & 2.4 GHz wireless `0x06BF`).

## Features
- **"Crimson Core" dark interface**: a two-column dashboard that fits on one screen without scrolling (battery, polling rate and startup on the left; DPI stages and the apply buttons on the right), rounded cards, battery ring gauge, segmented polling-rate control, per-stage LED color, log-scale DPI sliders, dark Windows title bar. Everything is anti-aliased and scales with Windows display scaling (100–300 %).
- **App icon in the title bar and taskbar** (own taskbar identity, so it no longer shows the Python/Tk icon).
- **Live system tray battery percentage**: large pixel-crisp digits that fill the tray icon, styled like the Windows tray icons (white on a dark taskbar, black on a light one, switching automatically with the Windows theme; red when low, blue while charging, grey "zZ" when asleep, grey dash when disconnected). Rendered at the exact tray size for your scaling. Hover tooltip shows battery %, charging status, active DPI, polling rate and connection.
- **DPI Control**: Up to 5 customizable stages (200–26,000 DPI in steps of 50) with indicator LED colors and quick presets. Sliders, mouse wheel and arrow keys all work.
- **Polling Rate Control**: 125 / 250 / 500 / 1000 / 2000 / 4000 Hz.
- **Scroll-wheel lighting** (header switch **Performance / Lighting**): lights on/off, brightness, and 7 effects (Solid, Breathing, Alternating, Wave, Spectrum, Confetti, Sunrise) with color pickers, a gradient editor with draggable stops, and speed. Effects are kept as named presets (create, rename, delete) in `%APPDATA%\PulsefireSagaProControl\lighting.json`. An animated picture of the mouse previews the effect, and while the page is open the mouse shows it live. **Apply live** uploads the effect to the mouse, which then plays it on its own with the app closed; **Save to mouse** also keeps it after the mouse is switched off.
- **Onboard Memory Save**: Apply live or save directly to the mouse's onboard memory so settings persist even without the app running.
- **Quick Tray Menu**: Right-click the tray icon to switch DPI stage (with LED color dots) or polling rate without opening the window. The menu follows the Windows light/dark app theme.
- **Zero third-party native DLLs**: Uses only signed Python 3.12 stdlib + Windows built-in `hid.dll`, `setupapi.dll`, `user32.dll`, `gdi32.dll`, `shell32.dll`, `dwmapi.dll` and `uxtheme.dll`. All graphics (icons, rounded shapes) are drawn by a tiny pure-Python rasterizer (`gfx.py`).

## How to Run
Double-click **`PulsefireSagaPro.pyw`** (opens the settings window and adds the battery icon to your system tray).

Closing the settings window (`X`) keeps the battery icon running in the system tray. Right-click the tray icon and choose **Exit** to close completely.

To start minimized in the tray when Windows boots, switch on **Start minimized with Windows** at the bottom left of the window (or right-click the tray icon -> **Start with Windows**).

Want a desktop shortcut? Create a shortcut to `PulsefireSagaPro.pyw` and pick `assets/app.ico` as its icon (Properties -> Change Icon).

## Project Layout
| File | Purpose |
| --- | --- |
| `app.py` | Settings window and app logic |
| `lighting_page.py` | Lighting page: presets, effect editor, LED preview |
| `lighting.py` | Lighting effects, presets and their storage |
| `widgets.py` | Custom-drawn Tk widgets (cards, buttons, segmented control, switches, sliders, battery ring) |
| `theme.py` | Colors and battery thresholds shared by window, icon and tray |
| `icons.py` | App icon and tray battery badge artwork |
| `gfx.py` | Pure-Python anti-aliased rasterizer + PNG/ICO encoders |
| `tray_icon.py` | Native notification-area icon and menu |
| `hid_win32.py`, `protocol.py` | HID driver and Saga Pro protocol |
| `tools/make_icons.py` | Regenerates `assets/app.ico` / `assets/app.png` |
| `assets/header_mouse_<h>.png` | Mouse picture in the window header, one transparent PNG per display scale (100–300 %) |
