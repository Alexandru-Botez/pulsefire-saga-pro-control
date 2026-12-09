"""Motion helpers and the animated widgets: tweens, the ambient clock, the rolling number,
the Saved flash of a button, the context menu and the line icons."""

import time
import tkinter as tk
import unittest
from unittest import mock

from saga_pro.ui import icons, motion
from saga_pro.ui.widgets import Button, ContextMenu, RollingNumber, Segmented, Ui
from tests.test_ui import HAVE_TK, TkErrors, pump


class EasingTests(unittest.TestCase):
    def test_curves_start_at_0_and_end_at_1(self):
        for ease in (motion.ease_out_cubic, motion.ease_in_out_sine, motion.ease_out_back, motion.spring):
            self.assertAlmostEqual(ease(0.0), 0.0, places=6)
            self.assertAlmostEqual(ease(1.0), 1.0, places=6)

    def test_back_easing_overshoots_a_little(self):
        peak = max(motion.ease_out_back(i / 100) for i in range(101))
        self.assertGreater(peak, 1.0)
        self.assertLess(peak, 1.2)

    def test_loops_use_few_levels(self):
        levels = {motion.breathe(i / 50) for i in range(200)}
        self.assertLessEqual(len(levels), 12)          # few LED images, still a smooth fade


class IconTests(unittest.TestCase):
    def test_every_line_icon_draws_at_every_size_and_frame(self):
        glyphs = [icons.gauge_glyph, icons.bulb_glyph, icons.battery_line_glyph, icons.sliders_line_glyph,
                  icons.refresh_glyph, icons.signal_glyph, icons.plug_glyph, icons.screen_glyph, icons.pulse_glyph,
                  icons.bolt_glyph, icons.check_glyph, icons.chip_line_glyph, icons.target_line_glyph,
                  icons.drop_glyph, icons.copy_glyph, icons.power_glyph]
        for g in glyphs:
            for size in (14, 18, 24):
                for t in (0.0, 0.5, 1.0):
                    img = g(size, "#FFFFFF", t)
                    self.assertEqual((img.w, img.h), (size, size))
                    self.assertGreater(sum(1 for a in img.a if a > 0.5), size, g.__name__)

    def test_the_selected_page_gets_a_red_dot(self):
        plain = icons.gauge_glyph(18, "#FFFFFF")
        dotted = icons.gauge_glyph(18, "#FFFFFF", dot="#E31837")
        corner = 2 * 18 + 15                       # a pixel near the top right corner
        self.assertLess(plain.a[corner], 0.1)
        self.assertGreater(dotted.a[corner], 0.9)

    def test_refresh_turns_once_on_hover(self):
        self.assertEqual(icons.refresh_glyph.motion, "loop")
        frame = lambda t: icons.refresh_glyph(18, "#FFFFFF", t).rgba_bytes()
        self.assertEqual(frame(0.0), frame(1.0))                  # a whole turn ends where it started
        self.assertNotEqual(frame(0.0), frame(0.5))


@unittest.skipUnless(HAVE_TK, "Tk is not available")
class TweenTests(unittest.TestCase):
    def setUp(self):
        motion.set_animations(True)
        self.addCleanup(motion.set_animations, None)
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.errors = TkErrors(self.root)
        self.ui = Ui(self.root)
        self.box = tk.Frame(self.root, width=50, height=50)
        self.box.pack()
        pump(self.root, 0.1)

    def tearDown(self):
        self.assertEqual(self.errors.errors, [])

    def test_tweens_share_one_frame_clock(self):
        """Running tweens step in the same frames, and Windows' fine timer is asked for only
        while one runs (and given back once)."""
        calls = []
        with mock.patch.object(motion, "_fine_timer", calls.append):
            a, b = [], []
            ta = motion.Tween(self.box, 150, a.append)
            tb = motion.Tween(self.box, 150, b.append, done=lambda: motion.Tween(self.box, 60, b.append))
            pump(self.root, 0.5)
        self.assertFalse(ta.running or tb.running)
        self.assertEqual(calls, [True, False])
        first_b = b[:b.index(1.0) + 1]
        self.assertEqual(len(a), len(first_b))        # stepped in the same frames
        self.assertGreater(len(b), len(first_b))       # the tween started from done() ran too
        self.assertGreaterEqual(len(a), 4)

    def test_runs_to_the_end_once(self):
        steps, done = [], []
        tw = motion.Tween(self.box, 120, steps.append, done=lambda: done.append(1))
        self.assertTrue(tw.running)
        pump(self.root, 0.4)
        self.assertFalse(tw.running)
        self.assertEqual(steps[-1], 1.0)
        self.assertEqual(done, [1])
        self.assertEqual(steps, sorted(steps))
        tw.finish()
        tw.cancel()
        self.assertEqual(done, [1])
        self.assertEqual(steps.count(1.0), 1)

    def test_jumps_to_the_end_when_not_on_screen_or_turned_off(self):
        hidden = tk.Frame(self.root)                # never packed
        steps = []
        motion.Tween(hidden, 500, steps.append)
        self.assertEqual(steps, [1.0])
        motion.set_animations(False)
        steps = []
        motion.Tween(self.box, 500, steps.append)
        self.assertEqual(steps, [1.0])

    def test_ambient_clock_runs_only_while_visible(self):
        visible = {"on": False}
        seen = []
        amb = motion.Ambient(self.root, lambda: visible["on"])
        amb.add(seen.append)
        self.assertFalse(amb.running)
        pump(self.root, 0.2)
        self.assertEqual(seen, [])
        visible["on"] = True
        amb.wake()
        pump(self.root, 0.3)
        self.assertTrue(seen)
        visible["on"] = False                       # hidden without sleep(): it stops by itself
        pump(self.root, 0.2)
        self.assertFalse(amb.running)
        n = len(seen)
        pump(self.root, 0.2)
        self.assertEqual(len(seen), n)

    def test_rolling_number_shows_the_new_value(self):
        num = RollingNumber(self.root, self.ui, "800", "hero", "#FFFFFF", "#000000")
        num.pack()
        pump(self.root, 0.05)
        num.set("1,600")
        self.assertEqual(num.text, "1,600")
        self.assertTrue(num.rolling)
        num.set("3,200")                            # a new value while rolling
        pump(self.root, 0.8)
        self.assertFalse(num.rolling)
        items = sorted(num.find_all(), key=lambda i: num.coords(i)[0])
        texts = "".join(num.itemcget(i, "text") for i in items)
        self.assertEqual(texts, "3,200")
        for item in num.find_all():                 # every digit back on the line
            self.assertEqual(num.coords(item)[1], 0)
        # Digits in cells as wide as the widest digit (so they never jump), the comma as it is
        digit = max(self.ui.measure(d, "hero") for d in "0123456789")
        width = sum(digit if ch.isdigit() else self.ui.measure(ch, "hero") for ch in "3,200")
        self.assertAlmostEqual(int(num.cget("width")), width, delta=3)

    def positions(self, num):
        return [(num.itemcget(i, "text"), num.coords(i)[0]) for i in sorted(num.find_all(),
                                                                          key=lambda i: num.coords(i)[0])]

    def test_rolling_number_keeps_even_spacing(self):
        """Digits that stay (",", "00" in 3,200 -> 1,600) sit where a fresh 1,600 has them:
        no gap after a narrow digit, no digit cut off at the end."""
        num = RollingNumber(self.root, self.ui, "3,200", "hero", "#FFFFFF", "#000000")
        num.pack()
        fresh = RollingNumber(self.root, self.ui, "1,600", "hero", "#FFFFFF", "#000000")
        fresh.pack()
        pump(self.root, 0.05)
        num.set("1,600")
        pump(self.root, 0.8)
        self.assertEqual(self.positions(num), self.positions(fresh))
        self.assertEqual(int(num.cget("width")), int(fresh.cget("width")))
        xs = [x for _, x in self.positions(num)]
        self.assertAlmostEqual(xs[3] - xs[2], xs[4] - xs[3])         # digits evenly spaced

    def test_rolling_number_widens_and_narrows_gradually(self):
        """What sits next to the number slides over both ways, never jumps."""
        num = RollingNumber(self.root, self.ui, "800", "hero", "#FFFFFF", "#000000")
        num.pack(side="left")
        pump(self.root, 0.05)
        for text in ("1,600", "800"):
            start = int(num.cget("width"))
            num.set(text)
            widths = []
            pump(self.root, 0.8, until=lambda: widths.append(int(num.cget("width"))) or not num.rolling)
            end = int(num.cget("width"))
            self.assertNotEqual(start, end)
            between = [w for w in widths if min(start, end) < w < max(start, end)]
            self.assertGreaterEqual(len(between), 3, widths)

    def test_rolling_number_carries_on_when_set_again(self):
        """A new value mid-roll does not jump to the end of the last one first."""
        num = RollingNumber(self.root, self.ui, "800", "hero", "#FFFFFF", "#000000")
        num.pack()
        pump(self.root, 0.05)
        num.set("1,600")
        pump(self.root, 0.1)
        moving = [num.coords(i)[1] for i in num.find_all() if num.coords(i)[1] != 0]
        self.assertTrue(moving)                      # halfway through
        num.set("3,200")
        self.assertTrue(num.rolling)
        pump(self.root, 0.8)
        self.assertEqual("".join(t for t, _ in self.positions(num)), "3,200")
        self.assertTrue(all(num.coords(i)[1] == 0 for i in num.find_all()))

    def test_flash_shows_saved_and_comes_back(self):
        clicks = []
        btn = Button(self.root, self.ui, "Save to mouse", lambda: clicks.append(1), variant="primary", width=160,
                     height=32, icon=icons.chip_line_glyph)
        btn.pack()
        pump(self.root, 0.05)
        btn.set_enabled(False)                      # nothing left to save once saved
        btn.flash("Saved", icons.check_glyph, hold_ms=150)
        self.assertEqual(btn.flash_text, "Saved")
        self.assertEqual(btn.text, "Save to mouse")
        pump(self.root, 1.2)
        self.assertIsNone(btn.flash_text)
        self.assertEqual(btn.coords(btn._txt)[1], btn._ch / 2)
        self.assertFalse(btn.enabled)
        self.assertEqual(clicks, [])

    def test_segmented_slides_onto_the_choice(self):
        var = tk.IntVar(value=1)
        seg = Segmented(self.root, self.ui, [(1, "1"), (2, "2"), (3, "3")], var, lambda v: None, width=300)
        seg.pack()
        pump(self.root, 0.05)
        var.set(3)
        seg.refresh()
        pump(self.root, 0.6)
        self.assertAlmostEqual(seg.coords(seg._pill)[0], seg._x(2), delta=0.5)

    def test_context_menu_runs_the_chosen_row(self):
        ran = []
        items = [(icons.target_line_glyph, "Make active", "Enter", lambda: ran.append("a"), False),
                 (icons.copy_glyph, "Copy DPI", "Ctrl+C", lambda: ran.append("c"), False)]
        menu = ContextMenu(self.box, self.ui, "Stage 2 · 800 DPI", items)
        menu.open(self.box.winfo_rootx(), self.box.winfo_rooty())
        self.assertTrue(menu.is_open)
        self.assertEqual(menu.labels, ["Make active", "Copy DPI"])
        menu._select(menu.index + 1)
        menu.invoke(menu.index)
        self.assertEqual(ran, ["c"])
        self.assertFalse(menu.is_open)


if __name__ == "__main__":
    unittest.main()
