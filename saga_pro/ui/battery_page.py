"""
Battery page: the level now, time left (or to full), average use per day and the last full
charge; the level over the last 7 / 14 / 30 days; the low-battery and fully-charged
notifications; the last charges.

Everything comes from readings the app makes anyway (battery_estimate.BatteryHistory): nothing
extra is asked of the mouse.
"""

from __future__ import annotations

import time
import tkinter as tk
from typing import TYPE_CHECKING, List, Optional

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

    def set_series(self, series, now: float) -> None:
        self.delete("bar")
        self.delete("axis")
        n = len(series)
        if not n:
            return
        px = self.ui.px
        step = self._cw / n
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
        marks = 6
        for k in range(marks):
            frac = k / (marks - 1)
            t = series[0][0] + frac * (series[-1][0] + 86400 / PER_DAY - series[0][0])
            text = "Now" if k == marks - 1 else day_label(t, now)
            anchor = "w" if k == 0 else ("e" if k == marks - 1 else "center")
            self.create_text(round(frac * self._cw), self._plot_h + px(9), text=text, anchor=anchor,
                             font=self.ui.font("label"), fill=theme.MUTED, tags=("axis",))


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
        if bat is not None and not asleep and connected:
            charging = bat.charge == ChargeStatus.CHARGING
            color = theme.battery_color(bat.level, charging)
            arrow = {ChargeStatus.CHARGING: "▲ ", ChargeStatus.NOT_CHARGING: "▼ ",
                     ChargeStatus.FULLY_CHARGED: "■ "}.get(bat.charge, "")
            self.state_label.configure(text=arrow + bat.charge.label, fg=color)
            self.now_tile.set(f"{bat.level}%", f"{bat.voltage_mv / 1000:.2f} V · {bat.temperature_c} °C", color)
            est = hist.estimate(bat.level, bat.charge, table.polling_rate if table else None, now=now)
            self._show_estimate(est)
        else:
            text, color = ("Asleep", theme.WARNING) if asleep else ("Not connected", theme.MUTED)
            self.state_label.configure(text=text, fg=color)
            self.now_tile.set("--", "Move the mouse to wake it" if asleep else "Waiting for the mouse",
                              theme.MUTED)
            self._show_estimate(None)

        drain = hist.drain_per_day(now)
        if drain is None:
            self.drain_tile.set("--", "Not enough data yet", theme.MUTED)
        else:
            self.drain_tile.set(f"{drain:.0f} %/d", profile_label(hist.profile))

        charges = hist.charges(limit=CHARGE_ROWS)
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
        self.chart.set_series(hist.level_series(now, days=days, per_day=PER_DAY), now)
        self._draw_charges(charges, now)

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

    def _draw_charges(self, charges: List[Charge], now: float) -> None:
        c, ui, px = self.table, self.ui, self.ui.px
        c.delete("all")
        xs = [px(x) for x in self._cols]
        for x, text, anchor in zip(xs, ("Date", "Charge", "Took", "Lasted"), ("w", "w", "w", "e")):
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
