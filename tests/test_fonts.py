import os
import sys
import tkinter as tk
import tkinter.font as tkfont
import unittest
from unittest import mock

from saga_pro.ui import fonts
from saga_pro.ui.widgets import Ui
from tests.test_ui import HAVE_TK

FILES = ["Inter-Bold.ttf", "Inter-Regular.ttf", "Inter-SemiBold.ttf", "InterDisplay-Light.ttf",
         "InterDisplay-SemiBold.ttf", "JetBrainsMono-Bold.ttf", "JetBrainsMono-Regular.ttf"]


class FontFileTests(unittest.TestCase):
    def test_the_fonts_ship_with_their_licenses(self):
        names = set(os.listdir(fonts.FONTS_DIR))
        self.assertTrue(set(FILES) <= names, names)
        for lic in ("Inter-OFL.txt", "JetBrainsMono-OFL.txt"):
            with open(os.path.join(fonts.FONTS_DIR, lic), encoding="utf-8") as f:
                self.assertIn("SIL Open Font License", f.read())


@unittest.skipUnless(HAVE_TK and sys.platform == "win32", "Tk on Windows only")
class FontTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def test_inter_and_jetbrains_mono_are_used(self):
        self.assertEqual(sorted(fonts.load()), FILES)
        self.assertIs(fonts.load(), fonts.load())                      # loaded once
        ui = Ui(self.root)
        self.assertEqual((ui.family, ui.mono), ("Inter", "JetBrains Mono"))
        self.assertEqual(ui.fonts["big"][0], "Inter Display Light")
        self.assertEqual(ui.fonts["hero"][0], "Inter Display SemiBold")
        self.assertEqual(ui.fonts["button"][0], "Inter SemiBold")
        self.assertEqual(tkfont.Font(self.root, font=ui.fonts["label"]).actual("family"), "Inter")

    def test_segoe_ui_and_consolas_if_they_cannot_be_loaded(self):
        real = tkfont.families(self.root)
        without = [f for f in real if not f.startswith(("Inter", "JetBrains"))]
        with mock.patch.object(tkfont, "families", return_value=without):
            ui = Ui(self.root)
        self.assertTrue(ui.family.startswith("Segoe UI"), ui.family)
        self.assertEqual(ui.mono, "Consolas")
        self.assertFalse(ui.fonts["big"][0].startswith("Inter"))       # no Inter weights with Segoe


if __name__ == "__main__":
    unittest.main()
