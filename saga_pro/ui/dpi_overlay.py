"""
On-screen DPI indicator: a small dark pill at the bottom of the screen the pointer is on,
shown for a moment when the DPI stage changes ("800 DPI · Stage 2", stage color and one
pip per enabled stage).

It never takes the focus (a game keeps the keyboard), clicks go through it, it stays out of
the taskbar and Alt+Tab, and it fades out by itself. Like every normal window it shows over
borderless / windowed games, not over exclusive full screen.
"""

from __future__ import annotations

import ctypes
import sys
import time
import tkinter as tk
from ctypes import wintypes
from typing import Optional, Sequence, Tuple

from . import icons, motion, theme
from .gfx import rgb_to_hex
from .widgets import Ui

WIDTH, HEIGHT = 200, 60          # 96-DPI px
BOTTOM_GAP = 64                  # above the bottom of the work area (taskbar excluded)
MAX_ALPHA = 0.96
FADE_IN_MS, HOLD_MS, FADE_OUT_MS = 90, 1200, 240
STEP_MS = 15

if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi")
    GWL_EXSTYLE = -20
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_LAYERED = 0x00080000
    WS_EX_NOACTIVATE = 0x08000000
    HWND_TOPMOST = -1
    SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x2, 0x10, 0x40
    SW_HIDE = 0
    MONITOR_DEFAULTTONEAREST = 2
    DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND = 33, 2
    DWMWA_BORDER_COLOR = 34

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]

    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, wintypes.UINT]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user32.MonitorFromPoint.restype = wintypes.HMONITOR
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long


def _hex(color) -> str:
    return color if isinstance(color, str) else rgb_to_hex(color)


def _colorref(color: str) -> int:
    """'#RRGGBB' as a Windows COLORREF (0x00BBGGRR)."""
    r, g, b = int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)
    return r | (g << 8) | (b << 16)


def work_area_at_pointer(root: tk.Misc) -> Tuple[int, int, int, int]:
    """(left, top, right, bottom) of the work area of the monitor the pointer is on."""
    if sys.platform == "win32":
        pt = wintypes.POINT()
        if user32.GetCursorPos(ctypes.byref(pt)):
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            mon = user32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
            if mon and user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
                r = mi.rcWork
                return r.left, r.top, r.right, r.bottom
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


class DpiOverlay:
    def __init__(self, root: tk.Misc, ui: Ui) -> None:
        self.root, self.ui = root, ui
        self.top: Optional[tk.Toplevel] = None
        self.canvas: Optional[tk.Canvas] = None
        self._hwnd: Optional[int] = None
        self._phase = "hidden"           # hidden, in, hold, out
        self._alpha = 0.0
        self._job: Optional[str] = None
        self._hold_until = 0.0
        self.shown: Optional[Tuple[int, int]] = None      # (stage index, DPI) on screen
        self._images = []

    @property
    def visible(self) -> bool:
        return self._phase != "hidden"

    # ---- window ----------------------------------------------------------------------

    def prepare(self) -> None:
        """Create the (hidden) window ahead of time, so the first DPI change shows at once."""
        if self.top is not None:
            return
        px = self.ui.px
        w, h = px(WIDTH), px(HEIGHT)
        top = self.top = tk.Toplevel(self.root)
        top.withdraw()
        top.overrideredirect(True)
        top.attributes("-alpha", 0.0)
        top.attributes("-topmost", True)
        top.configure(bg=theme.BORDER_STRONG)
        self.canvas = tk.Canvas(top, width=w - 2, height=h - 2, bg=theme.SURFACE, highlightthickness=0, bd=0)
        self.canvas.pack(padx=1, pady=1)
        top.geometry(f"{w}x{h}+-32000+-32000")
        top.deiconify()
        top.update_idletasks()
        if sys.platform == "win32":
            hwnd = self._hwnd = user32.GetParent(top.winfo_id()) or top.winfo_id()
            style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE,
                                     style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
            for attr, value in ((DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND),       # Windows 11
                                (DWMWA_BORDER_COLOR, _colorref(theme.BORDER_STRONG))):
                v = ctypes.c_int(value)
                dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
            user32.ShowWindow(hwnd, SW_HIDE)
        else:
            top.withdraw()

    def _draw(self, stage: int, dpi: int, color, stages: Sequence[Tuple[int, object]]) -> None:
        c, ui, px = self.canvas, self.ui, self.ui.px
        c.delete("all")
        w, h = px(WIDTH) - 2, px(HEIGHT) - 2
        dot = px(26)
        img = ui.gfx_image(("osd-dot", dot, _hex(color)), lambda: icons.stage_dot(dot, color, ring=theme.SURFACE_HOVER))
        self._images = [img]
        c.create_image(px(14), h / 2, image=img, anchor="w")
        x = px(14) + dot + px(10)
        num = f"{dpi:,}"
        c.create_text(x, px(22), text=num, font=ui.font("ring"), fill=theme.TEXT, anchor="w")
        c.create_text(x + ui.measure(num, "ring") + px(5), px(24), text="DPI", font=ui.font("label"),
                      fill=theme.MUTED, anchor="w")
        c.create_text(x, px(42), text=f"Stage {stage + 1}", font=ui.font("tiny"), fill=theme.MUTED, anchor="w")
        # One pip per enabled stage, the active one in its LED color
        pw, ph, gap = px(10), max(2, px(4)), px(4)
        x1 = w - px(14)
        x0 = x1 - len(stages) * pw - (len(stages) - 1) * gap
        for k, (idx, col) in enumerate(stages):
            px0 = x0 + k * (pw + gap)
            fill = _hex(col) if idx == stage else theme.BORDER_STRONG
            pip = ui.rrect(pw, ph, ph / 2, fill, theme.SURFACE)
            self._images.append(pip)
            c.create_image(px0, px(42), image=pip, anchor="w")

    # ---- showing ---------------------------------------------------------------------

    def show(self, stage: int, dpi: int, color, stages: Sequence[Tuple[int, object]]) -> None:
        """Show (or update) the indicator for `stage`; `stages` = (index, color) of the enabled ones."""
        self.prepare()
        self._draw(stage, dpi, color, stages or [(stage, color)])
        self.shown = (stage, dpi)
        self._hold_until = time.monotonic() + (FADE_IN_MS + HOLD_MS) / 1000.0
        if self._phase == "hidden":
            px = self.ui.px
            w, h = px(WIDTH), px(HEIGHT)
            left, _top, right, bottom = work_area_at_pointer(self.root)
            x, y = left + (right - left - w) // 2, bottom - h - px(BOTTOM_GAP)
            self._alpha = 0.0
            self.top.attributes("-alpha", 0.0)
            self.top.update_idletasks()
            if self._hwnd:
                user32.SetWindowPos(self._hwnd, HWND_TOPMOST, x, y, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
            else:
                self.top.geometry(f"{w}x{h}+{x}+{y}")
                self.top.deiconify()
        if self._phase in ("hidden", "out"):
            self._phase = "in"
            self._schedule(0)

    def update_if_shown(self, stage: int, dpi: int, color, stages: Sequence[Tuple[int, object]]) -> None:
        """Correct what is on screen (the mouse was read again) without showing it anew."""
        if self.visible and self.shown != (stage, dpi):
            self._draw(stage, dpi, color, stages or [(stage, color)])
            self.shown = (stage, dpi)

    def hide(self) -> None:
        if self._job:
            try:
                self.root.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
        self._phase, self._alpha = "hidden", 0.0
        if self.top is None:
            return
        try:
            self.top.attributes("-alpha", 0.0)
            if self._hwnd:
                user32.ShowWindow(self._hwnd, SW_HIDE)
            else:
                self.top.withdraw()
        except tk.TclError:
            pass

    def destroy(self) -> None:
        self.hide()
        if self.top is not None:
            try:
                self.top.destroy()
            except tk.TclError:
                pass
            self.top = None

    def _schedule(self, ms: int) -> None:
        if self._job:
            try:
                self.root.after_cancel(self._job)
            except tk.TclError:
                pass
        self._job = self.root.after(ms, self._tick)

    def _tick(self) -> None:
        self._job = None
        fade = motion.animations_enabled()       # Windows' "Animation effects" off: no fades, it just shows
        if self._phase == "in":
            self._alpha = min(MAX_ALPHA, self._alpha + MAX_ALPHA * STEP_MS / FADE_IN_MS) if fade else MAX_ALPHA
            if self._alpha >= MAX_ALPHA:
                self._phase = "hold"
        elif self._phase == "hold":
            left = self._hold_until - time.monotonic()
            if left > 0:
                self._schedule(int(left * 1000) + 1)
                return
            self._phase = "out"
        elif self._phase == "out":
            self._alpha = max(0.0, self._alpha - MAX_ALPHA * STEP_MS / FADE_OUT_MS) if fade else 0.0
            if self._alpha <= 0.0:
                self.hide()
                return
        else:
            return
        try:
            self.top.attributes("-alpha", self._alpha)
        except tk.TclError:
            return
        self._schedule(STEP_MS if self._phase != "hold" else 0)
