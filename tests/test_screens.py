"""Tooltips, menus, the color picker, the DPI indicator, the tray panel and the window open on
the monitor they belong to."""

import tkinter as tk
import unittest
from unittest import mock

from saga_pro.ui import screens
from saga_pro.ui.widgets import ContextMenu, Tooltip, Ui

LEFT = (-1920, 0, 0, 1040)                 # a second monitor left of the main one


class FitTests(unittest.TestCase):
    def test_kept_inside_the_area(self):
        self.assertEqual(screens.fit(-50, 1000, 200, 100, LEFT), (-200, 940))
        self.assertEqual(screens.fit(-3000, -10, 200, 100, LEFT, margin=8), (-1912, 8))
        self.assertEqual(screens.fit(-900, 400, 200, 100, LEFT), (-900, 400))   # already inside

    def test_falls_back_to_the_main_screen(self):
        with mock.patch.object(screens, "pointer", lambda: None):
            root = tk.Tk()
            self.addCleanup(root.destroy)
            self.assertEqual(screens.work_area_at_pointer(root),
                             (0, 0, root.winfo_screenwidth(), root.winfo_screenheight()))


class OnTheirMonitorTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.ui = Ui(self.root)

    def test_menu_opens_on_the_monitor_on_the_left(self):
        from saga_pro.ui import icons
        menu = ContextMenu(self.root, self.ui, "Stage 1", [(icons.check_glyph, "Copy", "Ctrl+C", lambda: None, False)])
        with mock.patch("saga_pro.ui.widgets.work_area", lambda x, y, fallback: LEFT):
            menu.open(-300, 1030)                     # near the bottom right corner of that monitor
        self.root.update_idletasks()
        x, y = menu.top.winfo_x(), menu.top.winfo_y()
        self.assertLess(x, 0)                         # not pushed onto the main monitor
        self.assertLessEqual(x + menu.top.winfo_reqwidth(), 0)
        self.assertLessEqual(y + menu.top.winfo_reqheight(), 1040)
        menu.close()

    def test_tooltip_uses_its_widgets_monitor(self):
        self.root.deiconify()
        btn = tk.Label(self.root, text="x")
        btn.pack()
        self.root.update()
        tip = Tooltip(btn, self.ui, lambda: "A hint")
        seen = []
        with mock.patch("saga_pro.ui.widgets.work_area", lambda x, y, fallback: (seen.append((x, y)), LEFT)[1]):
            tip.show()
        self.assertEqual(len(seen), 1)
        self.assertIsNotNone(tip._tip)
        self.root.update_idletasks()
        x = int(tip._tip.wm_geometry().replace("-", "+-").split("+")[-2] or 0)
        self.assertLess(x, 0, tip._tip.wm_geometry())
        tip.hide()


if __name__ == "__main__":
    unittest.main()
