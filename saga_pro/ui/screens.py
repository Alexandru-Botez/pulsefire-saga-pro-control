"""
Where things fit on screen: the usable area (without the taskbar) of the monitor that holds a
point, or the pointer. With two or more monitors the tooltips, menus, color picker, DPI
indicator, tray panel and the window open on the monitor they belong to, instead of being
pushed onto the main one (a monitor on the left has negative coordinates).
"""

from __future__ import annotations

import sys
import tkinter as tk
from typing import Optional, Tuple

Box = Tuple[int, int, int, int]            # left, top, right, bottom

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32")     # its own prototypes, apart from the other modules'
    MONITOR_DEFAULTTONEAREST = 2

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]

    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user32.GetCursorPos.restype = wintypes.BOOL
    _user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    _user32.MonitorFromPoint.restype = wintypes.HMONITOR
    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    _user32.GetMonitorInfoW.restype = wintypes.BOOL


def screen_box(widget: tk.Misc) -> Box:
    """The main screen, when Windows cannot say (or not on Windows)."""
    return 0, 0, widget.winfo_screenwidth(), widget.winfo_screenheight()


def work_area(x: int, y: int, fallback: Box) -> Box:
    """(left, top, right, bottom) of the work area of the monitor that holds (x, y), or the
    nearest one; `fallback` when Windows cannot say."""
    if sys.platform == "win32":
        try:
            mon = _user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), MONITOR_DEFAULTTONEAREST)
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(info)
            if mon and _user32.GetMonitorInfoW(mon, ctypes.byref(info)):
                r = info.rcWork
                return r.left, r.top, r.right, r.bottom
        except (OSError, ValueError):
            pass
    return fallback


def pointer() -> Optional[Tuple[int, int]]:
    if sys.platform == "win32":
        pt = wintypes.POINT()
        if _user32.GetCursorPos(ctypes.byref(pt)):
            return pt.x, pt.y
    return None


def work_area_at_pointer(root: tk.Misc) -> Box:
    """(left, top, right, bottom) of the work area of the monitor the pointer is on."""
    at = pointer()
    if at is None:
        return screen_box(root)
    return work_area(at[0], at[1], screen_box(root))


def fit(x: int, y: int, w: int, h: int, area: Box, margin: int = 0) -> Tuple[int, int]:
    """(x, y) moved so a w × h box stays inside `area` (its top left kept in view first)."""
    left, top, right, bottom = area
    x = max(left + margin, min(x, right - w - margin))
    y = max(top + margin, min(y, bottom - h - margin))
    return x, y
