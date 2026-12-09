"""
"Telemetry" design tokens shared by the settings window, the tray panel, the app icon and the
tray badge: near-black panels with hairline borders, monospace labels, light numerals and the
HyperX red as the only accent. Each DPI stage keeps its own LED color.
"""

from typing import Optional

# Surfaces
BG = "#0A0A0A"           # window background, inset fields
SIDEBAR = "#0D0D0E"      # navigation column
SURFACE = "#0F0F10"      # panels
SURFACE_2 = "#17171A"    # raised: selected page, selected segment, active stage, tiles
SURFACE_HOVER = "#1C1C1F"
FIELD = "#0A0A0A"

# Lines
HAIRLINE = "#1A1A1D"     # dividers inside panels
BORDER = "#1F1F22"       # panel borders
BORDER_STRONG = "#2A2A2E"   # control borders (segments, secondary buttons, fields)
TRACK = "#26262A"        # slider tracks, switch when off
TRACK_ON_RAISED = "#2E2E33"

# Text
TEXT = "#F2F2F5"
TEXT_2 = "#B8B8BF"
TEXT_3 = "#A3A3AB"
MUTED = "#8E8E95"        # labels (5.8:1 on the panels)
DIM = "#5E5E66"          # decoration only (ticks, separators): never text that has to be read
DISABLED = "#4A4A52"     # switched-off decoration (hollow LEDs, tracks); text uses TEXT_OFF
TEXT_OFF = "#7B7B84"     # text of something switched off, still readable (4.5:1 on the panels)
FOCUS = TEXT_2           # the keyboard focus ring, the same on every control

# Brand & states
ACCENT = "#E31837"          # HyperX red (white text on it: 4.7:1)
ACCENT_HOVER = "#F0223F"
ACCENT_PRESSED = "#C11430"
SUCCESS = "#3DDC84"
WARNING = "#FFB224"
DANGER = "#FF4D5E"
INFO = "#3BB8FF"

# Tray battery glyphs, per taskbar theme (all >= 4.5:1 against the Windows 11 taskbar)
TRAY_DARK = {"ink": TEXT, "low": DANGER, "charging": INFO, "muted": MUTED}
TRAY_LIGHT = {"ink": "#1B1B1F", "low": "#C8102E", "charging": "#0A6FB0", "muted": "#6B6D78"}

LOW_BATTERY_PCT = 20
GOOD_BATTERY_PCT = 50


def battery_color(level: Optional[int], charging: bool = False) -> str:
    if level is None:
        return MUTED
    if charging:
        return INFO
    if level >= GOOD_BATTERY_PCT:
        return SUCCESS
    if level >= LOW_BATTERY_PCT:
        return WARNING
    return DANGER
