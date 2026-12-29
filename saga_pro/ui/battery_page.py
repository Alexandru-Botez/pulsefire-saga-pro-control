"""
Battery page. On the left, the read-outs: the level now, time left (or to full), the average
drain with a row for each lights setting under it, and the last full charge. On the right, the
level over the last 7 / 14 / 30 / 90 days, going on past "now" as a dashed forecast to empty
(or full), or over the last year folded into rows of three months (a click on a row opens those
months like the 90 days); under it a card with a switch between the battery's health (charge cycles,
how long a full battery lasts, the drain week by week or month by month with the same settings) and
the last charges. The battery notifications are on the Settings page (and in the tray icon's
menu).

Everything comes from readings the app makes anyway (battery_estimate.BatteryHistory): nothing
extra is asked of the mouse.
"""

from __future__ import annotations

import time
import tkinter as tk
from typing import TYPE_CHECKING, Callable, Dict, List, Optional, Sequence, Tuple

from . import theme
from ..battery_estimate import MOUSE_OFF, Charge, Estimate, Gap
from ..device.protocol import BatteryInfo, ChargeStatus
from .gfx import Image, StrokeLayer, mix, rgb_to_hex, sd_circle
from .performance_page import TITLE_H, page_title
from .widgets import Segmented, Tile, Tooltip, Ui, make_label, panel

if TYPE_CHECKING:
    from ..app import SagaProApp

RANGES = ((7, "7 days"), (14, "14 days"), (30, "30 days"), (90, "90 days"), (365, "1 year"))
AXIS_H = 34                     # the calendar under the chart: two rows
GAP = 10
LEFT_W = 200                    # the read-outs column
TILE_H = 66                     # Now, Time left
DRAIN_H = 122                   # Average drain, with a row for each lights setting
DRAIN_SCALE = 30.0              # %/day a full bar is (more if one setting uses more)
FULL_H = 70                     # Last full (whatever is left of the column)
BOTTOM_H = 128                  # the Health / Charges card, under the chart
CHARGE_ROWS = 3
FUTURE_MIN, FUTURE_MAX = 0.12, 0.35   # part of the chart width past "now" for a forecast
FOLD_ROWS, FOLD_MONTHS = 4, 3   # the year: 12 months folded into 4 rows of 3
LIGHTS = (("off", "Off"), ("dim", "Dim"), ("bright", "On"))   # usage_profile() classes, bar labels
HEALTH_POINTS = 12              # weeks or months on the health line
WEAR_MIN_WEEKS = 8              # before that a rising drain says more about the use than about wear


def short_duration(seconds: Optional[float]) -> str:
    """'45 min', '2 h 05', '3.9 d' for the charges table."""
    if seconds is None:
        return "—"
    minutes = int(round(max(0.0, seconds) / 60))
    if minutes < 60:
        return f"{minutes} min"
    if minutes < 48 * 60:
        h, m = divmod(minutes, 60)
        return f"{h} h {m:02d}"
    return f"{minutes / 1440:.1f} d"


def gap_name(gap: Gap) -> str:
    return "Mouse off" if gap.kind == MOUSE_OFF else "PC off"


def gap_duration(seconds: float) -> str:
    """'3 d 11 h', '2 d'."""
    days, hours = divmod(int(round(seconds / 3600)), 24)
    return f"{days} d {hours} h" if hours else f"{days} d"


def future_label(t: float, now: float) -> str:
    """'18:30' later today, 'Fri 12' on another day: when the forecast reaches empty or full."""
    lt, ln = time.localtime(t), time.localtime(now)
    if (lt.tm_year, lt.tm_yday) == (ln.tm_year, ln.tm_yday):
        return time.strftime("%H:%M", lt)
    return f"{time.strftime('%a', lt)} {lt.tm_mday}"


def day_label(t: float, now: float) -> str:
    lt, ln = time.localtime(t), time.localtime(now)
    if (lt.tm_year, lt.tm_yday) == (ln.tm_year, ln.tm_yday):
        return "Today"
    yesterday = time.localtime(now - 86400)
    if (lt.tm_year, lt.tm_yday) == (yesterday.tm_year, yesterday.tm_yday):
        return "Yesterday"
    return time.strftime("%d %b", lt).lstrip("0")


def when_label(t: float) -> str:
    """'Tue 3 Dec · 18:40', for the pointer on the chart."""
    lt = time.localtime(t)
    return f"{time.strftime('%a', lt)} {lt.tm_mday} {time.strftime('%b', lt)} · {time.strftime('%H:%M', lt)}"


def months_label(start: float, end: float) -> str:
    """'Apr – Jun 2026', 'Nov 2025 – Jan 2026': the months from `start` until `end`."""
    a, b = time.localtime(start), time.localtime(_month_start(end, -1))
    if a.tm_year == b.tm_year:
        return f"{time.strftime('%b', a)} – {time.strftime('%b', b)} {b.tm_year}"
    return f"{time.strftime('%b', a)} {a.tm_year} – {time.strftime('%b', b)} {b.tm_year}"


LOW_LINE = rgb_to_hex(mix(theme.SURFACE, theme.DANGER, 0.55))     # the 20 % line
HATCH = rgb_to_hex(mix(theme.SURFACE, theme.TEXT, 0.09))           # time with no data


FADE_STEPS = 24
FADE_TO = 0.85                      # how far the forecast's color goes towards the card's at its end


def _fade_line(layer: StrokeLayer, a: Tuple[float, float], b: Tuple[float, float], color: str,
               width: float) -> None:
    """A line from a to b in `color` that fades out towards b: the forecast, less sure further on."""
    (xa, ya), (xb, yb) = a, b
    for k in range(FADE_STEPS):
        f0, f1 = k / FADE_STEPS, (k + 1) / FADE_STEPS
        c = rgb_to_hex(mix(color, theme.SURFACE, FADE_TO * f0))
        layer.polyline([(xa + (xb - xa) * f0, ya + (yb - ya) * f0), (xa + (xb - xa) * f1, ya + (yb - ya) * f1)],
                       c, width)


def _until_now(curve, cols: list, now: float) -> list:
    """The columns with the last one at the level of `now`, not of its middle: on a long view a
    column is an hour or more, and a charge just begun would be missing from the line."""
    if not cols or cols[-1][1] is None:
        return cols
    t, _v, lo, hi, _plugged = cols[-1]
    _t, level, _lo, _hi, plugged = curve(now, now + 1, 1)[0]
    return cols[:-1] + [(t, level, lo, hi, plugged)]


def _midnight(t: float) -> float:
    lt = time.localtime(t)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))


def _next_day(t: float) -> float:
    lt = time.localtime(t)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + 1, 0, 0, 0, 0, 0, -1))


def _month_start(t: float, add: int = 0) -> float:
    lt = time.localtime(t)
    m = lt.tm_mon - 1 + add
    return time.mktime((lt.tm_year + m // 12, m % 12 + 1, 1, 0, 0, 0, 0, 0, -1))


class LevelChart(tk.Canvas):
    """The battery level over time as a smooth line (anti-aliased: gfx.StrokeLayer) with the area
    under it, blue while plugged in, over a red band under 20 %; past "now" a dashed forecast
    to empty (or full) on the same time scale. Under it a calendar: each day's number with the
    month when it changes (over a year: the months, with the year). A day or more without
    readings is hatched and named ("PC off · 3 d 11 h"), with the line cut there. Pointing at it
    shows the time and the level there."""

    def __init__(self, parent: tk.Misc, ui: Ui, width: int, height: int) -> None:
        self.ui = ui
        px = ui.px
        self._cw, self._plot_h = px(width), px(height)
        self._x0 = max(px(34), ui.measure("100%", "label") + px(10))
        self._x1, self._top = px(width) - px(6), px(8)
        super().__init__(parent, width=self._cw, height=self._plot_h + px(AXIS_H), bg=theme.SURFACE,
                         highlightthickness=0, bd=0)
        self._img: Optional[tk.PhotoImage] = None          # the line layer, kept alive
        self._view: Optional[tuple] = None                   # (start, now, end, columns, forecast, x of now)
        self._zoomed = False                                 # the forecast on a scale of its own
        self.points = 0                                      # columns with data (tests)
        self.first_data: Optional[float] = None              # time of the first one (tests)
        self.forecast: Optional[Tuple[str, bool, str]] = None   # (kind, gets there, label) (tests)
        self.axis_texts: List[str] = []                      # day numbers or months (tests)
        self._day_items: List[Tuple[int, float, float]] = []   # day numbers: item, left, right
        self.axis_rows: List[str] = []                       # months or years, second row (tests)
        self.hover_text = ""                                 # (tests)
        # The year, folded: a row per 3 months under a strip with their names,
        # (start, end, top, bottom, columns, x of t, y of level, top of the names)
        self._rows: List[tuple] = []
        self._row_gap = px(4)
        self._now = 0.0
        self._gaps: List[Gap] = []
        self.gap_dots = 0                                    # the readings around them (tests)
        self.gap_labels: List[str] = []                      # one a gap in sight, "" when too thin (tests)
        self._forecast: Optional[Tuple[str, float, int]] = None
        self.hover_row: Optional[int] = None                 # (tests)
        self.on_open: Optional[Callable[[float, float], None]] = None   # a row clicked: its months
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda _e: self._hide_hover())
        self.bind("<Button-1>", self._on_click)

    def _x(self, t: float) -> float:
        start, now, end, _cols, _fc, xn = self._view
        if t <= now or end <= now:
            return self._x0 + (xn - self._x0) * (t - start) / (now - start)
        return xn + (self._x1 - xn) * (t - now) / (end - now)

    def _t(self, x: float) -> float:
        start, now, end, _cols, _fc, xn = self._view
        if x <= xn or end <= now:
            return start + (x - self._x0) / max(1.0, xn - self._x0) * (now - start)
        return now + (x - xn) / max(1.0, self._x1 - xn) * (end - now)

    def _y(self, level: float) -> float:
        return self._top + (self._plot_h - self._top) * (1 - max(0.0, min(100.0, level)) / 100)

    def set_view(self, curve, start: float, now: float, end: float, now_share: float = 1.0,
                 forecast: Optional[Tuple[str, float, int]] = None, gaps: Sequence[Gap] = ()) -> None:
        """`curve(start, end, n)`: BatteryHistory.level_curve, `gaps`: BatteryHistory.gaps(). The chart shows the past from
        `start` to `now` on the first `now_share` of its width, then until `end` (when
        `forecast` = (kind, seconds, level now)) a dashed line to empty ("left") or full
        ("to_full"): on the same time scale when the shares match, else zoomed in."""
        self.delete("plot")
        self._hide_hover()
        self._rows = []
        self._gaps, self.gap_labels, self.gap_dots = list(gaps), [], 0
        self.configure(cursor="")
        ui, px = self.ui, self.ui.px
        x0, x1, h = self._x0, self._x1, self._plot_h
        xn = x0 + (x1 - x0) * now_share
        past_scale = (xn - x0) / (now - start)
        self._zoomed = end > now and abs((x1 - xn) / (end - now) - past_scale) > 0.05 * past_scale
        self._now = now
        self._view = (start, now, end, [], forecast, xn)
        n = max(1, int(round(xn - x0)))
        cols = _until_now(curve, curve(start, now, n), now)
        self._view = (start, now, end, cols, forecast, xn)
        y20 = self._y(theme.LOW_BATTERY_PCT)
        first_k = next((k for k, c in enumerate(cols) if c[1] is not None), None)
        no_data_x = x0 + first_k if first_k is not None else xn          # where the history starts
        in_gap = self._gap_at(start) is not None            # it starts earlier: a gap, not "no data yet"
        if no_data_x > x0 + px(4) and not in_gap:           # before it: hatched, not "empty battery"
            self._hatch(x0, self._top, no_data_x, h)
        days = self._draw_axis(start, now, end)
        if days is not None:                                # today, a shade lighter
            self.create_rectangle(days[0], self._top - px(4), days[1], h, width=0,
                                  fill=rgb_to_hex(mix(theme.SURFACE, theme.TEXT, 0.035)), tags=("plot",))
        runs = self._runs(cols, x0, self._y)
        if runs and cols[-1][1] is not None:                # end the line at "now", exactly
            last = runs[-1][-1]
            runs[-1].append((self._x(now), last[1], last[2], last[3], last[4]))
        self._draw_area(runs, h, y20, self._y, band=1 / past_scale > 3 * 3600)   # long views: a column is hours
        # Grid and levels
        grid = rgb_to_hex(mix(theme.SURFACE, theme.TEXT, 0.07))
        for level in (100, 50, theme.LOW_BATTERY_PCT):
            y = self._y(level)
            if level == theme.LOW_BATTERY_PCT:              # low battery: a red dashed line
                self.create_line(x0, y, x1, y, fill=LOW_LINE, dash=(3, 3), tags=("plot",))
            else:
                self.create_line(x0, y, x1, y, fill=grid, tags=("plot",))
            self.create_text(x0 - px(6), y, text=f"{level}%", anchor="e", font=ui.font("label"), fill=theme.MUTED,
                             tags=("plot",))
        self.create_line(x0, h, x1, h, fill=theme.TRACK, tags=("plot",))
        # The line and the forecast, smooth
        layer = StrokeLayer(self._cw, h + 1)
        width = max(1.5, 2 * ui.scale)
        self._stroke(layer, runs, width)
        for gap in self._gaps:                              # a dot on each side: the readings around it
            before = [k for k, c in enumerate(cols) if c[0] <= gap.start][-1:]
            after = [k for k, c in enumerate(cols) if c[0] >= gap.end][:1]
            for k in before + after:
                if cols[k][1] is not None:
                    layer.polyline([(x0 + k + 0.5, self._y(cols[k][1]))],
                                   theme.INFO if cols[k][4] else theme.SUCCESS, 3 * width)
                    self.gap_dots += 1
        self.points = sum(len(r) for r in runs) - (1 if runs else 0)
        self.first_data = next((t for t, v, *_ in cols if v is not None), None)
        self.forecast = None
        if forecast is not None and end > now:
            self._draw_forecast(layer, forecast, now, end, width)
        self._img = tk.PhotoImage(data=layer.png_base64(veil=theme.SURFACE))
        self.create_image(0, 0, anchor="nw", image=self._img, tags=("plot",))
        if end > now:                                       # the line between past and forecast
            xn = self._x(now)
            self.create_line(xn, self._top - px(4), xn, h, fill=theme.BORDER_STRONG, dash=(2, 3), tags=("plot",))
            wn, hn = ui.measure("Now", "label"), ui.linespace("label")
            self.create_rectangle(xn + px(1), 0, xn + wn + px(7), hn, width=0, fill=theme.SURFACE, tags=("plot",))
            self.create_text(xn + px(4), 0, text="Now", anchor="nw", font=ui.font("label"), fill=theme.TEXT_2,
                             tags=("plot",))
        self._draw_gaps(start, now, self._x, self._top, h)
        if not in_gap and (not runs or (runs[0][0][0] - x0) > (x1 - x0) * 0.3):   # mostly empty: say why
            right = runs[0][0][0] if runs else self._x(now)
            self._note((x0 + right) / 2, (self._top + h) / 2, "No data yet" if not runs else "No data before this")
        self.tag_raise("forecast_label")

    # ---- times without readings ----------------------------------------------------------

    def _gap_at(self, t: float) -> Optional[Gap]:
        return next((g for g in self._gaps if g.start < t < g.end), None)

    def _draw_gaps(self, start: float, end: float, x_of, top: float, base: float) -> None:
        """Each gap between `start` and `end` hatched, with its name and how long it was if they fit."""
        ui, px = self.ui, self.ui.px
        for gap in self._gaps:
            a, b = max(start, gap.start), min(end, gap.end)
            if b <= a:
                continue
            xa, xb = x_of(a), x_of(b)
            self._hatch(xa, top, xb, base)
            name = gap_name(gap)
            until = min(gap.end, self._now)
            text = next((t for t in (f"{name} · {gap_duration(until - gap.start)}", name)
                         if ui.measure(t, "label") + px(20) <= xb - xa), "")
            self.gap_labels.append(text)
            if text:
                self._note((xa + xb) / 2, (top + base) / 2, text)

    # ---- the line, the area under it ----------------------------------------------------

    def _hatch(self, xa: float, top: float, xb: float, bottom: float) -> None:
        """Thin diagonal lines over a time with no data, so it doesn't read as an empty battery."""
        step, span = self.ui.px(8), bottom - top
        k = xa - span
        while k < xb:
            sx, sy = (xa, bottom - (xa - k)) if k < xa else (k, bottom)
            ex, ey = (xb, bottom - (xb - k)) if k + span > xb else (k + span, top)
            if ex > sx:
                self.create_line(sx, sy, ex, ey, fill=HATCH, tags=("plot",))
            k += step

    def _note(self, x: float, y: float, text: str) -> None:
        """A muted note over the chart, on a patch of the card's color (clear of the hatching)."""
        px, ui = self.ui.px, self.ui
        w, h = ui.measure(text, "label"), ui.linespace("label")
        self.create_rectangle(x - w / 2 - px(8), y - h / 2 - px(3), x + w / 2 + px(8), y + h / 2 + px(3), width=0,
                              fill=theme.SURFACE, tags=("plot",))
        self.create_text(x, y, text=text, font=ui.font("label"), fill=theme.MUTED, tags=("plot",))

    @staticmethod
    def _runs(cols, x0: float, y_of) -> List[List[Tuple[float, float, Optional[float], Optional[float], bool]]]:
        """Runs of columns with data (none before the history starts): (x, y, lowest, highest,
        plugged in) per column."""
        runs: List[List[Tuple[float, float, Optional[float], Optional[float], bool]]] = []
        for k, (_t, v, lo, hi, plugged) in enumerate(cols):
            if v is None:
                if runs and runs[-1]:
                    runs.append([])
                continue
            if not runs:
                runs.append([])
            runs[-1].append((x0 + k + 0.5, y_of(v), lo, hi, plugged))
        return [r for r in runs if r]

    def _draw_area(self, runs, base: float, y20: float, y_of, band: bool) -> None:
        """The area under the line, green, red where the level was under 20 %, and, when a
        column is hours, how far the level went up and down in it."""
        area = rgb_to_hex(mix(theme.SURFACE, theme.SUCCESS, 0.12))
        area_low = rgb_to_hex(mix(theme.SURFACE, theme.DANGER, 0.18))
        swing = rgb_to_hex(mix(theme.SURFACE, theme.SUCCESS, 0.2))
        for run in runs:
            xa, xb = run[0][0], run[-1][0]
            self.create_polygon([(xa, base)] + [(x, y + 1) for x, y, *_ in run] + [(xb, base)],
                                fill=area, outline="", tags=("plot",))
            low: list = []
            for p in run + [None]:                          # stretches under 20 %, in red
                if p is not None and p[1] > y20:
                    low.append(p)
                    continue
                if low:
                    pts = [(x, y + 1) for x, y, *_ in low]
                    if len(pts) == 1:
                        pts = [(pts[0][0] - 0.5, pts[0][1]), (pts[0][0] + 0.5, pts[0][1])]
                    self.create_polygon([(pts[0][0], base)] + pts + [(pts[-1][0], base)], fill=area_low,
                                        outline="", tags=("plot",))
                    low = []
            if band:
                hi_pts = [(x, y_of(hi)) for x, _y, _lo, hi, _p in run if hi is not None]
                lo_pts = [(x, y_of(lo)) for x, _y, lo, _hi, _p in run if lo is not None]
                if len(hi_pts) > 1:
                    self.create_polygon(hi_pts + lo_pts[::-1], fill=swing, outline="", tags=("plot",))

    @staticmethod
    def _stroke(layer: StrokeLayer, runs, width: float) -> None:
        """The line, smooth: green on battery, blue while plugged in. A stretch from a point on
        battery to one plugged in (or back) is blue if it goes up: the level rises only on the
        cable, so a charge shorter than a few columns is blue all the way up."""
        def color(a, b) -> str:
            if a[4] == b[4]:
                plugged = a[4]
            else:
                plugged = b[1] < a[1]                       # y grows downwards: going up
            return theme.INFO if plugged else theme.SUCCESS

        for run in runs:
            if len(run) == 1:
                layer.polyline([(run[0][0], run[0][1])], theme.INFO if run[0][4] else theme.SUCCESS, width)
                continue
            seg, now = [run[0]], color(run[0], run[1])
            for a, b in zip(run, run[1:]):
                c = color(a, b)
                if c != now:                                # another color from here
                    layer.polyline([(x, y) for x, y, *_ in seg], now, width)
                    seg, now = [a], c
                seg.append(b)
            layer.polyline([(x, y) for x, y, *_ in seg], now, width)

    # ---- the year, folded ---------------------------------------------------------------

    def set_year(self, curve, now: float, forecast: Optional[Tuple[str, float, int]] = None,
                 gaps: Sequence[Gap] = ()) -> None:
        """The last 12 months (this one last) in 4 rows of 3, each row the line view on its own
        scale: the area, blue while plugged in, the red band under 20 %, each month named where
        it starts. In the last row the forecast goes on in the rest of this month. Clicking a
        row with data calls on_open(start, end) with its months."""
        self.delete("plot")
        self._hide_hover()
        ui, px = self.ui, self.ui.px
        self._view, self._zoomed = None, False
        self._now, self._forecast = now, forecast
        self._gaps, self.gap_labels = list(gaps), []
        x0, x1 = px(2), self._x1
        total = self._plot_h + px(AXIS_H)
        gap, strip = self._row_gap, ui.linespace("tiny")
        row_h = (total - gap * (FOLD_ROWS - 1)) / FOLD_ROWS
        first = _month_start(now, 1 - FOLD_ROWS * FOLD_MONTHS)
        grid = rgb_to_hex(mix(theme.SURFACE, theme.TEXT, 0.07))
        layer = StrokeLayer(self._cw, int(total) + 1)
        width = max(1.5, 2 * ui.scale)
        self._rows = []
        self.points, self.first_data, self.forecast = 0, None, None
        self.axis_texts, self.axis_rows = [], []
        empty_rows = 0                                      # rows with no data before the first one with some
        for r in range(FOLD_ROWS):
            start = _month_start(first, r * FOLD_MONTHS)
            end = _month_start(first, (r + 1) * FOLD_MONTHS)
            names = r * (row_h + gap)
            top, base = names + strip, names + row_h

            def y_of(v: float, top: float = top, base: float = base) -> float:
                return base - (base - top - px(1)) * max(0.0, min(100.0, v)) / 100

            def x_of(t: float, start: float = start, end: float = end) -> float:
                return x0 + (x1 - x0) * (t - start) / (end - start)

            n = max(0, int(round(x_of(min(end, now)) - x0)))
            cols = curve(start, min(end, now), n) if n else []
            if start <= now < end:
                cols = _until_now(curve, cols, now)
            self._rows.append((start, end, top, base, cols, x_of, y_of, names))
            y20 = y_of(theme.LOW_BATTERY_PCT)
            self.create_line(x0, y20, x1, y20, fill=LOW_LINE, dash=(3, 3), tags=("plot",))
            if self.first_data is None and self._gap_at(start) is None:   # no data yet: hatched up to where it starts
                k = next((k for k, c in enumerate(cols) if c[1] is not None), None)
                right = x0 + k if k is not None else x_of(min(end, now))
                if right > x0 + px(4):
                    self._hatch(x0, top, right, base)
            months = []
            m = start
            while m < end:
                if m > start:
                    self.create_line(x_of(m), names + px(1), x_of(m), base, fill=grid, tags=("plot",))
                months.append(m)
                m = _month_start(m, 1)
            runs = self._runs(cols, x0, y_of)
            if runs and start <= now < end and cols[-1][1] is not None:   # end the line at "now", exactly
                last = runs[-1][-1]
                runs[-1].append((x_of(now), last[1], last[2], last[3], last[4]))
            self._draw_area(runs, base, y20, y_of, band=(end - start) / (x1 - x0) > 3 * 3600)
            for m in months:                                # each month's name where it starts
                lt = time.localtime(m)
                name = time.strftime("%b", lt) + (f" {lt.tm_year}" if lt.tm_mon == 1 or m == first else "")
                fg = theme.TEXT if m <= now < _month_start(m, 1) else theme.MUTED
                self.create_text(x_of(m) + px(4), names + strip / 2, text=name, anchor="w", font=ui.font("tiny"),
                                 fill=fg, tags=("plot",))
                self.axis_texts.append(name)
            self.create_line(x0, base, x1, base, fill=theme.TRACK, tags=("plot",))
            self._stroke(layer, runs, width)
            self._draw_gaps(start, min(end, now), x_of, top, base)
            self.points += sum(len(run) for run in runs)
            if self.first_data is None:
                self.first_data = next((t for t, v, *_ in cols if v is not None), None)
                empty_rows += self.first_data is None
            if any(c[1] is not None for c in cols):          # a row with data opens on a click: say so
                self.create_text(x1, names + strip / 2, text="›", anchor="e", font=ui.font("label"),
                                 fill=theme.MUTED, tags=("plot", "open_hint"))
            if start <= now < end:
                xn = x_of(now)
                self.create_line(xn, top, xn, base, fill=theme.BORDER_STRONG, dash=(2, 3), tags=("plot",))
                if forecast is not None:
                    self._draw_row_forecast(layer, forecast, now, end, x_of, y_of, width)
        if empty_rows:                                      # say why the first rows are empty
            text = "No data yet" if self.first_data is None else "No data before " + time.strftime(
                "%d %b", time.localtime(self.first_data)).lstrip("0")
            rows = FOLD_ROWS if self.first_data is None else empty_rows
            _s, _e, top, base, *_rest = self._rows[(rows - 1) // 2]      # in the middle one of them
            self._note((x0 + x1) / 2, (top + base) / 2, text)
        self._img = tk.PhotoImage(data=layer.png_base64(veil=theme.SURFACE))
        self.create_image(0, 0, anchor="nw", image=self._img, tags=("plot",))

    def _draw_row_forecast(self, layer: StrokeLayer, forecast: Tuple[str, float, int], now: float, end: float,
                           x_of, y_of, width: float) -> None:
        """Fading out towards empty (or full) in the rest of this month."""
        px = self.ui.px
        kind, seconds, level = forecast
        target = 100 if kind == "to_full" else 0
        t_end = now + seconds
        reached = t_end <= end
        if reached:
            xe, ye = x_of(t_end), y_of(target)
        else:
            xe, ye = x_of(end), y_of(level + (target - level) * (end - now) / seconds)
        color = theme.INFO if kind == "to_full" else theme.battery_color(level)
        _fade_line(layer, (x_of(now), y_of(level)), (xe, ye), color, width)
        self.forecast = (kind, reached, future_label(t_end, now))

    def row_at(self, y: float) -> Optional[int]:
        """The folded row at y (the gap between two rows split between them)."""
        for i, (_s, _e, _top, base, *_rest, names) in enumerate(self._rows):
            if names - self._row_gap / 2 <= y <= base + self._row_gap / 2:
                return i
        return None

    def open_row(self, r: int) -> None:
        """As when clicking row r: its months, if it has data."""
        start, end, _top, _base, cols, *_rest = self._rows[r]
        if self.on_open is not None and any(c[1] is not None for c in cols):
            self.on_open(start, end)

    def _on_click(self, e: tk.Event) -> None:
        r = self.row_at(e.y) if self._rows else None
        if r is not None:
            self.open_row(r)

    def _draw_forecast(self, layer: StrokeLayer, forecast: Tuple[str, float, int], now: float, end: float,
                       width: float) -> None:
        """The line goes on in the battery's color and fades out towards the day it should be
        empty (or full), marked by a thin dotted line, the day named in the calendar under it
        ("Sun 13"); a day past the chart's end is named at its right edge ("Sun 13 →")."""
        kind, seconds, level = forecast
        full = kind == "to_full"
        target = 100 if full else 0
        color = theme.INFO if full else theme.battery_color(level)
        t_end = now + seconds
        reached = t_end <= end
        if not reached:                                     # off the chart: where the line leaves it
            frac = (end - now) / seconds
            xe, ye = self._x(end), self._y(level + (target - level) * frac)
        else:
            xe, ye = self._x(t_end), self._y(target)
        xn, yn = self._x(now), self._y(level)
        _fade_line(layer, (xn, yn), (xe, ye), color, width)
        day = future_label(t_end, now) + ("" if reached else " →")
        if reached:
            self.create_line(xe, self._top, xe, self._plot_h, fill=rgb_to_hex(mix(theme.SURFACE, color, 0.45)),
                             dash=(2, 3), tags=("plot",))
        self._day_in_calendar(xe if reached else self._x1, day, color, centered=reached)
        self.forecast = (kind, reached, ("Full " if full else "Empty ") + day)

    def _day_in_calendar(self, x: float, text: str, color: str, centered: bool) -> None:
        """The forecast's day in the row of day numbers, in the forecast's color, under the dotted
        line (or at the chart's right edge when the day is past it); the day numbers it would
        cover make room."""
        ui, px = self.ui, self.ui.px
        w = ui.measure(text, "label")
        left = min(max(x - w / 2, self._x0), self._x1 - w) if centered else self._x1 - w
        gap = px(4)
        for item, a, b in self._day_items:
            if b > left - gap and a < left + w + gap:
                there = self.itemcget(item, "text")
                self.delete(item)
                if there in self.axis_texts:
                    self.axis_texts.remove(there)
        self.create_text(left, self._plot_h + px(11), text=text, anchor="w", font=ui.font("label"),
                         fill=color, tags=("plot", "forecast_label"))

    # ---- the calendar under the chart --------------------------------------------------

    def _draw_axis(self, start: float, now: float, end: float) -> Optional[Tuple[float, float]]:
        """Day numbers (or 'Tue 3' when there is room), every day or every few days counted
        from today (every week over 90 days), the month on the second row when it changes.
        Returns today's x range for the shade over the chart."""
        ui, px = self.ui, self.ui.px
        x0, x1, h = self._x0, self._x1, self._plot_h
        row1, row2 = h + px(11), h + px(26)
        future_fg = theme.TEXT_OFF          # days to come: dimmer than the past, still readable
        tick = theme.DIM
        font = ui.font("label")
        self.axis_texts, self.axis_rows = [], []
        self._day_items = []                # (item, left, right) of each day number
        xn = self._view[5]
        day_w = (xn - x0) * 86400 / (now - start)
        today = _midnight(now)
        if self._zoomed:                                    # no calendar under a zoomed-in forecast
            end = now
        step = next((s for s in (1, 2, 3, 5, 7, 14, 28) if day_w * s >= px(22)), 28)
        weekday = day_w >= px(46)
        today_x = None
        d = _midnight(start)
        first_month_x = None
        while d < end:
            nd = _next_day(d)
            xa, xb = self._x(d), (min(self._x(nd), xn) if self._zoomed else self._x(nd))
            va, vb = max(xa, x0), min(xb, x1)
            lt = time.localtime(d)
            index = int(round((d - today) / 86400))
            if x0 <= xa <= x1 and day_w >= px(5):
                self.create_line(xa, h, xa, h + px(4), fill=tick, tags=("plot",))
            if index == 0 and vb > va:
                today_x = (va, vb)
            if index % step == 0 and vb - va >= 0.6 * (xb - xa):
                text = f"{time.strftime('%a', lt)} {lt.tm_mday}" if weekday else str(lt.tm_mday)
                fg = theme.TEXT if index == 0 else (future_fg if index > 0 else theme.MUTED)
                item = self.create_text((va + vb) / 2, row1, text=text, font=font, fill=fg, tags=("plot",))
                w = ui.measure(text, "label")
                self._day_items.append((item, (va + vb - w) / 2, (va + vb + w) / 2))
                self.axis_texts.append(text)
            if lt.tm_mday == 1 and xa > x0 + px(2) and xa < x1:   # a new month, in the month row only
                self.create_line(xa, row2 - px(7), xa, row2 + px(7), fill=tick, tags=("plot",))
                self.create_text(xa + px(4), row2, text=time.strftime("%b", lt), anchor="w", font=font,
                                 fill=theme.MUTED, tags=("plot",))
                self.axis_rows.append(time.strftime("%b", lt))
                if first_month_x is None:
                    first_month_x = xa
            d = nd
        if first_month_x is None or first_month_x > x0 + px(34):   # the month of the first day
            name = time.strftime("%b", time.localtime(max(start, _midnight(start))))
            self.create_text(x0, row2, text=name, anchor="w", font=font, fill=theme.MUTED, tags=("plot",))
            self.axis_rows.insert(0, name)
        return today_x

    # ---- pointing at the chart ---------------------------------------------------------

    def _hide_hover(self) -> None:
        self.delete("hover")
        self.hover_text = ""
        self.hover_row = None

    def _dot(self, color: str) -> tk.PhotoImage:
        r = self.ui.px(4)
        size = 2 * r + 3

        def make() -> Image:
            im = Image(size, size)
            im.fill(sd_circle(size / 2, size / 2, r), color)
            im.fill(sd_circle(size / 2, size / 2, r - max(1, self.ui.px(1.5))), theme.SURFACE)
            im.fill(sd_circle(size / 2, size / 2, r - max(1, self.ui.px(2.5))), color)
            return im
        return self.ui.gfx_image(("chart_dot", color, size), make)

    def show_at(self, x: float, y: Optional[float] = None) -> None:
        """The time and level at x (in the folded year: in the row at y), as when pointing there."""
        self._hide_hover()
        if self._rows:
            self._show_row(x, y)
            return
        if self._view is None or not self._x0 <= x <= self._x1:
            return
        start, now, end, cols, forecast, _xn = self._view
        px = self.ui.px
        t = self._t(x)
        if t <= now:
            k = min(len(cols) - 1, max(0, int(x - self._x0)))
            if not cols or cols[k][1] is None:
                self._show_gap(x, t, self._top - px(4), self._plot_h, px(2))
                return
            level, plugged = cols[k][1], cols[k][4]
            text = f"{when_label(t)} · {level:.0f}%" + (" · charging" if plugged else "")
            color = theme.INFO if plugged else theme.SUCCESS
        elif forecast is not None:
            kind, seconds, lv = forecast
            target = 100 if kind == "to_full" else 0
            if t > now + seconds:
                return
            level = lv + (target - lv) * (t - now) / seconds
            text = f"{when_label(t)} · {level:.0f}% · forecast"
            color = theme.INFO if kind == "to_full" else theme.battery_color(int(level))
        else:
            return
        ui, px = self.ui, self.ui.px
        y = self._y(level)
        self.create_line(x, self._top - px(4), x, self._plot_h, fill=theme.MUTED, tags=("hover",))
        self.create_image(x, y, image=self._dot(color), tags=("hover",))
        w = ui.measure(text, "label") + px(14)
        bx = x + px(10) if x + px(10) + w <= self._cw else x - px(10) - w
        by = px(2) if y > px(40) else self._plot_h - px(24)
        self.create_rectangle(bx, by, bx + w, by + px(20), fill=theme.SURFACE_2, outline=theme.BORDER_STRONG,
                              tags=("hover",))
        self.create_text(bx + px(7), by + px(10), text=text, anchor="w", font=ui.font("label"), fill=theme.TEXT,
                         tags=("hover",))
        self.hover_text = text

    def _show_gap(self, x: float, t: float, top: float, base: float, by: float) -> None:
        """Pointing at a time without readings: how long it was, and from when to when."""
        gap = self._gap_at(t)
        if gap is None:
            return
        ui, px = self.ui, self.ui.px
        ongoing = gap.end > self._now
        text = (f"{gap_name(gap)} {gap_duration(min(gap.end, self._now) - gap.start)} · {when_label(gap.start)}"
                f" – {'now' if ongoing else when_label(gap.end)}")
        self.create_line(x, top, x, base, fill=theme.MUTED, tags=("hover",))
        w = ui.measure(text, "label") + px(14)
        bx = max(0, min(x + px(10), self._cw - w - 1))
        self.create_rectangle(bx, by, bx + w, by + px(20), fill=theme.SURFACE_2, outline=theme.BORDER_STRONG,
                              tags=("hover",))
        self.create_text(bx + px(7), by + px(10), text=text, anchor="w", font=ui.font("label"), fill=theme.TEXT,
                         tags=("hover",))
        self.hover_text = text

    def _show_row(self, x: float, y: Optional[float]) -> None:
        """In the folded year: the row under the pointer outlined (a click opens it), and the time
        and level at x in it."""
        r = len(self._rows) - 1 if y is None else self.row_at(y)
        x0, x1 = self.ui.px(2), self._x1
        if r is None or not x0 <= x <= x1:
            return
        ui, px = self.ui, self.ui.px
        start, end, top, base, cols, x_of, y_of, names = self._rows[r]
        has_data = any(c[1] is not None for c in cols)
        self.configure(cursor="hand2" if has_data else "")
        self.hover_row = r
        if has_data:
            self.create_rectangle(x0 - px(1), names, x1 + px(1), base + px(2), outline=theme.BORDER_STRONG,
                                  tags=("hover",))
        t = start + (x - x0) / (x1 - x0) * (end - start)
        level = None
        if t <= self._now:
            k = int(x - x0)
            if 0 <= k < len(cols) and cols[k][1] is not None:
                level, plugged = cols[k][1], cols[k][4]
                text = f"{when_label(t)} · {level:.0f}%" + (" · charging" if plugged else "")
                color = theme.INFO if plugged else theme.SUCCESS
        elif self._forecast is not None:
            kind, seconds, lv = self._forecast
            if t <= self._now + seconds:
                level = lv + ((100 if kind == "to_full" else 0) - lv) * (t - self._now) / seconds
                text = f"{when_label(t)} · {level:.0f}% · forecast"
                color = theme.INFO if kind == "to_full" else theme.battery_color(int(level))
        if level is None:
            if t <= self._now:
                self._show_gap(x, t, top, base, names - px(22) if r > 0 else base + px(4))
            return
        yd = y_of(level)
        self.create_line(x, top, x, base, fill=theme.MUTED, tags=("hover",))
        self.create_image(x, yd, image=self._dot(color), tags=("hover",))
        w = ui.measure(text, "label") + px(14)
        bx = x + px(10) if x + px(10) + w <= self._cw else x - px(10) - w
        by = names - px(22) if r > 0 else base + px(4)     # over the row above (under the first): this one in sight
        self.create_rectangle(bx, by, bx + w, by + px(20), fill=theme.SURFACE_2, outline=theme.BORDER_STRONG,
                              tags=("hover",))
        self.create_text(bx + px(7), by + px(10), text=text, anchor="w", font=ui.font("label"), fill=theme.TEXT,
                         tags=("hover",))
        self.hover_text = text

    def _on_motion(self, e: tk.Event) -> None:
        self.show_at(e.x, e.y)


def round_rect(c: tk.Canvas, x0: float, y0: float, x1: float, y1: float, r: float, fill: str,
               tags: Tuple[str, ...] = ()) -> None:
    """A filled rectangle with round corners (Tk has none): two rectangles and four circles."""
    r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    if r < 1:
        c.create_rectangle(x0, y0, x1, y1, width=0, fill=fill, tags=tags)
        return
    c.create_rectangle(x0 + r, y0, x1 - r, y1, width=0, fill=fill, tags=tags)
    c.create_rectangle(x0, y0 + r, x1, y1 - r, width=0, fill=fill, tags=tags)
    for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r), (x0 + r, y1 - r), (x1 - r, y1 - r)):
        c.create_oval(cx - r, cy - r, cx + r, cy + r, width=0, fill=fill, tags=tags)


class BatteryPage:
    def __init__(self, parent: tk.Widget, ui: Ui, app: "SagaProApp", width: int, height: int) -> None:
        self.ui = ui
        self.app = app
        px = ui.px
        self.frame = tk.Frame(parent, bg=theme.BG, width=px(width), height=px(height))
        self.frame.pack_propagate(False)
        self.range_var = tk.IntVar(value=14)
        self._chart_key: Optional[tuple] = None
        self.months: Optional[Tuple[float, float]] = None   # a row of the year opened: (start, end)

        # Title row: state, range of the chart
        _row, right = page_title(self.frame, ui, "Battery")
        self.state_label = make_label(_row, ui, "", "body", theme.MUTED, theme.BG)
        self.state_label.pack(side="left", padx=(px(14), 0), pady=(px(4), 0))
        self.range_seg = Segmented(right, ui, list(RANGES), self.range_var,
                                   lambda _v: self.back_to_year(), width=330, height=28, bg=theme.BG)
        self.range_seg.pack(side="right")
        self.range_seg.bind("<Button-1>", self._range_clicked, add="+")

        body_h = height - TITLE_H - GAP
        body = tk.Frame(self.frame, bg=theme.BG)
        body.pack(fill="both", expand=True, pady=(px(GAP), 0))

        # Left: the read-outs, one under the other
        left = tk.Frame(body, bg=theme.BG, width=px(LEFT_W), height=px(body_h))
        left.pack(side="left", anchor="n")
        left.pack_propagate(False)
        full_h = body_h - TILE_H * 2 - DRAIN_H - 3 * GAP
        self.now_tile = Tile(left, ui, "Now", LEFT_W, TILE_H)
        self.left_tile = Tile(left, ui, "Time left", LEFT_W, TILE_H)
        self.drain_tile = Tile(left, ui, "Average drain", LEFT_W, DRAIN_H, text_height=TILE_H)   # value as in Now
        self.full_tile = Tile(left, ui, "Last full", LEFT_W, full_h)
        for i, t in enumerate((self.now_tile, self.left_tile, self.drain_tile, self.full_tile)):
            t.pack(pady=(0 if i == 0 else px(GAP), 0))
        self.drain_bars: List[Tuple[str, Optional[float], bool]] = []   # (lights, %/day, now) (tests)
        self._learning: set = set()            # lights settings used too little yet to tell
        self._by_profile: Dict[str, Optional[float]] = {}
        Tooltip(self.drain_tile, ui, self._drain_tip, width=300)

        # Right: the level over time, and under it health and the last charges
        right_w = width - LEFT_W - GAP
        col = tk.Frame(body, bg=theme.BG, width=px(right_w), height=px(body_h))
        col.pack(side="right", anchor="n")
        col.pack_propagate(False)
        chart_h = body_h - BOTTOM_H - GAP
        chart_card, chart_box = panel(col, ui, right_w, chart_h, padx=16, pady=12)
        chart_card.pack(anchor="n")
        hdr = tk.Frame(chart_box, bg=theme.SURFACE)
        hdr.pack(fill="x")
        self.chart_title = make_label(hdr, ui, "", "label", theme.MUTED, theme.SURFACE)
        self.chart_title.pack(side="left")
        self.back_link = make_label(hdr, ui, "← Year", "label", theme.INFO, theme.SURFACE)
        self.back_link.configure(cursor="hand2")
        self.back_link.bind("<Button-1>", lambda _e: self.back_to_year())   # "← Year", with 3 months open
        for text, color in (("Charging", theme.INFO), ("On battery", theme.SUCCESS)):
            make_label(hdr, ui, text, "label", theme.MUTED, theme.SURFACE).pack(side="right", padx=(px(5), px(10)))
            key = tk.Canvas(hdr, width=px(12), height=px(12), bg=theme.SURFACE, highlightthickness=0, bd=0)
            key.create_line(px(1), px(6), px(11), px(6), fill=color, width=max(2, px(2)), capstyle="round")
            key.pack(side="right")
        hdr.update_idletasks()
        plot_h = chart_h - 24 - 8 - AXIS_H - int(round(hdr.winfo_reqheight() / ui.scale))
        self.chart = LevelChart(chart_box, ui, right_w - 32, plot_h)
        self.chart.pack(pady=(px(8), 0))
        self.chart.on_open = self.open_months

        # Under it: health or the last charges, one at a time (the switch at the top right)
        info_card, info_box = panel(col, ui, right_w, BOTTOM_H, padx=14, pady=12)
        info_card.pack(pady=(px(GAP), 0))
        self.info = tk.Canvas(info_box, width=px(right_w - 28), height=px(BOTTOM_H - 24), bg=theme.SURFACE,
                              highlightthickness=0, bd=0)
        self.info.pack()
        self.tab_var = tk.IntVar(value=1)          # Charges first
        self.tab_seg = Segmented(info_box, ui, [(0, "Health"), (1, "Charges")], self.tab_var,
                                 lambda _v: self.refresh(), width=150, height=26)
        self.tab_seg.place(relx=1.0, x=0, y=0, anchor="ne")
        self.health_texts: Dict[str, str] = {}  # texts shown on Health (tests)
        self.charge_rows: List[tuple] = []      # texts shown on Charges (tests)
        self.charge_tags: List[str] = []        # (tests)
        self.charge_first = 0                   # the first charge shown: the wheel and ‹ › go through them all
        self._charges: List[Charge] = []
        self._gaps: List[Gap] = []
        self._now = 0.0
        self._spark: List[Tuple[float, float, float, float]] = []   # Health line: (x, y, time, %/d)
        self._spark_period = 30
        self.health_hover: Optional[str] = None  # what pointing at the line shows (tests)
        self.info.bind("<Motion>", self._on_info_motion)
        self.info.bind("<Leave>", lambda _e: self._show_spark_point(None))
        self.info.bind("<MouseWheel>", self._on_info_wheel)
        Tooltip(self.info, ui, self._info_tip, width=300)
        self.refresh()

    # ---- drawing --------------------------------------------------------------------

    def refresh(self) -> None:
        app = self.app
        hist = app.battery_history
        now = time.time()
        with app.state_lock:
            bat: Optional[BatteryInfo] = app.battery
            table = app.dpi_table
            asleep, connected = app.asleep, app.connected

        # State and the level now
        forecast: Optional[Tuple[str, float, int]] = None
        if bat is not None and not asleep and connected:
            charging = bat.charge == ChargeStatus.CHARGING
            color = theme.battery_color(bat.level, charging)
            arrow = {ChargeStatus.CHARGING: "▲ ", ChargeStatus.NOT_CHARGING: "▼ ",
                     ChargeStatus.FULLY_CHARGED: "■ "}.get(bat.charge, "")
            self.state_label.configure(text=arrow + bat.charge.label, fg=color)
            self.now_tile.set(f"{bat.level}%", f"{bat.voltage_mv / 1000:.2f} V · {bat.temperature_c} °C", color)
            est = hist.estimate(bat.level, bat.charge, table.polling_rate if table else None, now=now)
            self._show_estimate(est)
            if est is not None and est.seconds is not None and est.source == "use" and est.kind in ("left", "to_full"):
                forecast = (est.kind, max(60.0, est.seconds), bat.level)
        else:
            text, color = ("Asleep", theme.WARNING) if asleep else ("Not connected", theme.MUTED)
            self.state_label.configure(text=text, fg=color)
            self.now_tile.set("--", "Move the mouse to wake it" if asleep else "Waiting for the mouse",
                              theme.MUTED)
            self._show_estimate(None)

        drain = hist.drain_per_day(now)
        self._by_profile = hist.drain_by_profile(now)
        if drain is None:
            self.drain_tile.set("--", "Not enough data yet", theme.MUTED)
        else:
            self.drain_tile.set(f"{drain:.0f} %/d")       # the setting of now: its row, under it
        self._draw_drain_bars(hist.profile if drain is not None else None)

        charges = hist.charges(limit=None)
        last_full = hist.last_full()
        if last_full is None:
            self.full_tile.set("--", "Not seen yet", theme.MUTED)
        else:
            done = next((c for c in charges if c.start <= last_full), None)      # the charge that filled it
            if done is not None and done.took is not None:
                sub = f"{short_duration(done.took)} to charge"
            elif done is not None and done.done_by is not None:       # filled up with the PC off
                sub = time.strftime("Full by %H:%M", time.localtime(done.done_by))
            else:
                sub = time.strftime("At %H:%M", time.localtime(last_full))
            self.full_tile.set(day_label(last_full, now), sub)

        self._draw_chart(hist, now, forecast)
        self._charges, self._now, self._gaps = charges, now, hist.gaps()
        if self.tab == "health":
            self._draw_health(hist, charges, now)
        else:
            self._draw_charges(charges, now)

    def _draw_chart(self, hist, now: float, forecast: Optional[Tuple[str, float, int]]) -> None:
        """The last days with the forecast, the year folded, or 3 months of it."""
        days = self.range_var.get()
        months = self.months if days == 365 else None
        if months is not None:
            start, stop = months
            title = "Level · " + months_label(start, stop)
        else:
            start, stop = now - days * 86400.0, now
            title = "Level · last year · click a row to open it" if days == 365 else f"Level · last {days} days"
        self.chart_title.configure(text=title)
        if months is not None:
            self.back_link.pack(side="left", padx=(self.ui.px(10), 0))
        else:
            self.back_link.pack_forget()
        live = stop >= now                # "now" in the view: the forecast after it
        entries = hist.entries()
        key = (days, months, int(now // 60) if live else None, len(entries), entries[-1][:3] if entries else None,
               forecast and (forecast[0], int(forecast[1] // 60), forecast[2]))
        if key == self._chart_key:        # redrawn when something changed, at most once a minute
            return
        self._chart_key = key
        gaps = hist.gaps()
        if days == 365 and months is None:
            self.chart.set_year(hist.level_curve, now, forecast, gaps)
            return
        if not live:
            self.chart.set_view(hist.level_curve, start, stop, stop, gaps=gaps)
            return
        past = now - start
        future, share = 0.0, 1.0
        if forecast is not None:          # past "now": on the same time scale as the past...
            share = past / (past + forecast[1])
            future = forecast[1]
            if share < 1 - FUTURE_MAX:    # ...cut off at 35 % of the width
                share = 1 - FUTURE_MAX
                future = past * FUTURE_MAX / (1 - FUTURE_MAX)
            elif share > 1 - FUTURE_MIN:  # ...or zoomed in to 12 % when it would be thinner (90 days)
                share = 1 - FUTURE_MIN
        self.chart.set_view(hist.level_curve, start, now, now + future, share, forecast, gaps)

    def open_months(self, start: float, end: float) -> None:
        """A row of the year clicked: those 3 months, like the 90 days."""
        self.months = (start, end)
        self.refresh()

    def back_to_year(self) -> None:
        self.months = None
        self.refresh()

    def _range_clicked(self, _e=None) -> None:
        """After the switch's own click: "1 year" again with 3 months of it open, back to the year
        (another range has already closed them)."""
        if self.months is not None:
            self.back_to_year()

    @property
    def tab(self) -> str:
        return "health" if self.tab_var.get() == 0 else "charges"

    def show_tab(self, name: str) -> None:
        """Health or Charges in the card under the chart, as a click on the switch."""
        self.tab_var.set(0 if name == "health" else 1)
        self.tab_seg.refresh()
        self.refresh()

    def _info_tip(self) -> str:
        if self.health_hover is not None:
            return ""                           # pointing at the line: its value is on the card
        if self.tab == "charges":
            return ("The last charges: when, from what level to what level, how long it took to charge and "
                    "how long the charge lasted. PC off (or Mouse off): charged while the app had no readings, "
                    "so only when it was found charged is known.")
        return ("Lithium batteries wear slowly with use. Charge cycles add up all the percent charged (two "
                "charges from 50 % make one). A full battery lasts: worked out from the charges you used up, "
                "in proportion to how far. The line is the battery used a day with the settings you have "
                "now, week by week (month by month once there are a few months): if it rises with the same "
                "use over a couple of months, the battery holds less.")

    def _show_estimate(self, est: Optional[Estimate]) -> None:
        if est is None:
            self.left_tile.set("--", "", theme.MUTED, label="Time left")
            return
        if est.kind == "full":
            self.left_tile.set("Full", "Unplug any time", theme.SUCCESS, label="Time left")
        elif est.kind == "to_full":
            self.left_tile.set(est.short(), self._when(est) or ("At this charge speed" if est.seconds is not None
                                                                else "Measuring..."),
                               theme.INFO if est.seconds is not None else theme.MUTED, label="Full in")
        else:
            sub = self._when(est) or {"use": "At your pace", "rated": "Rated · continuous use"}.get(est.source, "")
            self.left_tile.set(est.short(), sub, theme.TEXT if est.seconds is not None else theme.MUTED,
                               label="Time left")

    @staticmethod
    def _when(est: Estimate) -> str:
        """'Empty Sun 13' / 'Full 18:40': the day the chart's forecast reaches, at your pace."""
        if est.seconds is None or est.source != "use" or est.kind not in ("left", "to_full"):
            return ""
        now = time.time()
        return ("Full " if est.kind == "to_full" else "Empty ") + future_label(now + est.seconds, now)

    # ---- average drain: a row for each lights setting, under the value -----------------

    def _draw_drain_bars(self, profile: Optional[str]) -> None:
        """Under the value, a row for each lights setting (at the polling rate of now): its %/day
        as a bar on a fixed scale (0-30 %/day, more if needed: one setting known does not fill
        it) and as a number; "learning" while it has been used too little to tell, "not yet"
        when not at all. The setting of now in color."""
        t, ui, px = self.drain_tile, self.ui, self.ui.px
        t.delete("bars")
        self.drain_bars = []
        empty = profile is None and not self._by_profile        # where the rows will be, until then
        h, w = int(t.cget("height")), int(t.cget("width"))
        lights_now, _, poll = (profile or "?/std").partition("/")
        rates = [(key, label, self._by_profile.get(f"{key}/{poll}")) for key, label in LIGHTS]
        self._learning = {key for key, _l, rate in rates if rate is None and f"{key}/{poll}" in self._by_profile}
        scale = max([DRAIN_SCALE] + [r for _k, _l, r in rates if r])
        x_name, x_track = px(12), px(44)
        x_value = w - px(12)
        track_w = x_value - x_track - ui.measure("learning", "label") - px(8)    # the widest text on the right
        bar_h = max(4, px(6))
        for i, (key, label, rate) in enumerate(rates):
            y = h - px(13) - (len(rates) - 1 - i) * px(16)
            now = key == lights_now and not empty
            t.create_text(x_name, y, text=label, anchor="w", font=ui.font("label"),
                          fill=theme.TEXT if now else theme.MUTED, tags=("bars",))
            t.create_image(x_track, y, anchor="w", image=ui.rrect(track_w, bar_h, bar_h / 2, theme.TRACK),
                           tags=("bars",))
            if rate:
                bw = max(bar_h, round(track_w * min(1.0, rate / scale)))
                t.create_image(x_track, y, anchor="w", tags=("bars",),
                               image=ui.rrect(bw, bar_h, bar_h / 2, theme.SUCCESS if now else theme.DIM))
            text = f"{rate:.0f} %/d" if rate else ("learning" if key in self._learning else "not yet")
            t.create_text(x_value, y, text=text, anchor="e",
                          font=ui.font("label"), fill=theme.TEXT if now and rate else theme.MUTED, tags=("bars",))
            if not empty:
                self.drain_bars.append((key, rate, now))

    def _drain_tip(self) -> str:
        if not self.drain_bars:
            return "How much battery a day goes, from your own use. It shows up after a few percent."
        lines = ["Battery used a day with each lights setting, from your own use (recent days count more):"]
        for key, rate, now in self.drain_bars:
            name = {"off": "Lights off", "dim": "Lights dim (up to 40 %)", "bright": "Lights on"}[key]
            text = f"{rate:.0f} %/day, a charge lasts ~{100 / rate:.1f} days" if rate else (
                "learning: shown after 10 % used over a day with it" if key in self._learning else "not used yet")
            lines.append(f"{name}: {text}" + ("  ← now" if now else ""))
        return "\n".join(lines)

    # ---- health: cycles and the drain with the same settings over time ------------------

    def _draw_health(self, hist, charges: List[Charge], now: float) -> None:
        """Charge cycles and how long a full battery lasts; under them the drain with the settings of
        now, week by week until there are a few months of it, then month by month. In the first
        weeks it doesn't warn: it is too early to tell wear from a week of more use."""
        c, ui, px = self.info, self.ui, self.ui.px
        c.delete("all")
        w, h = int(c.cget("width")), int(c.cget("height"))
        cycles = hist.charge_cycles()
        full = hist.full_lasts()
        lasts = f"~{short_duration(full)}" if full is not None else "--"
        for x, label, value in ((0, "Charge cycles", f"{cycles:.1f}"), (px(120), "A full battery lasts", lasts)):
            c.create_text(x, px(7), text=label, anchor="w", font=ui.font("label"), fill=theme.MUTED)
            c.create_text(x, px(31), text=value, anchor="w", font=ui.font("big"),
                          fill=theme.MUTED if value == "--" else theme.TEXT)
        period, word = 30, "Monthly"
        pts: List[Tuple[int, float, float]] = []          # (block, %/d, start of the block)
        if hist.profile:
            months = hist.drain_by_period(now, hist.profile, 30, HEALTH_POINTS)
            pts = [(k, v, t) for k, (t, v) in enumerate(months) if v is not None]
            if len(pts) < 3:
                period, word = 7, "Weekly"
                weeks = hist.drain_by_period(now, hist.profile, 7, HEALTH_POINTS)
                pts = [(k, v, t) for k, (t, v) in enumerate(weeks) if v is not None]
        self._spark_period = period
        early = period == 7 and len(pts) < WEAR_MIN_WEEKS
        if pts:
            first, last = pts[0][1], pts[-1][1]
            trend = f"{first:.0f} → {last:.0f} %/d" if len(pts) > 1 else f"{last:.0f} %/d"
            rising = len(pts) > 1 and not early and last > first * 1.15
            falling = len(pts) > 1 and not early and last < first * 0.95
        else:
            trend, rising, falling = "--", False, False
        # The line's color says where it goes: amber up (more than 15 %), green down, blue level or too early
        line_color = theme.WARNING if rising else (theme.SUCCESS if falling else theme.INFO)
        # "Same settings 15 → 13 %/d", then the line to the right edge
        y_row = px(67)
        c.create_text(0, y_row, text="Same settings", anchor="w", font=ui.font("label"), fill=theme.MUTED)
        x = ui.measure("Same settings", "label") + px(8)
        c.create_text(x, y_row, text=trend, anchor="w", font=ui.font("body"),
                      fill=theme.WARNING if rising else (theme.TEXT if pts else theme.MUTED))
        x0, x1 = x + ui.measure(trend, "body") + px(16), w - px(4)
        y0, y1 = y_row - px(9), y_row + px(9)
        r = px(2.5)
        self._spark = []
        if len(pts) > 1:
            lo, hi = min(v for _k, v, _t in pts), max(v for _k, v, _t in pts)
            span = (hi - lo) or 1.0
            k0, k1 = pts[0][0], pts[-1][0]
            for k, v, t in pts:
                self._spark.append((x0 + (x1 - x0) * (k - k0) / (k1 - k0), y1 - (y1 - y0) * (v - lo) / span, t, v))
            # Smooth (anti-aliased) like the level chart, on a layer the size of the line's box
            pad = px(4)
            bx0, by0 = int(x0 - pad), int(y0 - pad)
            layer = StrokeLayer(int(x1 - x0 + 2 * pad) + 1, int(y1 - y0 + 2 * pad) + 1)
            layer.polyline([(x - bx0, y - by0) for x, y, _t, _v in self._spark], line_color, max(1.5, 2 * ui.scale))
            layer.dot(self._spark[-1][0] - bx0, self._spark[-1][1] - by0, r, line_color)
            self._spark_img = tk.PhotoImage(data=layer.png_base64(veil=theme.SURFACE))
            c.create_image(bx0, by0, anchor="nw", image=self._spark_img)
            c.create_oval(0, 0, 0, 0, width=0, fill=line_color, state="hidden", tags=("spark_dot",))
        else:                     # one point or none: where the line will be, until there is one
            c.create_line(x0, y_row, x1, y_row, fill=theme.TRACK, dash=(2, 4))
            if pts:
                c.create_oval(x1 - r, y_row - r, x1 + r, y_row + r, width=0, fill=theme.INFO)
        if len(pts) < 2:
            caption = "The line fills in week by week"
        elif early:
            caption = f"Too early to tell wear · {len(pts)} of {WEAR_MIN_WEEKS} weeks"
        else:
            caption = f"{word} drain with your settings · lower is better"
        c.create_text(0, h, text=caption, anchor="sw", font=ui.font("label"), fill=theme.MUTED,
                      tags=("caption",))
        self._caption = caption
        self.health_hover = None
        self.health_texts = {"cycles": f"{cycles:.1f}", "lasts": lasts, "trend": trend, "caption": caption}

    def _on_info_motion(self, e: tk.Event) -> None:
        """Pointing at the Health line: the week or month under the pointer and its drain."""
        if self.tab != "health" or not self._spark:
            return
        px = self.ui.px
        xs = [p[0] for p in self._spark]
        if not (xs[0] - px(8) <= e.x <= xs[-1] + px(8) and abs(e.y - px(67)) <= px(16)):
            self._show_spark_point(None)
            return
        self._show_spark_point(min(range(len(xs)), key=lambda i: abs(xs[i] - e.x)))

    def _show_spark_point(self, i: Optional[int]) -> None:
        c, px = self.info, self.ui.px
        if self.tab != "health" or not self._spark:
            return
        if i is None:
            c.itemconfigure("spark_dot", state="hidden")
            c.itemconfigure("caption", text=self._caption, fill=theme.MUTED)
            self.health_hover = None
            return
        x, y, t, v = self._spark[i]
        r = px(3.5)
        c.coords("spark_dot", x - r, y - r, x + r, y + r)
        c.itemconfigure("spark_dot", state="normal")
        lt = time.localtime(t)
        when = (time.strftime("%B %Y", lt) if self._spark_period == 30
                else "Week of " + time.strftime("%d %b", lt).lstrip("0"))
        self.health_hover = f"{when} · {v:.0f} %/d"
        c.itemconfigure("caption", text=self.health_hover, fill=theme.TEXT)

    # ---- the last charges -------------------------------------------------------------

    def _on_info_wheel(self, e: tk.Event) -> str:
        if self.tab == "charges":
            self.scroll_charges(-1 if e.delta > 0 else 1)
        return "break"

    def scroll_charges(self, rows: int) -> None:
        """Older (positive) or newer charges, `rows` at a time; the newest are first."""
        top = max(0, len(self._charges) - CHARGE_ROWS)
        first = max(0, min(top, self.charge_first + rows))
        if first != self.charge_first:
            self.charge_first = first
            self._draw_charges(self._charges, self._now)

    def _draw_tag(self, x: float, yc: float, text: str, seen: bool) -> float:
        """What a charge is, all tags as wide: blue when the app saw it, gray with a dashed border when
        it was made with the PC or the mouse off. Returns its right edge."""
        c, ui, px = self.info, self.ui, self.ui.px
        w = max(ui.measure(t, "label") for t in ("Charged", "Charging", "PC off", "Mouse off")) + px(12)
        y0, y1, r = yc - px(9), yc + px(9), px(4)
        x1 = x + w
        if seen:
            c.create_image(x, y0, anchor="nw", image=ui.rrect(w, y1 - y0, r, mix(theme.SURFACE, theme.INFO, 0.2)))
        else:                                     # round corners: each a smooth bend between two straight sides
            corners = ((x + r, y0), (x1 - r, y0), (x1, y0), (x1, y0 + r), (x1, y1 - r), (x1, y1), (x1 - r, y1),
                       (x + r, y1), (x, y1), (x, y1 - r), (x, y0 + r), (x, y0))
            pts = [p for i, p in enumerate(corners) for p in ([p] if i % 3 == 2 else [p, p])]
            c.create_polygon(pts, smooth=True, fill=theme.SURFACE_HOVER, outline=theme.DIM, dash=(3, 2))
        c.create_text((x + x1) / 2, yc, text=text, font=ui.font("label"), fill=theme.INFO if seen else theme.TEXT_2)
        return x1

    def _draw_charges(self, charges: List[Charge], now: float) -> None:
        """A line a charge: the day, the levels, a tag (charged, or made with the PC off), how long
        it took and how long it lasted. Three at a time, the newest first; the wheel or ‹ › go back through all of them."""
        c, ui, px = self.info, self.ui, self.ui.px
        c.delete("all")
        w = int(c.cget("width"))
        c.create_text(0, px(7), text="Last charges", anchor="w", font=ui.font("label"), fill=theme.MUTED)
        self.charge_rows, self.charge_tags = [], []
        self.charge_pager = ""
        if not charges:
            c.create_text(0, px(40), anchor="w", font=ui.font("small"), fill=theme.MUTED,
                          text="No charge recorded yet: this fills in as you use the mouse.")
            return
        self.charge_first = max(0, min(self.charge_first, len(charges) - CHARGE_ROWS))
        first = self.charge_first
        if len(charges) > CHARGE_ROWS:          # ‹ 4–6 of 9 › after the title
            last = min(len(charges), first + CHARGE_ROWS)
            self.charge_pager = f"{first + 1}–{last} of {len(charges)}"
            x = ui.measure("Last charges", "label") + px(14)
            for text, step, on in (("‹", -CHARGE_ROWS, first > 0), (None, 0, False),
                                   ("›", CHARGE_ROWS, last < len(charges))):
                if text is None:
                    c.create_text(x, px(7), text=self.charge_pager, anchor="w", font=ui.font("label"),
                                  fill=theme.TEXT_2)
                    x += ui.measure(self.charge_pager, "label") + px(8)
                    continue
                item = c.create_text(x, px(7), text=text, anchor="w", font=ui.font("body"),
                                     fill=theme.TEXT if on else theme.DISABLED,
                                     activefill=theme.ACCENT if on else theme.DISABLED)
                if on:
                    c.tag_bind(item, "<Button-1>", lambda _e, s=step: self.scroll_charges(s))
                    c.tag_bind(item, "<Enter>", lambda _e: c.configure(cursor="hand2"))
                    c.tag_bind(item, "<Leave>", lambda _e: c.configure(cursor=""))
                x += ui.measure(text, "body") + px(8)
        for i, ch in enumerate(charges[first:first + CHARGE_ROWS]):
            y = px(30 + i * 24)                   # under the switch
            c.create_line(0, y, w, y, fill=theme.HAIRLINE)
            yc = y + px(12)
            tag, seen = "Charged", True
            if ch.took is None and ch.done_by is None:
                tag, took, lasted = "Charging", "", "—"
            else:
                if ch.took is not None:
                    took = f"took {short_duration(ch.took)}"
                else:                             # it ended while the app was closed
                    took = time.strftime("full by %H:%M" if ch.to_level >= 100 else "done by %H:%M",
                                         time.localtime(ch.done_by))
                    if ch.unseen:                 # all of it was: after a gap, or a night
                        gap = next((g for g in self._gaps if abs(g.end - ch.start) < 1), None)
                        tag, seen = gap_name(gap) if gap is not None else "PC off", False
                lasted = short_duration(ch.lasted) if ch.lasted is not None else (
                    f"{short_duration(now - ch.unplugged)} so far" if ch.unplugged is not None else "—")
            row = (day_label(ch.start, now), f"{ch.from_level}% → {ch.to_level}%", took, lasted)
            self.charge_rows.append(row)
            self.charge_tags.append(tag)
            c.create_text(0, yc, text=row[0], anchor="w", font=ui.font("label"), fill=theme.TEXT_2)
            c.create_text(px(84), yc, text=row[1], anchor="w", font=ui.font("mono"),
                          fill=theme.TEXT if seen else theme.TEXT_2)
            x = self._draw_tag(px(166), yc, tag, seen)
            c.create_text(x + px(8), yc, text=took, anchor="w", font=ui.font("label"), fill=theme.MUTED)
            if lasted != "—":
                c.create_text(w, yc, text=f"lasted {lasted}", anchor="e", font=ui.font("label"), fill=theme.MUTED)
