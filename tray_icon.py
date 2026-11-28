"""
Native Windows System Tray icon (Shell_NotifyIconW + GDI dynamic battery badge).
Zero third-party dependencies — uses only signed Windows DLLs via ctypes.
"""

import ctypes
from ctypes import wintypes
import threading
from typing import Callable, List, Optional, Tuple

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WM_USER = 0x0400
WM_TRAY = WM_USER + 20
WM_UPDATE_ICON = WM_USER + 21
WM_QUIT_TRAY = WM_USER + 22
WM_COMMAND = 0x0111
WM_DESTROY = 0x0002
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
MF_CHECKED = 0x00000008
MF_GRAYED = 0x00000001
MF_POPUP = 0x00000010
TPM_RIGHTBUTTON = 0x0002
TPM_NONOTIFY = 0x0080
TPM_RETURNCMD = 0x0100

TRANSPARENT = 1
DT_CENTER = 0x00000001
DT_VCENTER = 0x00000004
DT_SINGLELINE = 0x00000020
FW_BOLD = 700
FW_EXTRABOLD = 800
CLEARTYPE_QUALITY = 5
BI_RGB = 0
DIB_RGB_COLORS = 0

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", BITMAPINFOHEADER),
        ("bmiColors", wintypes.DWORD * 3),
    ]


class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", POINT),
    ]


user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.restype = wintypes.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
user32.AppendMenuW.restype = wintypes.BOOL
user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
user32.TrackPopupMenu.restype = wintypes.UINT
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]
user32.CreateIconIndirect.restype = wintypes.HICON
user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.DestroyIcon.restype = wintypes.BOOL
user32.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(RECT), wintypes.HBRUSH]
user32.DrawTextW.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(RECT), wintypes.UINT]
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]

gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
gdi32.CreateBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.CreateSolidBrush.argtypes = [wintypes.COLORREF]
gdi32.CreateSolidBrush.restype = wintypes.HBRUSH
gdi32.CreatePen.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.COLORREF]
gdi32.CreatePen.restype = wintypes.HPEN
gdi32.RoundRect.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
gdi32.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
gdi32.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
gdi32.CreateFontW.argtypes = [
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR,
]
gdi32.CreateFontW.restype = wintypes.HFONT
gdi32.GdiFlush.restype = wintypes.BOOL

shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL

kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE


def rgb(r: int, g: int, b: int) -> int:
    return (b << 16) | (g << 8) | r


def create_battery_hicon(level: Optional[int], charging: bool = False, asleep: bool = False) -> int:
    """Render a crisp 32x32 tray badge showing battery percentage and status bar."""
    size = 32
    screen_dc = user32.GetDC(None)
    mem_dc = gdi32.CreateCompatibleDC(screen_dc)

    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = size
    bmi.bmiHeader.biHeight = -size  # top-down DIB
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = BI_RGB

    bits = ctypes.c_void_p()
    hbm_color = gdi32.CreateDIBSection(mem_dc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
    old_bmp = gdi32.SelectObject(mem_dc, hbm_color)

    # Clear to dark card background with full alpha later
    bg_color = rgb(24, 26, 36)
    if level is None:
        accent = rgb(130, 136, 154)
        text = "ZZ" if asleep else "--"
        fill_pct = 0.0
    else:
        pct = max(0, min(100, int(level)))
        fill_pct = pct / 100.0
        text = str(pct)
        if charging:
            accent = rgb(56, 189, 248)  # bright sky blue while charging
        elif pct >= 50:
            accent = rgb(34, 197, 94)   # green
        elif pct >= 20:
            accent = rgb(250, 204, 21)  # amber
        else:
            accent = rgb(239, 68, 68)   # red

    # Rounded badge background + colored border
    border_pen = gdi32.CreatePen(0, 2, accent)
    bg_brush = gdi32.CreateSolidBrush(bg_color)
    old_pen = gdi32.SelectObject(mem_dc, border_pen)
    old_brush = gdi32.SelectObject(mem_dc, bg_brush)
    gdi32.RoundRect(mem_dc, 1, 1, size - 1, size - 1, 7, 7)

    # Bottom battery fill bar
    bar_rect = RECT(4, size - 7, 4 + int((size - 8) * fill_pct), size - 3)
    bar_brush = gdi32.CreateSolidBrush(accent)
    if fill_pct > 0:
        user32.FillRect(mem_dc, ctypes.byref(bar_rect), bar_brush)

    # Charging dot in top-right corner
    if charging:
        dot_rect = RECT(size - 7, 3, size - 3, 7)
        user32.FillRect(mem_dc, ctypes.byref(dot_rect), bar_brush)

    # Crisp centered percentage text
    font_h = 15 if len(text) >= 3 else 18
    font = gdi32.CreateFontW(
        -font_h, 0, 0, 0, FW_EXTRABOLD, 0, 0, 0, 0, 0, 0, CLEARTYPE_QUALITY, 0, "Segoe UI"
    )
    old_font = gdi32.SelectObject(mem_dc, font)
    gdi32.SetBkMode(mem_dc, TRANSPARENT)
    gdi32.SetTextColor(mem_dc, rgb(250, 250, 255))
    text_rect = RECT(0, 1, size, size - 7)
    user32.DrawTextW(mem_dc, text, -1, ctypes.byref(text_rect), DT_CENTER | DT_VCENTER | DT_SINGLELINE)
    gdi32.GdiFlush()

    # GDI leaves alpha=0 on drawn pixels; force opaque alpha=255 for the badge interior
    pixel_count = size * size
    arr = (ctypes.c_uint32 * pixel_count).from_address(bits.value)
    for idx in range(pixel_count):
        px = arr[idx]
        if (px & 0x00FFFFFF) != 0:
            arr[idx] = px | 0xFF000000

    # Cleanup GDI objects
    gdi32.SelectObject(mem_dc, old_font)
    gdi32.SelectObject(mem_dc, old_pen)
    gdi32.SelectObject(mem_dc, old_brush)
    gdi32.SelectObject(mem_dc, old_bmp)
    gdi32.DeleteObject(font)
    gdi32.DeleteObject(border_pen)
    gdi32.DeleteObject(bg_brush)
    gdi32.DeleteObject(bar_brush)

    # Monochrome mask bitmap (all 0 = use color alpha)
    hbm_mask = gdi32.CreateBitmap(size, size, 1, 1, None)
    ii = ICONINFO(True, 0, 0, hbm_mask, hbm_color)
    hicon = user32.CreateIconIndirect(ctypes.byref(ii))

    gdi32.DeleteObject(hbm_color)
    gdi32.DeleteObject(hbm_mask)
    gdi32.DeleteDC(mem_dc)
    user32.ReleaseDC(None, screen_dc)
    return hicon


class TrayMenuSpec:
    """Menu definition rebuilt dynamically whenever user right-clicks the tray icon."""

    def __init__(
        self,
        status_text: str,
        dpi_items: List[Tuple[int, str, bool]],
        polling_items: List[Tuple[int, str, bool]],
        startup_enabled: bool,
    ) -> None:
        self.status_text = status_text
        self.dpi_items = dpi_items
        self.polling_items = polling_items
        self.startup_enabled = startup_enabled


class WindowsTrayIcon:
    """Runs a native Win32 notification-area icon on its own message-loop thread."""

    ID_OPEN = 1001
    ID_REFRESH = 1002
    ID_STARTUP = 1003
    ID_EXIT = 1004
    ID_DPI_BASE = 2000
    ID_POLL_BASE = 3000

    def __init__(
        self,
        on_open: Callable[[], None],
        on_refresh: Callable[[], None],
        on_select_dpi: Callable[[int], None],
        on_select_polling: Callable[[int], None],
        on_toggle_startup: Callable[[], None],
        on_exit: Callable[[], None],
        get_menu_spec: Callable[[], TrayMenuSpec],
    ) -> None:
        self._on_open = on_open
        self._on_refresh = on_refresh
        self._on_select_dpi = on_select_dpi
        self._on_select_polling = on_select_polling
        self._on_toggle_startup = on_toggle_startup
        self._on_exit = on_exit
        self._get_menu_spec = get_menu_spec

        self._hwnd: Optional[int] = None
        self._hicon: Optional[int] = None
        self._lock = threading.Lock()
        self._pending_state = (None, False, False, "Pulsefire Saga Pro — Connecting...")
        self._ready = threading.Event()
        self._wndproc_ref = WNDPROC(self._wndproc)
        self._thread = threading.Thread(target=self._run, name="TrayIconThread", daemon=True)

    def start(self) -> None:
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def update(self, level: Optional[int], charging: bool, asleep: bool, tooltip: str) -> None:
        with self._lock:
            self._pending_state = (level, charging, asleep, tooltip[:127])
            hwnd = self._hwnd
        if hwnd:
            user32.PostMessageW(hwnd, WM_UPDATE_ICON, 0, 0)

    def stop(self) -> None:
        with self._lock:
            hwnd = self._hwnd
        if hwnd:
            user32.PostMessageW(hwnd, WM_QUIT_TRAY, 0, 0)
        self._thread.join(timeout=2.0)

    def _apply_icon(self, add: bool = False) -> None:
        with self._lock:
            level, charging, asleep, tooltip = self._pending_state
        new_icon = create_battery_hicon(level, charging=charging, asleep=asleep)
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = new_icon
        nid.szTip = tooltip

        shell32.Shell_NotifyIconW(NIM_ADD if add else NIM_MODIFY, ctypes.byref(nid))
        old_icon = self._hicon
        self._hicon = new_icon
        if old_icon:
            user32.DestroyIcon(old_icon)

    def _show_context_menu(self) -> None:
        spec = self._get_menu_spec()
        menu = user32.CreatePopupMenu()
        dpi_sub = user32.CreatePopupMenu()
        poll_sub = user32.CreatePopupMenu()

        user32.AppendMenuW(menu, MF_STRING | MF_GRAYED, 0, spec.status_text)
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, self.ID_OPEN, "Open Settings...")

        for idx, label, checked in spec.dpi_items:
            flags = MF_STRING | (MF_CHECKED if checked else 0)
            user32.AppendMenuW(dpi_sub, flags, self.ID_DPI_BASE + idx, label)
        user32.AppendMenuW(menu, MF_POPUP, dpi_sub, "DPI Stage")

        for rate, label, checked in spec.polling_items:
            flags = MF_STRING | (MF_CHECKED if checked else 0)
            user32.AppendMenuW(poll_sub, flags, self.ID_POLL_BASE + rate, label)
        user32.AppendMenuW(menu, MF_POPUP, poll_sub, "Polling Rate")

        user32.AppendMenuW(menu, MF_STRING, self.ID_REFRESH, "Refresh Now")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        startup_flags = MF_STRING | (MF_CHECKED if spec.startup_enabled else 0)
        user32.AppendMenuW(menu, startup_flags, self.ID_STARTUP, "Start with Windows")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, self.ID_EXIT, "Exit")

        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self._hwnd)
        cmd = user32.TrackPopupMenu(
            menu, TPM_RIGHTBUTTON | TPM_NONOTIFY | TPM_RETURNCMD, pt.x, pt.y, 0, self._hwnd, None
        )
        user32.PostMessageW(self._hwnd, 0, 0, 0)
        user32.DestroyMenu(menu)

        if cmd == self.ID_OPEN:
            self._on_open()
        elif cmd == self.ID_REFRESH:
            self._on_refresh()
        elif cmd == self.ID_STARTUP:
            self._on_toggle_startup()
        elif cmd == self.ID_EXIT:
            self._on_exit()
        elif self.ID_DPI_BASE <= cmd < self.ID_DPI_BASE + 10:
            self._on_select_dpi(cmd - self.ID_DPI_BASE)
        elif self.ID_POLL_BASE <= cmd < self.ID_POLL_BASE + 20000:
            self._on_select_polling(cmd - self.ID_POLL_BASE)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TRAY:
            event = lparam & 0xFFFF
            if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                self._on_open()
            elif event == WM_RBUTTONUP:
                self._show_context_menu()
            return 0
        if msg == WM_UPDATE_ICON:
            self._apply_icon(add=False)
            return 0
        if msg == WM_QUIT_TRAY:
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = hwnd
            nid.uID = 1
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            if self._hicon:
                user32.DestroyIcon(self._hicon)
                self._hicon = None
            user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _run(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = f"SagaProTray_{id(self)}"
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        user32.RegisterClassW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(0, cls_name, "PulsefireSagaProTray", 0, 0, 0, 0, 0, None, None, hinst, None)
        with self._lock:
            self._hwnd = hwnd
        self._apply_icon(add=True)
        self._ready.set()

        msg = MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
