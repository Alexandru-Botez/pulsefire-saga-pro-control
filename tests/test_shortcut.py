"""The shortcut with the app icon, and Start with Windows pointing at the launcher."""

import ctypes
import os
import sys
import tempfile
import unittest
from unittest import mock

from saga_pro import app as A
from saga_pro import shortcut as S

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class ShortcutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name
        self.path = os.path.join(self.folder, S.SHORTCUT_NAME)

    def read(self):
        ctypes.windll.ole32.CoInitialize(None)
        try:
            return S.read_shortcut(self.path)
        finally:
            ctypes.windll.ole32.CoUninitialize()

    def test_created_with_the_app_icon_then_left_alone(self):
        written = S.ensure_shortcuts(A.LAUNCHER, A.APP_ICON_FILE, A.APP_USER_MODEL_ID, folders=[self.folder])
        self.assertEqual(written, [self.path])
        target, args, workdir, icon = self.read()
        self.assertEqual(os.path.basename(target).lower(), "pythonw.exe")
        self.assertEqual(args, f'"{A.LAUNCHER}"')
        self.assertEqual(os.path.normcase(workdir), os.path.normcase(ROOT))
        self.assertEqual(os.path.normcase(icon), os.path.normcase(os.path.join(ROOT, "assets", "app.ico")))
        self.assertTrue(os.path.exists(icon))
        stamp = os.stat(self.path).st_mtime_ns
        self.assertEqual(S.ensure_shortcuts(A.LAUNCHER, A.APP_ICON_FILE, folders=[self.folder]), [])
        self.assertEqual(os.stat(self.path).st_mtime_ns, stamp)            # already right: not rewritten

    def test_fixed_after_the_folder_moved(self):
        S.ensure_shortcuts(os.path.join(self.folder, "old", "PulsefireSagaPro.pyw"), A.APP_ICON_FILE,
                           folders=[self.folder])
        self.assertEqual(S.ensure_shortcuts(A.LAUNCHER, A.APP_ICON_FILE, folders=[self.folder]), [self.path])
        self.assertEqual(self.read()[1], f'"{A.LAUNCHER}"')

    def test_problems_are_ignored(self):
        missing = os.path.join(self.folder, "no", "such", "folder")
        self.assertEqual(S.ensure_shortcuts(A.LAUNCHER, A.APP_ICON_FILE, folders=[missing, None]), [])

    def test_start_menu_follows_appdata(self):
        programs = os.path.join(self.folder, "Microsoft", "Windows", "Start Menu", "Programs")
        with mock.patch.dict(os.environ, {"APPDATA": self.folder}):
            self.assertIsNone(S.start_menu_folder())                       # not there: nothing made
            os.makedirs(programs)
            self.assertEqual(S.start_menu_folder(), programs)


class StartupCommandTests(unittest.TestCase):
    def setUp(self):
        # main() starts the diagnostics log and its crash hooks: keep both out of the tests
        for patcher in (mock.patch.object(A.diagnostics, "start"),
                        mock.patch.object(A.diagnostics, "install_hooks")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_start_with_windows_runs_the_launcher(self):
        cmd = A.startup_command()
        self.assertIn(f'"{A.LAUNCHER}"', cmd)
        self.assertTrue(cmd.endswith("--minimized"))
        self.assertTrue(os.path.exists(A.LAUNCHER))

    def test_old_entry_is_updated_on_launch(self):
        old = r'"C:\Python\pythonw.exe" "C:\App\app.py" --minimized'          # versions up to 1.1.0
        calls = []
        with mock.patch.object(A, "registered_startup_command", lambda: old), \
                mock.patch.object(A, "set_startup_enabled", lambda on: calls.append(on)), \
                mock.patch.object(A, "ensure_shortcuts", lambda *a: None), \
                mock.patch.object(A, "SagaProApp", side_effect=SystemExit), \
                mock.patch.object(sys, "argv", ["PulsefireSagaPro.pyw"]), \
                mock.patch.object(A.ctypes, "get_last_error", lambda: 0):   # even if the app is running
            with self.assertRaises(SystemExit):
                A.main()
        self.assertEqual(calls, [True])

    def test_main_starts_the_diagnostics_log(self):
        with mock.patch.object(A, "registered_startup_command", A.startup_command), \
                mock.patch.object(A, "ensure_shortcuts", lambda *a: None), \
                mock.patch.object(A, "SagaProApp", side_effect=SystemExit), \
                mock.patch.object(sys, "argv", ["PulsefireSagaPro.pyw"]), \
                mock.patch.object(A.ctypes, "get_last_error", lambda: 0):
            with self.assertRaises(SystemExit):
                A.main()
        A.diagnostics.start.assert_called_once_with()
        A.diagnostics.install_hooks.assert_called_once_with()

    def test_current_entry_is_left_alone(self):
        calls = []
        with mock.patch.object(A, "registered_startup_command", A.startup_command), \
                mock.patch.object(A, "set_startup_enabled", lambda on: calls.append(on)), \
                mock.patch.object(A, "ensure_shortcuts", lambda *a: None), \
                mock.patch.object(A, "SagaProApp", side_effect=SystemExit), \
                mock.patch.object(sys, "argv", ["PulsefireSagaPro.pyw"]), \
                mock.patch.object(A.ctypes, "get_last_error", lambda: 0):   # even if the app is running
            with self.assertRaises(SystemExit):
                A.main()
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
