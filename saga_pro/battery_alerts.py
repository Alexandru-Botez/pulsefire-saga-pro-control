"""
When to show a Windows notification about the battery.

- Low battery: once, when the battery goes down to the chosen level (5, 10 or 15 %) while
  discharging. It comes again only after the mouse was charged, or went back 3 % above that
  level, so a reading bouncing between 10 and 11 % never repeats it.
- Fully charged: once, when the mouse goes from charging to full (or reaches 100 % while
  charging). A mouse plugged in and already full when the app starts does not count.

Pure logic, fed with each battery reading; the app shows what it returns.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .device.protocol import ChargeStatus

REARM_MARGIN = 3          # % above the low level that counts as "recovered"


@dataclass
class Alert:
    kind: str             # "low" or "full"
    level: int


class BatteryAlerts:
    def __init__(self) -> None:
        self._low_sent = False
        self._full_sent = False
        self._prev: Optional[tuple] = None      # (level, charge) of the previous reading

    def check(self, level: int, charge: ChargeStatus, low_pct: int, full_on: bool) -> Optional[Alert]:
        prev, self._prev = self._prev, (level, charge)
        alert: Optional[Alert] = None
        if charge == ChargeStatus.NOT_CHARGING:
            self._full_sent = False
            if low_pct and level <= low_pct:
                if not self._low_sent:
                    self._low_sent = True
                    alert = Alert("low", level)
            elif level > low_pct + REARM_MARGIN:
                self._low_sent = False
        elif charge in (ChargeStatus.CHARGING, ChargeStatus.FULLY_CHARGED):
            self._low_sent = False
            was_charging_below_full = (prev is not None and prev[1] == ChargeStatus.CHARGING
                                       and (prev[0] < 100 or charge == ChargeStatus.FULLY_CHARGED))
            became_full = charge == ChargeStatus.FULLY_CHARGED or level >= 100
            if became_full and was_charging_below_full and not self._full_sent:
                self._full_sent = True
                if full_on:
                    alert = Alert("full", level)
        return alert
