"""The HID layer without a mouse: the link watcher's thread is driven through a Windows named
pipe standing in for the dongle, and the handles are checked to be shared, so other programs
(NGENUITY, games) can keep using the mouse while this app runs."""

import ctypes
import os
import sys
import threading
import time
import unittest
from ctypes import wintypes
from unittest import mock

from saga_pro.device import hid_win32 as H
from saga_pro.device.protocol import REPORT_SIZE

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                 wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
k32.CreateNamedPipeW.restype = ctypes.c_void_p
k32.WriteFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                          ctypes.c_void_p]
k32.WriteFile.restype = wintypes.BOOL
k32.CloseHandle.argtypes = [ctypes.c_void_p]
k32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.OpenThread.restype = ctypes.c_void_p
k32.GetThreadTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(ctypes.c_ulonglong)] * 4
k32.GetThreadTimes.restype = wintypes.BOOL

PIPE_ACCESS_OUTBOUND = 0x00000002
PIPE_TYPE_MESSAGE = 0x00000004
THREAD_QUERY_LIMITED_INFORMATION = 0x0800


def thread_cpu_seconds(thread: threading.Thread) -> float:
    """CPU time (kernel + user) a thread has used so far."""
    h = k32.OpenThread(THREAD_QUERY_LIMITED_INFORMATION, False, thread.native_id)
    if not h:
        raise OSError(ctypes.get_last_error())
    try:
        t = [ctypes.c_ulonglong() for _ in range(4)]
        if not k32.GetThreadTimes(h, *[ctypes.byref(x) for x in t]):
            raise OSError(ctypes.get_last_error())
        return (t[2].value + t[3].value) / 1e7
    finally:
        k32.CloseHandle(h)


class FakeDongle:
    """Server end of a named pipe: what it sends arrives like input reports."""

    def __init__(self) -> None:
        self.path = rf"\\.\pipe\saga-pro-test-{os.getpid()}-{id(self)}"
        self.h = k32.CreateNamedPipeW(self.path, PIPE_ACCESS_OUTBOUND, PIPE_TYPE_MESSAGE, 1, 4096, 4096, 0, None)
        if not self.h or self.h == H.INVALID_HANDLE_VALUE:
            raise OSError(ctypes.get_last_error())

    def send(self, hex_bytes: str) -> None:
        data = bytes.fromhex(hex_bytes).ljust(REPORT_SIZE, b"\x00")
        n = wintypes.DWORD(0)
        self.assert_ok(k32.WriteFile(self.h, data, len(data), ctypes.byref(n), None))

    @staticmethod
    def assert_ok(ok) -> None:
        if not ok:
            raise OSError(ctypes.get_last_error())

    def unplug(self) -> None:
        if self.h:
            k32.CloseHandle(self.h)
            self.h = None


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class LinkWatcherTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.got = threading.Event()

        def on_link(up):
            self.events.append(("link", up))
            self.got.set()

        def on_dpi(stage, dpi):
            self.events.append(("dpi", stage, dpi))
            self.got.set()

        self.watcher = H.LinkWatcher(on_link, on_dpi)
        self.addCleanup(self.watcher.stop)
        self.dongle = FakeDongle()
        self.addCleanup(self.dongle.unplug)

    def wait_for(self, n: int, timeout: float = 2.0) -> None:
        end = time.monotonic() + timeout
        while len(self.events) < n and time.monotonic() < end:
            self.got.wait(0.05)
            self.got.clear()
        self.assertGreaterEqual(len(self.events), n, self.events)

    def test_reports_reach_the_callbacks(self):
        self.assertTrue(self.watcher.watch(self.dongle.path))
        self.assertTrue(self.watcher.active)
        self.dongle.send("fb 01 01 00 01")       # button press: ignored
        self.dongle.send("fb 0a 00")             # link lost
        self.dongle.send("51 02 64")             # some reply: ignored
        self.dongle.send("fb 0a 01")             # link back
        self.dongle.send("fb 08 02 3f 00")       # DPI button: stage 3, 3200 DPI
        self.dongle.send("fb 08 04 07 02")       # stage 5, 26000 DPI (code 0x0207)
        self.wait_for(4)
        self.assertEqual(self.events, [("link", False), ("link", True), ("dpi", 2, 3200), ("dpi", 4, 26000)])

    def test_waiting_costs_no_cpu_and_stop_is_quick(self):
        self.assertTrue(self.watcher.watch(self.dongle.path))
        thread = self.watcher._thread
        time.sleep(0.1)
        before = thread_cpu_seconds(thread)
        time.sleep(1.0)
        used = thread_cpu_seconds(thread) - before
        self.assertLess(used, 0.005, f"the watcher used {used * 1000:.1f} ms of CPU while waiting")
        t0 = time.monotonic()
        self.watcher.stop()
        self.assertLess(time.monotonic() - t0, 0.5)
        self.assertFalse(thread.is_alive())
        self.assertFalse(self.watcher.active)

    def test_a_vanished_device_ends_the_thread_and_watch_reopens(self):
        self.assertTrue(self.watcher.watch(self.dongle.path))
        thread = self.watcher._thread
        self.dongle.unplug()
        thread.join(1.0)
        self.assertFalse(thread.is_alive())
        self.assertFalse(self.watcher.active)
        self.assertFalse(self.watcher.watch(self.dongle.path))      # gone: cannot reopen
        again = FakeDongle()
        self.addCleanup(again.unplug)
        self.assertTrue(self.watcher.watch(again.path))             # a new device path

    def test_same_path_is_free_and_none_stops(self):
        self.assertTrue(self.watcher.watch(self.dongle.path))
        thread = self.watcher._thread
        self.assertTrue(self.watcher.watch(self.dongle.path))
        self.assertIs(self.watcher._thread, thread)
        self.assertFalse(self.watcher.watch(None))
        self.assertFalse(thread.is_alive())

    def test_unopenable_path(self):
        self.assertFalse(self.watcher.watch(r"\\.\pipe\no-such-pipe-for-saga-tests"))
        self.assertFalse(self.watcher.active)

    def test_a_failing_callback_does_not_end_the_watcher(self):
        boom = H.LinkWatcher(lambda up: 1 / 0)
        self.addCleanup(boom.stop)
        self.assertTrue(boom.watch(self.dongle.path))
        self.dongle.send("fb 0a 00")
        time.sleep(0.2)
        self.assertTrue(boom.active)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WriteRetryTests(unittest.TestCase):
    """A write the mouse did not answer (busy saving, or the 2.4 GHz link re-syncing) is sent again."""

    def run_write(self, replies):
        """How many times the command was sent, and the error it ended with (or None)."""
        dev = H.SagaProDevice()
        with mock.patch.object(dev, "_execute", side_effect=replies) as execute,                 mock.patch.object(H.time, "sleep"):
            try:
                dev._execute_retrying((0x32, 0x01), b"table")
                error = None
            except H.HidError as exc:
                error = exc
        return execute.call_count, error

    def test_a_missed_ack_is_sent_again(self):
        self.assertEqual(self.run_write([H.NoReplyError("no ACK"), None]), (2, None))

    def test_gives_up_after_three_tries(self):
        calls, error = self.run_write([H.NoReplyError("no ACK")] * 3)
        self.assertEqual(calls, 3)
        self.assertIsInstance(error, H.NoReplyError)

    def test_a_rejected_command_is_not_sent_again(self):
        calls, error = self.run_write([H.HidError("rejected"), None])
        self.assertEqual(calls, 1)
        self.assertNotIsInstance(error, H.NoReplyError)


class SharedHandleTests(unittest.TestCase):
    """Both handles let other programs open the mouse too (no exclusive access)."""

    def capture_create(self):
        calls = []

        def fake(path, access, share, sa, disposition, flags, template):
            calls.append((path, access, share, flags))
            return H.INVALID_HANDLE_VALUE
        return calls, fake

    def test_watcher_opens_read_only_and_shared(self):
        calls, fake = self.capture_create()
        with mock.patch.object(H.kernel32, "CreateFileW", fake):
            self.assertFalse(H.LinkWatcher(lambda up: None).watch("x"))
        (_, access, share, flags), = calls
        self.assertEqual(access, H.GENERIC_READ)
        self.assertEqual(share, H.FILE_SHARE_READ | H.FILE_SHARE_WRITE)
        self.assertTrue(flags & H.FILE_FLAG_OVERLAPPED)

    def test_device_handle_is_shared(self):
        calls, fake = self.capture_create()
        info = H.DetectedDevice("x", 0x03F0, 0x06BF, "Pulsefire Saga Pro", 0xFF13, 64, 64)
        with mock.patch.object(H, "find_saga_pro", lambda: info), mock.patch.object(H.kernel32, "CreateFileW", fake):
            with self.assertRaises(H.HidError):
                H.SagaProDevice().ensure_connected()
        (_, _access, share, _flags), = calls
        self.assertEqual(share, H.FILE_SHARE_READ | H.FILE_SHARE_WRITE)


if __name__ == "__main__":
    unittest.main()
