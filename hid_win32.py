"""
Native Win32 USB HID driver for HyperX Pulsefire Saga Pro.
Uses only built-in Windows DLLs (hid.dll, setupapi.dll, kernel32.dll) via ctypes.
Zero third-party native dependencies.
"""

import ctypes
from ctypes import wintypes
import threading
import time
from dataclasses import dataclass
from typing import Optional, Tuple

from protocol import (
    ACK_STATUS_OFFSET,
    BatteryInfo,
    Command,
    DpiTable,
    LIVE_SLOT,
    REPORT_SIZE,
    SAGA_PRO_PIDS,
    SAVED_SLOT,
    VENDOR_ID,
    WIRED_PIDS,
    build_packet,
    encode_dpi_table,
    is_ack_for,
    is_reply_for,
    parse_battery,
    parse_connection,
    parse_dpi_table,
)

hid = ctypes.WinDLL("hid", use_last_error=True)
setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

DIGCF_PRESENT = 0x02
DIGCF_DEVICEINTERFACE = 0x10
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x01
FILE_SHARE_WRITE = 0x02
OPEN_EXISTING = 3
FILE_FLAG_OVERLAPPED = 0x40000000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
ERROR_IO_PENDING = 997
WAIT_OBJECT_0 = 0
HIDP_STATUS_SUCCESS = 0x00110000


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("InterfaceClassGuid", GUID),
        ("Flags", wintypes.DWORD),
        ("Reserved", ctypes.POINTER(ctypes.c_ulong)),
    ]


class HIDD_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("Size", wintypes.DWORD),
        ("VendorID", wintypes.USHORT),
        ("ProductID", wintypes.USHORT),
        ("VersionNumber", wintypes.USHORT),
    ]


class HIDP_CAPS(ctypes.Structure):
    _fields_ = [
        ("Usage", wintypes.USHORT),
        ("UsagePage", wintypes.USHORT),
        ("InputReportByteLength", wintypes.USHORT),
        ("OutputReportByteLength", wintypes.USHORT),
        ("FeatureReportByteLength", wintypes.USHORT),
        ("Reserved", wintypes.USHORT * 17),
        ("NumberLinkCollectionNodes", wintypes.USHORT),
        ("NumberInputButtonCaps", wintypes.USHORT),
        ("NumberInputValueCaps", wintypes.USHORT),
        ("NumberInputDataIndices", wintypes.USHORT),
        ("NumberOutputButtonCaps", wintypes.USHORT),
        ("NumberOutputValueCaps", wintypes.USHORT),
        ("NumberOutputDataIndices", wintypes.USHORT),
        ("NumberFeatureButtonCaps", wintypes.USHORT),
        ("NumberFeatureValueCaps", wintypes.USHORT),
        ("NumberFeatureDataIndices", wintypes.USHORT),
    ]


class OVERLAPPED(ctypes.Structure):
    _fields_ = [
        ("Internal", ctypes.c_void_p),
        ("InternalHigh", ctypes.c_void_p),
        ("Offset", wintypes.DWORD),
        ("OffsetHigh", wintypes.DWORD),
        ("hEvent", wintypes.HANDLE),
    ]


setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD]
setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
setupapi.SetupDiEnumDeviceInterfaces.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(GUID), wintypes.DWORD, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)]
setupapi.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL
setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [ctypes.c_void_p, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA), ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wintypes.BOOL
setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL

kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
kernel32.CreateFileW.restype = ctypes.c_void_p
kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.WriteFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(OVERLAPPED)]
kernel32.WriteFile.restype = wintypes.BOOL
kernel32.ReadFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(OVERLAPPED)]
kernel32.ReadFile.restype = wintypes.BOOL
kernel32.GetOverlappedResult.argtypes = [ctypes.c_void_p, ctypes.POINTER(OVERLAPPED), ctypes.POINTER(wintypes.DWORD), wintypes.BOOL]
kernel32.GetOverlappedResult.restype = wintypes.BOOL
kernel32.CancelIoEx.argtypes = [ctypes.c_void_p, ctypes.POINTER(OVERLAPPED)]
kernel32.CancelIoEx.restype = wintypes.BOOL
kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateEventW.restype = ctypes.c_void_p
kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD

hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(GUID)]
hid.HidD_GetAttributes.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDD_ATTRIBUTES)]
hid.HidD_GetAttributes.restype = wintypes.BOOL
hid.HidD_GetPreparsedData.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
hid.HidD_GetPreparsedData.restype = wintypes.BOOL
hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
hid.HidD_FreePreparsedData.restype = wintypes.BOOL
hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
hid.HidP_GetCaps.restype = wintypes.LONG
hid.HidD_GetProductString.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.ULONG]
hid.HidD_GetProductString.restype = wintypes.BOOL
hid.HidD_FlushQueue.argtypes = [ctypes.c_void_p]
hid.HidD_FlushQueue.restype = wintypes.BOOL


class HidError(Exception):
    pass


class DeviceNotFoundError(HidError):
    pass


class NoReplyError(HidError):
    pass


@dataclass(frozen=True)
class DetectedDevice:
    path: str
    vid: int
    pid: int
    product_name: str
    usage_page: int
    in_len: int
    out_len: int

    @property
    def is_wired(self) -> bool:
        return self.pid in WIRED_PIDS

    @property
    def connection_label(self) -> str:
        if self.pid == 0x04BF:
            return "Wired USB-C"
        if self.pid == 0x06BF:
            return "2.4 GHz Wireless"
        return f"USB (0x{self.pid:04X})"


def find_saga_pro() -> Optional[DetectedDevice]:
    """Find the vendor HID interface for a connected HyperX Pulsefire Saga Pro."""
    guid = GUID()
    hid.HidD_GetHidGuid(ctypes.byref(guid))
    dev_info = setupapi.SetupDiGetClassDevsW(
        ctypes.byref(guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE
    )
    if dev_info == INVALID_HANDLE_VALUE:
        return None

    candidates = []
    try:
        idx = 0
        while True:
            iface = SP_DEVICE_INTERFACE_DATA()
            iface.cbSize = ctypes.sizeof(SP_DEVICE_INTERFACE_DATA)
            if not setupapi.SetupDiEnumDeviceInterfaces(dev_info, None, ctypes.byref(guid), idx, ctypes.byref(iface)):
                break
            idx += 1
            req = wintypes.DWORD(0)
            setupapi.SetupDiGetDeviceInterfaceDetailW(dev_info, ctypes.byref(iface), None, 0, ctypes.byref(req), None)
            if req.value == 0:
                continue
            buf = ctypes.create_string_buffer(req.value)
            cb = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            ctypes.memmove(buf, ctypes.byref(wintypes.DWORD(cb)), 4)
            if not setupapi.SetupDiGetDeviceInterfaceDetailW(dev_info, ctypes.byref(iface), buf, req.value, ctypes.byref(req), None):
                continue
            path = ctypes.wstring_at(ctypes.addressof(buf) + 4)

            h = kernel32.CreateFileW(path, 0, FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING, 0, None)
            if h == INVALID_HANDLE_VALUE:
                continue
            try:
                attrs = HIDD_ATTRIBUTES()
                attrs.Size = ctypes.sizeof(HIDD_ATTRIBUTES)
                if not hid.HidD_GetAttributes(h, ctypes.byref(attrs)):
                    continue
                if attrs.VendorID != VENDOR_ID:
                    continue

                pbuf = ctypes.create_unicode_buffer(256)
                hid.HidD_GetProductString(h, pbuf, ctypes.sizeof(pbuf))
                name = pbuf.value.strip()

                is_saga = (attrs.ProductID in SAGA_PRO_PIDS) or ("saga pro" in name.lower())
                if not is_saga:
                    continue

                ppd = ctypes.c_void_p()
                if hid.HidD_GetPreparsedData(h, ctypes.byref(ppd)):
                    try:
                        caps = HIDP_CAPS()
                        if hid.HidP_GetCaps(ppd, ctypes.byref(caps)) == HIDP_STATUS_SUCCESS:
                            if caps.UsagePage >= 0xFF00 and caps.InputReportByteLength >= REPORT_SIZE and caps.OutputReportByteLength >= REPORT_SIZE:
                                candidates.append(
                                    DetectedDevice(
                                        path=path,
                                        vid=attrs.VendorID,
                                        pid=attrs.ProductID,
                                        product_name=name or "HyperX Pulsefire Saga Pro",
                                        usage_page=caps.UsagePage,
                                        in_len=caps.InputReportByteLength,
                                        out_len=caps.OutputReportByteLength,
                                    )
                                )
                    finally:
                        hid.HidD_FreePreparsedData(ppd)
            finally:
                kernel32.CloseHandle(h)
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(dev_info)

    if not candidates:
        return None
    # Prefer wired if both wired and wireless dongle are connected simultaneously
    candidates.sort(key=lambda d: (0 if d.is_wired else 1, d.pid))
    return candidates[0]


class SagaProDevice:
    """Thread-safe HID client for HyperX Pulsefire Saga Pro."""

    MIN_SEND_INTERVAL = 0.015

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._handle: Optional[int] = None
        self._info: Optional[DetectedDevice] = None
        self._last_send: float = 0.0

    @property
    def device_info(self) -> Optional[DetectedDevice]:
        return self._info

    def close(self) -> None:
        with self._lock:
            if self._handle is not None and self._handle != INVALID_HANDLE_VALUE:
                kernel32.CloseHandle(self._handle)
            self._handle = None
            self._info = None

    def ensure_connected(self) -> DetectedDevice:
        with self._lock:
            detected = find_saga_pro()
            if detected is None:
                self.close()
                raise DeviceNotFoundError("HyperX Pulsefire Saga Pro not detected")

            if self._handle is not None and self._info is not None and self._info.path == detected.path:
                return self._info

            self.close()
            h = kernel32.CreateFileW(
                detected.path,
                GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                FILE_FLAG_OVERLAPPED,
                None,
            )
            if h == INVALID_HANDLE_VALUE:
                err = ctypes.get_last_error()
                raise HidError(f"Could not open HID interface (Win32 error {err})")

            hid.HidD_FlushQueue(h)
            self._handle = h
            self._info = detected
            return detected

    def _write(self, packet: bytes) -> None:
        now = time.monotonic()
        wait = self._last_send + self.MIN_SEND_INTERVAL - now
        if wait > 0:
            time.sleep(wait)

        buf = ctypes.create_string_buffer(packet, len(packet))
        ov = OVERLAPPED()
        ov.hEvent = kernel32.CreateEventW(None, True, False, None)
        try:
            written = wintypes.DWORD(0)
            ok = kernel32.WriteFile(self._handle, buf, len(packet), ctypes.byref(written), ctypes.byref(ov))
            if not ok:
                err = ctypes.get_last_error()
                if err != ERROR_IO_PENDING:
                    self.close()
                    raise HidError(f"HID write failed (Win32 error {err})")
                if kernel32.WaitForSingleObject(ov.hEvent, 500) != WAIT_OBJECT_0:
                    kernel32.CancelIoEx(self._handle, ctypes.byref(ov))
                    raise HidError("HID write timed out")
                if not kernel32.GetOverlappedResult(self._handle, ctypes.byref(ov), ctypes.byref(written), False):
                    err = ctypes.get_last_error()
                    self.close()
                    raise HidError(f"HID write overlapped error ({err})")
            self._last_send = time.monotonic()
        finally:
            kernel32.CloseHandle(ov.hEvent)

    def _read(self, timeout_ms: int = 300) -> Optional[bytes]:
        size = self._info.in_len if self._info else REPORT_SIZE
        buf = ctypes.create_string_buffer(size)
        ov = OVERLAPPED()
        ov.hEvent = kernel32.CreateEventW(None, True, False, None)
        try:
            read_bytes = wintypes.DWORD(0)
            ok = kernel32.ReadFile(self._handle, buf, size, ctypes.byref(read_bytes), ctypes.byref(ov))
            if not ok:
                err = ctypes.get_last_error()
                if err != ERROR_IO_PENDING:
                    self.close()
                    raise HidError(f"HID read failed (Win32 error {err})")
                if kernel32.WaitForSingleObject(ov.hEvent, timeout_ms) != WAIT_OBJECT_0:
                    kernel32.CancelIoEx(self._handle, ctypes.byref(ov))
                    return None
                if not kernel32.GetOverlappedResult(self._handle, ctypes.byref(ov), ctypes.byref(read_bytes), False):
                    err = ctypes.get_last_error()
                    if err != 995:  # ERROR_OPERATION_ABORTED
                        self.close()
                    return None
            return bytes(buf.raw[: read_bytes.value])
        finally:
            kernel32.CloseHandle(ov.hEvent)

    def _query(self, cmd: Tuple[int, int], payload: bytes = b"", timeout_s: float = 0.6) -> bytes:
        with self._lock:
            self.ensure_connected()
            hid.HidD_FlushQueue(self._handle)
            self._write(build_packet(cmd, payload))
            deadline = time.monotonic() + timeout_s
            while True:
                left_ms = int((deadline - time.monotonic()) * 1000)
                if left_ms <= 0:
                    break
                rep = self._read(min(left_ms, 250))
                if rep is None:
                    continue
                if is_reply_for(rep, cmd):
                    return rep
            raise NoReplyError(f"No reply for command {cmd[0]:02X} {cmd[1]:02X}")

    def _execute(self, cmd: Tuple[int, int], packet: bytes, timeout_s: float = 0.6) -> None:
        with self._lock:
            self.ensure_connected()
            hid.HidD_FlushQueue(self._handle)
            self._write(packet)
            deadline = time.monotonic() + timeout_s
            while True:
                left_ms = int((deadline - time.monotonic()) * 1000)
                if left_ms <= 0:
                    break
                rep = self._read(min(left_ms, 250))
                if rep is None:
                    continue
                if is_ack_for(rep, cmd):
                    status = rep[ACK_STATUS_OFFSET]
                    if status != 0:
                        raise HidError(f"Mouse rejected command {cmd[0]:02X} {cmd[1]:02X} (status 0x{status:02X})")
                    return
            raise NoReplyError(f"No ACK for command {cmd[0]:02X} {cmd[1]:02X}")

    def is_awake(self) -> bool:
        """Returns True if wired or wireless mouse is awake, False if wireless mouse is asleep."""
        with self._lock:
            info = self.ensure_connected()
            if info.is_wired:
                return True
            try:
                rep = self._query(Command.CONNECTION_READ, timeout_s=0.35)
                return parse_connection(rep)
            except NoReplyError:
                return True

    def read_battery(self) -> BatteryInfo:
        """Read current battery percentage, charging state, voltage, and temperature."""
        with self._lock:
            last_err: Optional[Exception] = None
            for _ in range(2):
                try:
                    rep = self._query(Command.BATTERY_READ, timeout_s=0.55)
                    return parse_battery(rep)
                except NoReplyError as exc:
                    last_err = exc
                    time.sleep(0.05)
            assert last_err is not None
            raise last_err

    def read_dpi_table(self, slot: int = LIVE_SLOT) -> DpiTable:
        """Read DPI stages and polling rate from live slot (0) or onboard slot (1)."""
        with self._lock:
            rep = self._query(Command.DPI_TABLE_READ, bytes([slot]), timeout_s=0.6)
            return parse_dpi_table(rep)

    def write_dpi_table(self, table: DpiTable, save_to_onboard: bool = True) -> DpiTable:
        """Write DPI stages and polling rate to live slot (0) and optionally onboard memory (1), then verify."""
        with self._lock:
            self._execute(Command.DPI_TABLE_WRITE, encode_dpi_table(table, LIVE_SLOT))
            if save_to_onboard:
                time.sleep(0.03)
                self._execute(Command.DPI_TABLE_WRITE, encode_dpi_table(table, SAVED_SLOT))
            time.sleep(0.04)
            return self.read_dpi_table(LIVE_SLOT)
