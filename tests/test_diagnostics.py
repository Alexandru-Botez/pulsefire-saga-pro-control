"""The diagnostics log (in a temporary folder, never the real %APPDATA%)."""

import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

from saga_pro import diagnostics as D


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name
        self.path = os.path.join(self.folder, "logs", D.LOG_NAME)
        self.addCleanup(D.stop)

    def text(self):
        with open(self.path, encoding="utf-8") as f:
            return f.read()

    def test_nothing_is_written_before_start(self):
        D.stop()
        D.log("hello")
        self.assertIsNone(D.log_path())
        self.assertFalse(os.path.exists(self.path))

    def test_entries_have_time_thread_and_indented_details(self):
        self.assertEqual(D.start(self.path), self.path)
        D.log("first line\nsecond line")
        t = threading.Thread(target=D.log, args=("from a worker",), name="worker-7")
        t.start()
        t.join()
        lines = self.text().splitlines()
        self.assertRegex(lines[0], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} \[MainThread\] first line$")
        self.assertEqual(lines[1], "    second line")
        self.assertIn("[worker-7] from a worker", lines[2])

    def test_full_log_is_kept_as_old(self):
        D.start(self.path)
        with mock.patch.object(D, "MAX_BYTES", 200):
            for i in range(20):
                D.log(f"entry {i:02d} " + "x" * 20)
        old = D.old_path(self.path)
        self.assertTrue(os.path.exists(old))
        self.assertLess(os.path.getsize(self.path), 400)
        self.assertIn("entry 19", self.text())

    def test_writing_never_raises(self):
        blocker = os.path.join(self.folder, "file")
        open(blocker, "w").close()
        D.start(os.path.join(blocker, "diagnostics.log"))        # its folder is a file
        D.log("lost, quietly")
        D.log_exception("also lost")

    def test_exceptions_come_with_their_traceback(self):
        D.start(self.path)
        try:
            {}["missing"]
        except KeyError:
            D.log_exception("Looking something up failed")
        text = self.text()
        self.assertIn("Looking something up failed", text)
        self.assertIn("    Traceback (most recent call last):", text)
        self.assertIn("KeyError: 'missing'", text)

    def test_repeated_states_fill_one_line(self):
        D.start(self.path)
        mouse = D.Changes("Mouse")
        for _ in range(5):
            mouse.note("asleep")
        mouse.note("answering")
        lines = self.text().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].endswith("Mouse: asleep"))
        self.assertTrue(lines[1].endswith("Mouse: answering  (previous state seen 5 times)"))

    def test_crashed_background_threads_are_logged(self):
        D.start(self.path)
        saved = sys.excepthook, threading.excepthook
        self.addCleanup(lambda: (setattr(sys, "excepthook", saved[0]), setattr(threading, "excepthook", saved[1])))
        with mock.patch.object(threading, "excepthook", lambda args: None):
            D.install_hooks()                           # chains to the silent hook above
            t = threading.Thread(target=lambda: 1 / 0, name="doomed")
            t.start()
            t.join()
        text = self.text()
        self.assertIn("Background thread doomed crashed", text)
        self.assertIn("ZeroDivisionError", text)

    def test_thread_stacks_show_every_thread(self):
        stacks = D.thread_stacks()
        self.assertIn("Thread MainThread:", stacks)
        self.assertIn("test_thread_stacks_show_every_thread", stacks)

    def test_system_summary(self):
        text = D.system_summary("9.9.9")
        self.assertIn("Pulsefire Saga Pro Control 9.9.9", text)
        self.assertIn("Python", text)

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_tray_icon_errors_are_logged(self):
        from saga_pro.ui import tray_icon as T
        D.start(self.path)

        def broken_menu():
            raise RuntimeError("menu went wrong")

        tray = T.WindowsTrayIcon(on_open=lambda: None, on_refresh=lambda: None, on_select_dpi=lambda i: None,
                                 on_select_polling=lambda r: None, on_toggle_startup=lambda: None,
                                 on_exit=lambda: None, get_menu_spec=broken_menu)
        self.assertEqual(tray._wndproc(0, T.WM_TRAY, 0, T.WM_RBUTTONUP), 0)     # right-click: no crash
        text = self.text()
        self.assertIn("Tray icon: handling message 0x0414 failed", text)
        self.assertIn("RuntimeError: menu went wrong", text)


if __name__ == "__main__":
    unittest.main()
