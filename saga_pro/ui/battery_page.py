"""
Battery page: the level now, time left (or to full), average use per day (with how much each
lights setting uses, as bars) and the last full charge; the level over the last 7 / 14 / 30
days, going on past "now" as a dashed forecast to empty (or full); the low-battery and
fully-charged notifications; the last charges, and the battery's health (charge cycles, how
long a charge lasts, the drain month by month with the same settings).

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
from ..settings import LOW_ALERT_CHOICES
from .gfx import mix, rgb_to_hex
from .performance_page import page_title
from .widgets import Card, Segmented, Tile, Toggle, Tooltip, Ui, make_label, panel

if TYPE_CHECKING:
    from ..app import SagaProApp

RANGES = (7, 14, 30)            # days shown in the chart
PER_DAY = 4                     # chart bars per day
CHART_H = 84
TILE_H = 72
TILE_GAP = 10
ALERTS_W = 252
CHARGE_ROWS = 3
FORECAST_SHARE = 0.3            # the chart goes on past "now" for 30 % of its range
LIGHTS = (("off", "Off"), ("dim", "Dim"), ("bright", "On"))   # usage_profile() classes, bar labels
HEALTH_MONTHS = 12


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

    def __init__(self, parent: tk.Misc, ui: Ui, width: int, height: int = CHART_H) -> None:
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
        """`forecast`: (kind, seconds, level now), "left" (to empty) or "to_full", drawn as a
        dashed line past "now" on the same time scale as the bars."""
        self.delete("bar")
        self.delete("axis")
        self.delete("forecast")
        self.forecast = None
        n = len(series)
        if not n:
            return
        px = self.ui.px
        slot = 86400 / PER_DAY
        span = series[-1][0] + slot - series[0][0]
        ahead = span * FORECAST_SHARE if forecast else 0.0
        past_w = self._cw * span / (span + ahead)
        step = past_w / n
        gap = 1 if step < 6 else 2
        self.bars = 0
        for i, (_t, level, charging) in enumerate(series):
            if level is None:
                continue
            color = theme.INFO if charging else theme.battery_color(level)
            if i < n - 1:                         # older bars a little dimmer: "now" stands out
                color = rgb_to_hex(mix(theme.SURFACE, color, 0.72))
            top = self._plot_h - max(px(2), round(self._plot_h * level / 100))
            x0 = round(i * step)
            x1 = max(x0 + 1, round((i + 1) * step) - gap)
            self.create_rectangle(x0, top, x1, self._plot_h, width=0, fill=color, tags=("bar",))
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
        self._draw_forecast(forecast, now, past_w, ahead, axis_y)

    def _draw_forecast(self, forecast: Tuple[str, float, int], now: float, x_now: float, ahead: float,
                       axis_y: float) -> None:
        """Dashed line from the level now to empty (or full) at the speed of the estimate; the
        moment it gets there under it, or at the right edge with an arrow if that is later."""
        px, ui = self.ui.px, self.ui
        kind, seconds, level = forecast
        target = 100 if kind == "to_full" else 0
        color = theme.INFO if kind == "to_full" else theme.battery_color(level)
        reached = seconds <= ahead
        if reached:
            x_end, lv_end = x_now + (self._cw - x_now) * seconds / ahead, target
        else:
            x_end, lv_end = self._cw, level + (target - level) * ahead / seconds
        self.create_line(x_now, 0, x_now, self._plot_h, fill=theme.BORDER_STRONG, dash=(2, 3), tags=("forecast",))
        # Dashes drawn one by one: Tk on Windows turns dash patterns into dots
        xa, ya, xb, yb = x_now, self._y(level), x_end, self._y(lv_end)
        length = ((xb - xa) ** 2 + (yb - ya) ** 2) ** 0.5
        dash, gap = px(6), px(4)
        d = 0.0
        while d < length:
            e = min(length, d + dash)
            self.create_line(xa + (xb - xa) * d / length, ya + (yb - ya) * d / length,
                             xa + (xb - xa) * e / length, ya + (yb - ya) * e / length,
                             fill=color, width=max(1, px(2)), capstyle="round", tags=("forecast",))
            d += dash + gap
        when = future_label(now + seconds, now)
        label = f"{'Full' if kind == 'to_full' else 'Empty'} {when}" + ("" if reached else " →")
        if reached:
            r = px(3)
            y = self._y(target)
            self.create_oval(x_end - r, y - r, x_end + r, y + r, width=0,
                             fill=theme.INFO if kind == "to_full" else theme.DANGER, tags=("forecast",))
        # Axis: "Now" at the line between past and forecast, the end under its point
        font = ui.font("label")
        w_now, w_end = ui.measure("Now", "label"), ui.measure(label, "label")
        self.create_text(x_now, axis_y, text="Now", anchor="center", font=font, fill=theme.TEXT_2, tags=("axis",))
        x_lbl = min(x_end + w_end / 2, self._cw) - w_end / 2      # centered under its point, inside the chart
        x_lbl = max(x_lbl, x_now + w_now / 2 + px(8) + w_end / 2)  # clear of "Now"
        self.create_text(round(x_lbl), axis_y, text=label, anchor="center", font=font, fill=theme.TEXT_2,
                         tags=("axis",))
        self.forecast = (kind, reached, label)


class BatteryPage:
    def __init__(self, parent: tk.Widget, ui: Ui, app: "SagaProApp", width: int, height: int) -> None:
        self.ui = ui
        self.app = app
        px = ui.px
        self.frame = tk.Frame(parent, bg=theme.BG, width=px(width), height=px(height))
        self.frame.pack_propagate(False)
        self.range_var = tk.IntVar(value=14)
        self.alert_var = tk.IntVar(value=app.settings.get("low_battery_alert"))
        self.full_var = tk.BooleanVar(value=app.settings.get("full_charge_alert"))

        # Title row: state, range of the chart
        _row, right = page_title(self.frame, ui, "Battery")
        self.state_label = make_label(_row, ui, "", "body", theme.MUTED, theme.BG)
        self.state_label.pack(side="left", padx=(px(14), 0), pady=(px(4), 0))
        self.range_seg = Segmented(right, ui, [(d, f"{d} days") for d in RANGES], self.range_var,
                                   lambda _v: self.refresh(), width=192, height=28, bg=theme.BG)
        self.range_seg.pack(side="right")

        # Read-outs
        tiles = tk.Frame(self.frame, bg=theme.BG)
        tiles.pack(fill="x", pady=(px(10), 0))
        tile_w = (width - 3 * TILE_GAP) // 4
        self.now_tile = Tile(tiles, ui, "Now", tile_w, TILE_H)
        self.left_tile = Tile(tiles, ui, "Time left", tile_w, TILE_H)
        self.drain_tile = Tile(tiles, ui, "Average drain", tile_w, TILE_H)
        self.drain_bars: List[Tuple[str, Optional[float], bool]] = []   # (lights, %/day, now) (tests)
        self._by_profile: Dict[str, float] = {}
        Tooltip(self.drain_tile, ui, self._drain_tip, width=300)
        self.full_tile = Tile(tiles, ui, "Last full", width - 3 * (tile_w + TILE_GAP), TILE_H)
        for i, t in enumerate((self.now_tile, self.left_tile, self.drain_tile, self.full_tile)):
            t.pack(side="left", padx=(0 if i == 0 else px(TILE_GAP), 0))

        # Level over time
        chart_card = Card(self.frame, ui, width, padx=16, pady=12)
        chart_card.pack(pady=(px(10), 0))
        hdr = tk.Frame(chart_card.body, bg=theme.SURFACE)
        hdr.pack(fill="x")
        self.chart_title = make_label(hdr, ui, "", "label", theme.MUTED, theme.SURFACE)
        self.chart_title.pack(side="left")
        for text, color in (("Charging", theme.INFO), ("On battery", theme.SUCCESS)):
            make_label(hdr, ui, text, "label", theme.MUTED, theme.SURFACE).pack(side="right", padx=(px(4), px(10)))
            make_label(hdr, ui, "■", "label", color, theme.SURFACE).pack(side="right")
        self.chart = LevelChart(chart_card.body, ui, width - 32)
        self.chart.pack(pady=(px(8), 0))

        # Notifications and the last charges
        bottom = tk.Frame(self.frame, bg=theme.BG)
        bottom.pack(fill="both", expand=True, pady=(px(10), 0))
        bottom_h = 102
        alerts_card, alerts = panel(bottom, ui, ALERTS_W, bottom_h, padx=14, pady=12)
        alerts_card.pack(side="left", anchor="n")
        make_label(alerts, ui, "Low battery alert", "label", theme.MUTED, theme.SURFACE).pack(anchor="w")
        self.alert_seg = Segmented(alerts, ui, [(p, f"{p}%" if p else "Off") for p in LOW_ALERT_CHOICES],
                                   self.alert_var, self._on_alert, width=ALERTS_W - 28, height=28)
        self.alert_seg.pack(anchor="w", pady=(px(6), 0))
        full = tk.Frame(alerts, bg=theme.SURFACE)
        full.pack(fill="x", pady=(px(10), 0))
        lbl = make_label(full, ui, "When fully charged", "label", theme.TEXT_2, theme.SURFACE, cursor="hand2")
        lbl.pack(side="left")
        lbl.bind("<Button-1>", lambda e: (self.full_var.set(not self.full_var.get()), self._on_full()))
        Toggle(full, ui, self.full_var, self._on_full, width=26, height=14).pack(side="right")
        Tooltip(self.alert_seg, ui, lambda: "A Windows notification when the battery drops to this level.")

        charges_card, charges = panel(bottom, ui, width - ALERTS_W - 10, bottom_h, padx=14, pady=12)
        charges_card.pack(side="right", anchor="n")
        self._cols = (0, 92, 252, width - ALERTS_W - 10 - 28)      # x of DATE, CHARGE, TOOK, LASTED (right)
        tw = width - ALERTS_W - 10 - 28
        self.table = tk.Canvas(charges, width=px(tw), height=px(16 + CHARGE_ROWS * 21), bg=theme.SURFACE,
                               highlightthickness=0, bd=0)
        self.table.pack()
        self.charge_rows: List[tuple] = []      # texts shown (tests)
        self.health_texts: Dict[str, str] = {}  # texts shown on the Health tab (tests)
        self.tab = "charges"
        for name in ("charges", "health"):
            tag = f"tab_{name}"
            self.table.tag_bind(tag, "<Button-1>", lambda _e, n=name: self.show_tab(n))
            self.table.tag_bind(tag, "<Enter>", lambda _e: self.table.configure(cursor="hand2"))
            self.table.tag_bind(tag, "<Leave>", lambda _e: self.table.configure(cursor=""))
        Tooltip(self.table, ui, self._table_tip, width=300)
        self.refresh()

    def show_tab(self, name: str) -> None:
        """Charges or Health, in the card at the bottom right."""
        if name != self.tab:
            self.tab = name
            self.refresh()

    # ---- events ---------------------------------------------------------------------

    def _on_alert(self, pct: int) -> None:
        self.app.set_low_alert(pct)

    def _on_full(self) -> None:
        if bool(self.full_var.get()) != self.app.settings.get("full_charge_alert"):
            self.app.toggle_full_alert()

    def sync_alerts(self) -> None:
        """The alert settings changed (here or in the tray menu)."""
        self.alert_var.set(self.app.settings.get("low_battery_alert"))
        self.alert_seg.refresh()
        self.full_var.set(self.app.settings.get("full_charge_alert"))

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
            self._draw_drain_bars(None)
        else:
            x0 = self._draw_drain_bars(hist.profile)
            sub = profile_label(hist.profile)
            if self.ui.measure(sub, "label") > x0 - self.ui.px(18):      # no room: the lights only
                sub = sub.split(" · ")[0]
            self.drain_tile.set(f"{drain:.0f} %/d", sub)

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
        self.chart_title.configure(text=f"Level · last {days} days")
        self.chart.set_series(hist.level_series(now, days=days, per_day=PER_DAY), now, forecast)
        self._draw_tabs()
        if self.tab == "health":
            self._draw_health(hist, charges, now)
        else:
            self._draw_charges(charges[:CHARGE_ROWS], now)

    # ---- average drain: a bar for each lights setting ---------------------------------

    def _draw_drain_bars(self, profile: Optional[str]) -> int:
        """Bars at the right of the Average drain tile: %/day with the lights off, dim and on (at
        the polling rate of now), the setting of now in color, the others gray behind it. Returns
        where they start (x), for the line under the value."""
        t, ui, px = self.drain_tile, self.ui, self.ui.px
        t.delete("bars")
        self.drain_bars = []
        w, h = int(t.cget("width")), int(t.cget("height"))
        col = px(25)
        x0 = w - px(8) - 3 * col
        if profile is None and not self._by_profile:
            return w
        lights_now, _, poll = (profile or "?/std").partition("/")
        rates = [(key, label, self._by_profile.get(f"{key}/{poll}")) for key, label in LIGHTS]
        top = max((r for _k, _l, r in rates if r), default=0.0)
        y0, y1 = px(13), h - px(24)
        for i, (key, label, rate) in enumerate(rates):
            cx = x0 + col * i + col / 2
            now = key == lights_now
            if rate and top:
                bh = max(px(3), round((y1 - y0) * rate / top))
                fill = theme.SUCCESS if now else theme.TRACK_ON_RAISED
            else:
                bh, fill = px(2), theme.TRACK                       # no data with that setting yet
            t.create_rectangle(cx - px(6), y1 - bh, cx + px(6), y1, width=0, fill=fill, tags=("bars",))
            t.create_text(cx, h - px(14), text=label, anchor="center", font=ui.font("label"),
                          fill=theme.TEXT_2 if now else theme.MUTED, tags=("bars",))
            self.drain_bars.append((key, rate, now))
        return x0

    def _drain_tip(self) -> str:
        if not self.drain_bars:
            return "How much battery a day goes, from your own use. It shows up after a few percent."
        lines = ["Battery used a day with each lights setting, from your own use (recent days count more):"]
        for (key, rate, now), (_k, label) in zip(self.drain_bars, LIGHTS):
            name = {"off": "Lights off", "dim": "Lights dim (up to 40 %)", "bright": "Lights on"}[key]
            text = f"{rate:.0f} %/day, a charge lasts ~{100 / rate:.1f} days" if rate else "not enough data yet"
            lines.append(f"{name}: {text}" + ("  ← now" if now else ""))
        return "\n".join(lines)

    # ---- the card at the bottom right: Charges / Health ------------------------------

    def _draw_tabs(self) -> None:
        c, ui, px = self.table, self.ui, self.ui.px
        c.delete("all")
        x = 0
        for name, text in (("charges", "Charges"), ("health", "Health")):
            on = name == self.tab
            w = ui.measure(text, "label")
            # a hit area a little larger than the text (filled: Tk clicks only filled shapes)
            c.create_rectangle(x - px(4), 0, x + w + px(4), px(15), width=0, fill=theme.SURFACE,
                               tags=(f"tab_{name}",))
            c.create_text(x, px(7), text=text, anchor="w", font=ui.font("label"),
                          fill=theme.TEXT if on else theme.MUTED, tags=(f"tab_{name}",))
            if on:
                c.create_rectangle(x, px(14), x + w, px(16), width=0, fill=theme.ACCENT)
            x += w + px(16)

    def _table_tip(self) -> str:
        if self.tab == "health":
            return ("Lithium batteries wear slowly with use. Charge cycles add up all the percent charged "
                    "(two charges from 50 % make one). If the drain with the same settings rises month "
                    "after month, the battery is holding less.")
        return "The last charges: when, from what level, how long it took, how long the charge lasted."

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

    def _draw_health(self, hist, charges: List[Charge], now: float) -> None:
        """Charge cycles, how long a charge lasts, and the drain month by month with the
        settings of now: rising with the same use means the battery holds less."""
        c, ui, px = self.table, self.ui, self.ui.px
        w = int(c.cget("width"))
        c.create_line(0, px(16), w, px(16), fill=theme.HAIRLINE)
        cols = (0, px(118), px(236))
        cycles = hist.charge_cycles()
        lasted = [ch.lasted for ch in charges if ch.lasted is not None]
        lasts = short_duration(sum(lasted) / len(lasted)) if lasted else "--"
        self.health_texts = {"cycles": f"{cycles:.1f}", "lasts": lasts}
        for x, label, value in ((cols[0], "Charge cycles", f"{cycles:.1f}"), (cols[1], "A charge lasts", lasts)):
            c.create_text(x, px(29), text=label, anchor="w", font=ui.font("label"), fill=theme.MUTED)
            c.create_text(x, px(54), text=value, anchor="w", font=ui.font("big"),
                          fill=theme.TEXT if value != "--" else theme.MUTED)
        x0 = cols[2]
        c.create_text(x0, px(29), text="Drain, same settings", anchor="w", font=ui.font("label"), fill=theme.MUTED)
        months = hist.drain_by_month(now, profile=hist.profile, months=HEALTH_MONTHS) if hist.profile else []
        pts = [(k, v) for k, (_t, v) in enumerate(months) if v is not None]
        if len(pts) < 2:
            self.health_texts["trend"] = "learning"
            c.create_text(x0, px(50), text="Learning: about 2 months", anchor="w", font=ui.font("small"),
                          fill=theme.TEXT_2)
            c.create_text(x0, px(68), text="of use with these settings", anchor="w", font=ui.font("label"),
                          fill=theme.MUTED)
            return
        # Sparkline from the first month with data to now, then first -> last
        sw, y0, y1 = w - x0 - px(4), px(40), px(58)
        lo, hi = min(v for _k, v in pts), max(v for _k, v in pts)
        span = (hi - lo) or 1.0
        k0, k1 = pts[0][0], pts[-1][0]
        xy = []
        for k, v in pts:
            xy += [x0 + sw * (k - k0) / (k1 - k0), y1 - (y1 - y0) * (v - lo) / span]
        c.create_line(*xy, fill=theme.INFO, width=max(1, px(2)), capstyle="round", joinstyle="round")
        r = px(2)
        c.create_oval(xy[-2] - r, xy[-1] - r, xy[-2] + r, xy[-1] + r, width=0, fill=theme.INFO)
        first, last = pts[0][1], pts[-1][1]
        trend = f"{first:.0f} → {last:.0f} %/d"
        self.health_texts["trend"] = trend
        worse = last > first * 1.15
        c.create_text(x0, px(70), text=trend + (" · rising" if worse else ""), anchor="w", font=ui.font("label"),
                      fill=theme.WARNING if worse else theme.TEXT_2)

    def _draw_charges(self, charges: List[Charge], now: float) -> None:
        c, ui, px = self.table, self.ui, self.ui.px
        xs = [px(x) for x in self._cols]
        for x, text, anchor in zip(xs[2:], ("Took", "Lasted"), ("w", "e")):
            c.create_text(x, px(7), text=text, anchor=anchor, font=ui.font("label"), fill=theme.MUTED)
        self.charge_rows = []
        if not charges:
            c.create_text(0, px(34), anchor="w", font=ui.font("small"), fill=theme.MUTED,
                          text="No charge recorded yet: this fills in as you use the mouse.")
            return
        w = int(c.cget("width"))
        for i, ch in enumerate(charges):
            y = px(16 + i * 21)
            c.create_line(0, y, w, y, fill=theme.HAIRLINE)
            if ch.took is None and ch.unplugged is None:
                took, lasted = "Charging", "—"
            else:
                took = short_duration(ch.took)
                lasted = short_duration(ch.lasted) if ch.lasted is not None else (
                    f"{short_duration(now - ch.unplugged)} so far" if ch.unplugged is not None else "—")
            row = (day_label(ch.start, now), f"{ch.from_level}% → {ch.to_level}%", took, lasted)
            self.charge_rows.append(row)
            for x, text, anchor, fg in zip(xs, row, ("w", "w", "w", "e"),
                                           (theme.TEXT_2, theme.TEXT_2, theme.TEXT_2, theme.TEXT)):
                c.create_text(x, y + px(11), text=text, anchor=anchor, font=ui.font("mono"), fill=fg)
