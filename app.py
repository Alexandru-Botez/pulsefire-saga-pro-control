"""
Pulsefire Saga Pro Control — lightweight NGENUITY replacement for Windows.
Features:
  - Live Windows system tray battery percentage icon & rich hover tooltip
  - DPI stages (200–26,000 in 50 DPI steps, up to 5 stages + indicator colors)
  - Polling rate (125 / 250 / 500 / 1000 / 2000 / 4000 Hz)
  - Live apply AND save to mouse onboard memory
  - Optional Start with Windows (standard Startup shortcut)
"""

import argparse
import ctypes
import os
import sys
import threading
import tkinter as tk
from tkinter import colorchooser, ttk
from typing import List, Optional, Tuple
import winreg

from hid_win32 import DeviceNotFoundError, HidError, NoReplyError, SagaProDevice
from protocol import (
    BatteryInfo,
    ChargeStatus,
    DPI_MAX,
    DPI_MIN,
    DPI_STEP,
    DpiStage,
    DpiTable,
    MAX_STAGES,
    SUPPORTED_POLLING_RATES,
    clamp_dpi,
)
from tray_icon import TrayMenuSpec, WindowsTrayIcon

APP_NAME = "Pulsefire Saga Pro Control"
RUN_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_REG_VALUE = "PulsefireSagaProControl"
POLL_INTERVAL_MS = 30000  # 30s battery & connection refresh

# Dark palette (HyperX-inspired)
BG = "#11131A"
CARD = "#1A1D28"
CARD_ALT = "#222636"
BORDER = "#2C3145"
TEXT = "#F3F4F8"
MUTED = "#98A0B8"
ACCENT = "#E51937"
ACCENT_HOVER = "#FF2A49"
GREEN = "#22C55E"
AMBER = "#FACC15"
CYAN = "#38BDF8"


def is_startup_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_KEY, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, RUN_REG_VALUE)
            return True
    except OSError:
        return False


def set_startup_enabled(enable: bool) -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enable:
                py_dir = os.path.dirname(sys.executable)
                pythonw = os.path.join(py_dir, "pythonw.exe")
                exe = pythonw if os.path.exists(pythonw) else sys.executable
                script = os.path.abspath(__file__)
                cmd = f'"{exe}" "{script}" --minimized'
                winreg.SetValueEx(key, RUN_REG_VALUE, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, RUN_REG_VALUE)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


class StageRow:
    def __init__(
        self,
        parent: tk.Widget,
        index: int,
        active_var: tk.IntVar,
        on_change: callable,
    ) -> None:
        self.index = index
        self.enabled_var = tk.BooleanVar(value=(index < 4))
        default_dpi = [400, 800, 1600, 3200, 6400][index]
        self.dpi_var = tk.IntVar(value=default_dpi)
        self.scale_var = tk.IntVar(value=min(default_dpi, 6400))
        self.color: Tuple[int, int, int] = [
            (255, 0, 0),
            (0, 0, 255),
            (255, 255, 0),
            (0, 255, 0),
            (255, 255, 255),
        ][index]
        self._on_change = on_change
        self._active_var = active_var

        self.frame = tk.Frame(parent, bg=CARD_ALT, padx=10, pady=6)
        self.frame.pack(fill="x", pady=3)

        self.radio = tk.Radiobutton(
            self.frame,
            text=f"Stage {index + 1}",
            variable=active_var,
            value=index,
            bg=CARD_ALT,
            fg=TEXT,
            activebackground=CARD_ALT,
            activeforeground=TEXT,
            selectcolor=BG,
            font=("Segoe UI", 9, "bold"),
            command=self._on_active_pick,
        )
        self.radio.pack(side="left")

        self.chk = tk.Checkbutton(
            self.frame,
            text="On",
            variable=self.enabled_var,
            bg=CARD_ALT,
            fg=MUTED,
            activebackground=CARD_ALT,
            activeforeground=TEXT,
            selectcolor=BG,
            font=("Segoe UI", 9),
            command=self._on_enable_toggle,
        )
        self.chk.pack(side="left", padx=(6, 10))

        self.color_btn = tk.Button(
            self.frame,
            text="",
            width=3,
            relief="flat",
            bd=0,
            cursor="hand2",
            bg=self.hex_color,
            activebackground=self.hex_color,
            command=self._pick_color,
        )
        self.color_btn.pack(side="left", padx=(0, 10))

        self.scale = tk.Scale(
            self.frame,
            from_=DPI_MIN,
            to=6400,
            resolution=DPI_STEP,
            orient="horizontal",
            showvalue=False,
            variable=self.scale_var,
            bg=CARD_ALT,
            fg=TEXT,
            troughcolor=BG,
            highlightthickness=0,
            activebackground=ACCENT,
            length=165,
            command=self._on_scale_drag,
        )
        self.scale.pack(side="left", padx=(0, 10), fill="x", expand=True)

        self.spin = tk.Spinbox(
            self.frame,
            from_=DPI_MIN,
            to=DPI_MAX,
            increment=DPI_STEP,
            textvariable=self.dpi_var,
            width=7,
            bg=BG,
            fg=TEXT,
            insertbackground=TEXT,
            buttonbackground=BORDER,
            relief="flat",
            font=("Segoe UI", 10, "bold"),
            justify="right",
            command=self._on_spin_change,
        )
        self.spin.pack(side="left")

        tk.Label(
            self.frame, text="DPI", bg=CARD_ALT, fg=MUTED, font=("Segoe UI", 9)
        ).pack(side="left", padx=(5, 0))

    @property
    def hex_color(self) -> str:
        r, g, b = self.color
        return f"#{r:02X}{g:02X}{b:02X}"

    def _on_scale_drag(self, val: str) -> None:
        self.dpi_var.set(int(float(val)))
        self._on_change()

    def _on_spin_change(self) -> None:
        try:
            v = int(self.dpi_var.get())
            self.scale_var.set(max(DPI_MIN, min(6400, v)))
        except (ValueError, tk.TclError):
            pass
        self._on_change()

    def _on_active_pick(self) -> None:
        if not self.enabled_var.get():
            self.enabled_var.set(True)
        self._on_change()

    def _on_enable_toggle(self) -> None:
        self._on_change()

    def _pick_color(self) -> None:
        chosen = colorchooser.askcolor(color=self.hex_color, title=f"Stage {self.index + 1} Indicator Color")
        if chosen and chosen[0]:
            r, g, b = (int(round(c)) for c in chosen[0])
            self.color = (r, g, b)
            self.color_btn.configure(bg=self.hex_color, activebackground=self.hex_color)
            self._on_change()

    def load_stage(self, stage: DpiStage) -> None:
        self.enabled_var.set(stage.enabled)
        self.dpi_var.set(stage.dpi)
        self.scale_var.set(max(DPI_MIN, min(6400, stage.dpi)))
        self.color = stage.color
        self.color_btn.configure(bg=self.hex_color, activebackground=self.hex_color)

    def to_stage(self) -> DpiStage:
        try:
            dpi = clamp_dpi(int(self.dpi_var.get()))
        except (ValueError, tk.TclError):
            dpi = 800
        self.dpi_var.set(dpi)
        return DpiStage(dpi=dpi, color=self.color, enabled=bool(self.enabled_var.get()))


class SagaProApp:
    def __init__(self, start_minimized: bool = False) -> None:
        self.device = SagaProDevice()
        self.state_lock = threading.Lock()
        self.battery: Optional[BatteryInfo] = None
        self.dpi_table: Optional[DpiTable] = None
        self.conn_label: str = "Searching..."
        self.asleep: bool = False
        self.connected: bool = False
        self.startup_var: Optional[tk.BooleanVar] = None
        self._exiting = False

        # Enable DPI awareness for sharp text & tray icons
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

        self.root = tk.Tk()
        self.root.title(APP_NAME)
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_window)

        self.active_stage_var = tk.IntVar(value=0)
        self.polling_var = tk.IntVar(value=1000)
        self.startup_var = tk.BooleanVar(value=is_startup_enabled())
        self.stage_rows: List[StageRow] = []
        self.poll_buttons: dict[int, tk.Button] = {}

        self._build_ui()

        if start_minimized:
            self.root.withdraw()
        else:
            self._center_window()

        self.tray = WindowsTrayIcon(
            on_open=lambda: self.root.after(0, self.show_window),
            on_refresh=lambda: self.root.after(0, self.refresh_async),
            on_select_dpi=lambda idx: self.root.after(0, lambda: self.quick_set_dpi_stage(idx)),
            on_select_polling=lambda rate: self.root.after(0, lambda: self.quick_set_polling(rate)),
            on_toggle_startup=lambda: self.root.after(0, self.toggle_startup),
            on_exit=lambda: self.root.after(0, self.quit_app),
            get_menu_spec=self._build_tray_menu_spec,
        )
        self.tray.start()

        self.refresh_async()
        self._schedule_poll()

    def _center_window(self) -> None:
        self.root.update_idletasks()
        w = self.root.winfo_width()
        h = self.root.winfo_height()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

    def _build_ui(self) -> None:
        outer = tk.Frame(self.root, bg=BG, padx=18, pady=16)
        outer.pack(fill="both", expand=True)

        # Header
        hdr = tk.Frame(outer, bg=BG)
        hdr.pack(fill="x", pady=(0, 12))
        tk.Label(
            hdr, text="PULSEFIRE SAGA PRO", bg=BG, fg=TEXT, font=("Segoe UI", 14, "bold")
        ).pack(side="left")
        self.conn_badge = tk.Label(
            hdr, text="Connecting...", bg=CARD_ALT, fg=MUTED, font=("Segoe UI", 9, "bold"), padx=10, pady=3
        )
        self.conn_badge.pack(side="right")

        # Battery & Telemetry Card
        bat_card = tk.Frame(outer, bg=CARD, padx=14, pady=12, highlightbackground=BORDER, highlightthickness=1)
        bat_card.pack(fill="x", pady=(0, 12))

        bat_left = tk.Frame(bat_card, bg=CARD)
        bat_left.pack(side="left", fill="x", expand=True)
        self.bat_pct_label = tk.Label(
            bat_left, text="--%", bg=CARD, fg=TEXT, font=("Segoe UI", 24, "bold")
        )
        self.bat_pct_label.pack(side="left")

        bat_meta = tk.Frame(bat_left, bg=CARD, padx=12)
        bat_meta.pack(side="left")
        self.bat_state_label = tk.Label(
            bat_meta, text="Battery Status", bg=CARD, fg=TEXT, font=("Segoe UI", 10, "bold"), anchor="w"
        )
        self.bat_state_label.pack(fill="x")
        self.bat_detail_label = tk.Label(
            bat_meta, text="Waiting for mouse...", bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w"
        )
        self.bat_detail_label.pack(fill="x")

        self.refresh_btn = tk.Button(
            bat_card,
            text="Refresh",
            bg=CARD_ALT,
            fg=TEXT,
            activebackground=BORDER,
            activeforeground=TEXT,
            relief="flat",
            padx=12,
            pady=6,
            cursor="hand2",
            font=("Segoe UI", 9, "bold"),
            command=self.refresh_async,
        )
        self.refresh_btn.pack(side="right")

        # Polling Rate Card
        poll_card = tk.Frame(outer, bg=CARD, padx=14, pady=12, highlightbackground=BORDER, highlightthickness=1)
        poll_card.pack(fill="x", pady=(0, 12))
        tk.Label(
            poll_card, text="POLLING RATE", bg=CARD, fg=MUTED, font=("Segoe UI", 9, "bold"), anchor="w"
        ).pack(fill="x", pady=(0, 8))

        poll_row = tk.Frame(poll_card, bg=CARD)
        poll_row.pack(fill="x")
        for rate in SUPPORTED_POLLING_RATES:
            btn = tk.Button(
                poll_row,
                text=f"{rate} Hz",
                bg=CARD_ALT,
                fg=TEXT,
                activebackground=ACCENT,
                activeforeground=TEXT,
                relief="flat",
                padx=10,
                pady=6,
                cursor="hand2",
                font=("Segoe UI", 9, "bold"),
                command=lambda r=rate: self._select_polling_ui(r),
            )
            btn.pack(side="left", expand=True, fill="x", padx=2)
            self.poll_buttons[rate] = btn

        # DPI Stages Card
        dpi_card = tk.Frame(outer, bg=CARD, padx=14, pady=12, highlightbackground=BORDER, highlightthickness=1)
        dpi_card.pack(fill="x", pady=(0, 12))

        dpi_hdr = tk.Frame(dpi_card, bg=CARD)
        dpi_hdr.pack(fill="x", pady=(0, 6))
        tk.Label(
            dpi_hdr, text="DPI STAGES (200 – 26,000)", bg=CARD, fg=MUTED, font=("Segoe UI", 9, "bold")
        ).pack(side="left")

        presets = tk.Frame(dpi_hdr, bg=CARD)
        presets.pack(side="right")
        tk.Label(presets, text="Active preset:", bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=(0, 4))
        for val in (400, 800, 1600, 3200):
            tk.Button(
                presets,
                text=str(val),
                bg=CARD_ALT,
                fg=TEXT,
                activebackground=BORDER,
                activeforeground=TEXT,
                relief="flat",
                padx=6,
                pady=1,
                cursor="hand2",
                font=("Segoe UI", 8, "bold"),
                command=lambda v=val: self._apply_preset_to_active(v),
            ).pack(side="left", padx=2)

        for i in range(MAX_STAGES):
            row = StageRow(dpi_card, i, self.active_stage_var, self._on_ui_edited)
            self.stage_rows.append(row)

        # Action Bar
        actions = tk.Frame(outer, bg=BG)
        actions.pack(fill="x", pady=(2, 8))

        self.apply_live_btn = tk.Button(
            actions,
            text="Apply Live",
            bg=CARD_ALT,
            fg=TEXT,
            activebackground=BORDER,
            activeforeground=TEXT,
            relief="flat",
            padx=14,
            pady=8,
            cursor="hand2",
            font=("Segoe UI", 10, "bold"),
            command=lambda: self.apply_settings_async(save_onboard=False),
        )
        self.apply_live_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.save_btn = tk.Button(
            actions,
            text="Apply & Save to Mouse",
            bg=ACCENT,
            fg=TEXT,
            activebackground=ACCENT_HOVER,
            activeforeground=TEXT,
            relief="flat",
            padx=16,
            pady=8,
            cursor="hand2",
            font=("Segoe UI", 10, "bold"),
            command=lambda: self.apply_settings_async(save_onboard=True),
        )
        self.save_btn.pack(side="left", fill="x", expand=True, padx=(6, 0))

        # Footer (Startup + Status)
        footer = tk.Frame(outer, bg=BG)
        footer.pack(fill="x")
        tk.Checkbutton(
            footer,
            text="Start minimized with Windows",
            variable=self.startup_var,
            bg=BG,
            fg=MUTED,
            activebackground=BG,
            activeforeground=TEXT,
            selectcolor=CARD,
            font=("Segoe UI", 9),
            command=self._on_startup_checkbox,
        ).pack(side="left")

        self.status_label = tk.Label(
            footer, text="Closing this window keeps the tray icon running.", bg=BG, fg=MUTED, font=("Segoe UI", 8)
        )
        self.status_label.pack(side="right")

        self._refresh_polling_buttons()

    def _on_ui_edited(self) -> None:
        # Guarantee at least one stage remains enabled
        if not any(row.enabled_var.get() for row in self.stage_rows):
            self.stage_rows[0].enabled_var.set(True)

    def _select_polling_ui(self, rate: int) -> None:
        self.polling_var.set(rate)
        self._refresh_polling_buttons()

    def _refresh_polling_buttons(self) -> None:
        current = self.polling_var.get()
        for rate, btn in self.poll_buttons.items():
            if rate == current:
                btn.configure(bg=ACCENT, fg=TEXT)
            else:
                btn.configure(bg=CARD_ALT, fg=MUTED)

    def _apply_preset_to_active(self, dpi: int) -> None:
        idx = self.active_stage_var.get()
        if 0 <= idx < len(self.stage_rows):
            self.stage_rows[idx].dpi_var.set(dpi)
            self.stage_rows[idx].scale_var.set(max(DPI_MIN, min(6400, dpi)))
            self.stage_rows[idx].enabled_var.set(True)

    def _on_startup_checkbox(self) -> None:
        want = bool(self.startup_var.get())
        if not set_startup_enabled(want):
            self.startup_var.set(is_startup_enabled())
            self._set_status("Could not update Windows startup setting.", error=True)
        else:
            self._set_status("Startup setting updated." if want else "Removed from Windows startup.")

    def toggle_startup(self) -> None:
        new_val = not is_startup_enabled()
        set_startup_enabled(new_val)
        self.startup_var.set(is_startup_enabled())

    def _set_status(self, msg: str, error: bool = False) -> None:
        self.status_label.configure(text=msg, fg=ACCENT if error else MUTED)

    def _schedule_poll(self) -> None:
        if not self._exiting:
            self.root.after(POLL_INTERVAL_MS, self._poll_tick)

    def _poll_tick(self) -> None:
        if not self._exiting:
            self.refresh_async(silent=True)
            self._schedule_poll()

    def refresh_async(self, silent: bool = False) -> None:
        if not silent:
            self._set_status("Reading mouse state...")
        threading.Thread(target=self._refresh_worker, args=(silent,), daemon=True).start()

    def _refresh_worker(self, silent: bool) -> None:
        try:
            dev_info = self.device.ensure_connected()
            awake = self.device.is_awake()
            if not awake:
                with self.state_lock:
                    self.connected = True
                    self.asleep = True
                    self.conn_label = f"{dev_info.connection_label} (Asleep)"
                self.root.after(0, lambda: self._sync_ui_from_state(silent=silent))
                return

            bat = self.device.read_battery()
            table = self.device.read_dpi_table()
            with self.state_lock:
                self.connected = True
                self.asleep = False
                self.conn_label = dev_info.connection_label
                self.battery = bat
                self.dpi_table = table
            self.root.after(0, lambda: self._sync_ui_from_state(silent=silent))
        except DeviceNotFoundError:
            with self.state_lock:
                self.connected = False
                self.asleep = False
                self.conn_label = "Not Connected"
                self.battery = None
            self.root.after(0, lambda: self._sync_ui_from_state(silent=silent, err="Mouse not connected."))
        except (NoReplyError, HidError) as exc:
            self.root.after(0, lambda e=str(exc): self._sync_ui_from_state(silent=silent, err=e))

    def _sync_ui_from_state(self, silent: bool = False, err: Optional[str] = None) -> None:
        with self.state_lock:
            connected = self.connected
            asleep = self.asleep
            conn_label = self.conn_label
            bat = self.battery
            table = self.dpi_table

        self.conn_badge.configure(
            text=conn_label,
            fg=GREEN if (connected and not asleep) else (AMBER if asleep else MUTED),
        )

        if bat is not None and not asleep:
            charging = bat.charge == ChargeStatus.CHARGING
            pct_color = CYAN if charging else (GREEN if bat.level >= 50 else (AMBER if bat.level >= 20 else ACCENT))
            self.bat_pct_label.configure(text=f"{bat.level}%", fg=pct_color)
            self.bat_state_label.configure(text=f"Battery · {bat.charge.label}")
            self.bat_detail_label.configure(
                text=f"{bat.voltage_mv / 1000:.2f} V  ·  {bat.temperature_c}°C"
            )
            dpi_txt = f"{table.active_dpi} DPI | {table.polling_rate} Hz" if table else ""
            tip = f"Pulsefire Saga Pro ({conn_label})\nBattery: {bat.level}% ({bat.charge.label})"
            if dpi_txt:
                tip += f"\n{dpi_txt}"
            self.tray.update(bat.level, charging, False, tip)
        elif asleep:
            self.bat_pct_label.configure(text="ZZ", fg=AMBER)
            self.bat_state_label.configure(text="Mouse Asleep")
            self.bat_detail_label.configure(text="Move or click the mouse to wake it.")
            self.tray.update(None, False, True, f"Pulsefire Saga Pro ({conn_label})")
        else:
            self.bat_pct_label.configure(text="--%", fg=MUTED)
            self.bat_state_label.configure(text="Disconnected")
            self.bat_detail_label.configure(text="Plug in the mouse or 2.4 GHz dongle.")
            self.tray.update(None, False, False, "Pulsefire Saga Pro — Disconnected")

        if table is not None and not silent:
            self.polling_var.set(table.polling_rate)
            self._refresh_polling_buttons()
            self.active_stage_var.set(table.active_stage)
            for i, stage in enumerate(table.stages):
                self.stage_rows[i].load_stage(stage)

        if err:
            self._set_status(err, error=True)
        elif not silent and table is not None:
            self._set_status(f"Synced: {table.active_dpi} DPI · {table.polling_rate} Hz")

    def _collect_table_from_ui(self) -> DpiTable:
        stages = [row.to_stage() for row in self.stage_rows]
        if not any(s.enabled for s in stages):
            stages[0].enabled = True
            self.stage_rows[0].enabled_var.set(True)
        active = self.active_stage_var.get()
        if not (0 <= active < len(stages)) or not stages[active].enabled:
            active = next(i for i, s in enumerate(stages) if s.enabled)
            self.active_stage_var.set(active)
        return DpiTable(polling_rate=self.polling_var.get(), active_stage=active, stages=stages)

    def apply_settings_async(self, save_onboard: bool = True) -> None:
        table = self._collect_table_from_ui()
        action = "Saving to mouse..." if save_onboard else "Applying live..."
        self._set_status(action)
        threading.Thread(target=self._write_worker, args=(table, save_onboard), daemon=True).start()

    def _write_worker(self, table: DpiTable, save_onboard: bool) -> None:
        try:
            confirmed = self.device.write_dpi_table(table, save_to_onboard=save_onboard)
            with self.state_lock:
                self.dpi_table = confirmed
            note = ""
            if confirmed.polling_rate != table.polling_rate:
                note = f" (mouse capped polling to {confirmed.polling_rate} Hz in this mode)"
            prefix = "Saved to mouse" if save_onboard else "Applied live"
            msg = f"{prefix}: {confirmed.active_dpi} DPI · {confirmed.polling_rate} Hz{note}"
            self.root.after(0, lambda: self._after_write_ok(msg))
        except Exception as exc:
            self.root.after(0, lambda e=str(exc): self._set_status(f"Write failed: {e}", error=True))

    def _after_write_ok(self, msg: str) -> None:
        self._sync_ui_from_state(silent=False)
        self._set_status(msg)

    def quick_set_dpi_stage(self, stage_idx: int) -> None:
        with self.state_lock:
            table = self.dpi_table
        if table is None:
            self.refresh_async()
            return
        stages = [DpiStage(s.dpi, s.color, s.enabled) for s in table.stages]
        if 0 <= stage_idx < len(stages):
            stages[stage_idx].enabled = True
            new_table = DpiTable(polling_rate=table.polling_rate, active_stage=stage_idx, stages=stages)
            threading.Thread(target=self._write_worker, args=(new_table, True), daemon=True).start()

    def quick_set_polling(self, rate: int) -> None:
        with self.state_lock:
            table = self.dpi_table
        if table is None:
            self.refresh_async()
            return
        new_table = DpiTable(
            polling_rate=rate,
            active_stage=table.active_stage,
            stages=[DpiStage(s.dpi, s.color, s.enabled) for s in table.stages],
        )
        threading.Thread(target=self._write_worker, args=(new_table, True), daemon=True).start()

    def _build_tray_menu_spec(self) -> TrayMenuSpec:
        with self.state_lock:
            bat = self.battery
            table = self.dpi_table
            conn = self.conn_label
            asleep = self.asleep

        if bat and not asleep:
            status = f"Battery: {bat.level}% ({bat.charge.label}) · {bat.voltage_mv / 1000:.2f}V"
        else:
            status = f"Pulsefire Saga Pro — {conn}"

        dpi_items = []
        if table:
            for i, s in enumerate(table.stages):
                if s.enabled:
                    dpi_items.append((i, f"Stage {i + 1}: {s.dpi} DPI", i == table.active_stage))
        else:
            dpi_items.append((0, "(Not synced yet)", False))

        poll_items = []
        cur_rate = table.polling_rate if table else 0
        for rate in SUPPORTED_POLLING_RATES:
            poll_items.append((rate, f"{rate} Hz", rate == cur_rate))

        return TrayMenuSpec(
            status_text=status,
            dpi_items=dpi_items,
            polling_items=poll_items,
            startup_enabled=is_startup_enabled(),
        )

    def show_window(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.refresh_async()

    def hide_window(self) -> None:
        self.root.withdraw()

    def quit_app(self) -> None:
        if self._exiting:
            return
        self._exiting = True
        self.tray.stop()
        self.device.close()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--minimized", action="store_true", help="Start minimized in the system tray")
    args = parser.parse_args()

    # Prevent duplicate tray icons
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    mutex = kernel32.CreateMutexW(None, False, "Local\\PulsefireSagaProControlMutex")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return

    try:
        app = SagaProApp(start_minimized=args.minimized)
        app.run()
    finally:
        if mutex:
            kernel32.CloseHandle(mutex)


if __name__ == "__main__":
    main()
