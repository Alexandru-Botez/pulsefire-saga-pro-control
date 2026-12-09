"""
Battery page. On the left, the read-outs: the level now, time left (or to full), the average
drain with a bar for each lights setting under it, and the last full charge. On the right, the
level over the last 7 / 14 / 30 / 90 days or a year, going on past "now" as a dashed forecast
to empty (or full); under it a card with a switch between the battery's health (charge cycles,
how long a charge lasts, the drain week by week or month by month with the same settings) and
the last charges. The battery notifications are on the Settings page (and in the tray icon's
menu).

Everything comes from readings the app makes anyway (battery_estimate.BatteryHistory): nothing
extra is asked of the mouse.
"""

from __future__ import annotations

import time
import tkinter as tk
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

from . import theme
from ..battery_estimate import Charge, Estimate, profile_label
from ..device.protocol import BatteryInfo, ChargeStatus
from .gfx import mix, rgb_to_hex
from .performance_page import TITLE_H, page_title
from .widgets import Segmented, Tile, Tooltip, Ui, make_label, panel

if TYPE_CHECKING:
    from ..app import SagaProApp

RANGES = ((7, "7 days"), (14, "14 days"), (30, "30 days"), (90, "90 days"), (365, "1 year"))
PER_DAY = {7: 4, 14: 4, 30: 4, 90: 1, 365: 1 / 7}    # chart bars per day: 6 h, a day, a week
GAP = 10
LEFT_W = 200                    # the read-outs column
TILE_H = 66                     # Now, Time left
DRAIN_H = 122                   # Average drain, with its bars
FULL_H = 70                     # Last full (whatever is left of the column)
BOTTOM_H = 128                  # the Health / Charges card, under the chart
CHARGE_ROWS = 3
FORECAST_SHARE = 0.24           # part of the chart width past "now", for the forecast
LIGHTS = (("off", "Off"), ("dim", "Dim"), ("bright", "On"))   # usage_profile() classes, bar labels
HEALTH_POINTS = 12              # weeks or months on the health line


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


class LevelChart(tk.Canvas):
    """Bars of the battery level over time, colored like the level; blue while charging."""

    def __init__(self, parent: tk.Misc, ui: Ui, width: int, height: int = 84) -> None:
        self.ui = ui
        px = ui.px
        self._cw, self._plot_h = px(width), px(height)
        self._axis_h = px(16)
        super().__init__(parent, width=self._cw, height=self._plot_h + self._axis_h, bg=theme.SURFACE,
                         highlightthickness=0, bd=0)
        for q in (0.25, 0.5, 0.75):
            y = round(self._plot_h * (1 - q))
            self.create_line(0, y, self._cw, y, fill=theme.HAIRLINE)
        self.create_line(0, self._plot_h, self._cw, self._plot_h, fill=theme.TRACK)
        self.bars = 0                  # bars drawn (tests)
        self.forecast: Optional[Tuple[str, bool, str]] = None   # (kind, end inside the chart, label) (tests)

    def _y(self, level: float) -> float:
        return self._plot_h * (1 - max(0.0, min(100.0, level)) / 100)

    def set_series(self, series, now: float, forecast: Optional[Tuple[str, float, int]] = None) -> None:
        """`series`: (slot start, level, charging) from level_series, a bar from the bottom; or
        (slot start, lowest, highest, charging) from level_ranges, a bar from the lowest to the
        highest level of the slot (the long views). `forecast`: (kind, seconds, level now),
        "left" (to empty) or "to_full": a dashed line past "now" to the point, on its own scale."""
        self.delete("bar")
        self.delete("axis")
        self.delete("forecast")
        self.forecast = None
        n = len(series)
        if not n:
            return
        px = self.ui.px
        span = (series[1][0] - series[0][0]) * n if n > 1 else 86400.0
        past_w = self._cw * (1 - FORECAST_SHARE) if forecast else self._cw
        step = past_w / n
        gap = 1 if step < 6 else 2
        self.bars = 0
        for i, item in enumerate(series):
            if len(item) == 3:
                _t, hi, charging = item
                lo = 0 if hi is not None else None
            else:
                _t, lo, hi, charging = item
            if hi is None:
                continue
            color = theme.INFO if charging else theme.battery_color(lo if len(item) == 4 else hi)
            if i < n - 1:                         # older bars a little dimmer: "now" stands out
                color = rgb_to_hex(mix(theme.SURFACE, color, 0.72))
            top = self._plot_h - max(px(2), round(self._plot_h * hi / 100))
            bottom = self._plot_h - round(self._plot_h * lo / 100)
            bottom = max(bottom, top + px(2))
            x0 = round(i * step)
            x1 = max(x0 + 1, round((i + 1) * step) - gap)
            self.create_rectangle(x0, top, x1, bottom, width=0, fill=color, tags=("bar",))
            self.bars += 1
        # Date marks under the chart
        axis_y = self._plot_h + px(9)
        font = self.ui.font("label")
        if not forecast:
            marks = 6
            for k in range(marks):
                frac = k / (marks - 1)
                t = series[0][0] + frac * span
                text = "Now" if k == marks - 1 else day_label(t, now)
                anchor = "w" if k == 0 else ("e" if k == marks - 1 else "center")
                self.create_text(round(frac * self._cw), axis_y, text=text, anchor=anchor,
                                 font=font, fill=theme.MUTED, tags=("axis",))
            return
        for k in range(4):
            self.create_text(round(k / 4 * past_w), axis_y, text=day_label(series[0][0] + k / 4 * span, now),
                             anchor="w" if k == 0 else "center", font=font, fill=theme.MUTED, tags=("axis",))
        self._draw_forecast(forecast, now, past_w, forecast[2])

    def _draw_forecast(self, forecast: Tuple[str, float, int], now: float, x_now: float, level: int) -> None:
        """Past "now", a dashed line from the level now to empty (or full) with a dot where it
        gets there and the day (or time) next to it; "Now" at the top of the line between."""
        px, ui = self.ui.px, self.ui
        kind, seconds, _level = forecast
        target = 100 if kind == "to_full" else 0
        color = theme.INFO if kind == "to_full" else theme.battery_color(level)
        x_end = self._cw - px(5)
        y0, y1 = self._y(level), self._y(target)
        self.create_line(x_now, 0, x_now, self._plot_h, fill=theme.BORDER_STRONG, dash=(2, 3), tags=("forecast",))
        # Dashes drawn one by one: Tk on Windows turns dash patterns into dots
        length = ((x_end - x_now) ** 2 + (y1 - y0) ** 2) ** 0.5
        dash, gap = px(6), px(4)
        d = 0.0
        while d < length:
            e = min(length, d + dash)
            self.create_line(x_now + (x_end - x_now) * d / length, y0 + (y1 - y0) * d / length,
                             x_now + (x_end - x_now) * e / length, y0 + (y1 - y0) * e / length,
                             fill=color, width=max(1, px(2)), capstyle="round", tags=("forecast",))
            d += dash + gap
        r = px(3)
        self.create_oval(x_end - r, y1 - r, x_end + r, y1 + r, width=0,
                         fill=theme.INFO if kind == "to_full" else theme.DANGER, tags=("forecast",))
        # The day next to the dot, clear of the line: above it on the way down, under it on the way up
        label = future_label(now + seconds, now)
        w = ui.measure(label, "label")
        y_line = y0 + (y1 - y0) * (x_end - w - x_now) / max(1.0, x_end - x_now)   # the line under the label's start
        if kind == "to_full":
            y_text, anchor = min(self._plot_h - px(6), max(y_line, y1) + px(4)), "ne"
        else:
            y_text, anchor = max(px(14), min(y_line, y1) - px(3)), "se"
        self.create_text(x_end + r, y_text, text=label, anchor=anchor, font=ui.font("label"), fill=theme.TEXT,
                         tags=("forecast",))
        # "Now" at the top, just past the line between (where the bars never are), on the panel
        # color so it reads over the dashes when the level is near the top
        wn, hn = ui.measure("Now", "label"), ui.linespace("label")
        self.create_rectangle(x_now + px(1), 0, x_now + wn + px(7), hn, width=0, fill=theme.SURFACE,
                              tags=("forecast",))
        self.create_text(x_now + px(4), 0, text="Now", anchor="nw", font=ui.font("label"), fill=theme.TEXT_2,
                         tags=("forecast",))
        self.forecast = (kind, True, label)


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

        # Title row: state, range of the chart
        _row, right = page_title(self.frame, ui, "Battery")
        self.state_label = make_label(_row, ui, "", "body", theme.MUTED, theme.BG)
        self.state_label.pack(side="left", padx=(px(14), 0), pady=(px(4), 0))
        self.range_seg = Segmented(right, ui, list(RANGES), self.range_var,
                                   lambda _v: self.refresh(), width=330, height=28, bg=theme.BG)
        self.range_seg.pack(side="right")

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
        self.drain_tile = Tile(left, ui, "Average drain", LEFT_W, DRAIN_H, text_height=72)
        self.full_tile = Tile(left, ui, "Last full", LEFT_W, full_h)
        for i, t in enumerate((self.now_tile, self.left_tile, self.drain_tile, self.full_tile)):
            t.pack(pady=(0 if i == 0 else px(GAP), 0))
        self.drain_bars: List[Tuple[str, Optional[float], bool]] = []   # (lights, %/day, now) (tests)
        self._by_profile: Dict[str, float] = {}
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
        for text, color in (("Charging", theme.INFO), ("On battery", theme.SUCCESS)):
            make_label(hdr, ui, text, "label", theme.MUTED, theme.SURFACE).pack(side="right", padx=(px(4), px(10)))
            make_label(hdr, ui, "■", "label", color, theme.SURFACE).pack(side="right")
        hdr.update_idletasks()
        plot_h = chart_h - 24 - 8 - 16 - int(round(hdr.winfo_reqheight() / ui.scale))
        self.chart = LevelChart(chart_box, ui, right_w - 32, plot_h)
        self.chart.pack(pady=(px(8), 0))

        # Under it: health or the last charges, one at a time (the switch at the top right)
        info_card, info_box = panel(col, ui, right_w, BOTTOM_H, padx=14, pady=12)
        info_card.pack(pady=(px(GAP), 0))
        self.info = tk.Canvas(info_box, width=px(right_w - 28), height=px(BOTTOM_H - 24), bg=theme.SURFACE,
                              highlightthickness=0, bd=0)
        self.info.pack()
        self.tab_var = tk.IntVar(value=0)
        self.tab_seg = Segmented(info_box, ui, [(0, "Health"), (1, "Charges")], self.tab_var,
                                 lambda _v: self.refresh(), width=150, height=26)
        self.tab_seg.place(relx=1.0, x=0, y=0, anchor="ne")
        self.health_texts: Dict[str, str] = {}  # texts shown on Health (tests)
        self.charge_rows: List[tuple] = []      # texts shown on Charges (tests)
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
            self.drain_tile.set(f"{drain:.0f} %/d", profile_label(hist.profile))
        self._draw_drain_bars(hist.profile if drain is not None else None)

        charges = hist.charges(limit=None)
        last_full = hist.last_full()
        if last_full is None:
            self.full_tile.set("--", "Not seen yet", theme.MUTED)
        else:
            done = next((c for c in charges if c.took is not None), None)
            sub = f"{short_duration(done.took)} to charge" if done else time.strftime("At %H:%M",
                                                                                       time.localtime(last_full))
            self.full_tile.set(day_label(last_full, now), sub)

        days = self.range_var.get()
        per_day = PER_DAY.get(days, 4)
        if per_day >= 4:
            self.chart_title.configure(text=f"Level · last {days} days")
            series = hist.level_series(now, days=days, per_day=per_day)
        else:            # a bar a day or a week: from the lowest to the highest level of it
            self.chart_title.configure(text=f"Level · last {'year' if days == 365 else f'{days} days'} · "
                                            f"{'daily' if per_day == 1 else 'weekly'} low to high")
            series = hist.level_ranges(now, days=days, per_day=per_day)
        self.chart.set_series(series, now, forecast)
        if self.tab == "health":
            self._draw_health(hist, charges, now)
        else:
            self._draw_charges(charges[:CHARGE_ROWS], now)

    @property
    def tab(self) -> str:
        return "health" if self.tab_var.get() == 0 else "charges"

    def show_tab(self, name: str) -> None:
        """Health or Charges in the card under the chart, as a click on the switch."""
        self.tab_var.set(0 if name == "health" else 1)
        self.tab_seg.refresh()
        self.refresh()

    def _info_tip(self) -> str:
        if self.tab == "charges":
            return ("The last charges: when, from what level to what level, how long it took to charge and "
                    "how long the charge lasted.")
        return ("Lithium batteries wear slowly with use. Charge cycles add up all the percent charged (two "
                "charges from 50 % make one). The line is the battery used a day with the settings you have "
                "now, week by week (month by month once there are a few months): if it rises with the same "
                "use, the battery holds less.")

    def _show_estimate(self, est: Optional[Estimate]) -> None:
        if est is None:
            self.left_tile.set("--", "", theme.MUTED, label="Time left")
            return
        if est.kind == "full":
            self.left_tile.set("Full", "Unplug any time", theme.SUCCESS, label="Time left")
        elif est.kind == "to_full":
            self.left_tile.set(est.short(), "At this charge speed" if est.seconds is not None else "Measuring...",
                               theme.INFO if est.seconds is not None else theme.MUTED, label="Full in")
        else:
            sub = {"use": "At your pace", "rated": "Rated · continuous use"}.get(est.source, "")
            self.left_tile.set(est.short(), sub, theme.TEXT if est.seconds is not None else theme.MUTED,
                               label="Time left")

    # ---- average drain: a bar for each lights setting, under the value -----------------

    def _draw_drain_bars(self, profile: Optional[str]) -> None:
        """Under the value: %/day with the lights off, dim and on (at the polling rate of now),
        the setting of now in color and the others gray; a short dash where there is no data
        with that setting yet."""
        t, ui, px = self.drain_tile, self.ui, self.ui.px
        t.delete("bars")
        self.drain_bars = []
        empty = profile is None and not self._by_profile        # where the bars will be, until then
        h = int(t.cget("height"))
        lights_now, _, poll = (profile or "?/std").partition("/")
        rates = [(key, label, self._by_profile.get(f"{key}/{poll}")) for key, label in LIGHTS]
        top = max((r for _k, _l, r in rates if r), default=0.0)
        base, tallest = h - px(25), px(30)
        bw, stride = px(22), px(30)
        for i, (key, label, rate) in enumerate(rates):
            x0 = px(12) + i * stride
            now = key == lights_now
            if rate and top:
                bh = max(px(4), round(tallest * rate / top))
                round_rect(t, x0, base - bh, x0 + bw, base, px(3), theme.SUCCESS if now else theme.TRACK_ON_RAISED,
                           ("bars",))
            else:                                                   # no data with that setting yet
                t.create_rectangle(x0, base - px(2), x0 + bw, base, width=0, fill=theme.TRACK, tags=("bars",))
            t.create_text(x0 + bw / 2, base + px(12), text=label, anchor="center", font=ui.font("label"),
                          fill=theme.TEXT_2 if now and not empty else theme.MUTED, tags=("bars",))
            if not empty:
                self.drain_bars.append((key, rate, now))

    def _drain_tip(self) -> str:
        if not self.drain_bars:
            return "How much battery a day goes, from your own use. It shows up after a few percent."
        lines = ["Battery used a day with each lights setting, from your own use (recent days count more):"]
        for key, rate, now in self.drain_bars:
            name = {"off": "Lights off", "dim": "Lights dim (up to 40 %)", "bright": "Lights on"}[key]
            text = f"{rate:.0f} %/day, a charge lasts ~{100 / rate:.1f} days" if rate else "not enough data yet"
            lines.append(f"{name}: {text}" + ("  ← now" if now else ""))
        return "\n".join(lines)

    # ---- health: cycles and the drain with the same settings over time ------------------

    def _draw_health(self, hist, charges: List[Charge], now: float) -> None:
        """Charge cycles and how long a charge lasts; under them the drain with the settings of
        now, week by week until there are a few months of it, then month by month."""
        c, ui, px = self.info, self.ui, self.ui.px
        c.delete("all")
        w, h = int(c.cget("width")), int(c.cget("height"))
        cycles = hist.charge_cycles()
        lasted = [ch.lasted for ch in charges if ch.lasted is not None]
        lasts = short_duration(sum(lasted) / len(lasted)) if lasted else "--"
        for x, label, value in ((0, "Charge cycles", f"{cycles:.1f}"), (px(120), "A charge lasts", lasts)):
            c.create_text(x, px(7), text=label, anchor="w", font=ui.font("label"), fill=theme.MUTED)
            c.create_text(x, px(31), text=value, anchor="w", font=ui.font("big"),
                          fill=theme.MUTED if value == "--" else theme.TEXT)
        period, word = 30, "Monthly"
        pts: List[Tuple[int, float]] = []
        if hist.profile:
            months = hist.drain_by_period(now, hist.profile, 30, HEALTH_POINTS)
            pts = [(k, v) for k, (_t, v) in enumerate(months) if v is not None]
            if len(pts) < 3:
                period, word = 7, "Weekly"
                weeks = hist.drain_by_period(now, hist.profile, 7, HEALTH_POINTS)
                pts = [(k, v) for k, (_t, v) in enumerate(weeks) if v is not None]
        if pts:
            first, last = pts[0][1], pts[-1][1]
            trend = f"{first:.0f} → {last:.0f} %/d" if len(pts) > 1 else f"{last:.0f} %/d"
            rising = len(pts) > 1 and last > first * 1.15
        else:
            trend, rising = "--", False
        # "Same settings 15 → 13 %/d", then the line to the right edge
        y_row = px(67)
        c.create_text(0, y_row, text="Same settings", anchor="w", font=ui.font("label"), fill=theme.MUTED)
        x = ui.measure("Same settings", "label") + px(8)
        c.create_text(x, y_row, text=trend, anchor="w", font=ui.font("body"),
                      fill=theme.WARNING if rising else (theme.TEXT if pts else theme.MUTED))
        x0, x1 = x + ui.measure(trend, "body") + px(16), w - px(4)
        y0, y1 = y_row - px(9), y_row + px(9)
        r = px(2.5)
        if len(pts) > 1:
            lo, hi = min(v for _k, v in pts), max(v for _k, v in pts)
            span = (hi - lo) or 1.0
            k0, k1 = pts[0][0], pts[-1][0]
            xy: List[float] = []
            for k, v in pts:
                xy += [x0 + (x1 - x0) * (k - k0) / (k1 - k0), y1 - (y1 - y0) * (v - lo) / span]
            c.create_line(*xy, fill=theme.INFO, width=max(1, px(2)), capstyle="round", joinstyle="round")
            c.create_oval(xy[-2] - r, xy[-1] - r, xy[-2] + r, xy[-1] + r, width=0, fill=theme.INFO)
        else:                     # one point or none: where the line will be, until there is one
            c.create_line(x0, y_row, x1, y_row, fill=theme.TRACK, dash=(2, 4))
            if pts:
                c.create_oval(x1 - r, y_row - r, x1 + r, y_row + r, width=0, fill=theme.INFO)
        caption = (f"{word} drain with your settings · lower is better" if len(pts) > 1
                   else "The line fills in week by week")
        c.create_text(0, h - px(6), text=caption, anchor="w", font=ui.font("label"), fill=theme.MUTED)
        self.health_texts = {"cycles": f"{cycles:.1f}", "lasts": lasts, "trend": trend, "caption": caption}

    # ---- the last charges -------------------------------------------------------------

    def _draw_charges(self, charges: List[Charge], now: float) -> None:
        """A line a charge: the day, the levels, how long it took and how long it lasted."""
        c, ui, px = self.info, self.ui, self.ui.px
        c.delete("all")
        w = int(c.cget("width"))
        c.create_text(0, px(7), text="Last charges", anchor="w", font=ui.font("label"), fill=theme.MUTED)
        self.charge_rows = []
        if not charges:
            c.create_text(0, px(40), anchor="w", font=ui.font("small"), fill=theme.MUTED,
                          text="No charge recorded yet: this fills in as you use the mouse.")
            return
        for i, ch in enumerate(charges):
            y = px(30 + i * 24)                   # under the switch
            c.create_line(0, y, w, y, fill=theme.HAIRLINE)
            yc = y + px(12)
            if ch.took is None and ch.unplugged is None:
                took, lasted = "Charging", "—"
            else:
                took = short_duration(ch.took)
                lasted = short_duration(ch.lasted) if ch.lasted is not None else (
                    f"{short_duration(now - ch.unplugged)} so far" if ch.unplugged is not None else "—")
            row = (day_label(ch.start, now), f"{ch.from_level}% → {ch.to_level}%", took, lasted)
            self.charge_rows.append(row)
            c.create_text(0, yc, text=row[0], anchor="w", font=ui.font("label"), fill=theme.TEXT_2)
            c.create_text(px(84), yc, text=row[1], anchor="w", font=ui.font("mono"), fill=theme.TEXT)
            c.create_text(px(214), yc, text="Charging" if took == "Charging" else f"took {took}", anchor="w",
                          font=ui.font("label"), fill=theme.INFO if took == "Charging" else theme.MUTED)
            if lasted != "—":
                c.create_text(w, yc, text=f"lasted {lasted}", anchor="e", font=ui.font("label"), fill=theme.MUTED)
