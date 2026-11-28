# Changelog

All notable changes to Pulsefire Saga Pro Control. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.0.0] - 2026-11-28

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

[Unreleased]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/Alexandru-Botez/pulsefire-saga-pro-control/releases/tag/v1.0.0
