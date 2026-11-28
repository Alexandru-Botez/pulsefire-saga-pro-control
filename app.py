"""
Pulsefire Saga Pro Control — lightweight NGENUITY replacement for Windows.
Features:
  - Live Windows system tray battery percentage icon & rich hover tooltip
  - DPI stages (200–26,000 in 50 DPI steps, up to 5 stages + indicator colors)
  - Polling rate (125 / 250 / 500 / 1000 / 2000 / 4000 Hz)
  - Live apply AND save to mouse onboard memory
  - Scroll-wheel LED: on/off, brightness, effects and presets (Lighting page)
  - Optional Start with Windows (standard Startup shortcut)
"""

import argparse
from collections import OrderedDict
import ctypes
from ctypes import wintypes
import os
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import colorchooser
from typing import Callable, List, Optional, Tuple
import winreg

import icons
import theme
from hid_win32 import DeviceNotFoundError, HidError, LightingState, NoReplyError, SagaProDevice
from lighting import Preset, color_at, config_dir, frames_for, load_config, loop_seconds, save_config
from lighting_page import PREVIEW_IMAGE_HEIGHT, LightingPage
from protocol import (
    BatteryInfo,
    ChargeStatus,
    DPI_MAX,
    DPI_MIN,
    DPI_STEP,
    DpiStage,
    DpiTable,
    LIGHT_MODE_OFF,
    LIVE_SLOT,
    MAX_STAGES,
    SAGA_PRO_PIDS,
    SAVED_SLOT,
    SUPPORTED_POLLING_RATES,
    VENDOR_ID,
    clamp_dpi,
)
from gfx import hex_to_rgb, rgb_to_hex
from tray_icon import TrayMenuSpec, WindowsTrayIcon
from version import __version__
from widgets import (
    BatteryRing,
    Button,
    Card,
    ColorDot,
    LogSlider,
    NumberField,
    RadioDot,
    Segmented,
    StatTile,
    StatusChip,
    Toggle,
    Ui,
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
LIVE_PREVIEW_FPS = 15        # live colors streamed while the Lighting page is open
LIGHT_SAVE_DELAY_MS = 500    # lighting.json is written this long after the last change
ERROR_LOG_NAME = "error.log"   # in %APPDATA%\PulsefireSagaProControl, next to lighting.json
ERROR_LOG_MAX_BYTES = 256 * 1024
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
ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
WINDOW_ICON_SIZES = (64, 48, 40, 32, 24, 20, 16)

DEFAULT_DPIS = (400, 800, 1600, 3200, 6400)
DEFAULT_COLORS = ((255, 0, 0), (0, 0, 255), (255, 255, 0), (0, 255, 0), (255, 255, 255))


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
        chosen = colorchooser.askcolor(color=self.hex_color, title=f"Stage {self.index + 1} Indicator Color",
                                       parent=self.app.root)
        if chosen and chosen[0]:
            self.color = tuple(int(round(c)) for c in chosen[0])  # type: ignore[assignment]
            self._refresh_visuals()

    def _on_slider(self, value: int, _final: bool) -> None:
        self.dpi = value
        self.dpi_text.set(str(value))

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
        self.root.report_callback_exception = self._on_callback_error
        self.ui = Ui(self.root)
        self._set_window_icon()

        self.active_stage_var = tk.IntVar(value=0)
        self.polling_var = tk.IntVar(value=1000)
        self.startup_var = tk.BooleanVar(value=is_startup_enabled())
        self.page_var = tk.IntVar(value=PAGE_DASHBOARD)
        self.stage_rows: List[StageRow] = []

        self._build_ui()
        threading.Thread(target=self._light_worker_loop, daemon=True).start()
        threading.Thread(target=self._stream_loop, daemon=True).start()

        if not start_minimized:
            self.show_window(refresh=False)

        self.tray = WindowsTrayIcon(
            on_open=lambda: self.root.after(0, self.show_window),
            on_refresh=lambda: self.root.after(0, self.refresh_async),
            on_select_dpi=lambda idx: self.root.after(0, lambda: self.quick_set_dpi_stage(idx)),
            on_select_polling=lambda rate: self.root.after(0, lambda: self.quick_set_polling(rate)),
            on_toggle_startup=lambda: self.root.after(0, self.toggle_startup),
            on_exit=lambda: self.root.after(0, self.quit_app),
            get_menu_spec=self._build_tray_menu_spec,
            on_hid_change=self._on_hid_change,
        )
        self.tray.start()

        self.refresh_async()
        self._schedule_poll()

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
        self.detail_label = make_label(mid, ui, "Waiting for mouse...", "small", theme.MUTED, theme.SURFACE,
                                       anchor="w", justify="left",
                                       wraplength=px(LEFT_INNER_WIDTH - RING_SIZE - text_gap))
        self.detail_label.pack(anchor="w", pady=(px(4), 0))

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
        make_label(hdr, ui, "HZ", "label", theme.MUTED, theme.SURFACE).pack(side="right")
        self.polling_seg = Segmented(card.body, ui, [(r, str(r)) for r in SUPPORTED_POLLING_RATES],
                                     self.polling_var, lambda _v: None, width=LEFT_INNER_WIDTH)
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
                               variant="primary", width=RIGHT_WIDTH - live_w - gap, height=40)
        self.save_btn.pack(side="left", padx=(px(gap), 0))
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

    def set_status(self, msg: str, kind: str = "info") -> None:
        self._set_status(msg, kind)

    def _on_callback_error(self, exc_type, exc, tb) -> None:
        """A bug in a Tk callback: keep the app running, log the traceback, say so in the status bar.
        (Under pythonw there is no console, so Tk's default report would be invisible.)"""
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            os.makedirs(config_dir(), exist_ok=True)
            path = os.path.join(config_dir(), ERROR_LOG_NAME)
            mode = "w" if os.path.exists(path) and os.path.getsize(path) > ERROR_LOG_MAX_BYTES else "a"
            with open(path, mode, encoding="utf-8") as f:
                f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')}\n{text}\n")
        except OSError:
            pass
        if sys.stderr is not None:
            sys.stderr.write(text)
        try:
            self._set_status(f"Unexpected error: {exc} (details in {ERROR_LOG_NAME})", kind="error")
        except Exception:
            pass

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
                self._submit_light("upload", lambda: self._light_upload_job(preset, bri, save=False, quiet=True))
                self._set_status("Lights on · loading the effect...", kind="busy")
            else:
                self._submit_light("upload", self._light_off_job)
                self._set_status("Lights off (live) · Save to mouse to keep them off.", kind="ok")
        elif what in ("brightness", "brightness_final"):
            bri = cfg.brightness
            self._submit_light("brightness", lambda: self.device.write_brightness(bri, LIVE_SLOT))
        if what != "brightness":
            self._schedule_light_save()
        self._update_stream()

    def lighting_apply(self, save: bool) -> None:
        cfg = self.light_cfg
        preset, bri, enabled = cfg.active.copy(), cfg.brightness, cfg.enabled
        self.lighting_page.set_busy(True)
        if enabled:
            self._set_status(f"Uploading “{preset.name}”...", kind="busy")
            self._submit_light("upload", lambda: self._light_upload_job(preset, bri, save=save))
        else:
            self._submit_light("upload", lambda: self._light_off_job(save=save, report=True))

    def _light_upload_job(self, preset: Preset, brightness: int, save: bool, quiet: bool = False) -> None:
        frames = frames_for(preset)
        slots = (LIVE_SLOT, SAVED_SLOT) if save else (LIVE_SLOT,)
        last = {"pct": -1}

        def progress(slot_i: int, frac: float) -> None:
            pct = int((slot_i + frac) / len(slots) * 100)
            if pct // 10 != last["pct"] // 10 and len(frames) > 1:
                last["pct"] = pct
                self.root.after(0, lambda: self._set_status(f"Uploading “{preset.name}”... {pct}%",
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
            self.root.after(0, lambda: self._after_light_job(msg, "ok"))
        except Exception as exc:
            self.root.after(0, lambda e=str(exc): self._after_light_job(f"Lighting failed: {e}", "error"))

    def _light_off_job(self, save: bool = False, report: bool = False) -> None:
        try:
            self._ensure_awake_for_lighting()
            self.device.lights_off(LIVE_SLOT)
            if save:
                self.device.lights_off(SAVED_SLOT)
            msg = "Saved to mouse · lights stay off" if save else "Lights off (live)"
            self.root.after(0, lambda: self._after_light_job(msg, "ok", report))
        except Exception as exc:
            self.root.after(0, lambda e=str(exc): self._after_light_job(f"Lighting failed: {e}", "error"))

    def _ensure_awake_for_lighting(self) -> None:
        if not self.device.is_awake():
            raise HidError("the mouse is asleep · move it to wake it, then try again")

    def _after_light_job(self, msg: str, kind: str, report: bool = True) -> None:
        self.lighting_page.set_busy(False)
        if report or kind == "error":
            self._set_status(msg, kind=kind)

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
                    self._light_cv.wait(0.5)
                if self._exiting:
                    return
                _key, job = self._light_jobs.popitem(last=False)
                self._light_busy = True
            try:
                job()
            except Exception as exc:
                self.root.after(0, lambda e=str(exc): self._set_status(f"Lighting failed: {e}", kind="error"))
            finally:
                self._light_busy = False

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
                self._stream_wake.wait(0.5)
                self._stream_wake.clear()
                continue
            preset, t0 = src
            now = time.monotonic()
            t = ((now - t0) / loop_seconds(preset.speed)) % 1.0 if preset.spec.animated else 0.0
            try:
                self.device.send_live_color(color_at(preset, t))
                failures = 0
            except Exception:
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
            self.root.after(POLL_INTERVAL_MS, self._poll_tick)

    def _poll_tick(self) -> None:
        if not self._exiting:
            self.refresh_async(silent=True)
            self._schedule_poll()

    def refresh_async(self, silent: bool = False) -> None:
        if self._refresh_inflight:
            # Merge with any request already waiting; a visible refresh wins over a silent one.
            self._refresh_queued = silent if self._refresh_queued is None else (self._refresh_queued and silent)
            return
        self._refresh_inflight = True
        if not silent:
            self._set_status("Reading mouse state...", kind="busy")
        threading.Thread(target=self._refresh_worker, args=(silent,), daemon=True).start()

    def _refresh_worker(self, silent: bool) -> None:
        ok = False  # True once battery and settings were read from an awake mouse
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
        finally:
            if not self._exiting:
                self.root.after(0, lambda: self._refresh_done(ok))

    def _refresh_done(self, ok: bool) -> None:
        self._refresh_inflight = False
        if self._refresh_queued is not None:
            silent, self._refresh_queued = self._refresh_queued, None
            self.refresh_async(silent=silent)   # its result settles any pending re-read
            return
        if self._link_waiting:
            self._link_waiting = False
            self._continue_link_refresh(ok)

    # ---- automatic refresh when the cable or the dongle is plugged in or out -----------

    def _on_hid_change(self, device_path: str, arrived: bool) -> None:
        """Tray thread: a HID device appeared or disappeared. React only to the Saga Pro."""
        path = device_path.upper()
        if f"VID_{VENDOR_ID:04X}" not in path:
            return
        if not any(f"PID_{pid:04X}" in path for pid in SAGA_PRO_PIDS):
            return
        if not self._exiting:
            self.root.after(0, self._start_link_refresh)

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
            self.detail_label.configure(text=f"{bat.voltage_mv / 1000:.2f} V  ·  {bat.temperature_c} °C")
            tip = f"Pulsefire Saga Pro · {bat.level}% ({bat.charge.label})"
            if table:
                tip += f"\n{table.active_dpi} DPI · {table.polling_rate} Hz"
            tip += f"\n{conn_label}"
            self.tray.update(bat.level, charging, False, tip)
        elif asleep:
            self.ring.set_state(None, theme.WARNING, "zZ", "ASLEEP", theme.WARNING)
            self.state_label.configure(text="Mouse asleep")
            self.detail_label.configure(text="Move or click the mouse to wake it.")
            self.tray.update(None, False, True, f"Pulsefire Saga Pro · Asleep\n{conn_label}")
        else:
            self.ring.set_state(None, theme.MUTED, "--", "BATTERY", theme.MUTED)
            self.state_label.configure(text="Disconnected")
            self.detail_label.configure(text="Plug in the mouse or the 2.4 GHz dongle.")
            self.tray.update(None, False, False, "Pulsefire Saga Pro · Disconnected")

        if table is not None and connected:
            self.dpi_tile.set(f"{table.active_dpi}", f"DPI · Stage {table.active_stage + 1}")
            self.hz_tile.set(f"{table.polling_rate}", "Hz polling")
        else:
            self.dpi_tile.set("--", "DPI", theme.MUTED)
            self.hz_tile.set("--", "Hz polling", theme.MUTED)

        if table is not None and not silent:
            self.polling_var.set(table.polling_rate)
            self.polling_seg.refresh()
            for i, stage in enumerate(table.stages):
                self.stage_rows[i].load_stage(stage)
            self.set_active_stage(table.active_stage, enable=False)

        with self.state_lock:
            light, self.light_state = self.light_state, None
        if light is not None and connected and not asleep:
            before = (self.light_cfg.enabled, self.light_cfg.brightness)
            self.lighting_page.set_device_state(light.mode != LIGHT_MODE_OFF, light.brightness)
            if (self.light_cfg.enabled, self.light_cfg.brightness) != before:
                self._schedule_light_save()
        self._update_stream()

        if err:
            if self._link_retry_pending():
                self._set_status("Connection changed · waiting for the mouse...", kind="busy")
            else:
                self._set_status(err, kind="error")
        elif asleep and self._link_retry_pending():
            self._set_status("Connection changed · waiting for the mouse...", kind="busy")
        elif not silent and table is not None:
            self._set_status(f"Synced · {table.active_dpi} DPI · {table.polling_rate} Hz", kind="ok")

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
        self._set_write_buttons(False)
        threading.Thread(target=self._write_worker, args=(table, save_onboard), daemon=True).start()

    def _set_write_buttons(self, enabled: bool) -> None:
        self.apply_live_btn.set_enabled(enabled)
        self.save_btn.set_enabled(enabled)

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
            self.root.after(0, lambda: self._after_write_ok(msg))
        except Exception as exc:
            self.root.after(0, lambda e=str(exc): self._after_write_failed(e))

    def _after_write_ok(self, msg: str) -> None:
        self._set_write_buttons(True)
        self._sync_ui_from_state(silent=False)
        self._set_status(msg, kind="ok")

    def _after_write_failed(self, err: str) -> None:
        self._set_write_buttons(True)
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

    # ---- tray ---------------------------------------------------------------------------

    def _build_tray_menu_spec(self) -> TrayMenuSpec:
        with self.state_lock:
            bat = self.battery
            table = self.dpi_table
            conn = self.conn_label
            asleep = self.asleep
            connected = self.connected

        if bat and not asleep:
            status = f"{bat.level}% · {bat.charge.label} · {bat.voltage_mv / 1000:.2f} V"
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

    def hide_window(self) -> None:
        self.root.withdraw()
        self.lighting_page.hide()
        self._update_stream()

    def quit_app(self) -> None:
        if self._exiting:
            return
        self._exiting = True
        if self._light_save_id is not None:
            self.root.after_cancel(self._light_save_id)
            self._save_light_cfg()
        self._stream_src = None
        with self._light_cv:
            self._light_cv.notify_all()
        self.tray.stop()
        self.device.close()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--minimized", action="store_true", help="Start minimized in the system tray")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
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
