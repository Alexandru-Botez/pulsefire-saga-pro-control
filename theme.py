"""
"Crimson Core" design tokens shared by the settings window, the app icon and the tray badge.
"""

from typing import Optional

# Surfaces
BG = "#0D0E12"           # window background, inset fields, segmented track
SURFACE = "#16171D"      # cards
SURFACE_2 = "#1F2028"    # raised controls, active stage row, stat tiles
SURFACE_HOVER = "#262731"
FIELD = "#0D0E12"

# Lines
BORDER = "#2A2B35"
BORDER_STRONG = "#3A3B47"
TRACK = "#2A2B35"
TRACK_ON_RAISED = "#33343F"

# Text
TEXT = "#F2F2F5"
TEXT_2 = "#C9CAD3"
TEXT_3 = "#A9ABB8"
MUTED = "#8D8F9E"
DISABLED = "#4A4B55"

# Brand & states
ACCENT = "#E31837"          # HyperX red (white text on it: 4.7:1)
ACCENT_HOVER = "#F0223F"
ACCENT_PRESSED = "#C11430"
SUCCESS = "#2ED47A"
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
