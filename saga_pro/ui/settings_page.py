"""
Settings page: start with Windows, the on-screen DPI indicator, the battery notifications, the
double-click filter, the diagnostics log and the version. Each switch is bound to the same
variable as the tray panel's (the battery notifications are also in the tray icon's menu). Each
setting has its icon in a small tile on the left and its control on the right; an (i) after a
title says it explains itself when pointed at.
"""

from __future__ import annotations

import tkinter as tk
from typing import TYPE_CHECKING, Callable, Optional

from . import icons, theme
from ..click_filter import REPRESS_MS
from ..settings import LOW_ALERT_CHOICES
from ..version import __version__
from .performance_page import page_title
from .widgets import Button, Card, Segmented, Toggle, Tooltip, Ui, make_label

if TYPE_CHECKING:
    from ..app import SagaProApp

ROW_PAD = 9
ALERT_SEG_W = 196
TILE = 32                 # the icon tile on the left of each setting
TILE_GAP = 14


class SettingsPage:
    def __init__(self, parent: tk.Widget, ui: Ui, app: "SagaProApp", width: int, height: int) -> None:
        self.ui = ui
        self.app = app
        px = ui.px
        self.frame = tk.Frame(parent, bg=theme.BG, width=px(width), height=px(height))
        self.frame.pack_propagate(False)
        page_title(self.frame, ui, "Settings")

        card = Card(self.frame, ui, width, padx=18, pady=4)
        card.pack(pady=(px(10), 0))
        self.card = card
        self._inner = width - 36
        body = card.body
        self._first = True
        self.tiles: list = []
        self.info_icons: list = []           # the (i) after titles with a hint (tests)
        self._row(body, "Start with Windows", icon=icons.power_glyph,
                  toggle=(app.startup_var, app._on_startup_checkbox))
        self._row(body, "Show DPI on screen", icon=icons.screen_glyph,
                  tip="Shows the new DPI at the bottom of the screen for a moment when the stage changes.",
                  toggle=(app.dpi_overlay_var, app._on_dpi_overlay_switch))
        self._battery_row(body)
        self._row(body, "Notify when fully charged", icon=icons.battery_line_glyph,
                  tip="A Windows notification when the battery is full, so you can unplug the cable.",
                  toggle=(self.full_var, self._on_full))
        self.filter_tip = (f"For a worn switch that clicks twice when pressed once: a second click less than "
                           f"{REPRESS_MS:.0f} ms after the first, faster than any finger, is dropped. Works for "
                           f"every mouse on this PC.")
        holder = self._row(body, "Double-click filter", icon=icons.funnel_glyph, tip=self.filter_tip,
                           toggle=(app.click_filter_var, app._on_click_filter_switch))
        self.filter_count = make_label(holder, ui, "", "label", theme.TEXT_2, theme.SURFACE)
        self.filter_count.pack(anchor="w", pady=(px(3), 0))
        self.log_tip = "What the app did and any errors, in a text file: useful when something goes wrong."
        self._row(body, "Diagnostics log", icon=icons.page_glyph, tip=self.log_tip,
                  button=("Open log", app.open_log))
        # The version, under the card
        self.version_label = make_label(self.frame, ui, f"Pulsefire Saga Pro Control {__version__} · lightweight "
                                                        f"NGENUITY replacement · no account, no telemetry",
                                        "tiny", theme.MUTED, theme.BG, anchor="w")
        self.version_label.pack(anchor="w", padx=(px(18), 0), pady=(px(8), 0))
        self.refresh()

    def _battery_row(self, parent: tk.Widget) -> None:
        """Low battery notifications: off, 5, 10 or 15 % (when fully charged: the next row)."""
        ui, px, app = self.ui, self.ui.px, self.app
        self.alert_var = tk.IntVar(value=app.settings.get("low_battery_alert"))
        self.full_var = tk.BooleanVar(value=app.settings.get("full_charge_alert"))
        tk.Frame(parent, bg=theme.HAIRLINE, height=max(1, px(1))).pack(fill="x")
        row = tk.Frame(parent, bg=theme.SURFACE)
        row.pack(fill="x", pady=px(ROW_PAD))
        self.alert_seg = Segmented(row, ui, [(p, f"{p}%" if p else "Off") for p in LOW_ALERT_CHOICES],
                                   self.alert_var, self._on_alert, width=ALERT_SEG_W, height=28)
        self.alert_seg.pack(side="right", anchor="n")
        Tooltip(self.alert_seg, ui, lambda: "A Windows notification when the battery drops to this level.")
        self._tile(row, icons.bell_glyph)
        holder = tk.Frame(row, bg=theme.SURFACE)
        holder.pack(side="left", fill="x", expand=True)
        self.alert_seg.pack_configure(anchor="center")
        make_label(holder, ui, "Low battery notifications", "body", theme.TEXT, theme.SURFACE).pack(anchor="w")

    def _on_alert(self, pct: int) -> None:
        self.app.set_low_alert(pct)

    def _on_full(self) -> None:
        if bool(self.full_var.get()) != self.app.settings.get("full_charge_alert"):
            self.app.toggle_full_alert()

    def sync_alerts(self) -> None:
        """The battery notifications changed (here or in the tray menu)."""
        self.alert_var.set(self.app.settings.get("low_battery_alert"))
        self.alert_seg.refresh()
        self.full_var.set(self.app.settings.get("full_charge_alert"))

    def _tile(self, row: tk.Frame, glyph: Callable) -> tk.Canvas:
        """The setting's icon in a small rounded tile, on the left of its title."""
        ui, px = self.ui, self.ui.px
        cv = tk.Canvas(row, width=px(TILE), height=px(TILE), bg=theme.SURFACE, highlightthickness=0, bd=0)
        bg = ui.rrect(px(TILE), px(TILE), px(8), theme.SURFACE_2, theme.SURFACE, theme.BORDER, max(1, px(1)))
        fg = ui.glyph(glyph, 16, theme.TEXT_2)
        cv.create_image(0, 0, anchor="nw", image=bg)
        cv.create_image(px(TILE) // 2, px(TILE) // 2, image=fg)
        cv.images = (bg, fg)        # type: ignore[attr-defined]  # keep references
        cv.pack(side="left", padx=(0, px(TILE_GAP)))
        self.tiles.append(cv)
        return cv

    def _row(self, parent: tk.Widget, title: str, desc: str = "", tip: str = "",
             toggle: Optional[tuple] = None, button: Optional[tuple] = None,
             icon: Optional[Callable] = None) -> tk.Frame:
        """A setting: its icon tile, its title (a click on it flips the switch), a line under it if
        `desc`, a hint when pointing at the title if `tip`, the switch or button on the right.
        Returns the title's column, for more under it."""
        ui, px = self.ui, self.ui.px
        if not self._first:
            tk.Frame(parent, bg=theme.HAIRLINE, height=max(1, px(1))).pack(fill="x")
        self._first = False
        row = tk.Frame(parent, bg=theme.SURFACE)
        row.pack(fill="x", pady=px(ROW_PAD))
        control_w = 0
        if toggle is not None:
            var, command = toggle
            Toggle(row, ui, var, command, width=34, height=18).pack(side="right")
            control_w = 34
        elif button is not None:
            text, command = button
            Button(row, ui, text, command, variant="chip", width=96, height=28, radius=4,
                   bg=theme.SURFACE).pack(side="right")
            control_w = 96
        if icon is not None:
            self._tile(row, icon)
        holder = tk.Frame(row, bg=theme.SURFACE)
        holder.pack(side="left", fill="x", expand=True)
        line = tk.Frame(holder, bg=theme.SURFACE)
        line.pack(anchor="w")
        lbl = make_label(line, ui, title, "body", theme.TEXT, theme.SURFACE)
        lbl.pack(side="left")
        if toggle is not None:
            var, command = toggle
            lbl.configure(cursor="hand2")
            lbl.bind("<Button-1>", lambda e, v=var, c=command: (v.set(not v.get()), c()))
        if tip:
            Tooltip(lbl, ui, lambda: tip, width=300)
            # (i): there is more to read when pointing at it
            img = ui.glyph(icons.info_glyph, 13, theme.MUTED)
            info = tk.Label(line, image=img, bg=theme.SURFACE, bd=0)
            info.image = img            # type: ignore[attr-defined]  # keep a reference
            info.pack(side="left", padx=(px(6), 0))
            Tooltip(info, ui, lambda: tip, width=300)
            self.info_icons.append(info)
        if desc:
            make_label(holder, ui, desc, "tiny", theme.MUTED, theme.SURFACE, justify="left", anchor="w",
                       wraplength=px(self._inner - control_w - 40 - TILE - TILE_GAP)).pack(anchor="w", pady=(px(2), 0))
        return holder

    def refresh(self) -> None:
        app = self.app
        if app.settings.get("click_filter"):
            self.filter_count.configure(text=f"Double clicks blocked since the app started: {app._clicks_blocked}")
            if not self.filter_count.winfo_manager():
                self.filter_count.pack(anchor="w", pady=(self.ui.px(3), 0))
        elif self.filter_count.winfo_manager():
            self.filter_count.pack_forget()
