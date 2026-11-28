"""
How long the battery lasts and how long it takes to charge, learned from your own use.

The mouse reports only a percentage (1 % steps) and whether it is charging: no current, no
capacity. So the app writes down the moment each new percentage first shows up, in
%APPDATA%\\PulsefireSagaProControl\\battery_history.json (one line per change, the last 60
days, a few KB), and estimates from that:

- Battery left: the average speed it went down over the last 14 days, measured on the clock,
  so time asleep and with the PC off counts too ("~3 days" of your normal use). Until there is
  enough data (3 % down over 2 hours) it uses HyperX's rating: up to 90 h at 1000 Hz, 30 h at
  4000 Hz of continuous use.
- Time to full: lithium batteries charge at a steady speed up to ~80 %, then slow down. The
  app learns the time per percent for each 10 % band from your past charges and scales it to
  the speed of the charge going on now (charger, USB port). Without past charges it uses the
  current speed and a typical slowdown for the last 20 %.

Nothing extra is asked of the mouse: it uses the battery readings the app makes anyway.
"""

from __future__ import annotations

import json
import os
import statistics
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional

from . import diagnostics
from .device.protocol import ChargeStatus
from .lighting import config_dir

FILE_NAME = "battery_history.json"
KEEP_SECONDS = 60 * 86400            # history kept on disk
KEEP_ENTRIES = 4000
DISCHARGE_WINDOW_S = 14 * 86400      # discharging speed: the last two weeks
MIN_DROP_PCT = 3                     # before that, HyperX's rating
MIN_SPAN_S = 2 * 3600
CONTINUOUS_S = 10 * 60               # readings closer than this: the app saw the change happen
MAX_STEP_S = 30 * 60                 # one percent of charge never takes longer than this
CURRENT_SAMPLES = 5                  # last steps of the charge going on now that set its speed

RATED_HOURS = {1000: 90.0, 4000: 30.0}   # HyperX: battery life at 1000 Hz and in 4K mode
# Typical lithium charge: time per percent in each 10 % band, relative to the steady part.
CHARGE_SHAPE = [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.6, 2.6]

DISCHARGING, CHARGING, FULL, OTHER = "d", "c", "f", "x"


def _kind(charge: ChargeStatus) -> str:
    if charge == ChargeStatus.NOT_CHARGING:
        return DISCHARGING
    if charge == ChargeStatus.CHARGING:
        return CHARGING
    if charge == ChargeStatus.FULLY_CHARGED:
        return FULL
    return OTHER


def rated_hours(polling_rate: Optional[int]) -> float:
    """HyperX's battery life for this polling rate (2000 Hz lies between the two ratings)."""
    rate = polling_rate or 1000
    if rate <= 1000:
        return RATED_HOURS[1000]
    if rate >= 4000:
        return RATED_HOURS[4000]
    lo, hi = RATED_HOURS[1000], RATED_HOURS[4000]
    return lo + (hi - lo) * (rate - 1000) / 3000


@dataclass
class Estimate:
    kind: str                     # "left" (discharging), "to_full" (charging), "full"
    seconds: Optional[float]      # None while there is not enough data yet
    source: str = ""              # "use" (your data), "rated" (HyperX's rating), "" otherwise

    def text(self) -> str:
        """Short line for the window and the tray tooltip."""
        if self.kind == "full":
            return "Fully charged"
        if self.seconds is None:
            return "Estimating time to full..." if self.kind == "to_full" else "Estimating battery life..."
        if self.kind == "to_full":
            return "Almost full" if self.seconds < 150 else f"Full in {format_duration(self.seconds, True)}"
        if self.source == "rated":       # hours of continuous use, not days on the calendar
            hours = self.seconds / 3600
            used = format_duration(self.seconds) if hours < 1 else f"~{int(round(hours))} h"
            return f"{used} of use left (rated)"
        return f"{format_duration(self.seconds)} left"


def format_duration(seconds: float, fine: bool = False) -> str:
    """Rounded on purpose: '~45 min', '~7 h', '~1 day 6 h', '~3.5 days'. `fine` (charging)
    rounds to 5 minutes: '~25 min', '~1 h 20 min'."""
    minutes = max(0.0, seconds) / 60
    if fine or minutes < 60:
        step = 5 if minutes >= 10 else 1
        m = max(1, int(round(minutes / step) * step))
        h, m = divmod(m, 60)
        if not h:
            return f"~{m} min"
        return f"~{h} h" if not m else f"~{h} h {m} min"
    hours = minutes / 60
    if hours < 23.5:
        return f"~{int(round(hours))} h"
    if hours < 48:
        days, h = divmod(int(round(hours)), 24)
        return f"~{days} day" if not h else f"~{days} day {h} h"
    days = round(hours / 12) / 2
    return f"~{days:g} days"


class BatteryHistory:
    """Readings over time and the estimates made from them. Thread safe: readings come from the
    refresh thread, estimates are asked for by the window."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = path or os.path.join(config_dir(), FILE_NAME)
        self._lock = threading.Lock()
        self._entries: List[list] = []        # [time, level, kind, seen_change (0/1)]
        self._last_seen: Optional[tuple] = None   # (time, level, kind) of the last reading this run
        self._unsaved = False                     # the last save failed: try again
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            entries = data.get("entries", []) if isinstance(data, dict) else []
            self._entries = [[float(e[0]), int(e[1]), str(e[2]), int(e[3])] for e in entries
                             if isinstance(e, list) and len(e) == 4]
        except (OSError, ValueError, TypeError, IndexError):
            self._entries = []

    # ---- readings -----------------------------------------------------------------------

    def record(self, level: int, charge: ChargeStatus, now: Optional[float] = None) -> None:
        """A battery reading. Stored only when the percentage or the charge state changed."""
        now = time.time() if now is None else now
        kind = _kind(charge)
        if not 0 <= level <= 100:
            return
        with self._lock:
            prev = self._last_seen
            self._last_seen = (now, level, kind)
            last = self._entries[-1] if self._entries else None
            changed = last is None or last[1] != level or last[2] != kind
            if not changed and not self._unsaved:
                return
            if changed:
                # The change happened since the previous reading, a moment ago: its time is right.
                seen = int(prev is not None and now - prev[0] <= CONTINUOUS_S)
                self._entries.append([round(now, 1), level, kind, seen])
                cutoff = now - KEEP_SECONDS
                self._entries = [e for e in self._entries if e[0] >= cutoff][-KEEP_ENTRIES:]
            entries = list(self._entries)
            was_unsaved = self._unsaved
        err = self._save(entries)
        with self._lock:
            self._unsaved = err is not None
        # A failed save is tried again on the next reading (every 30 s), logged once.
        if err is not None and not was_unsaved:
            diagnostics.log(f"Could not save the battery history, trying again with the next reading: {err!r}")
        elif err is None and was_unsaved:
            diagnostics.log("Battery history saved again")

    def _save(self, entries: List[list]) -> Optional[OSError]:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "entries": entries}, f, separators=(",", ":"))
            os.replace(tmp, self.path)
            return None
        except OSError as exc:
            return exc        # for example the file held open by another program for a moment

    # ---- estimates ----------------------------------------------------------------------

    def estimate(self, level: int, charge: ChargeStatus, polling_rate: Optional[int] = None,
                 now: Optional[float] = None) -> Optional[Estimate]:
        now = time.time() if now is None else now
        kind = _kind(charge)
        with self._lock:
            entries = list(self._entries)
        if kind == FULL:
            return Estimate("full", None)
        if kind == DISCHARGING:
            per_pct = self._discharge_seconds_per_pct(entries, now)
            if per_pct is None:
                return Estimate("left", level / 100 * rated_hours(polling_rate) * 3600, "rated")
            return Estimate("left", level * per_pct, "use")
        if kind == CHARGING:
            return Estimate("to_full", self._seconds_to_full(entries, level), "use")
        return None

    @staticmethod
    def _runs(entries: List[list], kind: str) -> List[List[list]]:
        """Consecutive entries of one kind (a charge splits two discharges, and so on)."""
        runs, cur = [], []
        for e in entries:
            if e[2] == kind:
                cur.append(e)
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        return runs

    def _discharge_seconds_per_pct(self, entries: List[list], now: float) -> Optional[float]:
        drop, span = 0, 0.0
        for run in self._runs([e for e in entries if e[0] >= now - DISCHARGE_WINDOW_S], DISCHARGING):
            # From the first percentage seen appearing to the last one: the clock time between
            # them, asleep and app closed included, for the drop between them.
            seen = [e for e in run if e[3]]
            if len(seen) < 2:
                continue
            first, last = seen[0], seen[-1]
            if first[1] > last[1]:
                drop += first[1] - last[1]
                span += last[0] - first[0]
        if drop < MIN_DROP_PCT or span < MIN_SPAN_S:
            return None
        return span / drop

    @staticmethod
    def _charge_steps(run: List[list]) -> List[tuple]:
        """(band, seconds) for each percent of the run whose start and end the app saw."""
        steps = []
        for a, b in zip(run, run[1:]):
            dt = b[0] - a[0]
            if a[3] and b[3] and b[1] == a[1] + 1 and 0 < dt <= MAX_STEP_S:
                steps.append((min(9, a[1] // 10), dt))
        return steps

    def _seconds_to_full(self, entries: List[list], level: int) -> Optional[float]:
        runs = self._runs(entries, CHARGING)
        current = runs[-1] if runs and entries and entries[-1][2] == CHARGING else []
        past = runs[:-1] if current else runs
        learned: Dict[int, float] = {}
        by_band: Dict[int, List[float]] = {}
        for run in past:
            for band, dt in self._charge_steps(run):
                by_band.setdefault(band, []).append(dt)
        for band, values in by_band.items():
            learned[band] = statistics.median(values)

        # Speed of this charge, as a factor of the learned (or typical) time per percent.
        now_steps = self._charge_steps(current)[-CURRENT_SAMPLES:]
        base: Optional[float] = None          # seconds per percent in the steady part
        if now_steps:
            base = statistics.median(dt / CHARGE_SHAPE[band] for band, dt in now_steps)
        scale = 1.0
        if now_steps and learned:
            ratios = [dt / learned[band] for band, dt in now_steps if band in learned]
            if ratios:
                scale = statistics.median(ratios)
        if base is None and learned:
            base = statistics.median(v / CHARGE_SHAPE[b] for b, v in learned.items())
        if base is None:
            return None

        total = 0.0
        for pct in range(max(0, level), 100):
            band = min(9, pct // 10)
            total += learned[band] * scale if band in learned else base * CHARGE_SHAPE[band]
        return total
