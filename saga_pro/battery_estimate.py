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
- Time to full: lithium batteries charge at a steady speed up to ~80 %, then slow down, a lot
  near the top (99 to 100 % alone takes over an hour). The app learns the time per percent from
  your past charges, for each 10 % band and for each percent from 90 up, and scales it to the
  speed of the charge going on now (charger, USB port). Without past charges it uses the
  current speed and the slowdown measured on this mouse.

A day or more without a reading (the PC off, the mouse switched off or away) is written down as a
gap, so the chart doesn't draw it as a slow charge or drain. To know when it began, the time of the
last reading is kept in battery_seen.json, saved every few minutes.

Nothing extra is asked of the mouse: it uses the battery readings the app makes anyway.
"""

from __future__ import annotations

import bisect
import json
import os
import statistics
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from . import diagnostics
from .device.protocol import BatteryInfo, ChargeStatus
from .lighting import config_dir

FILE_NAME = "battery_history.json"
SEEN_FILE_NAME = "battery_seen.json"  # when the mouse was last read and the app last running
SEEN_SAVE_S = 5 * 60                 # ...saved this often: how far off the start of a gap can be
GAP_S = 24 * 3600                    # this long without a reading is a gap (a night never is)
FULL_MIN_USED_PCT = 20               # charges used less than this say little about a full battery
UNSEEN_RISE_PCT = 5                  # up this much between two readings: it was charged unseen
KEEP_SECONDS = 5 * 365 * 86400       # history kept on disk: 5 years (one line per percent, ~200 KB a year)
KEEP_ENTRIES = 100000                # ...and at most this many lines (~4 MB), whatever the use
HALF_LIFE_S = 7 * 86400              # discharging speed: a day a week old counts half as much
WEIGHT_UNKNOWN = 0.25                # time recorded before the settings were (older versions)
WEIGHT_OTHER = 0.05                  # time with other lights or polling rate than now
MIN_DROP_PCT = 3                     # before that, HyperX's rating
MIN_SPAN_S = 2 * 3600
PROFILE_MIN_DROP_PCT = 10            # a lights setting's own drain, shown once it has this much...
PROFILE_MIN_SPAN_S = 86400           # ...over a day at least (less is mostly chance: a night asleep)
CONTINUOUS_S = 10 * 60               # readings closer than this: the app saw the change happen
MAX_STEP_S = 30 * 60                 # one percent of charge never takes longer than this...
MAX_TOP_STEP_S = 3 * 3600            # ...but from 90 % up, where the last one alone takes 1 h 45
CURRENT_SAMPLES = 10                 # last steps of the charge going on now that set its speed
ODD_JUMP_PCT = 10                    # no battery gains or loses this much within CONTINUOUS_S
ODD_VOLTAGE_MV = 2500                # under this the cell would be dead: not measured yet
ODD_CONFIRM_S = 60                   # an odd reading is believed once it lasted this long

RATED_HOURS = {1000: 90.0, 4000: 30.0}   # HyperX: battery life at 1000 Hz and in 4K mode
# Time per percent while charging, relative to the steady part, as measured on this mouse (6 to
# 100 % in 5 h: 85 % after an hour and a half): for each 10 % band, then for each percent from 90.
CHARGE_SHAPE = [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.5]
TOP_SHAPE = [3.0, 4.0, 5.0, 5.0, 5.5, 7.0, 10.0, 14.0, 27.0, 90.0]

DISCHARGING, CHARGING, FULL, OTHER = "d", "c", "f", "x"
PC_OFF, MOUSE_OFF = "pc", "mouse"     # why there was no reading: the app not running, or no answer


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
    took: Optional[float]         # seconds to the highest level (None: still charging, or `done_by`)
    unplugged: Optional[float]    # when it went back on battery (None: still on the cable)
    lasted: Optional[float]       # seconds on battery until the next charge (None: not charged since)
    done_by: Optional[float] = None   # it ended while the app was closed: first seen done then
    unseen: bool = False          # all of it was: `start` is when the mouse was found charged
    used: Optional[int] = None    # percent used in `lasted`


@dataclass
class Gap:
    """A day or more without a battery reading."""
    start: float                  # the last reading before it
    end: float                    # the first one after it (infinite: still going on)
    kind: str                     # PC_OFF or MOUSE_OFF


class ReadingCheck:
    """Tells a real battery reading from the one a mouse gives while it starts up: plugged in or
    switched on a moment ago, it can answer "0 %, not charging" before it has measured anything.
    Such a reading is believed only if it lasts."""

    def __init__(self) -> None:
        self._good: Optional[Tuple[float, int]] = None      # (time, level) of the last one believed
        self._odd_since: Optional[float] = None

    def believable(self, bat: BatteryInfo, now: Optional[float] = None) -> bool:
        now = time.time() if now is None else now
        odd = bat.level <= 0 or bat.voltage_mv < ODD_VOLTAGE_MV
        if self._good is not None and now - self._good[0] <= CONTINUOUS_S:
            odd = odd or abs(bat.level - self._good[1]) > ODD_JUMP_PCT
        if odd:
            if self._odd_since is None:
                self._odd_since = now
            if now - self._odd_since < ODD_CONFIRM_S:
                return False
        self._odd_since = None
        self._good = (now, bat.level)
        return True


def _without_odd_readings(entries: List[list]) -> List[list]:
    """The history without the readings ReadingCheck drops now, stored by versions before it: a
    level far from the ones a few minutes before and after it, which agree with each other."""
    out: List[list] = []
    for i, e in enumerate(entries):
        if out and i + 1 < len(entries):
            a, b = out[-1], entries[i + 1]
            if (e[0] - a[0] <= CONTINUOUS_S and b[0] - e[0] <= CONTINUOUS_S
                    and abs(a[1] - b[1]) <= ODD_JUMP_PCT
                    and min(abs(e[1] - a[1]), abs(e[1] - b[1])) > ODD_JUMP_PCT):
                continue
        out.append(e)
    return out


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
        self._cache: Dict[str, tuple] = {}        # name -> (state of the history, what was worked out)
        self._gaps: List[list] = []               # [start, end, PC_OFF or MOUSE_OFF], oldest first
        self._seen_path = os.path.join(os.path.dirname(self.path), SEEN_FILE_NAME)
        self._read_at: Optional[float] = None     # the last reading, of an earlier run too
        self._alive_at: Optional[float] = None    # when the app was last running
        self._closed_s = 0.0                      # longest time it was not, since the last reading
        self._seen_saved = (0.0, 0.0)             # the reading and the moment last saved there
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            entries = data.get("entries", []) if isinstance(data, dict) else []
            self._entries = [[float(e[0]), int(e[1]), str(e[2]), int(e[3])] + ([str(e[4])] if len(e) == 5 else [])
                             for e in entries if isinstance(e, list) and len(e) in (4, 5)]
            self._entries = _without_odd_readings(self._entries)
            try:
                self._gaps = [[float(g[0]), float(g[1]), str(g[2])] for g in data["gaps"]]
            except (KeyError, ValueError, TypeError, IndexError):      # written by a version before them
                self._gaps = self._gaps_between(self._entries)
        except (OSError, ValueError, TypeError, IndexError):
            self._entries = []
        try:
            with open(self._seen_path, encoding="utf-8") as f:
                seen = json.load(f)
            read_at, alive_at, closed = float(seen["read"]), float(seen["alive"]), float(seen["closed"])
            self._read_at, self._alive_at, self._closed_s = read_at, alive_at, closed
        except (OSError, ValueError, TypeError, KeyError):
            pass                                  # none yet: known from the next reading on

    @staticmethod
    def _gaps_between(entries: List[list]) -> List[list]:
        """The gaps in a history from before they were written down: a day or more up to a change
        the app didn't see happen. Not after "full": it can stay at 100 % on the cable for days."""
        return [[a[0], b[0], PC_OFF] for a, b in zip(entries, entries[1:])
                if not b[3] and a[2] != FULL and b[0] - a[0] >= GAP_S]

    # ---- readings -----------------------------------------------------------------------

    def alive(self, now: Optional[float] = None) -> None:
        """The app is running, whether the mouse answers or not: tells the PC off from the mouse off."""
        now = time.time() if now is None else now
        with self._lock:
            self._tick(now)
        self._save_seen(now)

    def _tick(self, now: float) -> None:
        if self._alive_at is not None:
            self._closed_s = max(self._closed_s, now - self._alive_at)
        self._alive_at = now

    def _save_seen(self, now: float) -> None:
        """Every few minutes, and at once when the mouse is back after longer than that. A failed
        save only makes the start of a gap less exact."""
        with self._lock:
            if self._read_at is None:
                return
            read_at, saved_at = self._seen_saved
            if 0 <= now - saved_at < SEEN_SAVE_S and self._read_at - read_at < SEEN_SAVE_S:
                return
            self._seen_saved = (self._read_at, now)
            seen = {"read": round(self._read_at, 1), "alive": round(now, 1), "closed": round(self._closed_s, 1)}
        self._write(self._seen_path, seen)

    def _end_gap(self, now: float) -> bool:
        """At a reading: writes down the gap it ends, if any, with the level held until its start."""
        if self._read_at is None or not self._entries:
            return False
        last = self._entries[-1]
        start = round(max(self._read_at, last[0]), 1)
        if now - start < GAP_S:
            return False
        if start > last[0]:
            self._entries.append([start, last[1], last[2], 0] + last[4:])
        kind = PC_OFF if self._closed_s >= (now - start) / 2 else MOUSE_OFF
        self._gaps.append([start, round(now, 1), kind])
        return True

    def record(self, level: int, charge: ChargeStatus, now: Optional[float] = None) -> None:
        """A battery reading. Stored only when the percentage or the charge state changed, or
        after a gap."""
        now = time.time() if now is None else now
        kind = _kind(charge)
        if not 0 <= level <= 100:
            return
        with self._lock:
            prev = self._last_seen
            self._last_seen = (now, level, kind)
            self._tick(now)
            after_gap = self._end_gap(now)
            self._read_at, self._closed_s = now, 0.0
            last = self._entries[-1] if self._entries else None
            changed = after_gap or last is None or last[1] != level or last[2] != kind
            store = changed or self._unsaved
            if changed:
                # The change happened since the previous reading, a moment ago: its time is right.
                seen = int(prev is not None and now - prev[0] <= CONTINUOUS_S)
                entry = [round(now, 1), level, kind, seen]
                if self.profile:
                    entry.append(self.profile)    # the settings the last percent went with
                self._entries.append(entry)
                cutoff = now - KEEP_SECONDS
                self._entries = [e for e in self._entries if e[0] >= cutoff][-KEEP_ENTRIES:]
                self._gaps = [g for g in self._gaps if g[1] >= cutoff]
            entries, gaps = list(self._entries), list(self._gaps)
            was_unsaved = self._unsaved
        self._save_seen(now)
        if not store:
            return
        err = self._save(entries, gaps)
        with self._lock:
            self._unsaved = err is not None
        # A failed save is tried again on the next reading (every 30 s), logged once.
        if err is not None and not was_unsaved:
            diagnostics.log(f"Could not save the battery history, trying again with the next reading: {err!r}")
        elif err is None and was_unsaved:
            diagnostics.log("Battery history saved again")

    def _save(self, entries: List[list], gaps: List[list]) -> Optional[OSError]:
        return self._write(self.path, {"version": 1, "entries": entries, "gaps": gaps})

    @staticmethod
    def _write(path: str, data: dict) -> Optional[OSError]:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, separators=(",", ":"))
            os.replace(tmp, path)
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
            return Estimate("to_full", self._seconds_to_full(entries, level, now), "use")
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
        """The readings now, oldest first. The list is a copy, the readings in it are not: they
        are never changed once written, and must not be."""
        with self._lock:
            return list(self._entries)

    def gaps(self) -> List[Gap]:
        """The times without readings of a day or more, oldest first, with the one going on now."""
        with self._lock:
            out = [Gap(*g) for g in self._gaps]
            if (self._read_at is not None and self._alive_at is not None and self._entries
                    and self._alive_at - self._read_at >= GAP_S):
                kind = PC_OFF if self._closed_s >= (self._alive_at - self._read_at) / 2 else MOUSE_OFF
                out.append(Gap(max(self._read_at, self._entries[-1][0]), float("inf"), kind))
        return out

    def _cached(self, name: str, entries: List[list], work):
        """work(entries), kept until the history changes. Readings are only added at the end and
        dropped from the start, so their count, the first and the last say whether it did (five
        years of readings take a while to go through on every refresh)."""
        key = (len(entries), entries[0][0] if entries else None, tuple(entries[-1][:3]) if entries else None)
        hit = self._cache.get(name)
        if hit is not None and hit[0] == key:
            return hit[1]
        value = work(entries)
        self._cache[name] = (key, value)
        return value

    def _steps(self, entries: List[list]) -> List[Tuple[float, float, int, Optional[str]]]:
        return self._cached("drain_steps", entries, self._drain_steps)

    def level_curve(self, start: float, end: float, n: int
                    ) -> List[Tuple[float, Optional[float], Optional[float], Optional[float], bool]]:
        """The level over [start, end) in `n` equal columns (a pixel each, for the chart), oldest
        first: (column middle, level there, lowest and highest in the column, plugged in during
        it). Straight between readings (levels are written down only when they change; a night
        asleep or with the app closed is a straight line too), the last level held after the
        last reading, None before the history starts and in a gap."""
        entries = self.entries()
        gaps = self.gaps()
        gap_starts = {g.start for g in gaps}
        out: List[Tuple[float, Optional[float], Optional[float], Optional[float], bool]] = []
        if n <= 0 or end <= start:
            return out
        last = len(entries) - 1

        def value(t: float, j: int) -> Optional[float]:          # j: last reading at or before t
            if j < 0:
                return None
            if j >= last:
                return float(entries[last][1])
            a, b = entries[j], entries[j + 1]
            if a[0] in gap_starts:
                return float(a[1])
            span = b[0] - a[0]
            return a[1] + (b[1] - a[1]) * ((t - a[0]) / span if span > 0 else 1.0)

        def plugged(j: int) -> bool:                              # from reading j to the next one
            if j < 0:
                return False
            if j >= last:
                return entries[last][2] in (CHARGING, FULL)
            # Plugged in from a reading on the cable, or when the level went up; not the time before
            # the first reading on the cable (a night on battery before a charge stays on battery)
            return entries[j][2] in (CHARGING, FULL) or (
                entries[j + 1][1] > entries[j][1] and entries[j][0] not in gap_starts)

        width = (end - start) / n
        j = bisect.bisect_right(entries, start, key=lambda e: e[0]) - 1     # the last reading at or before start
        for k in range(n):
            t0 = start + k * width
            t1, tc = t0 + width, t0 + width / 2
            while j < last and entries[j + 1][0] <= t0:
                j += 1
            vals = [] if j < 0 else [value(t0, j)]
            charging = plugged(j)
            jj, jc, vc = j, j, None
            while jj < last and entries[jj + 1][0] < t1:
                jj += 1
                vals.append(float(entries[jj][1]))
                charging = charging or plugged(jj)
                if entries[jj][0] <= tc:
                    jc = jj
            if jj >= 0:
                vals.append(value(t1, jj))
                vc = value(tc, jc) if jc >= 0 else vals[0]
            if any(g.start < tc < g.end for g in gaps):
                out.append((tc, None, None, None, False))
                continue
            got = [v for v in vals if v is not None]
            out.append((tc, vc, min(got) if got else None, max(got) if got else None, charging and bool(got)))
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
        return self._cached("charges", self.entries(), self._all_charges)[:limit]

    @staticmethod
    def _all_charges(entries: List[list]) -> List[Charge]:
        sessions: List[Tuple[int, int, bool]] = []      # first and last entry index of each charge, all unseen
        i = 0
        while i < len(entries):
            prev, e = entries[i - 1] if i else None, entries[i]
            # On battery at the last reading, much higher at this one: charged with the app closed
            unseen = (prev is not None and not e[3] and prev[2] == DISCHARGING and e[2] != CHARGING
                      and e[1] - prev[1] >= UNSEEN_RISE_PCT)
            if e[2] in (CHARGING, FULL):
                j = i
                while j + 1 < len(entries) and entries[j + 1][2] in (CHARGING, FULL):
                    j += 1
                if unseen or any(x[2] == CHARGING for x in entries[i:j + 1]):
                    sessions.append((i, j, unseen))
                i = j + 1
            else:
                if unseen:                                    # and unplugged before the app was back
                    sessions.append((i, i, True))
                i += 1
        out: List[Charge] = []
        for n, (a, b, all_unseen) in enumerate(sessions):
            run = entries[a:b + 1]
            top = max(e[1] for e in run)
            end = next(e for e in run if e[1] == top or e[2] == FULL)
            unseen = end is not run[0] and not end[3]       # the PC was off: no telling how long it took
            still = b == len(entries) - 1 and run[-1][2] == CHARGING
            unplugged = entries[b + 1][0] if b + 1 < len(entries) else None
            if all_unseen and run[0][2] == DISCHARGING:
                unplugged = run[0][0]
            until = used = None                   # the next charge, or the last reading before one unseen
            if n + 1 < len(sessions):
                nxt = sessions[n + 1]
                until = entries[nxt[0] - 1 if nxt[2] else nxt[0]][0]
                used = max(0, top - entries[nxt[0] - 1][1])
            lasted = until - unplugged if (until is not None and unplugged is not None) else None
            if all_unseen:
                out.append(Charge(run[0][0], entries[a - 1][1], top, None, unplugged, lasted, run[0][0], True,
                                  used))
                continue
            out.append(Charge(run[0][0], run[0][1], top, None if still or unseen else end[0] - run[0][0],
                              unplugged, lasted, end[0] if unseen and not still else None, used=used))
        return list(reversed(out))

    @staticmethod
    def _runs(entries: List[list], kind: str) -> List[List[list]]:
        """Consecutive entries of one kind, or of the kinds in `kind` ("cf": charging up to full
        included). A charge splits two discharges, and so on."""
        runs, cur = [], []
        for e in entries:
            if e[2] in kind:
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
        steps = self._steps(entries)
        if steps and now >= steps[-1][1]:
            # Every step in the past: time going on halves all the weights alike and the ratio
            # stays, so it is worked out once for these readings (at the end of the last step)
            return self._cached(f"per_pct {profile}", entries,
                                lambda _e: self._per_pct(steps, steps[-1][1], profile))
        return self._per_pct(steps, now, profile)

    @staticmethod
    def _per_pct(steps: List[Tuple[float, float, int, Optional[str]]], now: float,
                 profile: Optional[str]) -> Optional[float]:
        drop = span = 0.0              # all of it, unweighted: is there enough data at all?
        w_drop = w_span = 0.0
        for t0, t1, dl, then in steps:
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

    def drain_by_profile(self, now: Optional[float] = None) -> Dict[str, Optional[float]]:
        """Percent used per day with each of the settings seen (only time recorded with that
        setting, recent days counting more): {"off/std": 9.1, "dim/std": None, ...}, None for a
        setting used too little yet to tell (under 10 % over a day)."""
        now = time.time() if now is None else now
        entries = self.entries()
        steps = self._steps(entries)
        if steps and now >= steps[-1][1]:          # as in _discharge_seconds_per_pct: the same from now on
            return dict(self._cached("by_profile", entries, lambda _e: self._by_profile(steps, steps[-1][1])))
        return self._by_profile(steps, now)

    @staticmethod
    def _by_profile(steps: List[Tuple[float, float, int, Optional[str]]], now: float) -> Dict[str, Optional[float]]:
        sums: Dict[str, List[float]] = {}          # profile -> [drop, span, weighted drop, weighted span]
        for t0, t1, dl, then in steps:
            if then is None:
                continue
            acc = sums.setdefault(then, [0.0, 0.0, 0.0, 0.0])
            w = 0.5 ** (max(0.0, now - (t0 + t1) / 2) / HALF_LIFE_S)
            acc[0] += dl
            acc[1] += t1 - t0
            acc[2] += w * dl
            acc[3] += w * (t1 - t0)
        return {p: 86400.0 * a[2] / a[3] if a[0] >= PROFILE_MIN_DROP_PCT and a[1] >= PROFILE_MIN_SPAN_S
                and a[3] > 0 else None for p, a in sums.items()}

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
        for t0, t1, dl, then in self._steps(self.entries()):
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

    def full_lasts(self) -> Optional[float]:
        """Seconds a full battery lasts, from the charges used up so far: one used from 100 to 50 %
        counts for half. Short top-ups are left out. None: no charge used enough yet."""
        used = [(c.lasted, c.used) for c in self.charges(limit=None)
                if c.lasted is not None and c.used is not None and c.used >= FULL_MIN_USED_PCT]
        return 100.0 * sum(t for t, _u in used) / sum(u for _t, u in used) if used else None

    @staticmethod
    def _charge_key(pct: int) -> int:
        """Percents that take about the same time to charge: the 10 % band they are in (0-8), or
        the percent itself from 90 up, where each takes longer than the one before."""
        return pct if pct >= 90 else pct // 10

    @classmethod
    def _charge_steps(cls, run: List[list]) -> List[Tuple[int, float]]:
        """(_charge_key, seconds) for each percent of the run whose start and end the app saw."""
        steps = []
        for a, b in zip(run, run[1:]):
            dt = b[0] - a[0]
            most = MAX_TOP_STEP_S if a[1] >= 90 else MAX_STEP_S
            if a[3] and b[3] and b[1] == a[1] + 1 and 0 < dt <= most:
                steps.append((cls._charge_key(a[1]), dt))
        return steps

    @staticmethod
    def _typical(values: List[float]) -> float:
        """The mean without the odd ones out (a percent the PC slept through). Not the median: the
        app looks every 30 s, so equal steps read as 60 or 90 s and the median is always short."""
        mid = statistics.median(values)
        return statistics.fmean(v for v in values if v <= 3 * mid)

    def _seconds_to_full(self, entries: List[list], level: int, now: float) -> Optional[float]:
        def shape(key: int) -> float:
            return TOP_SHAPE[key - 90] if key >= 90 else CHARGE_SHAPE[key]

        runs = self._runs(entries, CHARGING + FULL)
        current = runs[-1] if runs and entries[-1][2] == CHARGING else []
        past = runs[:-1] if current else runs
        by_key: Dict[int, List[float]] = {}
        for run in past:
            for key, dt in self._charge_steps(run):
                by_key.setdefault(key, []).append(dt)
        learned = {key: self._typical(values) for key, values in by_key.items()}

        # Speed of this charge, as a factor of the learned (or typical) time per percent.
        now_steps = self._charge_steps(current)[-CURRENT_SAMPLES:]
        base: Optional[float] = None          # seconds per percent in the steady part
        if now_steps:
            base = self._typical([dt / shape(key) for key, dt in now_steps])
        scale = 1.0
        ratios = [dt / learned[key] for key, dt in now_steps if key in learned]
        if ratios:
            scale = self._typical(ratios)
        if base is None and learned:
            base = statistics.median(v / shape(key) for key, v in learned.items())
        if base is None:
            return None

        total = 0.0
        for pct in range(max(0, level), 100):
            key = self._charge_key(pct)
            step = learned[key] * scale if key in learned else base * shape(key)
            if pct == level and current and current[-1][1] == level and current[-1][3]:
                # Part of this percent is done already (the last one takes over an hour)
                step = max(step * 0.1, step - max(0.0, now - current[-1][0]))
            total += step
        return total
