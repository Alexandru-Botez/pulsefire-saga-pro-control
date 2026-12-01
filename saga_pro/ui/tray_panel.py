"""
Quick panel that opens over the tray icon on a click: battery, DPI stage, polling rate and the
everyday switches, without opening the window. Stage and polling changes are written to the
mouse and saved in its memory at once (like the tray menu); the window is one click away.

It closes when it loses the focus, on Esc, or on another click of the tray icon.
"""

from __future__ import annotations

import ctypes
import math
import sys
import time
import tkinter as tk
from typing import TYPE_CHECKING, List, Optional

from . import icons, theme
from ..device.protocol import DPI_MAX, DPI_MIN, SUPPORTED_POLLING_RATES, ChargeStatus
from .dpi_overlay import work_area_at_pointer
from .gfx import rgb_to_hex
from .widgets import Button, CellBar, Segmented, StatusChip, Toggle, Tooltip, Ui, cancel_after, led_image, make_label
from .sidebar import connection_glyph, short_connection

if TYPE_CHECKING:
    from ..app import SagaProApp

WIDTH = 360
PAD = 16
INNER = WIDTH - 2 * PAD
STAGE_GAP = 6
REOPEN_GUARD_S = 0.4      # the click on the tray icon that closed the panel must not reopen it
FOCUS_CHECK_MS = 60


def _rate_label(rate: int) -> str:
    return f"{rate // 1000}K" if rate >= 1000 else str(rate)


class PanelStage(tk.Canvas):
    """One DPI stage of the mouse: LED and DPI. A click switches the mouse to it."""

    def __init__(self, parent: tk.Misc, ui: Ui, index: int, width: int, command) -> None:
        self.ui = ui
        px = ui.px
        self._cw, self._ch = px(width), px(50)
        super().__init__(parent, width=self._cw, height=self._ch, bg=theme.SURFACE, highlightthickness=0, bd=0,
                         cursor="hand2", takefocus=1)
        self.stage_index = index
        self._bg = self.create_image(0, 0, anchor="nw")
        self._led = self.create_image(self._cw / 2, px(17), anchor="center")
        self._txt = self.create_text(self._cw / 2, px(36), text="--", font=ui.font("mono"), fill=theme.MUTED)
        self._refs: List[tk.PhotoImage] = []
        self._state = (0, theme.MUTED, False, False)
        self._hover = False
        for seq in ("<Button-1>", "<KeyPress-space>", "<Return>"):
            self.bind(seq, lambda e: command(self.stage_index))
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<FocusIn>", lambda e: self._set_hover(True))
        self.bind("<FocusOut>", lambda e: self._set_hover(False))

    def _set_hover(self, hover: bool) -> None:
        self._hover = hover
        self._paint()

    def set(self, dpi: int, color: str, enabled: bool, active: bool) -> None:
        self._state = (dpi, color, enabled, active)
        self._paint()

    @property
    def text(self) -> str:
        return self.itemcget(self._txt, "text")

    def _paint(self) -> None:
        ui, px = self.ui, self.ui.px
        dpi, color, enabled, active = self._state
        bw = max(1, px(1))
        if active:
            bg = ui.rrect(self._cw, self._ch, px(6), theme.SURFACE_2, theme.SURFACE, color, bw, volatile=True)
        else:
            bg = ui.rrect(self._cw, self._ch, px(6), theme.SURFACE, theme.SURFACE,
                          theme.BORDER_STRONG if self._hover else theme.BORDER, bw)
        led = led_image(ui, 20, 8, color if enabled else theme.DISABLED,
                        glow=(1.0 if active else 0.45) if enabled else 0.0, hollow=not enabled)
        self._refs = [bg, led]
        self.itemconfigure(self._bg, image=bg)
        self.itemconfigure(self._led, image=led)
        self.itemconfigure(self._txt, text=str(dpi) if dpi else "--",
                           fill="#FFFFFF" if active else (theme.TEXT_2 if enabled else theme.DISABLED))


class TrayPanel:
    def __init__(self, app: "SagaProApp", ui: Ui) -> None:
        self.app = app
        self.ui = ui
        self.top: Optional[tk.Toplevel] = None
        self._closed_at = 0.0
        self._focus_job: Optional[str] = None
        self.poll_var = tk.IntVar(master=app.root, value=1000)
        self.lights_var = tk.BooleanVar(master=app.root, value=app.light_cfg.enabled)
        self.stages: List[PanelStage] = []
        self._refs: List[tk.PhotoImage] = []

    # ---- showing ----------------------------------------------------------------------

    @property
    def visible(self) -> bool:
        try:
            return self.top is not None and self.top.state() == "normal"
        except tk.TclError:
            return False

    def toggle(self) -> None:
        """Tray icon clicked."""
        if self.visible:
            self.hide()
        elif time.monotonic() - self._closed_at > REOPEN_GUARD_S:
            self.show()

    def show(self) -> None:
        if self.top is None:
            self._build()
        top = self.top
        self.refresh()
        top.update_idletasks()
        w, h = top.winfo_reqwidth(), top.winfo_reqheight()
        left, upper, right, bottom = work_area_at_pointer(self.app.root)
        x, y = self.app.root.winfo_pointerxy()
        gap = self.ui.px(10)
        x = max(left + gap, min(x - w // 2, right - w - gap))
        y = max(upper + gap, min(y - h - gap, bottom - h - gap))
        top.geometry(f"+{x}+{y}")
        top.deiconify()
        top.lift()
        top.attributes("-topmost", True)
        top.focus_force()

    def hide(self, _e=None) -> None:
        if self.top is None:
            return
        cancel_after(self.top, self._focus_job)
        self._focus_job = None
        if self.visible:
            self._closed_at = time.monotonic()
        self.top.withdraw()

    def destroy(self) -> None:
        if self.top is not None:
            cancel_after(self.top, self._focus_job)
            try:
                self.top.destroy()
            except tk.TclError:
                pass
            self.top = None

    def _on_focus_out(self, _e=None) -> None:
        # Focus moves between the panel's own widgets too: look a moment later where it went.
        if self.top is not None and self._focus_job is None:
            self._focus_job = self.top.after(FOCUS_CHECK_MS, self._check_focus)

    def _check_focus(self) -> None:
        self._focus_job = None
        try:
            focus = self.top.focus_get()
        except (KeyError, tk.TclError):
            focus = None
        if focus is None or focus.winfo_toplevel() is not self.top:
            self.hide()

    def _open_window(self) -> None:
        self.hide()
        self.app.show_window()

    # ---- building ---------------------------------------------------------------------

    def _build(self) -> None:
        app, ui, px = self.app, self.ui, self.ui.px
        top = self.top = tk.Toplevel(app.root)
        top.withdraw()
        top.overrideredirect(True)
        top.configure(bg=theme.BORDER_STRONG)
        top.bind("<Escape>", self.hide)
        top.bind("<FocusOut>", self._on_focus_out, add="+")
        body = tk.Frame(top, bg=theme.SURFACE, padx=px(PAD), pady=px(PAD))
        body.pack(padx=1, pady=1)

        # Header: the mouse, its connection, open the window
        head = tk.Frame(body, bg=theme.SURFACE)
        head.pack(fill="x")
        photo = app._load_mouse_photo(40)
        if photo is not None:
            self._photo = photo
            tk.Label(head, image=photo, bg=theme.SURFACE, bd=0).pack(side="left")
        names = tk.Frame(head, bg=theme.SURFACE)
        names.pack(side="left", padx=(px(10), 0))
        make_label(names, ui, "Pulsefire Saga Pro", "title", theme.TEXT, theme.SURFACE).pack(anchor="w")
        self.conn_chip = StatusChip(names, ui, "Connecting", theme.MUTED, bg=theme.SURFACE, glyph=icons.signal_glyph)
        self.conn_chip.pack(anchor="w", pady=(px(2), 0))
        self.open_btn = Button(head, ui, "", self._open_window, variant="icon", width=30, height=30,
                               bg=theme.SURFACE, icon=icons.open_glyph)
        self.open_btn.pack(side="right")
        Tooltip(self.open_btn, ui, lambda: "Open the full window")

        # Battery
        bat = tk.Frame(body, bg=theme.SURFACE_2, padx=px(14), pady=px(12), highlightthickness=1,
                       highlightbackground=theme.BORDER, highlightcolor=theme.BORDER)
        bat.pack(fill="x", pady=(px(12), 0))
        row = tk.Frame(bat, bg=theme.SURFACE_2)
        row.pack(fill="x")
        self.level_label = make_label(row, ui, "--", "panel_big", theme.MUTED, theme.SURFACE_2)
        self.level_label.pack(side="left")
        lines = tk.Frame(row, bg=theme.SURFACE_2)
        lines.pack(side="left", padx=(px(12), 0), anchor="s", pady=(0, px(6)))
        self.estimate_label = make_label(lines, ui, "", "label", theme.TEXT_2, theme.SURFACE_2)
        self.estimate_label.pack(anchor="w")
        self.detail_label = make_label(lines, ui, "", "label", theme.MUTED, theme.SURFACE_2)
        self.detail_label.pack(anchor="w", pady=(px(2), 0))
        self.cells = CellBar(bat, ui, INNER - 30, bg=theme.SURFACE_2)
        self.cells.pack(pady=(px(8), 0))

        # DPI stage
        hdr = tk.Frame(body, bg=theme.SURFACE)
        hdr.pack(fill="x", pady=(px(14), px(8)))
        make_label(hdr, ui, "DPI stage", "label", theme.MUTED, theme.SURFACE).pack(side="left")
        make_label(hdr, ui, "Click to switch", "label", theme.MUTED, theme.SURFACE).pack(side="right")
        chips = tk.Frame(body, bg=theme.SURFACE)
        chips.pack(fill="x")
        sw = (INNER - 4 * STAGE_GAP) // 5
        for i in range(5):
            chip = PanelStage(chips, ui, i, sw if i < 4 else INNER - 4 * (sw + STAGE_GAP), self._pick_stage)
            chip.pack(side="left", padx=(0 if i == 0 else px(STAGE_GAP), 0))
            self.stages.append(chip)
        self.ruler = tk.Canvas(body, width=px(INNER), height=px(34), bg=theme.SURFACE, highlightthickness=0, bd=0)
        self.ruler.pack(pady=(px(8), 0))

        # Polling rate
        make_label(body, ui, "Polling rate · Hz", "label", theme.MUTED, theme.SURFACE).pack(anchor="w",
                                                                                         pady=(px(14), px(8)))
        self.poll_seg = Segmented(body, ui, [(r, _rate_label(r)) for r in SUPPORTED_POLLING_RATES], self.poll_var,
                                  self._pick_polling, width=INNER, height=30)
        self.poll_seg.pack()

        # Switches
        switches = tk.Frame(body, bg=theme.SURFACE)
        switches.pack(fill="x", pady=(px(12), 0))
        self.filter_hint = self._switch(switches, "Double-click filter", app.click_filter_var,
                                        app._on_click_filter_switch)
        self._switch(switches, "Show DPI on screen", app.dpi_overlay_var, app._on_dpi_overlay_switch)
        self.lights_hint = self._switch(switches, "Lights", self.lights_var, self._on_lights)
        self._switch(switches, "Start with Windows", app.startup_var, app._on_startup_checkbox)
        make_label(body, ui, "DPI and polling changes are saved to the mouse", "label", theme.MUTED,
                   theme.SURFACE).pack(anchor="w", pady=(px(10), 0))

        top.update_idletasks()
        self._round_corners()

    def _switch(self, parent: tk.Widget, title: str, var: tk.BooleanVar, command) -> tk.Label:
        ui, px = self.ui, self.ui.px
        tk.Frame(parent, bg=theme.HAIRLINE, height=max(1, px(1))).pack(fill="x")
        row = tk.Frame(parent, bg=theme.SURFACE, height=px(36))
        row.pack(fill="x")
        row.pack_propagate(False)
        lbl = make_label(row, ui, title, "small", theme.TEXT, theme.SURFACE, cursor="hand2")
        lbl.pack(side="left")
        lbl.bind("<Button-1>", lambda e: (var.set(not var.get()), command()))
        hint = make_label(row, ui, "", "label", theme.MUTED, theme.SURFACE)
        hint.pack(side="left", padx=(px(10), 0))
        Toggle(row, ui, var, command, width=30, height=16).pack(side="right")
        return hint

    def _round_corners(self) -> None:
        if sys.platform != "win32":
            return
        try:
            user32, dwmapi = ctypes.windll.user32, ctypes.windll.dwmapi
            hwnd = user32.GetParent(self.top.winfo_id()) or self.top.winfo_id()
            for attr, value in ((33, 2), (34, _colorref(theme.BORDER_STRONG))):   # round corners, border
                v = ctypes.c_int(value)
                dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
        except (AttributeError, OSError):
            pass

    # ---- actions ----------------------------------------------------------------------

    def _pick_stage(self, idx: int) -> None:
        self.app.quick_set_dpi_stage(idx)

    def _pick_polling(self, rate: int) -> None:
        self.app.quick_set_polling(rate)

    def _on_lights(self) -> None:
        self.app.set_lights(bool(self.lights_var.get()))

    # ---- state ------------------------------------------------------------------------

    def refresh(self) -> None:
        """Show the mouse's current state (called after every read of the mouse)."""
        if self.top is None:
            return
        app, ui, px = self.app, self.ui, self.ui.px
        with app.state_lock:
            bat, table = app.battery, app.dpi_table
            conn, asleep, connected = app.conn_label, app.asleep, app.connected
        dot = theme.SUCCESS if (connected and not asleep) else (theme.WARNING if asleep else theme.MUTED)
        self.conn_chip.set(short_connection(conn), dot, connection_glyph(conn))

        if bat is not None and connected and not asleep:
            charging = bat.charge == ChargeStatus.CHARGING
            color = theme.battery_color(bat.level, charging)
            self.level_label.configure(text=f"{bat.level}%", fg=color)
            est = app.battery_history.estimate(bat.level, bat.charge, table.polling_rate if table else None)
            if est is None:
                line = bat.charge.label
            elif est.kind == "full":
                line = "Fully charged"
            elif est.kind == "to_full":
                line = f"Full in {est.short()}" if est.seconds is not None else "Charging"
            else:
                line = f"{est.short()} left" if est.seconds is not None else "Estimating..."
            self.estimate_label.configure(text=line)
            self.detail_label.configure(text=f"{bat.voltage_mv / 1000:.2f} V · {bat.temperature_c} °C")
            self.cells.set(bat.level, color)
        else:
            self.level_label.configure(text="zZ" if asleep else "--", fg=theme.WARNING if asleep else theme.MUTED)
            self.estimate_label.configure(text="Asleep" if asleep else "Not connected")
            self.detail_label.configure(text="Move the mouse to wake it" if asleep else "Plug in the cable or dongle")
            self.cells.set(None, theme.MUTED)

        if table is not None and connected:
            for i, chip in enumerate(self.stages):
                s = table.stages[i]
                chip.set(s.dpi, rgb_to_hex(s.color), s.enabled, i == table.active_stage)
            self.poll_var.set(table.polling_rate)
            self.poll_seg.refresh(animate=False)
            self._draw_ruler(table.active_stage, table.active_dpi, rgb_to_hex(table.stages[table.active_stage].color))
        else:
            for chip in self.stages:
                chip.set(0, theme.MUTED, False, False)
            self._draw_ruler(None, None, theme.MUTED)

        n = app._clicks_blocked
        self.filter_hint.configure(text=(f"On · {n} blocked" if n else "On") if app.settings.get("click_filter")
                                   else "Off")
        cfg = app.light_cfg
        self.lights_var.set(cfg.enabled)
        self.lights_hint.configure(text=f"{cfg.active.name} · {cfg.brightness}%" if cfg.enabled else "Off")

    def _draw_ruler(self, stage: Optional[int], dpi: Optional[int], color: str) -> None:
        c, ui, px = self.ruler, self.ui, self.ui.px
        c.delete("all")
        w, h = px(INNER), px(34)
        bg = ui.rrect(w, h, px(6), theme.SURFACE_2, theme.SURFACE, theme.BORDER, max(1, px(1)))
        led = led_image(ui, 18, 8, color, glow=1.0 if stage is not None else 0.0)
        self._refs = [bg, led]
        c.create_image(0, 0, image=bg, anchor="nw")
        c.create_image(px(18), h / 2, image=led)
        c.create_text(px(32), h / 2, anchor="w", text=f"Stage {stage + 1}" if stage is not None else "Stage -",
                      font=ui.font("label"), fill=theme.TEXT_2)
        c.create_text(w - px(12), h / 2, anchor="e", text=f"{dpi:,}" if dpi else "--", font=ui.font("mono"),
                      fill=theme.TEXT)
        x0, x1 = px(96), w - px(64)
        ticks = 32
        lit = 0
        if dpi:
            t = math.log(max(DPI_MIN, min(DPI_MAX, dpi)) / DPI_MIN) / math.log(DPI_MAX / DPI_MIN)
            lit = max(1, int(round(t * ticks)))
        step = (x1 - x0) / ticks
        for i in range(ticks):
            xa = round(x0 + i * step)
            c.create_rectangle(xa, h / 2 - px(4), max(xa + 1, round(x0 + (i + 1) * step) - px(2)), h / 2 + px(4),
                               width=0, fill=color if i < lit else theme.TRACK)


def _colorref(hex_color: str) -> int:
    hex_color = hex_color.lstrip("#")
    r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
    return r | (g << 8) | (b << 16)
