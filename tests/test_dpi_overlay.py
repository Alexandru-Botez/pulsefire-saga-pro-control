"""On-screen DPI indicator: the window itself (kept off-screen here) and its tray menu item."""

import ctypes
import os
import sys
import tempfile
import time
import tkinter as tk
import unittest
from unittest import mock

from saga_pro import settings as S

STAGES = [(0, (255, 0, 0)), (1, (0, 0, 255)), (2, (255, 255, 0))]


def pump(root, seconds, until=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        root.update()
        if until is not None and until():
            return True
        time.sleep(0.005)
    return until() if until else True


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class OverlayTests(unittest.TestCase):
    def setUp(self):
        from saga_pro.ui import dpi_overlay as O
        from saga_pro.ui.widgets import Ui
        self.O = O
        patcher = mock.patch.object(O, "work_area_at_pointer", lambda root: (-30000, -30000, -29000, -29000))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.overlay = O.DpiOverlay(self.root, Ui(self.root))
        self.addCleanup(self.overlay.destroy)

    def test_never_takes_the_focus_and_lets_clicks_through(self):
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        before = user32.GetForegroundWindow()
        self.overlay.show(1, 800, (0, 0, 255), STAGES)
        pump(self.root, 0.2)
        self.assertEqual(user32.GetForegroundWindow(), before)
        ex = user32.GetWindowLongPtrW(self.overlay._hwnd, -20)
        for flag in (self.O.WS_EX_NOACTIVATE, self.O.WS_EX_TRANSPARENT, self.O.WS_EX_TOOLWINDOW):
            self.assertTrue(ex & flag, hex(flag))

    def test_five_digits_and_five_stages_fit_and_a_dark_color_shows(self):
        from saga_pro.ui import theme
        from saga_pro.ui.gfx import contrast
        five = [(k, (0, 0, 255)) for k in range(5)]
        self.overlay.show(4, 26000, (0, 0, 255), five)
        px = self.overlay.ui.px
        self.assertLessEqual(self.overlay.text_right, px(self.O.WIDTH) - px(14))   # "26,000 DPI" inside
        self.assertLess(self.overlay.stage_right + px(8), self.overlay.pips_left)  # "Stage 5" clear of the pips
        self.assertGreaterEqual(contrast(self.overlay.active_pip, theme.SURFACE), 3.0)   # pure blue lifted
        self.overlay.show(0, 800, (255, 0, 0), STAGES)
        self.assertEqual(self.overlay.active_pip, "#FF0000")          # a bright one as it is

    def test_fades_out_by_itself(self):
        self.overlay.show(1, 800, (0, 0, 255), STAGES)
        self.assertTrue(self.overlay.visible)
        self.assertEqual(self.overlay.shown, (1, 800))
        self.assertTrue(pump(self.root, 1.0, until=lambda: self.overlay._phase == "hold"))
        self.assertAlmostEqual(float(self.overlay.top.attributes("-alpha")), self.O.MAX_ALPHA, places=2)
        self.assertTrue(pump(self.root, 3.0, until=lambda: not self.overlay.visible))
        self.assertFalse(ctypes.windll.user32.IsWindowVisible(self.overlay._hwnd))

    def test_no_fades_with_animation_effects_off(self):
        from saga_pro.ui import motion
        motion.set_animations(False)
        self.addCleanup(motion.set_animations, None)
        self.overlay.show(1, 800, (0, 0, 255), STAGES)
        self.overlay._tick()                                          # the first frame: fully shown
        self.assertAlmostEqual(float(self.overlay.top.attributes("-alpha")), self.O.MAX_ALPHA, places=2)
        self.overlay._hold_until = 0
        self.overlay._tick()                                          # hold over...
        self.overlay._tick()                                          # ...and gone at once
        self.assertFalse(self.overlay.visible)

    def test_a_new_change_restarts_the_time_on_screen(self):
        self.overlay.show(0, 400, (255, 0, 0), STAGES)
        pump(self.root, 1.0)
        self.overlay.show(1, 800, (0, 0, 255), STAGES)
        pump(self.root, 0.9)                     # 1.9 s after the first: would be gone by now
        self.assertTrue(self.overlay.visible)
        self.assertEqual(self.overlay.shown, (1, 800))

    def test_corrected_only_while_shown(self):
        self.overlay.update_if_shown(2, 1600, (255, 255, 0), STAGES)
        self.assertIsNone(self.overlay.shown)                         # hidden: nothing to correct
        self.overlay.show(1, 800, (0, 0, 255), STAGES)
        self.overlay.update_if_shown(2, 1600, (255, 255, 0), STAGES)
        self.assertEqual(self.overlay.shown, (2, 1600))
        texts = [self.overlay.canvas.itemcget(i, "text") for i in self.overlay.canvas.find_all()
                 if self.overlay.canvas.type(i) == "text"]
        self.assertEqual(texts, ["1,600", "DPI", "Stage 3"])


class OverlaySettingTests(unittest.TestCase):
    def test_on_by_default_and_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "settings.json")
            s = S.Settings(path)
            self.assertTrue(s.get("dpi_overlay"))
            s.set("dpi_overlay", False)
            self.assertFalse(S.Settings(path).get("dpi_overlay"))


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class TrayItemTests(unittest.TestCase):
    def test_show_on_screen_in_the_dpi_submenu(self):
        from saga_pro.ui import tray_icon as T
        toggled = []
        tray = T.WindowsTrayIcon(on_open=lambda: None, on_refresh=lambda: None, on_select_dpi=lambda i: None,
                                 on_select_polling=lambda r: None, on_toggle_startup=lambda: None,
                                 on_exit=lambda: None,
                                 get_menu_spec=lambda: T.TrayMenuSpec("", [(0, "Stage 1", True)], [], False,
                                                                      dpi_overlay=True),
                                 on_toggle_dpi_overlay=lambda: toggled.append(True))
        tray._hwnd = 1
        appended = []
        with mock.patch.object(T.user32, "TrackPopupMenu", return_value=tray.ID_DPI_OVERLAY), \
                mock.patch.object(T.user32, "AppendMenuW", side_effect=lambda *a: appended.append(a) or 1), \
                mock.patch.object(T.user32, "SetForegroundWindow"), mock.patch.object(T.user32, "PostMessageW"):
            tray._show_context_menu()
        self.assertEqual(toggled, [True])
        item = next(a for a in appended if a[3] == "Show DPI on screen")
        self.assertTrue(item[1] & T.MF_CHECKED)
        self.assertEqual(item[2], tray.ID_DPI_OVERLAY)


if __name__ == "__main__":
    unittest.main()
