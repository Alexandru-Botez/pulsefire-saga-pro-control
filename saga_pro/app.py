"""
Pulsefire Saga Pro Control — lightweight NGENUITY replacement for Windows.
Features:
  - Live Windows system tray battery percentage icon & rich hover tooltip
  - DPI stages (200–26,000 in 50 DPI steps, up to 5 stages + indicator colors)
  - Polling rate (125 / 250 / 500 / 1000 / 2000 / 4000 Hz)
  - Live apply AND save to mouse onboard memory
  - Scroll-wheel LED: on/off, brightness, effects and presets (Lighting page)
  - Optional Start with Windows (standard Startup shortcut)
  - Optional double-click filter for a worn switch (click_filter.py)
"""

import argparse
from collections import OrderedDict
import ctypes
import functools
import hashlib
from ctypes import wintypes
import os
import sys
import threading
import time
import traceback
import tkinter as tk
from typing import Callable, List, Optional, Tuple
import winreg

from . import diagnostics
from .ui import icons, theme
from .ui.color_picker import open_color_popover
from .device.hid_win32 import DeviceNotFoundError, HidError, LightingState, LinkWatcher, NoReplyError, SagaProDevice
from .lighting import (LightingConfig, Preset, color_at, frames_for, load_config, loop_seconds,
                      save_config)
from .ui.dpi_overlay import DpiOverlay
from .ui.lighting_page import PREVIEW_IMAGE_HEIGHT, LightingPage
from .battery_alerts import BatteryAlerts
from .battery_estimate import BatteryHistory
from .click_filter import REPRESS_MS, ClickFilterProcess
from .settings import LOW_ALERT_CHOICES, Settings
from .mouse_memory import MouseMemory, fingerprint
from .shortcut import ensure_shortcuts, pythonw_exe
from .device.protocol import (
    BatteryInfo,
    ChargeStatus,
    DPI_MAX,
    DPI_MIN,
    DPI_STEP,
    DpiStage,
    DpiTable,
    LIGHT_MODE_FRAMES,
    LIGHT_MODE_OFF,
    LIVE_SLOT,
    MAX_STAGES,
    SAGA_PRO_PIDS,
    SAVED_SLOT,
    WIRED_PIDS,
    SUPPORTED_POLLING_RATES,
    VENDOR_ID,
    clamp_dpi,
)
from .ui.gfx import hex_to_rgb, rgb_to_hex
from .ui.tray_icon import TrayMenuSpec, WindowsTrayIcon
from .version import __version__
from .ui.widgets import (
    BatteryRing,
    Button,
    Card,
    ColorDot,
    LogSlider,
    NumberField,
    PopupMenu,
    RadioDot,
    Segmented,
    StatTile,
    StatusChip,
    Toggle,
    Tooltip,
    Ui,
    cancel_after,
    make_label,
)

APP_NAME = "Pulsefire Saga Pro Control"
APP_USER_MODEL_ID = "HyperX.PulsefireSagaProControl"
RUN_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_REG_VALUE = "PulsefireSagaProControl"
POLL_INTERVAL_MS = 30000  # 30s battery & connection refresh
# After the cable or the dongle is plugged in or out, re-read the mouse after each of
# these delays until one read succeeds: switching to 2.4 GHz takes the mouse a moment.
LINK_RETRY_DELAYS_MS = (600, 1500, 3000, 6000)
# The 2.4 GHz dongle reports when its radio link drops and comes back (see LinkWatcher).
LINK_LOST_GRACE_MS = 2500    # a re-sync takes ~1.6 s: show Asleep only when the link stays down longer
LINK_BACK_DELAY_MS = 400     # after the link is back, let it settle before reading the mouse
DPI_EVENT_DELAY_MS = 150     # after the DPI button on the mouse, re-read the stages
NO_REPLY_RETRY_MS = 2000     # no answer (usually a re-sync): ask again this much later...
NO_REPLY_RETRIES = 3         # ...this many times before showing the mouse as out of reach
LIVE_PREVIEW_FPS = 15        # live colors streamed while the Lighting page is open
LIGHT_SAVE_DELAY_MS = 500    # lighting.json is written this long after the last change
# Self-repairs, each written to the diagnostics log (diagnostics.py)
REFRESH_STUCK_S = 60         # a read of the mouse takes ~1 s: after this long, start over
WINDOW_FIX_DELAY_MS = 300    # a window smaller than its content is put back after this long...
WINDOW_FIX_MIN_GAP_S = 10    # ...at most this often, so the app never fights Windows in a loop
CLICK_FILTER_RESTARTS = 3    # the double-click filter process ended by itself: started again...
CLICK_FILTER_RESTART_MS = 2000   # ...this long after
PAGE_DASHBOARD, PAGE_LIGHTING = 0, 1

# Two-column dashboard (96-DPI pixels; scaled with the display):
# left = battery, polling rate, startup · right = DPI stages and the apply buttons.
LEFT_WIDTH = 300
RIGHT_WIDTH = 580
COLUMN_GAP = 16
CONTENT_WIDTH = LEFT_WIDTH + COLUMN_GAP + RIGHT_WIDTH
CARD_PAD_X = 20
LEFT_INNER_WIDTH = LEFT_WIDTH - 2 * CARD_PAD_X
INNER_WIDTH = RIGHT_WIDTH - 2 * CARD_PAD_X   # DPI stage rows
RING_SIZE = 96
SECTION_GAP = 12
HEADER_IMAGE_HEIGHT = 52   # product picture next to the title
ACTIONS_LIVE_WIDTH = 200   # "Apply live" button; "Save to mouse" takes the rest of the column
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # the folder with the launcher
ASSETS_DIR = os.path.join(ROOT_DIR, "assets")
LAUNCHER = os.path.join(ROOT_DIR, "PulsefireSagaPro.pyw")
APP_ICON_FILE = os.path.join(ASSETS_DIR, "app.ico")
WINDOW_ICON_SIZES = (64, 48, 40, 32, 24, 20, 16)

DEFAULT_DPIS = (400, 800, 1600, 3200, 6400)
DEFAULT_COLORS = ((255, 0, 0), (0, 0, 255), (255, 255, 0), (0, 255, 0), (255, 255, 255))

# Tooltips of Apply live / Save to mouse
TIPS = {
    "dpi_apply": "Send these settings to the mouse now. They last until it is switched off; "
                 "Save to mouse keeps them.",
    "dpi_apply_same": "Nothing to apply: the mouse already uses these settings.",
    "dpi_save": "Store these settings in the mouse's own memory: they stay after it is switched off, "
                "on any computer, even with this app closed.",
    "dpi_save_same": "Already saved in the mouse's own memory.",
    "light_apply": "Play this on the mouse now. It lasts until the mouse is switched off; "
                   "Save to mouse keeps it.",
    "light_apply_same": "Nothing to apply: the mouse already plays this.",
    "light_save": "Store this in the mouse's own memory: it stays after the mouse is switched off, "
                  "even with this app closed.",
    "light_save_same": "Already saved in the mouse's own memory.",
}


def table_fingerprint(table: DpiTable) -> list:
    """What a DPI table makes the mouse do, as plain data (compared to enable Apply / Save)."""
    return [int(table.polling_rate), int(table.active_stage),
            [[int(s.dpi), [int(c) for c in s.color], bool(s.enabled)] for s in table.stages]]


@functools.lru_cache(maxsize=64)
def _effect_digest(signature: tuple) -> str:
    effect, stops, speed, smooth, seed = signature
    frames = frames_for(Preset("", effect, list(stops), speed, smooth, seed))
    digest = hashlib.sha1(bytes(max(0, min(255, int(v))) for c in frames for v in c))
    if len(frames) > 1:
        digest.update(bytes([int(speed) & 0xFF]))       # the speed only matters when it moves
    return digest.hexdigest()[:16]


def lighting_target(cfg: LightingConfig) -> dict:
    """What Apply live / Save to mouse would put on the mouse for this lighting config."""
    if not cfg.enabled:
        return {"on": False}
    p = cfg.active
    return {"on": True, "bri": int(cfg.brightness), "speed": int(p.speed), "fx": _effect_digest(p.signature())}


def lighting_key(state) -> Optional[str]:
    """The part of a lighting target the mouse shows (None = unknown)."""
    if not isinstance(state, dict):
        return None
    if not state.get("on"):
        return "off"
    return f"{state.get('bri')}:{state.get('fx')}"


def startup_command() -> str:
    return f'"{pythonw_exe()}" "{LAUNCHER}" --minimized'


def registered_startup_command() -> Optional[str]:
    """The command Windows runs at sign-in for this app, or None when it is off."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_KEY, 0, winreg.KEY_READ) as key:
            return str(winreg.QueryValueEx(key, RUN_REG_VALUE)[0])
    except OSError:
        return None


def is_startup_enabled() -> bool:
    return registered_startup_command() is not None


def set_startup_enabled(enable: bool) -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enable:
                winreg.SetValueEx(key, RUN_REG_VALUE, 0, winreg.REG_SZ, startup_command())
            else:
                try:
                    winreg.DeleteValue(key, RUN_REG_VALUE)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


# --------------------------------------------------------------------------- Windows window chrome

def set_app_user_model_id() -> None:
    """Own taskbar identity, so Windows shows our icon instead of grouping under pythonw.exe."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass


def _colorref(hex_color: str) -> int:
    r, g, b = hex_to_rgb(hex_color)
    return r | (g << 8) | (b << 16)


def apply_dark_title_bar(root: tk.Tk) -> None:
    """Dark title bar matching the window (Windows 10 20H1+; caption colors on Windows 11)."""
    try:
        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi
    except (AttributeError, OSError):
        return
    try:
        user32.GetParent.argtypes = [wintypes.HWND]
        user32.GetParent.restype = wintypes.HWND
        user32.SetWindowPos.argtypes = [
            wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT,
        ]
        dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
        hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()

        def set_attr(attr: int, value: int) -> int:
            val = wintypes.DWORD(value)
            return dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val))

        if set_attr(20, 1) != 0:          # DWMWA_USE_IMMERSIVE_DARK_MODE
            set_attr(19, 1)               # same attribute on Windows 10 builds before 20H1
        set_attr(35, _colorref(theme.BG))       # DWMWA_CAPTION_COLOR (Windows 11)
        set_attr(36, _colorref(theme.TEXT_2))   # DWMWA_TEXT_COLOR
        set_attr(34, _colorref(theme.BORDER))   # DWMWA_BORDER_COLOR
        # SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)
    except Exception:
        pass


# --------------------------------------------------------------------------- DPI stage row

class StageRow:
    """One DPI stage: active radio, LED color, log slider, numeric field and on/off switch."""

    HEIGHT = 44

    def __init__(self, app: "SagaProApp", parent: tk.Widget, ui: Ui, index: int) -> None:
        self.app = app
        self.ui = ui
        self.index = index
        self.enabled_var = tk.BooleanVar(value=(index < 4))
        self.dpi = DEFAULT_DPIS[index]
        self.dpi_text = tk.StringVar(value=str(self.dpi))
        self.color: Tuple[int, int, int] = DEFAULT_COLORS[index]
        self.active = False

        px = ui.px
        self.w, self.h = px(INNER_WIDTH), px(self.HEIGHT)
        cv = self.canvas = tk.Canvas(parent, width=self.w, height=self.h, bg=theme.SURFACE,
                                     highlightthickness=0, bd=0)
        cv.pack(fill="x", pady=px(2))
        self._bg = cv.create_image(0, 0, anchor="nw")
        cy = self.h / 2

        # Left to right: radio · label · color · slider · field · switch
        x = 12
        self.radio = RadioDot(cv, ui, self._pick_active)
        cv.create_window(px(x), cy, window=self.radio, anchor="w")
        x += 16 + 12
        self.label = cv.create_text(px(x), cy, anchor="w", text=f"Stage {index + 1}",
                                    font=ui.font("body_bold"), fill=theme.TEXT_2)
        cv.tag_bind(self.label, "<Button-1>", lambda e: self._pick_active())
        x += 56 + 12
        self.dot = ColorDot(cv, ui, self.hex_color, self._pick_color)
        cv.create_window(px(x), cy, window=self.dot, anchor="w")
        x += 18 + 12
        switch_x = INNER_WIDTH - 12 - 36
        field_x = switch_x - 12 - 64
        self.slider = LogSlider(cv, ui, DPI_MIN, DPI_MAX, DPI_STEP, self.dpi, self._on_slider,
                                width=field_x - 12 - x, color=self.hex_color)
        cv.create_window(px(x), cy, window=self.slider, anchor="w")
        self.field = NumberField(cv, ui, self.dpi_text, self._on_field_commit, self._on_field_step)
        cv.create_window(px(field_x), cy, window=self.field, anchor="w")
        self.switch = Toggle(cv, ui, self.enabled_var, self._on_enable_toggle)
        cv.create_window(px(switch_x), cy, window=self.switch, anchor="w")
        self._refresh_visuals()

    @property
    def hex_color(self) -> str:
        return rgb_to_hex(self.color)

    # ---- interactions -----------------------------------------------------------

    def _pick_active(self) -> None:
        self.app.set_active_stage(self.index)

    def _pick_color(self) -> None:
        d = self.dot
        rx, ry = d.winfo_rootx(), d.winfo_rooty()

        def on_change(color: str, _final: bool) -> None:
            self.color = hex_to_rgb(color)
            self._refresh_visuals()

        open_color_popover(self.canvas, self.ui, self.hex_color, on_change,
                           (rx, ry, rx + d.winfo_width(), ry + d.winfo_height()),
                           title=f"STAGE {self.index + 1} COLOR", recents=self.app.light_cfg.recent_colors,
                           on_close=lambda _c, _keep: self.app.on_recent_colors_changed())

    def _on_slider(self, value: int, _final: bool) -> None:
        self.dpi = value
        self.dpi_text.set(str(value))
        self.app.dpi_ui_changed()

    def _on_field_commit(self) -> None:
        try:
            value = clamp_dpi(int(self.dpi_text.get()))
        except ValueError:
            value = self.dpi
        self.set_dpi(value)

    def _on_field_step(self, steps: int) -> None:
        self._on_field_commit()
        self.set_dpi(clamp_dpi(self.dpi + steps * DPI_STEP))

    def _on_enable_toggle(self) -> None:
        self.app.on_stage_enable_changed(self)

    # ---- state ------------------------------------------------------------------

    def set_dpi(self, value: int) -> None:
        self.dpi = clamp_dpi(value)
        self.dpi_text.set(str(self.dpi))
        self.slider.set_value(self.dpi)
        self.app.dpi_ui_changed()

    def set_active(self, active: bool) -> None:
        if active != self.active:
            self.active = active
            self._refresh_visuals()

    def _refresh_visuals(self) -> None:
        ui = self.ui
        enabled = bool(self.enabled_var.get())
        bg = theme.SURFACE_2 if self.active else theme.SURFACE
        if self.active:
            img = ui.rrect(self.w, self.h, ui.px(10), theme.SURFACE_2, theme.SURFACE, theme.ACCENT,
                           max(1, ui.px(1)))
            self.canvas.itemconfigure(self._bg, image=img)
        else:
            self.canvas.itemconfigure(self._bg, image="")
        label_fg = theme.TEXT if self.active else (theme.TEXT_2 if enabled else theme.MUTED)
        self.canvas.itemconfigure(self.label, fill=label_fg)
        self.radio.set_bg(bg)
        self.radio.set_selected(self.active)
        self.dot.set_bg(bg)
        self.dot.set_color(self.hex_color, dim=not enabled)
        self.slider.set_bg(bg, theme.TRACK_ON_RAISED if self.active else theme.TRACK)
        self.slider.set_color(self.hex_color)
        self.slider.set_enabled(enabled)
        self.field.set_style(bg, theme.BORDER_STRONG if self.active else theme.BORDER,
                             theme.TEXT if enabled else theme.MUTED)
        self.switch.set_bg(bg)
        self.app.dpi_ui_changed()

    def refresh(self) -> None:
        self._refresh_visuals()

    def load_stage(self, stage: DpiStage) -> None:
        self.enabled_var.set(stage.enabled)
        self.color = stage.color
        self.set_dpi(stage.dpi)
        self._refresh_visuals()

    def to_stage(self) -> DpiStage:
        self._on_field_commit()
        return DpiStage(dpi=clamp_dpi(self.dpi), color=self.color, enabled=bool(self.enabled_var.get()))


# --------------------------------------------------------------------------- application

class SagaProApp:
    def __init__(self, start_minimized: bool = False) -> None:
        self.device = SagaProDevice()
        self.state_lock = threading.Lock()
        self.battery: Optional[BatteryInfo] = None
        self.dpi_table: Optional[DpiTable] = None
        self.conn_label: str = "Searching..."
        self.asleep: bool = False
        self.connected: bool = False
        self._exiting = False
        self._chrome_applied = False
        # Refreshes run one at a time; a request during one runs right after it.
        self._refresh_inflight = False
        self._refresh_queued: Optional[bool] = None   # queued request's `silent`, None = none
        self._refresh_gen = 0                         # newest refresh; a stuck older one is ignored
        self._refresh_started = 0.0
        # Diagnostics log (diagnostics.py): states written only when they change
        self._mouse_log = diagnostics.Changes("Mouse")
        self._stream_log = diagnostics.Changes("Live preview on the mouse")
        self._usb_log = diagnostics.Changes("USB")      # one line per plug, not one per interface
        self._size_fix_job: Optional[str] = None
        self._last_size_fix = -WINDOW_FIX_MIN_GAP_S
        self._started_at = time.monotonic()
        # Re-read sequence after a USB plug/unplug (index into LINK_RETRY_DELAYS_MS)
        self._link_step: Optional[int] = None
        self._link_after_id: Optional[str] = None
        self._link_waiting = False
        # Lighting: saved presets, last state read from the mouse, one worker for device jobs
        self.light_cfg = load_config()
        self.light_state: Optional[LightingState] = None
        self._light_save_id: Optional[str] = None
        self._light_jobs: "OrderedDict[str, Callable[[], None]]" = OrderedDict()
        self._light_cv = threading.Condition()
        self._light_busy = False
        # Live preview stream: (preset, clock origin) to play, or None when stopped
        self._stream_src: Optional[Tuple[Preset, float]] = None
        self._stream_wake = threading.Event()
        # What the app last wrote to the mouse: Apply live / Save to mouse stay disabled while
        # they would change nothing (mouse_memory.py).
        self.memory = MouseMemory()
        # Battery readings over time, for "time left" and "full in" (battery_estimate.py)
        self.battery_history = BatteryHistory()
        # Low-battery / fully-charged notifications (battery_alerts.py), chosen in settings.json
        self.settings = Settings()
        self.battery_alerts = BatteryAlerts()
        self._alert_menu: Optional[PopupMenu] = None
        # Double-click filter: a small process of its own with a mouse hook (click_filter.py)
        self.click_filter = ClickFilterProcess(
            on_ready=lambda: self._call_soon(self._click_filter_ready),
            on_blocked=lambda total: self._call_soon(lambda: self._click_filter_blocked(total)),
            on_exit=lambda code, err: self._call_soon(lambda: self._click_filter_exited(code, err)))
        self._clicks_blocked = 0          # extra clicks dropped since the app started
        self._filter_proc_blocked = 0     # ...as counted by the filter process running now
        self._filter_restarts = 0
        self._dpi_writing = False
        self._ui_loaded_src: Optional[str] = None   # DPI table last loaded into the rows...
        self._ui_loaded_fp: Optional[str] = None    # ...and how the rows looked right after
        self._light_live = self.memory.get("lighting_live")
        self._light_seq = 0              # newest lighting upload; the buttons wait for it
        self._light_writing = False
        self._actions_job: Optional[str] = None
        self._actions_ready = False
        self._tips = {"dpi_apply": "", "dpi_save": ""}
        # Link events of the 2.4 GHz dongle: Asleep at once, a refresh when it is back
        self.link_watcher = LinkWatcher(self._on_link_event, self._on_dpi_stage_event)
        self._conn_base = "2.4 GHz Wireless"          # connection label without "(Asleep)"
        self._link_up: Optional[bool] = None
        self._link_lost_job: Optional[str] = None
        self._link_back_job: Optional[str] = None
        self._no_reply_count = 0
        self._no_reply_job: Optional[str] = None
        self._poll_job: Optional[str] = None

        # Enable DPI awareness for sharp text & tray icons
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
        set_app_user_model_id()

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(APP_NAME)
        self.root.configure(bg=theme.BG)
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_window)
        # Minimized or restored: the Lighting animation and the live preview only run while seen.
        self.root.bind("<Map>", self._on_root_map, add="+")
        self.root.bind("<Unmap>", self._on_root_map, add="+")
        self.root.bind("<Configure>", self._on_root_configure, add="+")
        self.root.report_callback_exception = self._on_callback_error
        self.ui = Ui(self.root)
        self._set_window_icon()

        self.active_stage_var = tk.IntVar(value=0)
        self.polling_var = tk.IntVar(value=1000)
        self.startup_var = tk.BooleanVar(value=is_startup_enabled())
        self.dpi_overlay_var = tk.BooleanVar(value=self.settings.get("dpi_overlay"))
        self.click_filter_var = tk.BooleanVar(value=self.settings.get("click_filter"))
        self.dpi_overlay = DpiOverlay(self.root, self.ui)
        self.page_var = tk.IntVar(value=PAGE_DASHBOARD)
        self.stage_rows: List[StageRow] = []

        self._build_ui()
        self._actions_ready = True
        self._update_actions()
        threading.Thread(target=self._light_worker_loop, name="lighting", daemon=True).start()
        threading.Thread(target=self._stream_loop, name="live-preview", daemon=True).start()

        if not start_minimized:
            self.show_window(refresh=False)

        self.tray = WindowsTrayIcon(
            on_open=lambda: self._call_soon(self.show_window),
            on_refresh=lambda: self._call_soon(self.refresh_async),
            on_select_dpi=lambda idx: self._call_soon(lambda: self.quick_set_dpi_stage(idx)),
            on_select_polling=lambda rate: self._call_soon(lambda: self.quick_set_polling(rate)),
            on_toggle_startup=lambda: self._call_soon(self.toggle_startup),
            on_exit=lambda: self._call_soon(self.quit_app),
            get_menu_spec=self._build_tray_menu_spec,
            on_hid_change=self._on_hid_change,
            on_open_log=lambda: self._call_soon(self.open_log),
            on_set_low_alert=lambda pct: self._call_soon(lambda: self.set_low_alert(pct)),
            on_toggle_full_alert=lambda: self._call_soon(self.toggle_full_alert),
            on_toggle_dpi_overlay=lambda: self._call_soon(self.toggle_dpi_overlay),
            on_toggle_click_filter=lambda: self._call_soon(self.toggle_click_filter),
        )
        self.tray.start()
        if self.settings.get("click_filter"):
            self._start_click_filter()
        self.root.after(1000, self._prepare_overlay)

        self.refresh_async()
        self._schedule_poll()

    def _prepare_overlay(self) -> None:
        try:
            self.dpi_overlay.prepare()
        except Exception as exc:
            diagnostics.log_exception("Preparing the on-screen DPI indicator failed", exc)

    # ---- window ---------------------------------------------------------------

    def _set_window_icon(self) -> None:
        """Title bar + taskbar icon (Tk picks the best size for each DPI)."""
        try:
            self._window_icons = [
                self.ui.gfx_image(("appicon", s), lambda s=s: icons.app_icon(s)) for s in WINDOW_ICON_SIZES
            ]
            self.root.iconphoto(True, *self._window_icons)
        except tk.TclError:
            pass

    def _center_window(self) -> None:
        self.root.update_idletasks()
        w = self.root.winfo_reqwidth()
        h = self.root.winfo_reqheight()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry(f"+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 2)}")

    def _build_ui(self) -> None:
        ui, px = self.ui, self.ui.px
        outer = tk.Frame(self.root, bg=theme.BG, padx=px(20))
        outer.pack(fill="both", expand=True, pady=(px(14), px(14)))

        self._build_header(outer)

        # Both pages share one grid cell; the header switch raises one over the other,
        # so the window keeps its size.
        pages = tk.Frame(outer, bg=theme.BG)
        pages.pack(fill="x")
        pages.grid_rowconfigure(0, weight=1)
        pages.grid_columnconfigure(0, weight=1)

        # Two columns. Row 0 holds the main cards, row 1 the bottom bars, so both
        # columns always end on the same line whatever the cards' exact heights.
        cols = self.dashboard = tk.Frame(pages, bg=theme.BG)
        cols.grid(row=0, column=0, sticky="nsew")
        cols.grid_rowconfigure(0, weight=1)

        left = tk.Frame(cols, bg=theme.BG)
        left.grid(row=0, column=0, sticky="ns")
        self._build_battery_card(left).pack(side="top")
        # Packed from the bottom: any height difference with the DPI card becomes
        # space between the two left cards instead of a gap under the column.
        self._build_polling_card(left).pack(side="bottom")

        right = tk.Frame(cols, bg=theme.BG)
        right.grid(row=0, column=1, sticky="n", padx=(px(COLUMN_GAP), 0))
        self._dpi_card = self._build_dpi_card(right)
        self._dpi_card.pack()

        self._build_startup_bar(cols).grid(row=1, column=0, sticky="s", pady=(px(SECTION_GAP), 0))
        self._build_actions(cols).grid(row=1, column=1, sticky="s", padx=(px(COLUMN_GAP), 0),
                                       pady=(px(SECTION_GAP), 0))

        self.lighting_page = LightingPage(pages, ui, self, self.light_cfg,
                                          self._load_mouse_photo(PREVIEW_IMAGE_HEIGHT),
                                          LEFT_WIDTH, RIGHT_WIDTH, COLUMN_GAP, CARD_PAD_X, ACTIONS_LIVE_WIDTH,
                                          SECTION_GAP)
        self.lighting_page.frame.grid(row=0, column=0, sticky="nsew")
        cols.tkraise()
        # Lighting cards exactly as tall as the dashboard's card row (the DPI card)
        self.root.update_idletasks()
        self.lighting_page.fit_height(self._dpi_card.body.winfo_reqheight() + 2 * px(16))

        # Footer: status line across the whole window
        footer = tk.Frame(outer, bg=theme.BG)
        footer.pack(fill="x", pady=(px(10), 0))
        self.status_icon = make_label(footer, ui, "", "icon_small", theme.MUTED, theme.BG)
        self.status_icon.pack(side="left", padx=(0, px(6)))
        make_label(footer, ui, f"v{__version__}", "tiny", theme.DISABLED, theme.BG).pack(side="right")
        self.status_text = make_label(footer, ui, "", "tiny", theme.MUTED, theme.BG, justify="left", anchor="w",
                                      wraplength=px(CONTENT_WIDTH - 80))
        self.status_text.pack(side="left", fill="x")
        self._set_status("Closing this window keeps the tray icon running.")

    def _build_header(self, parent: tk.Widget) -> None:
        """Logo and product name on the left; refresh button and connection chip on the right."""
        ui, px = self.ui, self.ui.px
        hdr = tk.Frame(parent, bg=theme.BG)
        hdr.pack(fill="x", pady=(0, px(SECTION_GAP)))
        self._logo = self._header_image()
        tk.Label(hdr, image=self._logo, bg=theme.BG, bd=0).pack(side="left")
        make_label(hdr, ui, "PULSEFIRE SAGA PRO", "title", theme.TEXT, theme.BG).pack(side="left", padx=(px(14), 0))
        self.page_seg = Segmented(hdr, ui, [(PAGE_DASHBOARD, "Performance"), (PAGE_LIGHTING, "Lighting")],
                                  self.page_var, self._on_page_change, width=232, height=34, bg=theme.BG)
        self.page_seg.pack(side="left", padx=(px(28), 0))
        self.refresh_btn = Button(hdr, ui, ui.icon("refresh"), self.refresh_async, variant="icon",
                                  width=32, height=32, radius=8, bg=theme.BG)
        self.refresh_btn.pack(side="right")
        self.conn_chip = StatusChip(hdr, ui, "Connecting...", theme.MUTED)
        self.conn_chip.pack(side="right", padx=(0, px(8)))

    def _header_image(self) -> tk.PhotoImage:
        """Product picture for the header, pre-scaled per display scale (assets/header_mouse_<h>.png)."""
        photo = self._load_mouse_photo(HEADER_IMAGE_HEIGHT)
        if photo is not None:
            return photo
        logo_px = self.ui.px(36)   # assets missing: fall back to the app icon
        return self.ui.gfx_image(("appicon", logo_px), lambda: icons.app_icon(logo_px))

    def _load_mouse_photo(self, height: int) -> Optional[tk.PhotoImage]:
        """The assets/header_mouse_<h>.png closest to `height` (96-DPI px) at this display scale."""
        want = self.ui.px(height)
        sizes = []
        try:
            for name in os.listdir(ASSETS_DIR):
                if name.startswith("header_mouse_") and name.endswith(".png"):
                    try:
                        sizes.append(int(name[len("header_mouse_"):-len(".png")]))
                    except ValueError:
                        pass
        except OSError:
            pass
        if sizes:
            best = min(sizes, key=lambda h: (abs(h - want), -h))
            try:
                return tk.PhotoImage(master=self.root, file=os.path.join(ASSETS_DIR, f"header_mouse_{best}.png"))
            except tk.TclError:
                pass
        return None

    def _build_battery_card(self, parent: tk.Widget) -> Card:
        """Battery ring with charge state, plus active DPI and polling rate tiles."""
        ui, px = self.ui, self.ui.px
        card = Card(parent, ui, LEFT_WIDTH, padx=CARD_PAD_X, pady=18)
        top = tk.Frame(card.body, bg=theme.SURFACE)
        top.pack(fill="x")
        self.ring = BatteryRing(top, ui, RING_SIZE)
        self.ring.pack(side="left")
        text_gap = 16
        holder = tk.Frame(top, bg=theme.SURFACE)
        holder.pack(side="left", fill="both", expand=True, padx=(px(text_gap), 0))
        mid = tk.Frame(holder, bg=theme.SURFACE)
        mid.pack(expand=True, anchor="w")  # centered on the ring, left aligned
        self.state_label = make_label(mid, ui, "Searching...", "state", theme.TEXT, theme.SURFACE, anchor="w")
        self.state_label.pack(anchor="w")
        # "~3 days left" / "Full in ~25 min": shown only while there is an estimate
        self.estimate_label = make_label(mid, ui, "", "small", theme.TEXT, theme.SURFACE, anchor="w")
        self.detail_label = make_label(mid, ui, "Waiting for mouse...", "small", theme.MUTED, theme.SURFACE,
                                       anchor="w", justify="left",
                                       wraplength=px(LEFT_INNER_WIDTH - RING_SIZE - text_gap))
        self.detail_label.pack(anchor="w", pady=(px(4), 0))
        # Battery notifications: "Alert at 10%" / "Alerts off", a click opens the choices
        self.alert_btn = Button(mid, ui, "", self.open_alert_menu, variant="chip", width=112, height=24,
                                radius=6, bg=theme.SURFACE, icon=icons.bell_glyph)
        self.alert_btn.pack(anchor="w", pady=(px(8), 0))
        Tooltip(self.alert_btn, ui, self._alert_tip)
        self._update_alert_button()

        tile_gap = 8
        tile_w = (LEFT_INNER_WIDTH - tile_gap) // 2
        tiles = tk.Frame(card.body, bg=theme.SURFACE)
        tiles.pack(fill="x", pady=(px(14), 0))
        self.dpi_tile = StatTile(tiles, ui, "--", "DPI", width=tile_w)
        self.dpi_tile.pack(side="left")
        self.hz_tile = StatTile(tiles, ui, "--", "Hz polling", width=tile_w)
        self.hz_tile.pack(side="right")
        return card

    def _build_polling_card(self, parent: tk.Widget) -> Card:
        ui, px = self.ui, self.ui.px
        card = Card(parent, ui, LEFT_WIDTH, padx=CARD_PAD_X, pady=16)
        hdr = tk.Frame(card.body, bg=theme.SURFACE)
        hdr.pack(fill="x", pady=(0, px(10)))
        make_label(hdr, ui, "POLLING RATE", "label", theme.MUTED, theme.SURFACE).pack(side="left")
        # Double-click filter for a worn switch (off unless switched on); the count in its tooltip
        lbl = make_label(hdr, ui, "Double-click filter", "tiny", theme.TEXT_2, theme.SURFACE, cursor="hand2")
        lbl.pack(side="right")
        lbl.bind("<Button-1>", lambda e: self.toggle_click_filter())
        sw = Toggle(hdr, ui, self.click_filter_var, self._on_click_filter_switch, width=26, height=14,
                    bg=theme.SURFACE)
        sw.pack(side="right", padx=(0, px(6)))
        for w in (sw, lbl):
            Tooltip(w, ui, self._click_filter_tip)
        self.polling_seg = Segmented(card.body, ui, [(r, str(r)) for r in SUPPORTED_POLLING_RATES],
                                     self.polling_var, lambda _v: self.dpi_ui_changed(), width=LEFT_INNER_WIDTH)
        self.polling_seg.pack(anchor="w")
        return card

    def _build_dpi_card(self, parent: tk.Widget) -> Card:
        ui, px = self.ui, self.ui.px
        card = Card(parent, ui, RIGHT_WIDTH, padx=CARD_PAD_X, pady=16)
        hdr = tk.Frame(card.body, bg=theme.SURFACE)
        hdr.pack(fill="x", pady=(0, px(6)))
        make_label(hdr, ui, "DPI STAGES", "label", theme.MUTED, theme.SURFACE).pack(side="left")
        make_label(hdr, ui, f"{DPI_MIN} – {DPI_MAX:,}", "tiny", theme.MUTED, theme.SURFACE).pack(
            side="left", padx=(px(8), 0))
        # On-screen indicator when the stage changes (DPI button on the mouse, tray menu)
        osd = Toggle(hdr, ui, self.dpi_overlay_var, self._on_dpi_overlay_switch, width=26, height=14,
                     bg=theme.SURFACE)
        osd.pack(side="left", padx=(px(18), 0))
        osd_lbl = make_label(hdr, ui, "Show on screen", "tiny", theme.TEXT_2, theme.SURFACE, cursor="hand2")
        osd_lbl.pack(side="left", padx=(px(6), 0))
        osd_lbl.bind("<Button-1>", lambda e: self.toggle_dpi_overlay())
        tip = ("When the DPI stage changes (DPI button on the mouse, tray menu), show the new DPI "
               "for a moment at the bottom of the screen.")
        Tooltip(osd, ui, lambda: tip)
        Tooltip(osd_lbl, ui, lambda: tip)
        for val in (3200, 1600, 800, 400):
            Button(hdr, ui, str(val), lambda v=val: self._apply_preset_to_active(v), variant="chip",
                   width=44, height=24, radius=6, bg=theme.SURFACE).pack(side="right", padx=(px(4), 0))
        make_label(hdr, ui, "Quick set", "tiny", theme.MUTED, theme.SURFACE).pack(side="right", padx=(0, px(4)))
        for i in range(MAX_STAGES):
            self.stage_rows.append(StageRow(self, card.body, ui, i))
        self.set_active_stage(0, enable=False)
        return card

    def _build_startup_bar(self, parent: tk.Widget) -> Card:
        """'Start minimized with Windows' switch, sized to line up with the action buttons."""
        ui, px = self.ui, self.ui.px
        card = Card(parent, ui, LEFT_WIDTH, padx=16, pady=11, radius=10)
        Toggle(card.body, ui, self.startup_var, self._on_startup_checkbox, width=30, height=16,
               bg=theme.SURFACE).pack(side="left")
        lbl = make_label(card.body, ui, "Start minimized with Windows", "small", theme.TEXT_2, theme.SURFACE,
                         cursor="hand2")
        lbl.pack(side="left", padx=(px(10), 0))
        lbl.bind("<Button-1>", lambda e: (self.startup_var.set(not self.startup_var.get()),
                                          self._on_startup_checkbox()))
        return card

    def _build_actions(self, parent: tk.Widget) -> tk.Frame:
        ui, px = self.ui, self.ui.px
        actions = tk.Frame(parent, bg=theme.BG)
        live_w, gap = ACTIONS_LIVE_WIDTH, 10
        self.apply_live_btn = Button(actions, ui, "Apply live", lambda: self.apply_settings_async(save_onboard=False),
                                     variant="secondary", width=live_w, height=40)
        self.apply_live_btn.pack(side="left")
        self.save_btn = Button(actions, ui, "Save to mouse", lambda: self.apply_settings_async(save_onboard=True),
                               variant="primary", width=RIGHT_WIDTH - live_w - gap, height=40,
                               icon=icons.chip_glyph)
        self.save_btn.pack(side="left", padx=(px(gap), 0))
        Tooltip(self.apply_live_btn, ui, lambda: self._tips["dpi_apply"])
        Tooltip(self.save_btn, ui, lambda: self._tips["dpi_save"])
        return actions

    # ---- UI events ----------------------------------------------------------------

    def set_active_stage(self, idx: int, enable: bool = True) -> None:
        if not (0 <= idx < len(self.stage_rows)):
            return
        self.active_stage_var.set(idx)
        if enable and not self.stage_rows[idx].enabled_var.get():
            self.stage_rows[idx].enabled_var.set(True)
        for i, row in enumerate(self.stage_rows):
            row.set_active(i == idx)
            row.refresh()

    def on_stage_enable_changed(self, row: StageRow) -> None:
        # Guarantee at least one stage remains enabled, and keep the active stage enabled.
        if not any(r.enabled_var.get() for r in self.stage_rows):
            row.enabled_var.set(True)
        active = self.active_stage_var.get()
        if not self.stage_rows[active].enabled_var.get():
            active = next(i for i, r in enumerate(self.stage_rows) if r.enabled_var.get())
        self.set_active_stage(active, enable=False)

    def _apply_preset_to_active(self, dpi: int) -> None:
        idx = self.active_stage_var.get()
        if 0 <= idx < len(self.stage_rows):
            row = self.stage_rows[idx]
            row.set_dpi(dpi)
            row.enabled_var.set(True)
            row.refresh()

    def _on_startup_checkbox(self) -> None:
        want = bool(self.startup_var.get())
        if not set_startup_enabled(want):
            self.startup_var.set(is_startup_enabled())
            self._set_status("Could not update Windows startup setting.", kind="error")
        else:
            self._set_status("Will start minimized with Windows." if want else "Removed from Windows startup.",
                             kind="ok")

    def toggle_startup(self) -> None:
        new_val = not is_startup_enabled()
        set_startup_enabled(new_val)
        self.startup_var.set(is_startup_enabled())

    # ---- battery notifications --------------------------------------------------------

    def set_low_alert(self, pct: int) -> None:
        if pct not in LOW_ALERT_CHOICES:
            return
        self.settings.set("low_battery_alert", pct)
        self._update_alert_button()
        self._set_status(f"Notification when the battery is at {pct}%." if pct
                         else "No low-battery notification.", kind="ok")

    def toggle_full_alert(self) -> None:
        on = not self.settings.get("full_charge_alert")
        self.settings.set("full_charge_alert", on)
        self._set_status("Notification when fully charged." if on
                         else "No notification when fully charged.", kind="ok")

    def _update_alert_button(self) -> None:
        pct = self.settings.get("low_battery_alert")
        self.alert_btn.set_text(f"Alert at {pct}%" if pct else "Alerts off",
                                icon=icons.bell_glyph if pct else icons.bell_off_glyph)

    def _alert_tip(self) -> str:
        pct = self.settings.get("low_battery_alert")
        low = (f"A Windows notification when the battery drops to {pct}%" if pct
               else "No notification when the battery is low")
        full = " and when it is fully charged." if self.settings.get("full_charge_alert") else "."
        return f"{low}{full} Click to change."

    def open_alert_menu(self) -> None:
        menu = self._alert_menu
        if menu is not None and (menu.alive or time.monotonic() - menu.closed_at < 0.3):
            menu.close()          # a second click on the button closes it
            return
        pct = self.settings.get("low_battery_alert")
        items = [(f"Low battery at {p}%" if p else "No low-battery alert", p == pct,
                  lambda p=p: self.set_low_alert(p)) for p in LOW_ALERT_CHOICES]
        items += [None, ("When fully charged", self.settings.get("full_charge_alert"), self.toggle_full_alert)]
        self._alert_menu = PopupMenu(self.alert_btn, self.ui, items)

    def _check_battery_alerts(self, bat: BatteryInfo, estimate: str) -> None:
        """Windows notification when the battery reaches the chosen level, or is fully charged."""
        try:
            alert = self.battery_alerts.check(bat.level, bat.charge, self.settings.get("low_battery_alert"),
                                              self.settings.get("full_charge_alert"))
            if alert is None:
                return
            if alert.kind == "low":
                text = f"{estimate}. " if estimate else ""
                self.tray.notify(f"Mouse battery low: {alert.level}%", f"{text}Plug in the cable to charge.",
                                 warning=True)
            else:
                self.tray.notify("Mouse fully charged", "100% · you can unplug the cable.")
            diagnostics.log(f"Battery notification: {alert.kind} at {alert.level}%")
        except Exception as exc:
            diagnostics.log_exception("Battery notification failed", exc)

    def set_status(self, msg: str, kind: str = "info") -> None:
        self._set_status(msg, kind)

    def _on_callback_error(self, exc_type, exc, tb) -> None:
        """A bug in a Tk callback: keep the app running, log the traceback, say so in the status bar.
        (Under pythonw there is no console, so Tk's default report would be invisible.)"""
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        diagnostics.log(f"Error in the window:\n{text}")
        if sys.stderr is not None:
            sys.stderr.write(text)
        try:
            self._set_status(f"Unexpected error: {exc} (tray menu > Open log)", kind="error")
        except Exception:
            pass

    def open_log(self) -> None:
        """Tray menu > Open log: the diagnostics log in the default text editor."""
        path = diagnostics.log_path() or diagnostics.default_path()
        diagnostics.log("Log opened from the tray menu")
        try:
            if not os.path.exists(path):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                open(path, "a", encoding="utf-8").close()
            os.startfile(path)
        except OSError as exc:
            self._set_status(f"Could not open the log: {exc}", kind="error")

    # ---- Apply live / Save to mouse: only when they would change something ------------------

    def dpi_ui_changed(self) -> None:
        """A DPI row or the polling rate changed in the window."""
        if self._actions_ready:
            self._schedule_actions()

    def on_recent_colors_changed(self) -> None:
        self._schedule_light_save()

    def _schedule_actions(self) -> None:
        """Update the buttons once the current burst of changes is over (a drag sends many)."""
        if self._actions_job is None and not self._exiting:
            self._actions_job = self.root.after_idle(self._update_actions)

    def _ui_table(self) -> DpiTable:
        """The DPI table shown in the window, as it would be written (unlike _collect_table_from_ui
        it changes nothing in the window)."""
        stages = [DpiStage(dpi=clamp_dpi(r.dpi), color=tuple(r.color), enabled=bool(r.enabled_var.get()))
                  for r in self.stage_rows]
        if not any(s.enabled for s in stages):
            stages[0].enabled = True
        active = self.active_stage_var.get()
        if not (0 <= active < len(stages)) or not stages[active].enabled:
            active = next(i for i, s in enumerate(stages) if s.enabled)
        return DpiTable(polling_rate=self.polling_var.get(), active_stage=active, stages=stages)

    def _ui_fp(self) -> str:
        return fingerprint(table_fingerprint(self._ui_table()))

    def _blocked(self, writing: bool) -> Optional[str]:
        """Why nothing can be written now ("" while writing: no tooltip), or None."""
        if writing:
            return ""
        with self.state_lock:
            connected, asleep = self.connected, self.asleep
        if not connected:
            return "Connect the mouse first."
        if asleep:
            return "The mouse is asleep · move it to wake it."
        return None

    def _update_actions(self) -> None:
        self._actions_job = None
        if self._exiting:
            return
        # Performance: the live table is read back from the mouse; the saved one is remembered.
        with self.state_lock:
            live = self.dpi_table
        ui_value = table_fingerprint(self._ui_table())
        reason = self._blocked(self._dpi_writing)
        if reason is None and live is None:
            reason = "Reading the mouse's settings..."
        if reason is None:
            apply_on = fingerprint(ui_value) != fingerprint(table_fingerprint(live))
            save_on = not self.memory.matches("dpi_saved", ui_value)
            self._tips["dpi_apply"] = TIPS["dpi_apply" if apply_on else "dpi_apply_same"]
            self._tips["dpi_save"] = TIPS["dpi_save" if save_on else "dpi_save_same"]
        else:
            apply_on = save_on = False
            self._tips["dpi_apply"] = self._tips["dpi_save"] = reason
        self.apply_live_btn.set_enabled(apply_on)
        self.save_btn.set_enabled(save_on)

        # Lighting: both the live and the saved effect are remembered (the mouse can't tell).
        key = lighting_key(lighting_target(self.light_cfg))
        reason = self._blocked(self._light_writing)
        if reason is None:
            apply_on = key != lighting_key(self._light_live)
            save_on = key != lighting_key(self.memory.get("lighting_saved"))
            self.lighting_page.set_actions(apply_on, save_on,
                                           TIPS["light_apply" if apply_on else "light_apply_same"],
                                           TIPS["light_save" if save_on else "light_save_same"])
        else:
            self.lighting_page.set_actions(False, False, reason, reason)

    def _set_light_live(self, live: Optional[dict], persist: bool = True) -> None:
        self._light_live = live
        if persist:
            self.memory.set("lighting_live", live)

    def _reconcile_light_live(self, st: LightingState) -> None:
        """After reading the mouse: what does it play now? It only tells mode, speed and
        brightness, so a remembered effect (live, else saved) is trusted when those match."""
        if st.mode == LIGHT_MODE_OFF:
            live: Optional[dict] = {"on": False}
        else:
            live = None
            if st.mode == LIGHT_MODE_FRAMES:
                for cand in (self._light_live, self.memory.get("lighting_saved")):
                    if isinstance(cand, dict) and cand.get("on") and cand.get("speed") == st.speed:
                        live = dict(cand, bri=st.brightness)
                        break
        self._set_light_live(live)

    # ---- pages ----------------------------------------------------------------------

    def _on_page_change(self, page: int) -> None:
        if page == PAGE_LIGHTING:
            self.lighting_page.show()
            if self.light_cfg.enabled and self.light_cfg.preview_on_mouse:
                self._set_status("Previewing on the mouse · Apply live or Save to mouse to keep the effect.")
        else:
            self.lighting_page.hide()
            self.dashboard.tkraise()
        self._update_stream()

    # ---- lighting ---------------------------------------------------------------------

    def lighting_changed(self, what: str) -> None:
        """Called by the Lighting page after every change it made to self.light_cfg."""
        cfg = self.light_cfg
        if what == "enabled":
            if cfg.enabled:
                preset, bri = cfg.active.copy(), cfg.brightness
                self._submit_light_write(lambda seq, target: self._light_upload_job(
                    preset, bri, False, seq, target, quiet=True))
                self._set_status("Lights on · loading the effect...", kind="busy")
            else:
                self._submit_light_write(lambda seq, target: self._light_off_job(seq, target))
                self._set_status("Lights off (live) · Save to mouse to keep them off.", kind="ok")
        elif what in ("brightness", "brightness_final"):
            bri = cfg.brightness
            live = self._light_live
            if isinstance(live, dict) and live.get("on"):
                # the live write follows right away: count it as done, or Apply would blink while dragging
                self._set_light_live(dict(live, bri=bri), persist=(what == "brightness_final"))
            self._submit_light("brightness", lambda: self._light_brightness_job(bri))
        if what != "brightness":
            self._schedule_light_save()
        self._update_stream()
        self._schedule_actions()

    def lighting_apply(self, save: bool) -> None:
        cfg = self.light_cfg
        preset, bri, enabled = cfg.active.copy(), cfg.brightness, cfg.enabled
        if enabled:
            self._set_status(f"Uploading “{preset.name}”...", kind="busy")
            self._submit_light_write(lambda seq, target: self._light_upload_job(preset, bri, save, seq, target))
        else:
            self._submit_light_write(lambda seq, target: self._light_off_job(seq, target, save=save, report=True))

    def _submit_light_write(self, make_job: Callable[[int, dict], None]) -> None:
        """Queue an upload or lights-off job. The buttons stay disabled until the newest one is done."""
        self._light_seq += 1
        seq, target = self._light_seq, lighting_target(self.light_cfg)
        self._light_writing = True
        self._submit_light("upload", lambda: make_job(seq, target))
        self._update_actions()

    def _light_brightness_job(self, bri: int) -> None:
        try:
            self.device.write_brightness(bri, LIVE_SLOT)
        except Exception:
            self._call_soon(lambda: self._set_light_live(None))    # what the mouse shows is unknown now
            raise

    def _light_upload_job(self, preset: Preset, brightness: int, save: bool, seq: int, target: dict,
                          quiet: bool = False) -> None:
        frames = frames_for(preset)
        slots = (LIVE_SLOT, SAVED_SLOT) if save else (LIVE_SLOT,)
        last = {"pct": -1}

        def progress(slot_i: int, frac: float) -> None:
            pct = int((slot_i + frac) / len(slots) * 100)
            if pct // 10 != last["pct"] // 10 and len(frames) > 1:
                last["pct"] = pct
                self._call_soon(lambda: self._set_status(f"Uploading “{preset.name}”... {pct}%",
                                                            kind="busy"))

        try:
            self._ensure_awake_for_lighting()
            for i, slot in enumerate(slots):
                self.device.upload_frames(frames, preset.speed, slot, lambda f, i=i: progress(i, f))
                self.device.write_brightness(brightness, slot)
            if save:
                msg = f"Saved to mouse · “{preset.name}” stays on after power off"
            else:
                msg = f"Applied live · “{preset.name}”" + ("" if quiet else " (Save to mouse to keep it)")
            self._call_soon(lambda: self._after_light_job(msg, "ok", seq=seq, target=target, save=save))
        except Exception as exc:
            self._call_soon(lambda e=str(exc): self._after_light_job(f"Lighting failed: {e}", "error", seq=seq))

    def _light_off_job(self, seq: int, target: dict, save: bool = False, report: bool = False) -> None:
        try:
            self._ensure_awake_for_lighting()
            self.device.lights_off(LIVE_SLOT)
            if save:
                self.device.lights_off(SAVED_SLOT)
            msg = "Saved to mouse · lights stay off" if save else "Lights off (live)"
            self._call_soon(lambda: self._after_light_job(msg, "ok", report, seq=seq, target=target, save=save))
        except Exception as exc:
            self._call_soon(lambda e=str(exc): self._after_light_job(f"Lighting failed: {e}", "error", seq=seq))

    def _ensure_awake_for_lighting(self) -> None:
        state = self.device.link_state()
        if state is None:
            raise HidError("the mouse is not answering · move it to wake it, then try again")
        if not state:
            raise HidError("the mouse is asleep · move it to wake it, then try again")

    def _after_light_job(self, msg: str, kind: str, report: bool = True, seq: Optional[int] = None,
                         target: Optional[dict] = None, save: bool = False) -> None:
        if seq is not None:
            if kind == "ok":
                self._set_light_live(target)
                if save:
                    self.memory.set("lighting_saved", target)
            else:
                self._set_light_live(None)          # may be half written
            if seq == self._light_seq:
                self._light_writing = False
        if report or kind == "error":
            self._set_status(msg, kind=kind)
        self._update_actions()

    def _submit_light(self, key: str, job: Callable[[], None]) -> None:
        """Queue a lighting device job; a newer job with the same key replaces a waiting one."""
        with self._light_cv:
            self._light_jobs.pop(key, None)
            self._light_jobs[key] = job
            self._light_cv.notify()

    def _light_worker_loop(self) -> None:
        while not self._exiting:
            with self._light_cv:
                while not self._light_jobs and not self._exiting:
                    self._light_cv.wait()           # woken by _submit_light / quit_app: no idle wake-ups
                if self._exiting:
                    return
                _key, job = self._light_jobs.popitem(last=False)
                self._light_busy = True
            try:
                job()
            except Exception as exc:
                diagnostics.log_exception(f"Lighting job {_key!r} failed", exc)
                self._call_soon(lambda e=str(exc): self._set_status(f"Lighting failed: {e}", kind="error"))
            finally:
                self._light_busy = False
                self._stream_wake.set()             # the preview stream waits for lighting jobs

    def _schedule_light_save(self) -> None:
        if self._light_save_id is not None:
            self.root.after_cancel(self._light_save_id)
        self._light_save_id = self.root.after(LIGHT_SAVE_DELAY_MS, self._save_light_cfg)

    def _save_light_cfg(self) -> None:
        self._light_save_id = None
        err = save_config(self.light_cfg)
        if err:
            self._set_status(f"Could not save lighting presets: {err}", kind="error")

    # ---- live preview stream ----------------------------------------------------------------

    def _update_stream(self) -> None:
        """Stream the edited effect to the mouse only while it can be seen being edited."""
        cfg = self.light_cfg
        with self.state_lock:
            reachable = self.connected and not self.asleep
        on = (self.page_var.get() == PAGE_LIGHTING and self._window_visible() and cfg.enabled
              and cfg.preview_on_mouse and reachable)
        self._stream_src = (cfg.active, self.lighting_page.clock_origin) if on else None
        self._stream_wake.set()

    def _on_root_map(self, e: tk.Event) -> None:
        if e.widget is not self.root or self._exiting or not self._actions_ready:
            return
        if self._window_visible() and self.page_var.get() == PAGE_LIGHTING:
            self.lighting_page.show()
        else:
            self.lighting_page.hide()
        self._update_stream()

    def _window_visible(self) -> bool:
        try:
            return self.root.state() == "normal"
        except tk.TclError:
            return False

    def _stream_loop(self) -> None:
        period = 1.0 / LIVE_PREVIEW_FPS
        failures = 0
        while not self._exiting:
            src = self._stream_src
            if src is None or self._light_busy:
                # Sleep until something changes (_update_stream, a finished lighting job, quit):
                # no wake-ups while the window is hidden. The flag is cleared after waking and the
                # state read again, so a change made in between is never missed.
                self._stream_wake.wait()
                self._stream_wake.clear()
                continue
            preset, t0 = src
            now = time.monotonic()
            t = ((now - t0) / loop_seconds(preset.speed)) % 1.0 if preset.spec.animated else 0.0
            try:
                self.device.send_live_color(color_at(preset, t))
                if failures:
                    self._stream_log.note("sending again")
                failures = 0
            except Exception as exc:
                self._stream_log.note(f"failed: {exc!r}")
                failures += 1
                time.sleep(min(3.0, 0.4 * failures))
                continue
            time.sleep(max(0.0, period - (time.monotonic() - now)))

    def _set_status(self, msg: str, kind: str = "info") -> None:
        icon, color = {
            "ok": ("check", theme.SUCCESS),
            "error": ("error", theme.DANGER),
            "busy": ("sync", theme.MUTED),
        }.get(kind, (None, theme.MUTED))
        self.status_icon.configure(text=self.ui.icon(icon) if icon else "", fg=color)
        self.status_text.configure(text=msg, fg=theme.DANGER if kind == "error" else theme.MUTED)

    # ---- device polling -------------------------------------------------------------

    def _schedule_poll(self) -> None:
        if not self._exiting:
            self._poll_job = self.root.after(POLL_INTERVAL_MS, self._poll_tick)

    def _poll_tick(self) -> None:
        self._poll_job = None
        if self._exiting:
            return
        try:
            self._check_refresh_stuck()
            self.refresh_async(silent=True)
        except Exception as exc:
            diagnostics.log_exception("Regular read of the mouse failed to start", exc)
        finally:
            self._schedule_poll()       # whatever happened, the next one stays scheduled

    def _check_refresh_stuck(self) -> None:
        """A read of the mouse takes about a second. One still running after a minute is stuck:
        log where every thread is, and let a new one start."""
        if not self._refresh_inflight:
            return
        running = time.monotonic() - self._refresh_started
        if running < REFRESH_STUCK_S:
            return
        diagnostics.log(f"Reading the mouse has been running for {running:.0f} s: starting over. "
                        f"Where each thread is:\n{diagnostics.thread_stacks()}")
        self._refresh_inflight = False
        self._refresh_queued = None

    def refresh_async(self, silent: bool = False) -> None:
        if self._refresh_inflight:
            # Merge with any request already waiting; a visible refresh wins over a silent one.
            self._refresh_queued = silent if self._refresh_queued is None else (self._refresh_queued and silent)
            return
        self._refresh_inflight = True
        self._refresh_gen += 1
        self._refresh_started = time.monotonic()
        if not silent:
            self._set_status("Reading mouse state...", kind="busy")
        threading.Thread(target=self._refresh_worker, args=(silent, self._refresh_gen), name="refresh",
                         daemon=True).start()

    def _record_battery(self, bat: BatteryInfo) -> None:
        """Battery history for the estimates: a problem there never stops the reading."""
        try:
            self.battery_history.record(bat.level, bat.charge)
        except Exception as exc:
            diagnostics.log_exception("Recording the battery reading failed", exc)

    def _refresh_worker(self, silent: bool, gen: int = 0) -> None:
        ok = False        # True once battery and settings were read from an awake mouse
        answered = False  # True once the mouse or the dongle answered at all
        try:
            dev_info = self.device.ensure_connected()
            self._conn_base = dev_info.connection_label
            self._watch_link(dev_info)
            state = self.device.link_state()
            if state is None:
                raise NoReplyError("the 2.4 GHz dongle did not answer")
            answered = True
            if not state:
                with self.state_lock:
                    self.connected = True
                    self.asleep = True
                    self.conn_label = f"{dev_info.connection_label} (Asleep)"
                self._mouse_log.note(f"asleep ({dev_info.connection_label})")
                self._call_soon(lambda: self._sync_ui_from_state(silent=silent))
                return

            bat = self.device.read_battery()
            self._record_battery(bat)
            table = self.device.read_dpi_table()
            light: Optional[LightingState] = None
            if not silent and not self._light_busy:
                try:
                    light = self.device.read_lighting(LIVE_SLOT)
                except (NoReplyError, HidError):
                    light = None   # lighting is optional: keep the rest of the refresh
            with self.state_lock:
                self.connected = True
                self.asleep = False
                self.conn_label = dev_info.connection_label
                self.battery = bat
                self.dpi_table = table
                if light is not None:
                    self.light_state = light
            ok = True
            self._mouse_log.note(f"answering ({dev_info.connection_label})")
            self._call_soon(lambda: self._sync_ui_from_state(silent=silent))
        except DeviceNotFoundError:
            self._mouse_log.note("not connected")
            self.link_watcher.watch(None)
            with self.state_lock:
                self.connected = False
                self.asleep = False
                self.conn_label = "Not Connected"
                self.battery = None
            self._call_soon(lambda: self._sync_ui_from_state(silent=silent, err="Mouse not connected."))
        except NoReplyError as exc:
            self._mouse_log.note(f"no reply ({exc})")
            self._call_soon(lambda e=str(exc): self._after_no_reply(silent, e))
        except HidError as exc:
            self._mouse_log.note(f"error ({exc})")
            self._call_soon(lambda e=str(exc): self._sync_ui_from_state(silent=silent, err=e))
        except Exception as exc:
            # A bug: log it and say so; the next regular read (30 s) tries again.
            self._mouse_log.note(f"unexpected error ({exc!r})")
            diagnostics.log_exception("Reading the mouse failed", exc)
            self._call_soon(lambda e=str(exc): self._sync_ui_from_state(
                silent=silent, err=f"Unexpected error: {e} (tray menu > Open log)"))
        finally:
            if not self._exiting:
                self._call_soon(lambda: self._refresh_done(ok or answered, gen))

    def _after_no_reply(self, silent: bool, err: str) -> None:
        """Nothing came back. Almost always the 2.4 GHz link re-syncing (~1.6 s), so ask again a
        little later and say nothing; only after several tries show the mouse as out of reach."""
        if self._exiting:
            return
        if self._link_retry_pending():
            self._set_status("Connection changed · waiting for the mouse...", kind="busy")
            return
        self._no_reply_count += 1
        if self._no_reply_count <= NO_REPLY_RETRIES:
            if not silent:
                self._set_status("Waiting for the mouse to answer...", kind="busy")
            cancel_after(self.root, self._no_reply_job)
            self._no_reply_job = self.root.after(NO_REPLY_RETRY_MS, lambda: self._retry_refresh(silent))
            return
        self._no_reply_count = 0
        with self.state_lock:
            self.connected = True
            self.asleep = True
            self.conn_label = f"{self._conn_base} (Asleep)"
        self._sync_ui_from_state(silent=True)
        if not silent:
            self._set_status("The mouse is not answering · move it to wake it.")

    def _retry_refresh(self, silent: bool) -> None:
        self._no_reply_job = None
        self.refresh_async(silent=silent)

    def _refresh_done(self, ok: bool, gen: Optional[int] = None) -> None:
        if gen is not None and gen != self._refresh_gen:
            diagnostics.log("A read of the mouse given up as stuck has finished after all")
            return
        self._refresh_inflight = False
        if ok:
            self._no_reply_count = 0
        if self._refresh_queued is not None:
            silent, self._refresh_queued = self._refresh_queued, None
            self.refresh_async(silent=silent)   # its result settles any pending re-read
            return
        if self._link_waiting:
            self._link_waiting = False
            self._continue_link_refresh(ok)

    # ---- link events of the 2.4 GHz dongle ------------------------------------------------

    def _watch_link(self, info) -> None:
        """Listen for the mouse's own reports: the dongle's link events, and the DPI button
        (the cable has no radio link, but the DPI button may report through it too)."""
        self.link_watcher.watch(info.path, info.in_len)

    def _on_link_event(self, up: bool) -> None:
        """Watcher thread: the radio link went down or came back."""
        self._call_soon(lambda: self._link_changed(up))

    def _on_dpi_stage_event(self, stage: Optional[int] = None, dpi: Optional[int] = None) -> None:
        """Watcher thread: the DPI button on the mouse switched the stage (to `stage`, `dpi` DPI,
        when the report says)."""
        self._call_soon(lambda: self._dpi_button_pressed(stage, dpi))

    def _dpi_button_pressed(self, stage: Optional[int], dpi: Optional[int]) -> None:
        if stage is not None:
            self._show_dpi_overlay(stage, dpi)
        self.root.after(DPI_EVENT_DELAY_MS, lambda: self.refresh_async(silent=True))

    # ---- on-screen DPI indicator --------------------------------------------------------

    def _overlay_stages(self, stage: int) -> Tuple[object, List[Tuple[int, object]]]:
        """(color of `stage`, (index, color) of the enabled stages) from the last table read."""
        with self.state_lock:
            table = self.dpi_table
        if table is None or not (0 <= stage < len(table.stages)):
            return theme.ACCENT, []
        enabled = [(i, s.color) for i, s in enumerate(table.stages) if s.enabled or i == stage]
        return table.stages[stage].color, enabled

    def _show_dpi_overlay(self, stage: int, dpi: Optional[int] = None) -> None:
        if not self.settings.get("dpi_overlay"):
            return
        color, stages = self._overlay_stages(stage)
        if dpi is None:
            with self.state_lock:
                table = self.dpi_table
            if table is None or not (0 <= stage < len(table.stages)):
                return                      # nothing to show yet: the re-read will tell
            dpi = table.stages[stage].dpi
        try:
            self.dpi_overlay.show(stage, dpi, color, stages)
        except Exception as exc:
            diagnostics.log_exception("On-screen DPI indicator failed", exc)

    def _on_dpi_overlay_switch(self) -> None:
        if bool(self.dpi_overlay_var.get()) != self.settings.get("dpi_overlay"):
            self.toggle_dpi_overlay()

    def toggle_dpi_overlay(self) -> None:
        on = not self.settings.get("dpi_overlay")
        self.settings.set("dpi_overlay", on)
        self.dpi_overlay_var.set(on)
        if not on:
            self.dpi_overlay.hide()
        self._set_status("DPI changes show on screen." if on else "DPI changes no longer show on screen.",
                         kind="ok")

    # ---- double-click filter ----------------------------------------------------------

    def _click_filter_tip(self) -> str:
        tip = (f"For a worn switch that clicks twice when pressed once: a second click less than "
               f"{REPRESS_MS:.0f} ms after the first, faster than any finger, is dropped. "
               f"Works for every mouse on this PC.")
        if self.settings.get("click_filter"):
            tip += f"\n\nDouble clicks blocked since the app started: {self._clicks_blocked}."
        return tip

    def _on_click_filter_switch(self) -> None:
        if bool(self.click_filter_var.get()) != self.settings.get("click_filter"):
            self.toggle_click_filter()

    def toggle_click_filter(self) -> None:
        on = not self.settings.get("click_filter")
        self.settings.set("click_filter", on)
        self.click_filter_var.set(on)
        if on:
            self._filter_restarts = 0
            self._start_click_filter()
            self._set_status("Double-click filter on: the extra clicks of the switch are dropped.", kind="ok")
        else:
            self.click_filter.stop()
            diagnostics.log(f"Double-click filter off ({self._clicks_blocked} blocked since the start)")
            self._set_status("Double-click filter off.", kind="ok")

    def _start_click_filter(self) -> None:
        self._filter_proc_blocked = 0
        try:
            self.click_filter.start()
        except Exception as exc:
            diagnostics.log_exception("Could not start the double-click filter", exc)
            self._set_status("Could not start the double-click filter (tray menu > Open log).", kind="error")

    def _click_filter_ready(self) -> None:
        diagnostics.log("Double-click filter on")

    def _click_filter_blocked(self, total: int) -> None:
        self._clicks_blocked += max(0, total - self._filter_proc_blocked)
        self._filter_proc_blocked = total

    def _click_filter_exited(self, code: Optional[int], err: str) -> None:
        """The filter process ended by itself: started again, three times at most."""
        last = err.strip().splitlines()[-1] if err.strip() else "no message"
        diagnostics.log(f"Double-click filter stopped by itself (exit code {code}): {last}")
        if not self.settings.get("click_filter") or self._exiting:
            return
        if self._filter_restarts < CLICK_FILTER_RESTARTS:
            self._filter_restarts += 1
            self.root.after(CLICK_FILTER_RESTART_MS, self._restart_click_filter)
        else:
            self._set_status("The double-click filter stopped. Switch it off and on to try again "
                             "(tray menu > Open log).", kind="error")

    def _restart_click_filter(self) -> None:
        if self.settings.get("click_filter") and not self._exiting:
            diagnostics.log("Double-click filter started again")
            self._start_click_filter()

    def _call_soon(self, fn: Callable[[], None]) -> None:
        if self._exiting:
            return
        try:
            self.root.after(0, fn)
        except (RuntimeError, tk.TclError):
            pass                                # the window is closing

    def _link_changed(self, up: bool) -> None:
        if self._exiting:
            return
        if up != self._link_up:
            diagnostics.log(f"2.4 GHz link {'up' if up else 'down'}")
        self._link_up = up
        cancel_after(self.root, self._link_lost_job)
        cancel_after(self.root, self._link_back_job)
        self._link_lost_job = self._link_back_job = None
        if up:
            self._link_back_job = self.root.after(LINK_BACK_DELAY_MS, self._on_link_back)
        else:
            self._link_lost_job = self.root.after(LINK_LOST_GRACE_MS, self._on_link_lost)

    def _on_link_lost(self) -> None:
        """The link stayed down: the mouse went to sleep (or out of range). Shown right away,
        without asking the mouse anything."""
        self._link_lost_job = None
        if self._link_up is not False:
            return
        with self.state_lock:
            if not self.connected or self.asleep:
                return
            self.asleep = True
            self.conn_label = f"{self._conn_base} (Asleep)"
        self._sync_ui_from_state(silent=True)

    def _on_link_back(self) -> None:
        self._link_back_job = None
        self._no_reply_count = 0
        self.refresh_async(silent=True)

    # ---- automatic refresh when the cable or the dongle is plugged in or out -----------

    def _on_hid_change(self, device_path: str, arrived: bool) -> None:
        """Tray thread: a HID device appeared or disappeared. React only to the Saga Pro."""
        path = device_path.upper()
        if f"VID_{VENDOR_ID:04X}" not in path:
            return
        pid = next((p for p in SAGA_PRO_PIDS if f"PID_{p:04X}" in path), None)
        if pid is None:
            return
        what = "USB cable" if pid in WIRED_PIDS else "2.4 GHz dongle"
        self._usb_log.note(f"{what} {'plugged in' if arrived else 'removed'}")
        if not self._exiting:
            self._call_soon(self._start_link_refresh)

    def _start_link_refresh(self) -> None:
        """(Re)start the re-read sequence. A burst of events (one per HID interface) restarts it."""
        if self._exiting:
            return
        if self._link_after_id is not None:
            self.root.after_cancel(self._link_after_id)
        self._link_step = 0
        self._link_waiting = False
        self._set_status("Connection changed · reading the mouse...", kind="busy")
        self._link_after_id = self.root.after(LINK_RETRY_DELAYS_MS[0], self._link_refresh_tick)

    def _link_refresh_tick(self) -> None:
        self._link_after_id = None
        if self._exiting or self._link_step is None:
            return
        self._link_waiting = True
        self.refresh_async(silent=False)   # visible: reload the settings shown in the window

    def _continue_link_refresh(self, ok: bool) -> None:
        if self._link_step is None:
            return
        self._link_step += 1
        if ok or self._link_step >= len(LINK_RETRY_DELAYS_MS):
            self._link_step = None
            return
        self._link_after_id = self.root.after(LINK_RETRY_DELAYS_MS[self._link_step], self._link_refresh_tick)

    def _link_retry_pending(self) -> bool:
        """True while a failed read will still be retried (its error is only transient)."""
        return self._link_step is not None and self._link_step < len(LINK_RETRY_DELAYS_MS) - 1

    def _sync_ui_from_state(self, silent: bool = False, err: Optional[str] = None) -> None:
        with self.state_lock:
            connected = self.connected
            asleep = self.asleep
            conn_label = self.conn_label
            bat = self.battery
            table = self.dpi_table

        dot = theme.SUCCESS if (connected and not asleep) else (theme.WARNING if asleep else theme.MUTED)
        self.conn_chip.set(conn_label, dot)

        if bat is not None and not asleep:
            charging = bat.charge == ChargeStatus.CHARGING
            color = theme.battery_color(bat.level, charging)
            self.ring.set_state(bat.level, color, f"{bat.level}%", "BATTERY", theme.TEXT)
            self.state_label.configure(text=bat.charge.label)
            estimate = self._battery_estimate_text(bat, table)
            self._show_estimate(estimate)
            self.detail_label.configure(text=f"{bat.voltage_mv / 1000:.2f} V  ·  {bat.temperature_c} °C")
            tip = f"Pulsefire Saga Pro · {bat.level}% ({bat.charge.label})"
            if estimate:
                tip += f"\n{estimate}"
            if table:
                tip += f"\n{table.active_dpi} DPI · {table.polling_rate} Hz"
            tip += f"\n{conn_label}"
            self.tray.update(bat.level, charging, False, tip)
            self._check_battery_alerts(bat, estimate)
        elif asleep:
            self.ring.set_state(None, theme.WARNING, "zZ", "ASLEEP", theme.WARNING)
            self.state_label.configure(text="Mouse asleep")
            self._show_estimate("")
            self.detail_label.configure(text="Move or click the mouse to wake it.")
            self.tray.update(None, False, True, f"Pulsefire Saga Pro · Asleep\n{conn_label}")
        else:
            self.ring.set_state(None, theme.MUTED, "--", "BATTERY", theme.MUTED)
            self.state_label.configure(text="Disconnected")
            self._show_estimate("")
            self.detail_label.configure(text="Plug in the mouse or the 2.4 GHz dongle.")
            self.tray.update(None, False, False, "Pulsefire Saga Pro · Disconnected")

        if table is not None and connected:
            color, stages = self._overlay_stages(table.active_stage)
            self.dpi_overlay.update_if_shown(table.active_stage, table.active_dpi, color, stages)
            self.dpi_tile.set(f"{table.active_dpi}", f"DPI · Stage {table.active_stage + 1}")
            self.hz_tile.set(f"{table.polling_rate}", "Hz polling")
        else:
            self.dpi_tile.set("--", "DPI", theme.MUTED)
            self.hz_tile.set("--", "Hz polling", theme.MUTED)

        if table is not None:
            # A visible refresh shows what the mouse uses. A silent one does too when it changed
            # (DPI button on the mouse, tray menu), unless the rows hold edits not applied yet.
            src = fingerprint(table_fingerprint(table))
            unedited = self._ui_loaded_fp is not None and self._ui_fp() == self._ui_loaded_fp
            if not silent or (unedited and src != self._ui_loaded_src):
                self.polling_var.set(table.polling_rate)
                self.polling_seg.refresh()
                for i, stage in enumerate(table.stages):
                    self.stage_rows[i].load_stage(stage)
                self.set_active_stage(table.active_stage, enable=False)
                self._ui_loaded_src, self._ui_loaded_fp = src, self._ui_fp()

        with self.state_lock:
            light, self.light_state = self.light_state, None
        if light is not None and connected and not asleep:
            before = (self.light_cfg.enabled, self.light_cfg.brightness)
            self.lighting_page.set_device_state(light.mode != LIGHT_MODE_OFF, light.brightness)
            if (self.light_cfg.enabled, self.light_cfg.brightness) != before:
                self._schedule_light_save()
            self._reconcile_light_live(light)
        self._update_stream()
        self._update_actions()

        if err:
            if self._link_retry_pending():
                self._set_status("Connection changed · waiting for the mouse...", kind="busy")
            else:
                self._set_status(err, kind="error")
        elif asleep and self._link_retry_pending():
            self._set_status("Connection changed · waiting for the mouse...", kind="busy")
        elif not silent and table is not None:
            self._set_status(f"Synced · {table.active_dpi} DPI · {table.polling_rate} Hz", kind="ok")

    def _battery_estimate_text(self, bat: BatteryInfo, table: Optional[DpiTable]) -> str:
        """'~3 days left', 'Full in ~25 min'... or '' when there is nothing to estimate."""
        est = self.battery_history.estimate(bat.level, bat.charge, table.polling_rate if table else None)
        return est.text() if est else ""

    def _show_estimate(self, text: str) -> None:
        """The estimate line under the charge state, hidden when there is none."""
        self.estimate_label.configure(text=text)
        if text and not self.estimate_label.winfo_manager():
            self.estimate_label.pack(anchor="w", after=self.state_label, pady=(self.ui.px(4), 0))
        elif not text and self.estimate_label.winfo_manager():
            self.estimate_label.pack_forget()

    # ---- writing ----------------------------------------------------------------------

    def _collect_table_from_ui(self) -> DpiTable:
        stages = [row.to_stage() for row in self.stage_rows]
        if not any(s.enabled for s in stages):
            stages[0].enabled = True
            self.stage_rows[0].enabled_var.set(True)
        active = self.active_stage_var.get()
        if not (0 <= active < len(stages)) or not stages[active].enabled:
            active = next(i for i, s in enumerate(stages) if s.enabled)
            self.set_active_stage(active, enable=False)
        return DpiTable(polling_rate=self.polling_var.get(), active_stage=active, stages=stages)

    def apply_settings_async(self, save_onboard: bool = True) -> None:
        table = self._collect_table_from_ui()
        self._set_status("Saving to mouse..." if save_onboard else "Applying live...", kind="busy")
        self._start_dpi_write(table, save_onboard)

    def _start_dpi_write(self, table: DpiTable, save_onboard: bool) -> None:
        self._dpi_writing = True
        self._update_actions()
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
            msg = f"{prefix} · {confirmed.active_dpi} DPI · {confirmed.polling_rate} Hz{note}"
            diagnostics.log(msg)
            self._call_soon(lambda: self._after_write_ok(msg, confirmed, save_onboard))
        except Exception as exc:
            diagnostics.log(f"DPI {'save' if save_onboard else 'apply'} failed: {exc!r}")
            self._call_soon(lambda e=str(exc): self._after_write_failed(e))

    def _after_write_ok(self, msg: str, confirmed: DpiTable, saved: bool) -> None:
        self._dpi_writing = False
        if saved:
            self.memory.set("dpi_saved", table_fingerprint(confirmed))
        self._sync_ui_from_state(silent=False)
        self._set_status(msg, kind="ok")

    def _after_write_failed(self, err: str) -> None:
        self._dpi_writing = False
        self._update_actions()
        self._set_status(f"Write failed: {err}", kind="error")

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
            self._start_dpi_write(new_table, True)
            self._show_dpi_overlay(stage_idx)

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
        self._start_dpi_write(new_table, True)

    # ---- tray ---------------------------------------------------------------------------

    def _build_tray_menu_spec(self) -> TrayMenuSpec:
        with self.state_lock:
            bat = self.battery
            table = self.dpi_table
            conn = self.conn_label
            asleep = self.asleep
            connected = self.connected

        if bat and not asleep:
            estimate = self._battery_estimate_text(bat, table)
            status = f"{bat.level}% · {estimate or bat.charge.label}"
        else:
            status = f"Pulsefire Saga Pro — {conn}"

        dpi_items = []
        active_color = None
        if table:
            for i, s in enumerate(table.stages):
                if s.enabled:
                    dpi_items.append((i, f"Stage {i + 1}\t{s.dpi} DPI", i == table.active_stage, s.color))
            active_color = table.stages[table.active_stage].color
        else:
            dpi_items.append((0, "(Not synced yet)", False, None))

        cur_rate = table.polling_rate if table else 0
        poll_items = [(rate, f"{rate} Hz", rate == cur_rate) for rate in SUPPORTED_POLLING_RATES]

        return TrayMenuSpec(
            status_text=status,
            dpi_items=dpi_items,
            polling_items=poll_items,
            startup_enabled=is_startup_enabled(),
            dpi_summary=f"{table.active_dpi}" if (table and connected) else "",
            polling_summary=f"{table.polling_rate} Hz" if (table and connected) else "",
            active_color=active_color,
            low_alert=self.settings.get("low_battery_alert"),
            full_alert=self.settings.get("full_charge_alert"),
            dpi_overlay=self.settings.get("dpi_overlay"),
            click_filter=self.settings.get("click_filter"),
        )

    def show_window(self, refresh: bool = True) -> None:
        first = not self._chrome_applied
        if first:
            # Map the window invisibly so the cards can size themselves and the dark
            # title bar is applied before anything is shown (no white flash).
            try:
                self.root.attributes("-alpha", 0.0)
            except tk.TclError:
                pass
        self.root.deiconify()
        if first:
            self.root.update()
            self._center_window()
            self.root.update_idletasks()
            apply_dark_title_bar(self.root)
            self._chrome_applied = True
            try:
                self.root.attributes("-alpha", 1.0)
            except tk.TclError:
                pass
        self.root.lift()
        self.root.focus_force()
        if self.page_var.get() == PAGE_LIGHTING:
            self.lighting_page.show()
        self._update_stream()
        if refresh:
            self.refresh_async()
        self.root.after(250, self._log_window_shown)

    def _log_window_shown(self) -> None:
        if self._exiting or not self._window_visible():
            return
        diagnostics.log(f"Window opened: {self.root.winfo_width()}x{self.root.winfo_height()} at "
                        f"{self.root.winfo_x()},{self.root.winfo_y()}, content "
                        f"{self.root.winfo_reqwidth()}x{self.root.winfo_reqheight()}")

    def hide_window(self) -> None:
        self.root.withdraw()
        self.lighting_page.hide()
        self._update_stream()

    # ---- window size guard ------------------------------------------------------------

    def _window_too_small(self, width: int, height: int) -> bool:
        """The window is not resizable: it should always be as big as its content."""
        return (width < self.root.winfo_reqwidth() * 0.8 or height < self.root.winfo_reqheight() * 0.8)

    def _on_root_configure(self, e: tk.Event) -> None:
        if e.widget is not self.root or self._exiting or self._size_fix_job is not None:
            return
        if self._window_visible() and self._window_too_small(e.width, e.height):
            # Checked again a moment later: while the window is being laid out it can be
            # smaller than its content for an instant.
            self._size_fix_job = self.root.after(WINDOW_FIX_DELAY_MS, self._fix_window_size)

    def _fix_window_size(self) -> None:
        """Once the window came up as a bare title bar and stayed so (cause unknown). Put back
        the size of its content, keep its position, and write down what was seen."""
        self._size_fix_job = None
        if self._exiting or not self._window_visible():
            return
        w, h = self.root.winfo_width(), self.root.winfo_height()
        if not self._window_too_small(w, h):
            return
        now = time.monotonic()
        if now - self._last_size_fix < WINDOW_FIX_MIN_GAP_S:
            return                    # never fight Windows in a loop
        self._last_size_fix = now
        x, y = self.root.winfo_x(), self.root.winfo_y()
        diagnostics.log(f"Window was {w}x{h} (geometry {self.root.geometry()}), its content needs "
                        f"{self.root.winfo_reqwidth()}x{self.root.winfo_reqheight()}: size restored")
        self.root.geometry("")        # forget the odd size: back to the size of the content...
        self.root.geometry(f"+{x}+{y}")   # ...where the window is now

    def quit_app(self) -> None:
        if self._exiting:
            return
        diagnostics.log(f"Exit after {(time.monotonic() - self._started_at) / 60:.0f} min")
        self._exiting = True
        if self._light_save_id is not None:
            self.root.after_cancel(self._light_save_id)
            self._save_light_cfg()
        for job in (self._actions_job, self._link_lost_job, self._link_back_job, self._no_reply_job,
                    self._link_after_id, self._poll_job, self._size_fix_job):
            cancel_after(self.root, job)
        self._stream_src = None
        self._stream_wake.set()
        with self._light_cv:
            self._light_cv.notify_all()
        self.link_watcher.stop()
        if self.settings.get("click_filter"):
            diagnostics.log(f"Double-click filter: {self._clicks_blocked} blocked since the start")
        self.click_filter.stop()
        self.dpi_overlay.destroy()
        self.tray.stop()
        self.device.close()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def _ensure_shortcuts_logged() -> None:
    written = ensure_shortcuts(LAUNCHER, APP_ICON_FILE, APP_USER_MODEL_ID)
    if written:
        diagnostics.log("Shortcut written: " + ", ".join(written))


def main() -> None:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--minimized", action="store_true", help="Start minimized in the system tray")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    args = parser.parse_args()
    diagnostics.start()
    diagnostics.install_hooks()

    # Prevent duplicate tray icons
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    mutex = kernel32.CreateMutexW(None, False, "Local\\PulsefireSagaProControlMutex")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        diagnostics.log("Started again while already running: this second copy closed itself")
        return
    diagnostics.log(f"Start | {diagnostics.system_summary(__version__)} | "
                    f"{'in the tray' if args.minimized else 'window open'} | {ROOT_DIR}")

    # Older versions started app.py from the main folder: point Start with Windows at the launcher.
    registered = registered_startup_command()
    if registered is not None and registered != startup_command():
        diagnostics.log("Start with Windows updated to the current launcher")
        set_startup_enabled(True)
    threading.Thread(target=_ensure_shortcuts_logged, name="shortcuts", daemon=True).start()

    try:
        app = SagaProApp(start_minimized=args.minimized)
        app.run()
    finally:
        if mutex:
            kernel32.CloseHandle(mutex)


if __name__ == "__main__":
    main()
