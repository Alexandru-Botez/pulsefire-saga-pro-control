"""
How long the battery lasts and how long it takes to charge, learned from your own use.

The mouse reports only a percentage (1 % steps) and whether it is charging: no current, no
capacity. So the app writes down the moment each new percentage first shows up, in
%APPDATA%\\PulsefireSagaProControl\\battery_history.json (one line per change, with the lights
and polling rate at that moment; the last year, a few hundred KB at most), and estimates from that:

- Battery left: the average speed it went down, measured on the clock, so time asleep and with
  the PC off counts too ("~3 days" of your normal use). The lights use far more than anything
  else, so the time spent with the lights and polling rate you have now counts the most (20
  times more than with other settings), and recent days more than old ones (half as much a week
  later): switch the lights off and the estimate follows within a percent or two, not two weeks
  later. Until there is enough data (3 % down over 2 hours) it uses HyperX's rating: up to 90 h
  at 1000 Hz, 30 h at 4000 Hz of continuous use.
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
from typing import Dict, List, Optional, Tuple

from . import diagnostics
from .device.protocol import ChargeStatus
from .lighting import config_dir

FILE_NAME = "battery_history.json"
KEEP_SECONDS = 365 * 86400           # history kept on disk: a year (one line per percent)
KEEP_ENTRIES = 20000
HALF_LIFE_S = 7 * 86400              # discharging speed: a day a week old counts half as much
WEIGHT_UNKNOWN = 0.25                # time recorded before the settings were (older versions)
WEIGHT_OTHER = 0.05                  # time with other lights or polling rate than now
MIN_DROP_PCT = 3                     # before that, HyperX's rating
MIN_SPAN_S = 2 * 3600
CONTINUOUS_S = 10 * 60               # readings closer than this: the app saw the change happen
MAX_STEP_S = 30 * 60                 # one percent of charge never takes longer than this
CURRENT_SAMPLES = 5                  # last steps of the charge going on now that set its speed

RATED_HOURS = {1000: 90.0, 4000: 30.0}   # HyperX: battery life at 1000 Hz and in 4K mode
# Typical lithium charge: time per percent in each 10 % band, relative to the steady part.
CHARGE_SHAPE = [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.6, 2.6]

DISCHARGING, CHARGING, FULL, OTHER = "d", "c", "f", "x"


def usage_profile(lights_on: Optional[bool], brightness: Optional[int], polling_rate: Optional[int]) -> str:
    """What the battery life depends on, in a few classes: the lights (off, dim up to 40 %,
    bright) and the polling rate (up to 1000 Hz, or faster). For example "off/std"."""
    if lights_on is None:
        lights = "?"
    elif not lights_on:
        lights = "off"
    else:
        lights = "dim" if (brightness or 0) <= 40 else "bright"
    return f"{lights}/{'fast' if (polling_rate or 1000) > 1000 else 'std'}"


def profile_label(profile: Optional[str]) -> str:
    """'Lights off', 'Lights dim · 4K', for the Battery page."""
    if not profile or "/" not in profile:
        return "Your use"
    lights, poll = profile.split("/", 1)
    text = {"off": "Lights off", "dim": "Lights dim", "bright": "Lights on"}.get(lights, "Your use")
    return text + (" · fast polling" if poll == "fast" else "")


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

    def short(self) -> str:
        """Compact value for a read-out tile: '~3.5 d', '~68 h', '~25 min', 'Full', '--'."""
        if self.kind == "full":
            return "Full"
        if self.seconds is None:
            return "--"
        minutes = max(0.0, self.seconds) / 60
        if minutes < 60:
            return f"~{max(1, int(round(minutes)))} min"
        hours = minutes / 60
        if hours < 48 or self.source == "rated":
            return f"~{int(round(hours))} h"
        return f"~{round(hours / 12) / 2:g} d"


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


@dataclass
class Charge:
    """One time the mouse was charged."""
    start: float                  # when charging was first seen
    from_level: int
    to_level: int
    took: Optional[float]         # seconds to the highest level (None: still charging)
    unplugged: Optional[float]    # when it went back on battery (None: still on the cable)
    lasted: Optional[float]       # seconds on battery until the next charge (None: not charged since)


class BatteryHistory:
    """Readings over time and the estimates made from them. Thread safe: readings come from the
    refresh thread, estimates are asked for by the window."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = path or os.path.join(config_dir(), FILE_NAME)
        self._lock = threading.Lock()
        self._entries: List[list] = []        # [time, level, kind, seen_change (0/1)(, profile)]
        self.profile: Optional[str] = None        # usage_profile() now, set by the app
        self._last_seen: Optional[tuple] = None   # (time, level, kind) of the last reading this run
        self._unsaved = False                     # the last save failed: try again
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            entries = data.get("entries", []) if isinstance(data, dict) else []
            self._entries = [[float(e[0]), int(e[1]), str(e[2]), int(e[3])] + ([str(e[4])] if len(e) == 5 else [])
                             for e in entries if isinstance(e, list) and len(e) in (4, 5)]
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
                entry = [round(now, 1), level, kind, seen]
                if self.profile:
                    entry.append(self.profile)    # the settings the last percent went with
                self._entries.append(entry)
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
            per_pct = self._discharge_seconds_per_pct(entries, now, self.profile)
            if per_pct is None:
                return Estimate("left", level / 100 * rated_hours(polling_rate) * 3600, "rated")
            return Estimate("left", level * per_pct, "use")
        if kind == CHARGING:
            return Estimate("to_full", self._seconds_to_full(entries, level), "use")
        return None

    # ---- history, for the Battery page ------------------------------------------------

    def discharge_min(self) -> Optional[int]:
        """Lowest level of the discharge the history ends with (None if it ends otherwise)."""
        low = None
        for e in reversed(self.entries()):
            if e[2] != DISCHARGING:
                break
            low = e[1] if low is None else min(low, e[1])
        return low

    def entries(self) -> List[list]:
        with self._lock:
            return [list(e) for e in self._entries]

    def level_series(self, now: Optional[float] = None, days: int = 14,
                     per_day: float = 4) -> List[Tuple[float, Optional[int], bool]]:
        """The level over the last `days`, in `per_day` slots a day (1/7: a slot a week), oldest first:
        (slot start, level at the end of the slot or None before the history starts,
        charging during the slot). Levels are only written down when they change, so a
        slot without readings keeps the level before it."""
        now = time.time() if now is None else now
        entries = self.entries()
        step = 86400.0 / per_day
        start = now - days * 86400.0
        out: List[Tuple[float, Optional[int], bool]] = []
        i = 0
        level: Optional[int] = None
        kind = ""
        while i < len(entries) and entries[i][0] < start:
            level, kind = entries[i][1], entries[i][2]
            i += 1
        for k in range(max(1, int(round(days * per_day)))):
            t0 = start + k * step
            t1 = t0 + step
            charging = kind == CHARGING
            while i < len(entries) and entries[i][0] < t1:
                level, kind = entries[i][1], entries[i][2]
                charging = charging or kind == CHARGING
                i += 1
            out.append((t0, level, charging))
        return out

    def level_ranges(self, now: Optional[float] = None, days: int = 90, per_day: float = 1
                     ) -> List[Tuple[float, Optional[int], Optional[int], bool]]:
        """Like level_series, for the long views (a bar a day or a week): (slot start, lowest
        level, highest level, charged during the slot), the level carried in from before the
        slot included. (None, None) before the history starts."""
        now = time.time() if now is None else now
        entries = self.entries()
        step = 86400.0 / per_day
        start = now - days * 86400.0
        out: List[Tuple[float, Optional[int], Optional[int], bool]] = []
        i = 0
        level: Optional[int] = None
        kind = ""
        while i < len(entries) and entries[i][0] < start:
            level, kind = entries[i][1], entries[i][2]
            i += 1
        for k in range(max(1, int(round(days * per_day)))):
            t0 = start + k * step
            t1 = t0 + step
            charging = kind == CHARGING
            lo = hi = level
            while i < len(entries) and entries[i][0] < t1:
                level, kind = entries[i][1], entries[i][2]
                charging = charging or kind == CHARGING
                lo = level if lo is None else min(lo, level)
                hi = level if hi is None else max(hi, level)
                i += 1
            out.append((t0, lo, hi, charging))
        return out

    def drain_per_day(self, now: Optional[float] = None) -> Optional[float]:
        """Percent used per day, weighted like the time left: recent days and the settings of
        now count the most (None: not enough data yet)."""
        now = time.time() if now is None else now
        per_pct = self._discharge_seconds_per_pct(self.entries(), now, self.profile)
        return None if per_pct is None else 86400.0 / per_pct

    def last_full(self) -> Optional[float]:
        """When the battery was last seen full (100 % or "fully charged")."""
        for e in reversed(self.entries()):
            if e[2] == FULL or e[1] >= 100:
                return e[0]
        return None

    def charges(self, limit: Optional[int] = 5) -> List[Charge]:
        """The last `limit` charges, newest first."""
        entries = self.entries()
        sessions: List[Tuple[int, int]] = []      # [first, last] entry index of each charge
        i = 0
        while i < len(entries):
            if entries[i][2] in (CHARGING, FULL):
                j = i
                while j + 1 < len(entries) and entries[j + 1][2] in (CHARGING, FULL):
                    j += 1
                if any(e[2] == CHARGING for e in entries[i:j + 1]):
                    sessions.append((i, j))
                i = j + 1
            else:
                i += 1
        out: List[Charge] = []
        for n, (a, b) in enumerate(sessions):
            run = entries[a:b + 1]
            top = max(e[1] for e in run)
            reached = next(e[0] for e in run if e[1] == top or e[2] == FULL)
            still = b == len(entries) - 1 and run[-1][2] == CHARGING
            unplugged = entries[b + 1][0] if b + 1 < len(entries) else None
            nxt = sessions[n + 1][0] if n + 1 < len(sessions) else None
            lasted = (entries[nxt][0] - unplugged) if (nxt is not None and unplugged is not None) else None
            out.append(Charge(run[0][0], run[0][1], top, None if still else reached - run[0][0],
                              unplugged, lasted))
        return list(reversed(out))[:limit]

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

    @classmethod
    def _drain_steps(cls, entries: List[list]) -> List[Tuple[float, float, int, Optional[str]]]:
        """(from, to, percent dropped, settings then) between each two percentages seen
        appearing while discharging: the clock time between them, asleep and app closed
        included. The settings are the ones stored with the later reading (None: unknown)."""
        out = []
        for run in cls._runs(entries, DISCHARGING):
            seen = [e for e in run if e[3]]
            for a, b in zip(seen, seen[1:]):
                if b[0] > a[0] and a[1] > b[1]:
                    out.append((a[0], b[0], a[1] - b[1], b[4] if len(b) > 4 else None))
        return out

    def _discharge_seconds_per_pct(self, entries: List[list], now: float,
                                   profile: Optional[str] = None) -> Optional[float]:
        """Seconds per percent while discharging, each step weighted by how recent it is and
        whether the settings then were the ones of now."""
        drop = span = 0.0              # all of it, unweighted: is there enough data at all?
        w_drop = w_span = 0.0
        for t0, t1, dl, then in self._drain_steps(entries):
            drop += dl
            span += t1 - t0
            like = 1.0 if (then is not None and then == profile) else (
                WEIGHT_UNKNOWN if then is None or profile is None else WEIGHT_OTHER)
            w = like * 0.5 ** (max(0.0, now - (t0 + t1) / 2) / HALF_LIFE_S)
            w_drop += w * dl
            w_span += w * (t1 - t0)
        if drop < MIN_DROP_PCT or span < MIN_SPAN_S or w_drop <= 0:
            return None
        return w_span / w_drop

    # ---- statistics, for the Battery page ----------------------------------------------

    def drain_by_profile(self, now: Optional[float] = None) -> Dict[str, float]:
        """Percent used per day with each of the settings seen (only time recorded with that
        setting, recent days counting more), for those with enough data: {"off/std": 9.1, ...}."""
        now = time.time() if now is None else now
        sums: Dict[str, List[float]] = {}          # profile -> [drop, span, weighted drop, weighted span]
        for t0, t1, dl, then in self._drain_steps(self.entries()):
            if then is None:
                continue
            acc = sums.setdefault(then, [0.0, 0.0, 0.0, 0.0])
            w = 0.5 ** (max(0.0, now - (t0 + t1) / 2) / HALF_LIFE_S)
            acc[0] += dl
            acc[1] += t1 - t0
            acc[2] += w * dl
            acc[3] += w * (t1 - t0)
        return {p: 86400.0 * a[2] / a[3] for p, a in sums.items()
                if a[0] >= MIN_DROP_PCT and a[1] >= MIN_SPAN_S and a[3] > 0}

    def drain_by_month(self, now: Optional[float] = None, profile: Optional[str] = None,
                       months: int = 12) -> List[Tuple[float, Optional[float]]]:
        """Percent used per day in each 30-day block, oldest first: (block start, %/day or None
        without enough data). With `profile`, only time with those settings: the same use month
        after month, so a rising drain means the battery is wearing."""
        return self.drain_by_period(now, profile, 30, months)

    def drain_by_period(self, now: Optional[float] = None, profile: Optional[str] = None,
                        days: int = 7, count: int = 12) -> List[Tuple[float, Optional[float]]]:
        """drain_by_month with blocks of `days` (7: week by week)."""
        now = time.time() if now is None else now
        block = days * 86400.0
        start = now - count * block
        acc = [[0.0, 0.0] for _ in range(count)]
        for t0, t1, dl, then in self._drain_steps(self.entries()):
            if profile is not None and then != profile:
                continue
            k = int(((t0 + t1) / 2 - start) // block)
            if 0 <= k < count:
                acc[k][0] += dl
                acc[k][1] += t1 - t0
        return [(start + k * block, 86400.0 * d / sp if d >= MIN_DROP_PCT and sp >= MIN_SPAN_S else None)
                for k, (d, sp) in enumerate(acc)]

    def charge_cycles(self) -> float:
        """Full charge cycles so far: all the percent charged added up, over 100 (two charges
        from 50 % to 100 % make one cycle). Lithium batteries are rated in cycles."""
        return sum(max(0, c.to_level - c.from_level) for c in self.charges(limit=None)) / 100.0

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
