"""
Shortcuts with the app icon.

Windows gives every .pyw file the Python icon (icons belong to the file type, not to one file),
so the app keeps a "Pulsefire Saga Pro Control" shortcut with assets/app.ico next to the
launcher and in the Start menu. Each launch checks them and rewrites one only if it is missing
or points somewhere else (for example after the folder was moved). Uses the Windows shell's
own COM objects through ctypes; any failure is ignored, it never stops the app.
"""

from __future__ import annotations

import ctypes
import os
import sys
import uuid
from ctypes import wintypes
from typing import List, Optional, Tuple

SHORTCUT_NAME = "Pulsefire Saga Pro Control.lnk"
DESCRIPTION = "Settings and tray battery for the HyperX Pulsefire Saga Pro"

HRESULT = ctypes.c_long
CLSCTX_INPROC_SERVER = 1
SLGP_RAWPATH = 4
VT_LPWSTR = 31


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


def guid(text: str) -> GUID:
    return GUID.from_buffer_copy(uuid.UUID(text).bytes_le)


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", wintypes.USHORT), ("reserved", wintypes.USHORT * 3), ("value", ctypes.c_wchar_p),
                ("_pad", ctypes.c_void_p)]


CLSID_SHELL_LINK = "{00021401-0000-0000-C000-000000000046}"
IID_SHELL_LINK_W = "{000214F9-0000-0000-C000-000000000046}"
IID_PERSIST_FILE = "{0000010B-0000-0000-C000-000000000046}"
IID_PROPERTY_STORE = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"
PKEY_APP_USER_MODEL_ID = ("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}", 5)

Wanted = Tuple[str, str, str, str]          # target, arguments, working folder, icon file


def pythonw_exe() -> str:
    """pythonw.exe next to the running Python (starts without a console window)."""
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return pythonw if os.path.exists(pythonw) else sys.executable


def start_menu_folder() -> Optional[str]:
    appdata = os.environ.get("APPDATA")
    folder = os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs") if appdata else None
    return folder if folder and os.path.isdir(folder) else None


class _Com:
    """Just enough COM to call methods of the shell's link objects by vtable index."""

    def __init__(self, ptr: int) -> None:
        self.ptr = ptr

    def call(self, index: int, argtypes: list, *args) -> None:
        vtbl = ctypes.cast(self.ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        fn = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, *argtypes)(vtbl[index])
        hr = fn(self.ptr, *args)
        if hr < 0:
            raise OSError(f"COM call {index} failed (0x{hr & 0xFFFFFFFF:08X})")

    def query(self, iid: str) -> "_Com":
        out = ctypes.c_void_p()
        self.call(0, [ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)], ctypes.byref(guid(iid)),
                  ctypes.byref(out))
        return _Com(out.value)

    def release(self) -> None:
        vtbl = ctypes.cast(self.ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vtbl[2])(self.ptr)


def _new_link() -> _Com:
    ole32 = ctypes.windll.ole32
    ole32.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, wintypes.DWORD,
                                       ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
    ole32.CoCreateInstance.restype = HRESULT
    out = ctypes.c_void_p()
    hr = ole32.CoCreateInstance(ctypes.byref(guid(CLSID_SHELL_LINK)), None, CLSCTX_INPROC_SERVER,
                                ctypes.byref(guid(IID_SHELL_LINK_W)), ctypes.byref(out))
    if hr < 0 or not out.value:
        raise OSError(f"CoCreateInstance failed (0x{hr & 0xFFFFFFFF:08X})")
    return _Com(out.value)


def read_shortcut(path: str) -> Optional[Wanted]:
    """(target, arguments, working folder, icon) of a .lnk file, or None if it cannot be read."""
    if not os.path.exists(path):
        return None
    link = _new_link()
    try:
        persist = link.query(IID_PERSIST_FILE)
        try:
            persist.call(5, [wintypes.LPCWSTR, wintypes.DWORD], path, 0)            # Load, read only
        finally:
            persist.release()
        buf = ctypes.create_unicode_buffer(1024)
        link.call(3, [wintypes.LPWSTR, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD], buf, 1024, None,
                  SLGP_RAWPATH)                                                     # GetPath
        target = buf.value
        link.call(10, [wintypes.LPWSTR, ctypes.c_int], buf, 1024)                    # GetArguments
        args = buf.value
        link.call(8, [wintypes.LPWSTR, ctypes.c_int], buf, 1024)                     # GetWorkingDirectory
        workdir = buf.value
        index = ctypes.c_int()
        link.call(16, [wintypes.LPWSTR, ctypes.c_int, ctypes.POINTER(ctypes.c_int)], buf, 1024,
                  ctypes.byref(index))                                              # GetIconLocation
        return target, args, workdir, buf.value
    finally:
        link.release()


def write_shortcut(path: str, wanted: Wanted, app_id: str = "") -> None:
    target, args, workdir, icon = wanted
    link = _new_link()
    try:
        link.call(20, [wintypes.LPCWSTR], target)                                   # SetPath
        link.call(11, [wintypes.LPCWSTR], args)                                     # SetArguments
        link.call(9, [wintypes.LPCWSTR], workdir)                                   # SetWorkingDirectory
        link.call(17, [wintypes.LPCWSTR, ctypes.c_int], icon, 0)                     # SetIconLocation
        link.call(7, [wintypes.LPCWSTR], DESCRIPTION)                               # SetDescription
        if app_id:          # same taskbar identity as the window: pinning groups with it
            store = link.query(IID_PROPERTY_STORE)
            try:
                key = PROPERTYKEY(guid(PKEY_APP_USER_MODEL_ID[0]), PKEY_APP_USER_MODEL_ID[1])
                value = PROPVARIANT(vt=VT_LPWSTR, value=app_id)
                store.call(6, [ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT)], ctypes.byref(key),
                           ctypes.byref(value))                                     # SetValue
                store.call(7, [])                                                   # Commit
            finally:
                store.release()
        persist = link.query(IID_PERSIST_FILE)
        try:
            persist.call(6, [wintypes.LPCWSTR, wintypes.BOOL], path, True)          # Save
        finally:
            persist.release()
    finally:
        link.release()


def _same(a: Optional[Wanted], b: Wanted) -> bool:
    return a is not None and all(os.path.normcase(x) == os.path.normcase(y) for x, y in zip(a, b))


def ensure_shortcuts(launcher: str, icon: str, app_id: str = "",
                     folders: Optional[List[Optional[str]]] = None) -> List[str]:
    """Create or fix the shortcut next to `launcher` and in the Start menu. Returns the paths it
    wrote; nothing is written when the shortcuts are already right."""
    if sys.platform != "win32":
        return []
    wanted: Wanted = (pythonw_exe(), f'"{launcher}"', os.path.dirname(launcher), icon)
    if folders is None:
        folders = [os.path.dirname(launcher), start_menu_folder()]
    written = []
    ole32 = ctypes.windll.ole32
    inited = ole32.CoInitialize(None) >= 0
    try:
        for folder in folders:
            if not folder:
                continue
            path = os.path.join(folder, SHORTCUT_NAME)
            try:
                if not _same(read_shortcut(path), wanted):
                    write_shortcut(path, wanted, app_id)
                    written.append(path)
            except OSError:
                pass            # read-only folder, odd shell setup: the .pyw still works
    finally:
        if inited:
            ole32.CoUninitialize()
    return written
