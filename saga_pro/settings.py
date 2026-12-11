"""
App preferences that are not mouse settings (battery notifications, on-screen DPI, double-click
filter), in %APPDATA%\\PulsefireSagaProControl\\settings.json.

Unknown or broken values fall back to the defaults, so an old or hand-edited file never stops
the app.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional

from . import diagnostics
from .lighting import config_dir

FILE_NAME = "settings.json"
LOW_ALERT_CHOICES = (0, 5, 10, 15)       # battery % for the low-battery notification; 0 = off
DEFAULTS: Dict[str, Any] = {
    "low_battery_alert": 10,
    "full_charge_alert": True,
    "dpi_overlay": True,              # on-screen indicator when the DPI stage changes
    "click_filter": False,            # drop the extra clicks of a bouncing switch (click_filter.py)
    "clicks_blocked": 0,              # ...how many it dropped in all, across restarts
    "clicks_blocked_since": 0,        # when it started counting (Unix time; 0: not yet)
    "clicks_blocked_last": 0,         # the last one it dropped (Unix time; 0: none yet)
}


def _valid(key: str, value: Any) -> bool:
    if key == "low_battery_alert":
        return isinstance(value, int) and not isinstance(value, bool) and value in LOW_ALERT_CHOICES
    if key in ("full_charge_alert", "dpi_overlay", "click_filter"):
        return isinstance(value, bool)
    if key in ("clicks_blocked", "clicks_blocked_since", "clicks_blocked_last"):
        return isinstance(value, int) and not isinstance(value, bool) and value >= 0
    return False


class Settings:
    def __init__(self, path: Optional[str] = None) -> None:
        self.path = path or os.path.join(config_dir(), FILE_NAME)
        self._values = dict(DEFAULTS)
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                for key, value in data.items():
                    if key in DEFAULTS and _valid(key, value):
                        self._values[key] = value
        except (OSError, ValueError):
            pass

    def get(self, key: str) -> Any:
        return self._values[key]

    def set(self, key: str, value: Any) -> None:
        if not _valid(key, value):
            raise ValueError(f"bad value for {key}: {value!r}")
        if self._values[key] == value:
            return
        self._values[key] = value
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._values, f, indent=2)
            os.replace(tmp, self.path)
        except OSError as exc:
            diagnostics.log(f"Could not save settings.json: {exc!r}")    # kept for this run anyway
