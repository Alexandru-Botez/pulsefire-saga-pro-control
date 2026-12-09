"""
Native Windows System Tray icon (Shell_NotifyIconW) with a live battery badge.
Zero third-party dependencies — uses only signed Windows DLLs via ctypes.
The badge pixels come from icons.py and are rendered at the exact tray size for the
current display scaling, so they stay crisp at 100–300 %.
"""

import ctypes
from ctypes import wintypes
import sys
import threading
from typing import Callable, List, Optional, Tuple
import winreg

from . import icons
from .. import diagnostics

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WM_USER = 0x0400
WM_TRAY = WM_USER + 20
WM_UPDATE_ICON = WM_USER + 21
WM_QUIT_TRAY = WM_USER + 22
WM_SHOW_BALLOON = WM_USER + 23
WM_DESTROY = 0x0002
WM_SETTINGCHANGE = 0x001A
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_DEVICECHANGE = 0x0219

# Device arrival/removal notifications (dbt.h)
DBT_DEVICEARRIVAL = 0x8000
DBT_DEVICEREMOVECOMPLETE = 0x8004
DBT_DEVTYP_DEVICEINTERFACE = 5
DEVICE_NOTIFY_WINDOW_HANDLE = 0

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010
NIIF_INFO = 0x00000001
NIIF_WARNING = 0x00000002
NIIF_RESPECT_QUIET_TIME = 0x00000080   # none in the first hour after a new Windows account is set up

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
MF_CHECKED = 0x00000008
MF_GRAYED = 0x00000001
MF_POPUP = 0x00000010
MIIM_BITMAP = 0x00000080
TPM_RIGHTBUTTON = 0x0002
TPM_NONOTIFY = 0x0080
TPM_RETURNCMD = 0x0100

SM_CXSMICON = 49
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


# HID device interface class: {4D1E55B2-F16F-11CF-88CB-001111000030}
GUID_DEVINTERFACE_HID = GUID(0x4D1E55B2, 0xF16F, 0x11CF, (ctypes.c_ubyte * 8)(0x88, 0xCB, 0x00, 0x11, 0x11, 0x00, 0x00, 0x30))


class DEV_BROADCAST_HDR(ctypes.Structure):
    _fields_ = [
        ("dbch_size", wintypes.DWORD),
        ("dbch_devicetype", wintypes.DWORD),
        ("dbch_reserved", wintypes.DWORD),
    ]


class DEV_BROADCAST_DEVICEINTERFACE_W(ctypes.Structure):
    _fields_ = [
        ("dbcc_size", wintypes.DWORD),
        ("dbcc_devicetype", wintypes.DWORD),
        ("dbcc_reserved", wintypes.DWORD),
        ("dbcc_classguid", GUID),
        ("dbcc_name", wintypes.WCHAR * 1),   # variable length, NUL terminated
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


class MENUITEMINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("fMask", wintypes.UINT),
        ("fType", wintypes.UINT),
        ("fState", wintypes.UINT),
        ("wID", wintypes.UINT),
        ("hSubMenu", wintypes.HMENU),
        ("hbmpChecked", wintypes.HBITMAP),
        ("hbmpUnchecked", wintypes.HBITMAP),
        ("dwItemData", ctypes.c_size_t),
        ("dwTypeData", wintypes.LPWSTR),
        ("cch", wintypes.UINT),
        ("hbmpItem", wintypes.HBITMAP),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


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
user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
user32.RegisterWindowMessageW.restype = wintypes.UINT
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
user32.SetMenuItemInfoW.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.BOOL, ctypes.POINTER(MENUITEMINFOW)]
user32.SetMenuItemInfoW.restype = wintypes.BOOL
user32.SetMenuDefaultItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
user32.SetMenuDefaultItem.restype = wintypes.BOOL
user32.GetMenuItemCount.argtypes = [wintypes.HMENU]
user32.GetMenuItemCount.restype = ctypes.c_int
user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
user32.TrackPopupMenu.restype = wintypes.UINT
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]
user32.CreateIconIndirect.restype = wintypes.HICON
user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.DestroyIcon.restype = wintypes.BOOL
user32.RegisterDeviceNotificationW.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD]
user32.RegisterDeviceNotificationW.restype = wintypes.HANDLE
user32.UnregisterDeviceNotification.argtypes = [wintypes.HANDLE]
user32.UnregisterDeviceNotification.restype = wintypes.BOOL
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]

gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
gdi32.CreateBitmap.restype = wintypes.HBITMAP
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]

shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL

kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE


# --------------------------------------------------------------------------- bitmaps & icons

def _dib_from_image(img) -> Optional[Tuple[int, ctypes.c_void_p]]:
    """Empty 32-bit top-down DIB section sized for the image; returns (HBITMAP, pixel pointer)."""
    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = img.w
    bmi.bmiHeader.biHeight = -img.h
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = BI_RGB
    bits = ctypes.c_void_p()
    screen_dc = user32.GetDC(None)
    hbm = gdi32.CreateDIBSection(screen_dc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
    user32.ReleaseDC(None, screen_dc)
    if not hbm or not bits.value:
        return None
    return hbm, bits


def hicon_from_image(img) -> Optional[int]:
    """HICON from a gfx.Image (32-bit color with straight alpha + empty AND mask)."""
    made = _dib_from_image(img)
    if not made:
        return None
    hbm_color, bits = made
    data = img.bgra_bytes(premultiplied=False)
    ctypes.memmove(bits, data, len(data))
    mask = ctypes.create_string_buffer(((img.w + 15) // 16) * 2 * img.h)
    hbm_mask = gdi32.CreateBitmap(img.w, img.h, 1, 1, mask)
    ii = ICONINFO(True, 0, 0, hbm_mask, hbm_color)
    hicon = user32.CreateIconIndirect(ctypes.byref(ii))
    gdi32.DeleteObject(hbm_color)
    gdi32.DeleteObject(hbm_mask)
    return hicon


def menu_bitmap_from_image(img) -> Optional[int]:
    made = _dib_from_image(img)
    if not made:
        return None
    hbm, bits = made
    data = img.bgra_bytes(premultiplied=True)
    ctypes.memmove(bits, data, len(data))
    return hbm


def tray_icon_size() -> int:
    return max(16, user32.GetSystemMetrics(SM_CXSMICON) or 16)


def taskbar_uses_light_theme() -> bool:
    """True when the taskbar is light (Settings > Personalization > Colors > Windows mode)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "SystemUsesLightTheme")[0] == 1
    except OSError:
        return False  # value missing on older builds: the taskbar is dark


def create_battery_hicon(level: Optional[int], charging: bool = False, asleep: bool = False,
                         size: Optional[int] = None, light: Optional[bool] = None) -> int:
    """Render the tray battery badge at the system small-icon size and return an HICON."""
    if light is None:
        light = taskbar_uses_light_theme()
    return hicon_from_image(icons.tray_badge(size or tray_icon_size(), level, charging, asleep, light=light))


# --------------------------------------------------------------------------- dark context menus

class _DarkMode:
    """
    Lets the tray menu follow the Windows app theme (dark/light) using the uxtheme
    exports Explorer and Notepad use (Windows 10 1809+). Silently does nothing elsewhere.
    """

    def __init__(self) -> None:
        self._ux = None
        try:
            if sys.getwindowsversion().build >= 17763:
                self._ux = ctypes.WinDLL("uxtheme")
        except (AttributeError, OSError):
            self._ux = None

    def _call(self, ordinal: int, *args) -> None:
        if self._ux is None:
            return
        try:
            fn = self._ux[ordinal]
            fn(*args)
        except (AttributeError, OSError, TypeError, ValueError):
            pass

    def init_app(self) -> None:
        self._call(135, ctypes.c_int(1))      # SetPreferredAppMode(AllowDark)
        self._call(104)                       # RefreshImmersiveColorPolicyState

    def init_window(self, hwnd: int) -> None:
        self._call(133, wintypes.HWND(hwnd), wintypes.BOOL(True))  # AllowDarkModeForWindow
        self._call(136)                       # FlushMenuThemes

    def on_theme_changed(self) -> None:
        self._call(104)
        self._call(136)


class TrayMenuSpec:
    """Menu definition rebuilt dynamically whenever user right-clicks the tray icon."""

    def __init__(
        self,
        status_text: str,
        dpi_items: List[Tuple],
        polling_items: List[Tuple[int, str, bool]],
        startup_enabled: bool,
        dpi_summary: str = "",
        polling_summary: str = "",
        active_color: Optional[Tuple[int, int, int]] = None,
        low_alert: int = 0,
        full_alert: bool = False,
        dpi_overlay: bool = False,
        click_filter: bool = False,
    ) -> None:
        self.status_text = status_text
        self.low_alert = low_alert          # battery % of the low-battery notification, 0 = off
        self.full_alert = full_alert        # notify when fully charged
        self.dpi_overlay = dpi_overlay      # on-screen indicator when the DPI stage changes
        self.click_filter = click_filter    # double-click filter on
        # (stage index, label, checked[, LED color])
        self.dpi_items = dpi_items
        self.polling_items = polling_items
        self.startup_enabled = startup_enabled
        self.dpi_summary = dpi_summary
        self.polling_summary = polling_summary
        self.active_color = active_color


class WindowsTrayIcon:
    """Runs a native Win32 notification-area icon on its own message-loop thread."""

    ID_OPEN = 1001
    ID_REFRESH = 1002
    ID_STARTUP = 1003
    ID_EXIT = 1004
    ID_OPEN_LOG = 1005
    ID_FULL_ALERT = 1006
    ID_DPI_OVERLAY = 1007
    ID_CLICK_FILTER = 1008
    ID_DPI_BASE = 2000
    ID_POLL_BASE = 3000
    ID_ALERT_BASE = 30000         # + battery % (0 = off); past the polling ids (3000 + rate)
    ALERT_CHOICES = (0, 5, 10, 15)

    def __init__(
        self,
        on_open: Callable[[], None],
        on_refresh: Callable[[], None],
        on_select_dpi: Callable[[int], None],
        on_select_polling: Callable[[int], None],
        on_toggle_startup: Callable[[], None],
        on_exit: Callable[[], None],
        get_menu_spec: Callable[[], TrayMenuSpec],
        on_hid_change: Optional[Callable[[str, bool], None]] = None,
        on_open_log: Optional[Callable[[], None]] = None,
        on_set_low_alert: Optional[Callable[[int], None]] = None,
        on_toggle_full_alert: Optional[Callable[[], None]] = None,
        on_toggle_dpi_overlay: Optional[Callable[[], None]] = None,
        on_toggle_click_filter: Optional[Callable[[], None]] = None,
        on_click: Optional[Callable[[], None]] = None,
    ) -> None:
        """
        `on_hid_change(device_path, arrived)` is called on the tray thread whenever a HID
        device interface is plugged in or removed (USB cable, wireless dongle...).
        `on_open_log` adds "Open log" to the menu; `on_set_low_alert(pct)` (0 = off) and
        `on_toggle_full_alert` add the "Battery alerts" submenu; `on_toggle_dpi_overlay` adds
        "Show DPI on screen" to the DPI stage submenu; `on_toggle_click_filter` adds "Double-click filter".
        `on_click` is a single left click on the icon (the quick panel); a double click then calls
        `on_open`. Without it, both open the window.
        """
        self._on_click = on_click
        self._skip_up = False             # the button release that ends a double click
        self._on_hid_change = on_hid_change
        self._on_open_log = on_open_log
        self._on_set_low_alert = on_set_low_alert
        self._on_toggle_full_alert = on_toggle_full_alert
        self._on_toggle_dpi_overlay = on_toggle_dpi_overlay
        self._on_toggle_click_filter = on_toggle_click_filter
        self._pending_balloon: Optional[Tuple[str, str, bool]] = None
        self._hdevnotify: Optional[int] = None
        self._on_open = on_open
        self._on_refresh = on_refresh
        self._on_select_dpi = on_select_dpi
        self._on_select_polling = on_select_polling
        self._on_toggle_startup = on_toggle_startup
        self._on_exit = on_exit
        self._get_menu_spec = get_menu_spec

        self._hwnd: Optional[int] = None
        self._hicon: Optional[int] = None
        self._icon_size = 16
        self._lock = threading.Lock()
        self._pending_state = (None, False, False, "Pulsefire Saga Pro — Connecting...")
        self._ready = threading.Event()
        self._dark = _DarkMode()
        self._wm_taskbar_created = 0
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

    def notify(self, title: str, text: str, warning: bool = False) -> None:
        """Show a Windows notification from the tray icon (a toast on Windows 10/11).
        It follows the user's notification settings and Focus / Do not disturb."""
        with self._lock:
            self._pending_balloon = (title[:63], text[:255], warning)
            hwnd = self._hwnd
        if hwnd:
            user32.PostMessageW(hwnd, WM_SHOW_BALLOON, 0, 0)

    def _show_balloon(self) -> None:
        with self._lock:
            pending, self._pending_balloon = self._pending_balloon, None
        if not pending:
            return
        title, text, warning = pending
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = NIF_INFO
        nid.szInfoTitle = title
        nid.szInfo = text
        nid.dwInfoFlags = (NIIF_WARNING if warning else NIIF_INFO) | NIIF_RESPECT_QUIET_TIME
        if not shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid)):
            diagnostics.log(f"Tray icon: notification not shown (error {ctypes.get_last_error()})")

    def stop(self) -> None:
        with self._lock:
            hwnd = self._hwnd
        if hwnd:
            user32.PostMessageW(hwnd, WM_QUIT_TRAY, 0, 0)
        self._thread.join(timeout=2.0)

    def _apply_icon(self, add: bool = False) -> None:
        with self._lock:
            level, charging, asleep, tooltip = self._pending_state
        new_icon = create_battery_hicon(level, charging=charging, asleep=asleep, size=self._icon_size)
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

    def _stage_bitmap(self, color, bitmaps: List[int]) -> Optional[int]:
        try:
            hbm = menu_bitmap_from_image(icons.stage_dot(self._icon_size, color))
        except Exception:
            return None
        if hbm:
            bitmaps.append(hbm)
        return hbm

    @staticmethod
    def _set_item_bitmap(menu: int, item: int, by_position: bool, hbm: Optional[int]) -> None:
        if not hbm:
            return
        mii = MENUITEMINFOW()
        mii.cbSize = ctypes.sizeof(MENUITEMINFOW)
        mii.fMask = MIIM_BITMAP
        mii.hbmpItem = hbm
        user32.SetMenuItemInfoW(menu, item, by_position, ctypes.byref(mii))

    def _show_context_menu(self) -> None:
        spec = self._get_menu_spec()
        bitmaps: List[int] = []
        menu = user32.CreatePopupMenu()
        dpi_sub = user32.CreatePopupMenu()
        poll_sub = user32.CreatePopupMenu()

        user32.AppendMenuW(menu, MF_STRING | MF_GRAYED, 0, spec.status_text)
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, self.ID_OPEN, "Open settings")
        user32.SetMenuDefaultItem(menu, self.ID_OPEN, False)

        for item in spec.dpi_items:
            idx, label, checked = item[0], item[1], item[2]
            color = item[3] if len(item) > 3 else None
            flags = MF_STRING | (MF_CHECKED if checked else 0)
            user32.AppendMenuW(dpi_sub, flags, self.ID_DPI_BASE + idx, label)
            if color is not None:
                self._set_item_bitmap(dpi_sub, self.ID_DPI_BASE + idx, False, self._stage_bitmap(color, bitmaps))
        if self._on_toggle_dpi_overlay is not None:
            user32.AppendMenuW(dpi_sub, MF_SEPARATOR, 0, None)
            flags = MF_STRING | (MF_CHECKED if spec.dpi_overlay else 0)
            user32.AppendMenuW(dpi_sub, flags, self.ID_DPI_OVERLAY, "Show DPI on screen")
        dpi_label = "DPI stage" + (f"\t{spec.dpi_summary}" if spec.dpi_summary else "")
        user32.AppendMenuW(menu, MF_POPUP, dpi_sub, dpi_label)
        if spec.active_color is not None:
            pos = user32.GetMenuItemCount(menu) - 1
            self._set_item_bitmap(menu, pos, True, self._stage_bitmap(spec.active_color, bitmaps))

        for rate, label, checked in spec.polling_items:
            flags = MF_STRING | (MF_CHECKED if checked else 0)
            user32.AppendMenuW(poll_sub, flags, self.ID_POLL_BASE + rate, label)
        poll_label = "Polling rate" + (f"\t{spec.polling_summary}" if spec.polling_summary else "")
        user32.AppendMenuW(menu, MF_POPUP, poll_sub, poll_label)

        user32.AppendMenuW(menu, MF_STRING, self.ID_REFRESH, "Refresh now")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        if self._on_set_low_alert is not None:
            alert_sub = user32.CreatePopupMenu()
            for pct in self.ALERT_CHOICES:
                flags = MF_STRING | (MF_CHECKED if spec.low_alert == pct else 0)
                user32.AppendMenuW(alert_sub, flags, self.ID_ALERT_BASE + pct,
                                   f"Low battery at {pct}%" if pct else "No low-battery alert")
            if self._on_toggle_full_alert is not None:
                user32.AppendMenuW(alert_sub, MF_SEPARATOR, 0, None)
                flags = MF_STRING | (MF_CHECKED if spec.full_alert else 0)
                user32.AppendMenuW(alert_sub, flags, self.ID_FULL_ALERT, "When fully charged")
            summary = f"{spec.low_alert}%" if spec.low_alert else "Off"
            user32.AppendMenuW(menu, MF_POPUP, alert_sub, f"Battery alerts\t{summary}")
        if self._on_toggle_click_filter is not None:
            flags = MF_STRING | (MF_CHECKED if spec.click_filter else 0)
            user32.AppendMenuW(menu, flags, self.ID_CLICK_FILTER, "Double-click filter")
        startup_flags = MF_STRING | (MF_CHECKED if spec.startup_enabled else 0)
        user32.AppendMenuW(menu, startup_flags, self.ID_STARTUP, "Start with Windows")
        if self._on_open_log is not None:
            user32.AppendMenuW(menu, MF_STRING, self.ID_OPEN_LOG, "Open log")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, self.ID_EXIT, "Exit")

        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self._hwnd)
        cmd = user32.TrackPopupMenu(
            menu, TPM_RIGHTBUTTON | TPM_NONOTIFY | TPM_RETURNCMD, pt.x, pt.y, 0, self._hwnd, None
        )
        user32.PostMessageW(self._hwnd, 0, 0, 0)
        user32.DestroyMenu(menu)  # also destroys the submenus
        for hbm in bitmaps:
            gdi32.DeleteObject(hbm)

        if cmd == self.ID_OPEN:
            self._on_open()
        elif cmd == self.ID_REFRESH:
            self._on_refresh()
        elif cmd == self.ID_STARTUP:
            self._on_toggle_startup()
        elif cmd == self.ID_EXIT:
            self._on_exit()
        elif cmd == self.ID_OPEN_LOG and self._on_open_log is not None:
            self._on_open_log()
        elif cmd == self.ID_CLICK_FILTER and self._on_toggle_click_filter is not None:
            self._on_toggle_click_filter()
        elif cmd == self.ID_DPI_OVERLAY and self._on_toggle_dpi_overlay is not None:
            self._on_toggle_dpi_overlay()
        elif cmd == self.ID_FULL_ALERT and self._on_toggle_full_alert is not None:
            self._on_toggle_full_alert()
        elif cmd - self.ID_ALERT_BASE in self.ALERT_CHOICES and self._on_set_low_alert is not None:
            self._on_set_low_alert(cmd - self.ID_ALERT_BASE)
        elif self.ID_DPI_BASE <= cmd < self.ID_DPI_BASE + 10:
            self._on_select_dpi(cmd - self.ID_DPI_BASE)
        elif self.ID_POLL_BASE <= cmd < self.ID_POLL_BASE + 20000:
            self._on_select_polling(cmd - self.ID_POLL_BASE)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        """Window procedure of the tray icon. An exception here would only be printed to a
        console pythonw does not have (the click would just do nothing), so it is logged."""
        try:
            return self._handle_message(hwnd, msg, wparam, lparam)
        except Exception as exc:
            diagnostics.log_exception(f"Tray icon: handling message 0x{msg:04X} failed", exc)
            return 0 if msg in (WM_TRAY, WM_UPDATE_ICON) else user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _handle_message(self, hwnd, msg, wparam, lparam):
        if msg == WM_TRAY:
            event = lparam & 0xFFFF
            if event == WM_LBUTTONUP:
                if self._skip_up:
                    self._skip_up = False
                elif self._on_click is not None:
                    self._on_click()
                else:
                    self._on_open()
            elif event == WM_LBUTTONDBLCLK:
                # Down, up (the click: panel), double click (the window), up: that last one is skipped.
                self._skip_up = self._on_click is not None
                self._on_open()
            elif event == WM_RBUTTONUP:
                self._show_context_menu()
            return 0
        if msg == WM_UPDATE_ICON:
            self._apply_icon(add=False)
            return 0
        if msg == WM_SHOW_BALLOON:
            self._show_balloon()
            return 0
        if self._wm_taskbar_created and msg == self._wm_taskbar_created:
            # Explorer restarted: the notification area is new, add the icon again.
            self._apply_icon(add=True)
            return 0
        if msg == WM_SETTINGCHANGE:
            try:
                if lparam and ctypes.wstring_at(lparam) == "ImmersiveColorSet":
                    self._dark.on_theme_changed()
                    self._apply_icon(add=False)  # light/dark taskbar: redraw the glyphs
            except (OSError, ValueError):
                pass
        if msg == WM_DEVICECHANGE:
            if wparam in (DBT_DEVICEARRIVAL, DBT_DEVICEREMOVECOMPLETE) and lparam:
                self._dispatch_device_change(lparam, arrived=(wparam == DBT_DEVICEARRIVAL))
            return 1  # TRUE: never veto a device change
        if msg == WM_QUIT_TRAY:
            self._unregister_device_notifications()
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

    # ---- device change notifications ----------------------------------------------

    def _register_device_notifications(self, hwnd: int) -> None:
        """Ask Windows to tell this window about HID devices being plugged in or removed."""
        if self._on_hid_change is None:
            return
        flt = DEV_BROADCAST_DEVICEINTERFACE_W()
        flt.dbcc_size = ctypes.sizeof(DEV_BROADCAST_DEVICEINTERFACE_W)
        flt.dbcc_devicetype = DBT_DEVTYP_DEVICEINTERFACE
        flt.dbcc_classguid = GUID_DEVINTERFACE_HID
        self._hdevnotify = user32.RegisterDeviceNotificationW(hwnd, ctypes.byref(flt), DEVICE_NOTIFY_WINDOW_HANDLE)

    def _unregister_device_notifications(self) -> None:
        if self._hdevnotify:
            user32.UnregisterDeviceNotification(self._hdevnotify)
            self._hdevnotify = None

    def _dispatch_device_change(self, lparam: int, arrived: bool) -> None:
        if self._on_hid_change is None:
            return
        try:
            hdr = DEV_BROADCAST_HDR.from_address(lparam)
            if hdr.dbch_devicetype != DBT_DEVTYP_DEVICEINTERFACE:
                return
            path = ctypes.wstring_at(lparam + DEV_BROADCAST_DEVICEINTERFACE_W.dbcc_name.offset)
            self._on_hid_change(path, arrived)
        except Exception:
            pass  # a notification must never take the tray thread down

    def _run(self) -> None:
        self._icon_size = tray_icon_size()
        self._dark.init_app()
        self._wm_taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")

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
        self._dark.init_window(hwnd)
        self._register_device_notifications(hwnd)
        self._apply_icon(add=True)
        self._ready.set()

        msg = MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
