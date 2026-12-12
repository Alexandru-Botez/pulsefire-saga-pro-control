"""The real windows driven with Tk events, against a fake mouse (no hardware, no tray icon,
settings in a temporary folder). Any exception inside a Tk callback fails the test."""

import copy
import gc
import json
import os
import tempfile
import threading
import time
import tkinter as tk
import types
import traceback
import unittest
from unittest import mock

from saga_pro import app as A
from saga_pro.ui import color_picker, theme
from saga_pro.device.hid_win32 import DetectedDevice, DeviceNotFoundError, LightingState
from saga_pro.lighting import QUICK_COLORS, LightingConfig
from saga_pro.ui.lighting_page import PREVIEW_IMAGE_HEIGHT, LightingPage
from saga_pro.device.protocol import DpiStage, DpiTable, BatteryInfo, ChargeStatus, LIGHT_MODE_FRAMES, LIVE_SLOT, SAVED_SLOT
from saga_pro.ui.widgets import Button, Tooltip, Ui

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def tk_available() -> bool:
    try:
        tk.Tk().destroy()
        return True
    except tk.TclError:
        return False


HAVE_TK = tk_available()


def pump(root: tk.Misc, seconds: float = 0.05, until=None) -> bool:
    """Run the Tk main loop for up to `seconds`, or until `until()` is true. It has to be the
    real mainloop: the app's worker threads can only reach Tk while it runs (as in the app)."""
    end = time.monotonic() + seconds
    done = {"ok": until is None}

    def check() -> None:
        if until is not None and until():
            done["ok"] = True
            root.quit()
        elif time.monotonic() >= end:
            root.quit()
        else:
            root.after(10, check)

    root.after(10, check)
    root.mainloop()
    return done["ok"]


def ev(widget: tk.Misc, sequence: str, x: float, y: float, **kw) -> None:
    widget.event_generate(sequence, x=int(x), y=int(y), **kw)


def click(widget: tk.Misc, x: float, y: float, button: int = 1) -> None:
    ev(widget, "<Motion>", x, y)
    ev(widget, f"<ButtonPress-{button}>", x, y)
    ev(widget, f"<ButtonRelease-{button}>", x, y)


def drag(widget: tk.Misc, x0: float, y: float, x1: float, steps: int = 5) -> None:
    ev(widget, "<Motion>", x0, y)
    ev(widget, "<ButtonPress-1>", x0, y)
    for i in range(1, steps + 1):
        ev(widget, "<B1-Motion>", x0 + (x1 - x0) * i / steps, y, state=0x100)
    ev(widget, "<ButtonRelease-1>", x1, y)


class TkErrors:
    """Collects exceptions raised inside Tk callbacks (Tk would only print them)."""

    def __init__(self, root: tk.Tk) -> None:
        self.errors = []
        root.report_callback_exception = self._report

    def _report(self, exc_type, exc, tb) -> None:
        self.errors.append("".join(traceback.format_exception(exc_type, exc, tb)))


# --------------------------------------------------------------------------- Lighting page alone

class FakeController:
    def __init__(self) -> None:
        self.changes, self.applied, self.status = [], [], []

    def lighting_changed(self, what: str) -> None:
        self.changes.append(what)

    def lighting_apply(self, save: bool) -> None:
        self.applied.append(save)

    def set_status(self, msg: str, kind: str = "info") -> None:
        self.status.append((msg, kind))


@unittest.skipUnless(HAVE_TK, "Tk is not available")
class LightingPageTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.root.geometry("+0+0")
        self.tk_errors = TkErrors(self.root)
        self.ui = Ui(self.root)
        self.ctl = FakeController()
        self.cfg = LightingConfig()                          # default presets, kept in memory only
        photo = tk.PhotoImage(master=self.root,
                              file=os.path.join(ROOT, "assets", f"header_mouse_{PREVIEW_IMAGE_HEIGHT}.png"))
        self.page = LightingPage(self.root, self.ui, self.ctl, self.cfg, photo, A.PAGE_WIDTH, A.PAGE_HEIGHT)
        self.page.frame.pack()
        self.page.show()
        pump(self.root, 0.2)

    def tearDown(self):
        self.page.hide()
        self.assertEqual(self.tk_errors.errors, [], "exception in a Tk callback:\n" + "\n".join(self.tk_errors.errors))

    def select(self, name: str) -> None:
        self.page.select_preset(next(p.id for p in self.cfg.presets if p.name == name))
        pump(self.root)

    def swatch(self, kind: str, index: int):
        ce = self.page.colors
        _, _, x, d = next(t for t in ce._swatch_layout() if t[0] == kind and t[1] == index)
        return x + d / 2, self.ui.px(ce.ROW_Y)

    def open_picker(self, kind: str = "well", index: int = 0) -> color_picker.ColorPopover:
        click(self.page.colors, *self.swatch(kind, index))
        pump(self.root, 0.1)
        pop = color_picker.current_popover()
        self.assertIsNotNone(pop, "the color picker did not open")
        self.addCleanup(lambda: pop.close(keep=True))
        return pop

    def test_clicking_a_quick_color_sets_it(self):
        # Regression: this click closed the app (ColorEditor overwrote Tk's _root).
        self.select("Crimson")
        click(self.page.colors, *self.swatch("quick", 1))
        pump(self.root)
        self.assertEqual(self.cfg.active.colors[0], QUICK_COLORS[1])
        self.assertIn("preset", self.ctl.changes)

    def test_one_click_on_the_second_color_opens_its_picker(self):
        self.select("Crimson")
        self.page._on_effect("alternating")
        ce = self.page.colors
        ce._sel = 0
        ce.redraw()
        pop = self.open_picker("well", 1)                           # one click, not two
        self.assertIsNotNone(pop)
        self.assertEqual(ce._sel, 1)                                 # and the quick colors go to it

    def test_preset_list_shows_a_bar_when_it_scrolls(self):
        pl = self.page.preset_list
        pl.redraw()
        self.assertLessEqual(len(self.cfg.presets), 5)
        self.assertIsNone(pl.scrollbar)
        for _ in range(3):
            self.page.new_preset()
            pump(self.root)
            if pl._entry is not None:
                pl._entry.event_generate("<FocusOut>")              # the new name is kept
        pl.redraw()
        pump(self.root)
        self.assertGreater(len(self.cfg.presets), 5)
        self.assertIsNotNone(pl.scrollbar)
        top = pl.scrollbar[0]
        pl.yview_moveto(1.0)
        pl._paint_scrollbar()
        self.assertGreater(pl.scrollbar[0], top)                     # the bar follows the list

    def test_lights_off_still_lets_you_edit(self):
        self.page.enabled_var.set(False)
        self.page._on_enabled()
        pump(self.root)
        sub = self.page.preview.itemcget(self.page.preview._sub, "text")
        self.assertIn("still edit", sub)
        self.assertNotIn("Switch Lights on to edit", sub)

    def test_two_color_effect_sets_the_selected_color(self):
        self.select("Crimson")
        self.page._on_effect("alternating")
        ce = self.page.colors
        ce._sel = 1
        ce.redraw()
        click(ce, *self.swatch("quick", 5))
        pump(self.root)
        self.assertEqual(self.cfg.active.effect, "alternating")
        self.assertEqual(self.cfg.active.colors[1], QUICK_COLORS[5])

    def test_gradient_add_drag_and_remove_a_stop(self):
        self.select("Sunset wave")
        ce = self.page.colors
        x0, y0, x1, y1 = ce._bar()
        mid_y = (y0 + y1) / 2
        n = len(self.cfg.active.stops)
        click(ce, x0 + (x1 - x0) * 0.62, mid_y)
        self.assertEqual(len(self.cfg.active.stops), n + 1)
        first = sorted(self.cfg.active.stops)[0][0]
        sx = ce._stop_x(first)
        drag(ce, sx, mid_y, sx + self.ui.px(30))
        self.assertGreater(sorted(self.cfg.active.stops)[0][0], first)
        click(ce, ce._stop_x(sorted(self.cfg.active.stops)[-1][0]), mid_y, button=3)
        self.assertEqual(len(self.cfg.active.stops), n)

    def test_effect_tiles_switch_the_effect(self):
        tiles = self.page.tiles
        for key in ("breathing", "wave", "spectrum", "solid"):
            _, _, _, x, y = tiles._tiles[key]
            click(tiles, x + self.ui.px(20), y + self.ui.px(15))
            pump(self.root)
            self.assertEqual(self.cfg.active.effect, key)

    def test_every_effect_draws_and_takes_clicks(self):
        ce = self.page.colors
        for key in ("solid", "breathing", "alternating", "wave", "spectrum", "confetti", "sunrise"):
            self.page._on_effect(key)
            pump(self.root)
            click(ce, ce.winfo_width() * 0.7, self.ui.px(17))
        self.assertEqual(self.cfg.active.effect, "sunrise")

    def test_preset_list_selects_rows(self):
        pl = self.page.preset_list
        row_h = self.ui.px(30)
        for row in (3, 0, 4):
            click(pl, self.ui.px(40), row * row_h + row_h / 2)
            pump(self.root)
            self.assertEqual(self.cfg.active_id, self.cfg.presets[row].id)
        ev(pl, "<MouseWheel>", 20, 20, delta=-120)

    def test_preset_delete_asks_in_the_row(self):
        """No system dialog: the row asks "Delete?" with Cancel and Delete, for a few seconds."""
        pl = self.page.preset_list
        n, target = len(self.cfg.presets), self.cfg.presets[2]

        def press(tag: str) -> None:
            x0, y0, x1, y1 = pl.bbox(tag)
            click(pl, (x0 + x1) / 2, (y0 + y1) / 2 - pl.canvasy(0))
            pump(self.root)

        with mock.patch("tkinter.messagebox.askyesno", side_effect=AssertionError("a system dialog")):
            pl.ask_delete(target.id)
            pump(self.root)
            texts = [pl.itemcget(i, "text") for i in pl.find_all() if pl.type(i) == "text"]
            self.assertIn("Delete?", texts)
            self.assertNotIn(target.name, texts)                  # the row asks instead of showing its name
            self.assertEqual(len(self.cfg.presets), n)
            press("confirm_cancel")
            self.assertIsNone(pl._confirm)
            self.assertEqual(len(self.cfg.presets), n)
            pl.ask_delete(target.id)
            self.assertTrue(pl.bind("<Escape>"))
            pl.cancel_delete()                                     # Esc (the hidden window has no focus here)
            pump(self.root)
            self.assertIsNone(pl._confirm)
            with mock.patch.object(type(pl), "CONFIRM_MS", 50):   # ...and so does waiting
                pl.ask_delete(target.id)
                pump(self.root, 0.3)
            self.assertIsNone(pl._confirm)
            pl.ask_delete(target.id)
            pump(self.root)
            press("confirm_delete")
        self.assertEqual(len(self.cfg.presets), n - 1)
        self.assertNotIn(target.id, [p.id for p in self.cfg.presets])
        self.assertIn("list", self.ctl.changes)
        # the last preset is kept
        while len(self.cfg.presets) > 1:
            self.page.delete_preset(self.cfg.presets[-1].id)
        pl.ask_delete(self.cfg.presets[0].id)
        self.assertIsNone(pl._confirm)
        self.assertEqual(self.ctl.status[-1], ("Keep at least one preset.", "error"))

    def test_effects_and_presets_from_the_keyboard(self):
        tiles, pl = self.page.tiles, self.page.preset_list
        self.assertEqual(str(tiles.cget("takefocus")), "1")
        self.assertEqual(str(pl.cget("takefocus")), "1")
        self.page._on_effect("solid")
        tiles._step(0, 1)                                            # Right
        self.assertEqual(self.cfg.active.effect, "breathing")
        tiles._step(1, 0)                                            # Down: the row under it
        self.assertEqual(self.cfg.active.effect, "confetti")
        tiles._step(0, -1)
        tiles._step(0, -1)                                           # Left past the row's start: the row above
        self.assertEqual(self.cfg.active.effect, "wave")
        tiles._step(-1, 0)
        tiles._step(-1, 0)                                           # Up from the top row: stays
        self.assertEqual(self.cfg.active.effect, "wave")
        first = self.cfg.presets[0].id
        self.page.select_preset(first)
        pl._step(1)                                                  # Down
        self.assertEqual(self.cfg.active_id, self.cfg.presets[1].id)
        pl._step(-1)
        pl._step(-1)                                                 # Up from the first: stays
        self.assertEqual(self.cfg.active_id, first)
        n = len(self.cfg.presets)
        pl._on_return()                                              # Enter without "Delete?": nothing
        self.assertEqual(len(self.cfg.presets), n)
        for seq in ("<Up>", "<Down>", "<F2>", "<Delete>", "<Return>", "<Escape>"):
            self.assertTrue(pl.bind(seq), seq)
        pl.ask_delete(first)                                         # Delete key...
        pl._on_return()                                              # ...then Enter
        self.assertEqual(len(self.cfg.presets), n - 1)
        self.assertNotIn(first, [p.id for p in self.cfg.presets])

    def test_speed_and_brightness_sliders(self):
        self.select("Sunset wave")
        for slider in (self.page.speed_slider, self.page.bri_slider):
            w, h = slider.winfo_width(), slider.winfo_height()
            ev(slider, "<Button-1>", w * 0.2, h / 2)
            ev(slider, "<B1-Motion>", w * 0.8, h / 2, state=0x100)
            ev(slider, "<ButtonRelease-1>", w * 0.8, h / 2)
            pump(self.root)
        self.assertGreater(self.cfg.active.speed, 60)
        self.assertGreater(self.cfg.brightness, 60)
        self.assertIn("brightness_final", self.ctl.changes)

    def test_apply_and_save_buttons(self):
        for btn in (self.page.apply_btn, self.page.save_btn):
            click(btn, btn.winfo_width() / 2, btn.winfo_height() / 2)
            pump(self.root)
        self.assertEqual(self.ctl.applied, [False, True])

    def test_disabled_buttons_ignore_clicks_and_explain_why(self):
        self.page.set_actions(False, True, "Nothing to apply", "Store it")
        for btn in (self.page.apply_btn, self.page.save_btn):
            click(btn, btn.winfo_width() / 2, btn.winfo_height() / 2)
            pump(self.root)
        self.assertEqual(self.ctl.applied, [True])
        self.assertFalse(self.page.apply_btn.enabled)
        self.assertEqual(self.page._tips["apply"], "Nothing to apply")

    # ---- color picker ----------------------------------------------------------------
    def test_picker_hex_field_turns_red_while_it_cannot_be_a_color(self):
        self.select("Crimson")
        pop = self.open_picker()
        for text, bad in (("#E31", False), ("#GG0000", True), ("#E3183700", True), ("#e31837", False)):
            pop.hex_var.set(text)
            pop._on_typing(types.SimpleNamespace(keysym="x"))
            self.assertEqual(pop.hex_invalid, bad, text)
        pop.hex_var.set("zz")
        pop._on_typing(types.SimpleNamespace(keysym="z"))
        pop._commit_entry()                                   # leaving the field: the color comes back
        self.assertFalse(pop.hex_invalid)
        self.assertEqual(pop.hex_var.get(), pop.color)
        pop.close(keep=True)
        pump(self.root)

    def test_picker_ring_stays_whole_and_the_color_before_comes_back(self):
        self.select("Crimson")
        before = self.cfg.active.colors[0].upper()
        pop = self.open_picker()
        pop.set_color("#0000FF")                              # top right corner of the shade square
        pump(self.root)
        x, y = pop.sv.coords(pop._sv_ring)
        r = self.ui.px(14) / 2
        self.assertGreaterEqual(x + r, 0)
        self.assertLessEqual(x + r, int(pop.sv.cget("width")))     # the whole ring inside the canvas
        self.assertGreaterEqual(y - r, 0)
        self.assertTrue(pop.changed)
        ev(pop.swatch, "<Button-1>", self.ui.px(pop.SWATCH_W) * 0.75, 5)   # the new half: nothing
        self.assertEqual(pop.color, "#0000FF")
        ev(pop.swatch, "<Button-1>", self.ui.px(pop.SWATCH_W) * 0.25, 5)   # the half with the color before
        pump(self.root)
        self.assertEqual(pop.color.upper(), before)
        self.assertFalse(pop.changed)
        self.assertEqual(self.cfg.active.colors[0].upper(), before)
        self.assertEqual(pop.entry.master, pop.field)         # the hex code in its rounded field
        pop.close(keep=True)
        pump(self.root)

    def test_color_well_opens_the_picker_and_follows_the_drag(self):
        self.select("Crimson")
        before = self.cfg.active.colors[0]
        pop = self.open_picker()
        self.assertEqual(pop.color, before.upper())
        # drag across the shade square: the effect follows at once
        w, h = pop.sv.winfo_width(), pop.sv.winfo_height()
        ev(pop.sv, "<ButtonPress-1>", w * 0.9, h * 0.1)
        ev(pop.sv, "<B1-Motion>", w * 0.5, h * 0.5, state=0x100)
        pump(self.root)
        mid = self.cfg.active.colors[0]
        self.assertNotEqual(mid.upper(), before.upper())
        ev(pop.sv, "<ButtonRelease-1>", w * 0.5, h * 0.5)
        # the hue bar changes the hue, the hex field follows
        hw, hh = pop.hue.winfo_width(), pop.hue.winfo_height()
        ev(pop.hue, "<ButtonPress-1>", hw * 0.6, hh / 2)
        ev(pop.hue, "<ButtonRelease-1>", hw * 0.6, hh / 2)
        pump(self.root)
        self.assertEqual(pop.hex_var.get(), pop.color)
        self.assertEqual(self.cfg.active.colors[0].upper(), pop.color)
        pop.close(keep=True)                                  # Done / Enter / a click outside
        pump(self.root)
        self.assertIsNone(color_picker.current_popover())
        self.assertEqual(self.cfg.recent_colors[0], self.cfg.active.colors[0].upper())
        self.assertIn("recents", self.ctl.changes)

    def test_escape_puts_the_original_color_back(self):
        self.select("Crimson")
        before = self.cfg.active.colors[0]
        pop = self.open_picker()
        pop.set_color("#00FF00")
        pump(self.root)
        self.assertEqual(self.cfg.active.colors[0].upper(), "#00FF00")
        pop.close(keep=False)                                 # Esc
        pump(self.root)
        self.assertEqual(self.cfg.active.colors[0].upper(), before.upper())
        self.assertEqual(self.cfg.recent_colors, [])

    def test_hex_field_and_recent_colors(self):
        self.select("Crimson")
        pop = self.open_picker()
        pop.hex_var.set("3bb")                                # short form, no '#'
        pop._commit_entry()
        pump(self.root)
        self.assertEqual(self.cfg.active.colors[0].upper(), "#33BBBB")
        pop.hex_var.set("not a color")
        pop._commit_entry()
        self.assertEqual(pop.hex_var.get(), "#33BBBB")       # put back
        pop.close(keep=True)
        pump(self.root)
        pop = self.open_picker()
        self.assertEqual(pop.recents[0], "#33BBBB")
        click(pop.dots, 2, 2)                                 # first recent color
        pump(self.root)
        self.assertEqual(pop.color, "#33BBBB")

    def test_a_click_outside_closes_the_picker(self):
        self.select("Crimson")
        pop = self.open_picker()
        pop.set_color("#123456")
        x0, y0 = pop.top.winfo_rootx(), pop.top.winfo_rooty()
        pop.top.event_generate("<ButtonPress-1>", x=-20, y=-20, rootx=x0 - 20, rooty=y0 - 20)
        pump(self.root)
        self.assertIsNone(color_picker.current_popover())
        self.assertEqual(self.cfg.active.colors[0].upper(), "#123456")

    def test_picker_opens_on_the_monitor_of_the_window(self):
        self.select("Crimson")
        pop = self.open_picker()
        w, h = pop.top.winfo_reqwidth(), pop.top.winfo_reqheight()
        second = (1920, 0, 3840, 1040)                     # a monitor right of the main one
        with mock.patch.object(color_picker, "work_area", lambda x, y, fallback: second):
            pop._place((3700, 300, 3800, 330))             # a well near its right edge
            pop.top.update_idletasks()
            x, y = pop.top.winfo_x(), pop.top.winfo_y()
            self.assertTrue(1920 <= x <= 3840 - w, x)       # stays on that monitor
            self.assertGreater(y, 330)                     # below the well
            pop._place((2000, 1000, 2100, 1030))           # no room below: opens above
            pop.top.update_idletasks()
            self.assertLessEqual(pop.top.winfo_y() + h, 1000)

    def test_color_row_fits_the_editor(self):
        ce = self.page.colors
        for effect in ("solid", "alternating"):
            self.select("Crimson")
            self.page._on_effect(effect)
            pump(self.root)
            layout = ce._swatch_layout()
            self.assertEqual([k for k, *_ in layout].count("quick"), len(QUICK_COLORS))
            self.assertNotIn("custom", [k for k, *_ in layout])          # no rainbow "+" button
            kind, _, x, w = layout[-1]
            self.assertLessEqual(x + w, ce.winfo_reqwidth(), effect)

    def test_two_colors_and_gradient_stops_open_the_picker(self):
        self.select("Crimson")
        self.page._on_effect("alternating")
        pump(self.root)
        pop = self.open_picker("well", 1)                     # one click on color 2
        pop.set_color("#0000FF")
        pop.close(keep=True)
        pump(self.root)
        self.assertEqual(self.cfg.active.colors[1].upper(), "#0000FF")
        self.select("Sunset wave")
        ce = self.page.colors
        x0, y0, x1, y1 = ce._bar()
        first = sorted(range(len(self.cfg.active.stops)), key=lambda i: self.cfg.active.stops[i][0])[0]
        click(ce, ce._stop_x(self.cfg.active.stops[first][0]), (y0 + y1) / 2)
        pump(self.root, 0.1)
        pop = color_picker.current_popover()
        self.assertIsNotNone(pop)
        pop.set_color("#FFFFFF")
        pop.close(keep=True)
        pump(self.root)
        self.assertEqual(self.cfg.active.stops[first][1].upper(), "#FFFFFF")

    def test_color_picker_helpers(self):
        self.assertEqual(color_picker.normalize_hex(" #e31837 "), "#E31837")
        self.assertEqual(color_picker.normalize_hex("f00"), "#FF0000")
        self.assertIsNone(color_picker.normalize_hex("#12345"))
        self.assertIsNone(color_picker.normalize_hex("#GGGGGG"))
        recents = ["#111111", "#222222"]
        color_picker.add_recent(recents, "#222222")
        self.assertEqual(recents, ["#222222", "#111111"])
        for i in range(20):
            color_picker.add_recent(recents, f"#0000{i:02X}")
        self.assertEqual(len(recents), color_picker.MAX_RECENT)

    def test_tooltip_shows_and_hides(self):
        btn = self.page.save_btn
        tip = Tooltip(btn, self.ui, lambda: "Stored in the mouse")
        tip.show()
        pump(self.root)
        self.assertIsNotNone(tip._tip)
        tip.hide()
        self.assertIsNone(tip._tip)
        empty = Tooltip(btn, self.ui, lambda: "")
        empty.show()
        self.assertIsNone(empty._tip)

    def test_switches_and_choices_for_keyboard_and_when_off(self):
        from saga_pro.ui.widgets import Segmented, Toggle
        var = tk.BooleanVar(master=self.root, value=False)
        calls = []
        tog = Toggle(self.root, self.ui, var, lambda: calls.append(var.get()))
        tog.pack()
        for seq in ("<KeyPress-space>", "<Return>"):
            self.assertTrue(tog.bind(seq), seq)                      # Enter as well as Space
        tog._on_click()
        self.assertEqual(calls, [True])
        tog.set_enabled(False)
        tog._on_click()
        self.assertEqual(calls, [True])                              # off: ignored
        self.assertEqual((str(tog.cget("takefocus")), tog.cget("cursor")), ("0", "arrow"))
        rate = tk.IntVar(master=self.root, value=1)
        seg = Segmented(self.root, self.ui, [(1, "A"), (2, "B")], rate, lambda v: calls.append(v), width=120)
        seg.pack()
        seg.set_enabled(False)
        seg._step(1)
        self.assertEqual(rate.get(), 1)
        seg.set_enabled(True)
        seg._step(1)
        self.assertEqual((rate.get(), calls[-1]), (2, 2))
        pump(self.root)
        # the spring's overshoot stops at the frame: the selection never covers its edge
        for x in (-50.0, seg._x(1) + 50):
            seg._place(x)
            self.assertGreaterEqual(seg.coords(seg._pill)[0], seg._x(0))
            self.assertLessEqual(seg.coords(seg._pill)[0], seg._x(1))
        seg._place(seg._x(0) + 3)                                   # in between: as it is
        self.assertEqual(seg.coords(seg._pill)[0], seg._x(0) + 3)

    def test_readable_text_and_one_focus_ring(self):
        def lum(h):
            c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
            return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

        def ratio(fg, bg):
            return (lum(fg) + 0.05) / (lum(bg) + 0.05)

        for fg in (theme.MUTED, theme.TEXT_OFF):                     # text that has to be read (WCAG AA)
            for bg in (theme.BG, theme.SURFACE):
                self.assertGreaterEqual(ratio(fg, bg), 4.5, (fg, bg))
        import inspect
        from saga_pro.ui import battery_page, color_picker as cp, dpi_scale, widgets
        self.assertNotIn("theme.DISABLED, self.PANEL", inspect.getsource(cp))     # "Esc to undo"
        self.assertNotIn("theme.DIM", inspect.getsource(dpi_scale))               # DPI axis numbers
        self.assertIn("future_fg = theme.TEXT_OFF", inspect.getsource(battery_page))
        src = inspect.getsource(widgets)
        self.assertNotIn("theme.ACCENT if self._focus", src)        # the slider and number field rings
        self.assertIn("theme.FOCUS, bw)", src)                       # ...and the segmented one

    def test_save_button_has_the_chip_icon(self):
        btn = self.page.save_btn
        self.assertIsNotNone(btn._icon_item)
        icon_x = btn.coords(btn._icon_item)[0]
        text_x = btn.coords(btn._txt)[0]
        self.assertLess(icon_x, text_x)                       # icon first, then the text
        self.assertGreater(icon_x, 0)
        btn.set_enabled(False)
        btn.set_enabled(True)

    def test_new_preset_is_added_selected_and_renamed(self):
        self.select("Crimson")
        n = len(self.cfg.presets)
        self.page.new_preset()
        pump(self.root, 0.1)
        self.assertEqual(len(self.cfg.presets), n + 1)
        i = self.cfg.index_of(self.cfg.active_id)
        self.assertEqual(self.cfg.presets[i - 1].name, "Crimson")       # inserted after the copied preset
        self.assertEqual(self.cfg.active.name, "Preset 1")
        entry = self.page.preset_list._entry                             # inline rename field is open
        self.assertIsNotNone(entry)
        entry.delete(0, "end")
        entry.insert(0, "  Renamed  ")
        # Clicking elsewhere confirms like Enter does; a generated key press would go to the
        # window that has the keyboard focus, which a test window may not get.
        entry.event_generate("<FocusOut>")
        pump(self.root)
        self.assertEqual(self.cfg.active.name, "Renamed")
        self.assertIsNone(self.page.preset_list._entry)


# --------------------------------------------------------------------------- whole app, fake mouse

class FakeMouse:
    """Stands in for SagaProDevice: answers like a Saga Pro (wired, or through the 2.4 GHz
    dongle) and records every call and every write."""

    def __init__(self, connected: bool = True, wireless: bool = False) -> None:
        self.connected = connected
        self.wireless = wireless
        self.link = True              # link_state(): True awake, False asleep, None = the dongle does not answer
        self.link_script = []         # answers given first, one per call
        self.writes = []
        self.calls = []
        self.lock = threading.Lock()
        self.table = DpiTable(1000, 1, [DpiStage(400, (255, 0, 0)), DpiStage(800, (0, 0, 255)),
                                        DpiStage(1600, (255, 255, 0)), DpiStage(3200, (0, 255, 0)),
                                        DpiStage(6400, (255, 255, 255), enabled=False)])

    def _check(self, name: str) -> None:
        with self.lock:
            self.calls.append(name)
        if not self.connected:
            raise DeviceNotFoundError("no mouse (test)")

    def ensure_connected(self) -> DetectedDevice:
        self._check("ensure_connected")
        pid = 0x06BF if self.wireless else 0x04BF
        return DetectedDevice("test", 0x03F0, pid, "Pulsefire Saga Pro", 0xFF13, 64, 64)

    def link_state(self):
        self._check("link_state")
        return self.link_script.pop(0) if self.link_script else self.link

    def is_awake(self) -> bool:
        return self.link_state() is True

    def read_battery(self) -> BatteryInfo:
        self._check("read_battery")
        return BatteryInfo(level=76, charge=ChargeStatus.NOT_CHARGING, temperature_c=25, voltage_mv=3900)

    def read_dpi_table(self, slot: int = LIVE_SLOT) -> DpiTable:
        self._check("read_dpi_table")
        return copy.deepcopy(self.table)

    def write_dpi_table(self, table: DpiTable, save_to_onboard: bool = True) -> DpiTable:
        self._check("write_dpi_table")
        self.writes.append(("dpi", save_to_onboard))
        self.table = copy.deepcopy(table)
        return copy.deepcopy(table)

    def read_lighting(self, slot: int = LIVE_SLOT) -> LightingState:
        self._check("read_lighting")
        return LightingState(mode=LIGHT_MODE_FRAMES, speed=50, brightness=100)

    def upload_frames(self, frames, speed, slot=LIVE_SLOT, progress=None) -> None:
        self._check("upload_frames")
        for i in range(len(frames)):
            if progress is not None:
                progress((i + 1) / len(frames))
        self.writes.append(("frames", slot, len(frames), speed))

    def write_brightness(self, percent: int, slot: int = LIVE_SLOT) -> None:
        self._check("write_brightness")
        self.writes.append(("brightness", slot, percent))

    def lights_off(self, slot: int = LIVE_SLOT) -> None:
        self._check("lights_off")
        self.writes.append(("off", slot))

    def send_live_color(self, color) -> None:
        self._check("send_live_color")

    def close(self) -> None:
        pass

    def calls_since(self, mark: int):
        with self.lock:
            return self.calls[mark:]


@unittest.skipUnless(HAVE_TK, "Tk is not available")
class AppTests(unittest.TestCase):
    def start(self, mouse: FakeMouse) -> A.SagaProApp:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for patcher in (mock.patch.dict(os.environ, {"APPDATA": tmp.name}),
                        mock.patch.object(A, "SagaProDevice", lambda: mouse),
                        mock.patch.object(A, "WindowsTrayIcon")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.mouse = mouse
        # Free the windows of earlier tests here, on the main thread. Otherwise the garbage
        # collector may run inside the refresh thread, and each of their images then waits
        # 1 s for a main loop that will never run again (the refresh misses its deadline).
        gc.collect()
        app = A.SagaProApp(start_minimized=True)
        self.addCleanup(app.quit_app)
        self.tk_errors = TkErrors(app.root)
        self.assertTrue(pump(app.root, 5, until=lambda: not app._refresh_inflight and app.conn_label != "Searching..."),
                        "first refresh did not finish")
        return app

    def tearDown(self):
        errors = getattr(self, "tk_errors", None)
        self.assertEqual(errors.errors if errors else [], [], "exception in a Tk callback")

    def status(self, app: A.SagaProApp) -> str:
        return app.status_text.cget("text")

    def status_is_error(self, app: A.SagaProApp) -> bool:
        return app.status_text.cget("fg") == theme.DANGER

    def wait_idle(self, app: A.SagaProApp, seconds: float = 5) -> None:
        """Until no refresh, write or lighting job is running."""
        self.assertTrue(pump(app.root, seconds, until=lambda: not (app._refresh_inflight or app._dpi_writing
                                                                    or app._light_writing or app._light_busy)))
        pump(app.root, 0.05)

    def test_connected_mouse_fills_the_dashboard(self):
        app = self.start(FakeMouse())
        self.assertEqual(app.conn_label, "Wired USB-C")
        self.assertEqual(app.battery.level, 76)
        table = app._collect_table_from_ui()
        self.assertEqual([s.dpi for s in table.stages], [400, 800, 1600, 3200, 6400])
        self.assertEqual(table.active_stage, 1)
        self.assertEqual(table.polling_rate, 1000)
        spec = app._build_tray_menu_spec()
        self.assertEqual(len(spec.dpi_items), 4)                       # enabled stages only

    def test_battery_time_left_in_window_and_tray(self):
        app = self.start(FakeMouse())
        left = "~68 h of use left (rated)"                            # 76 % of 90 h, no history yet
        app.select_page(A.PAGE_BATTERY)
        self.assertEqual(app.battery_page.left_tile.texts, ("Time left", "~68 h", "Rated · continuous use"))
        self.assertEqual(app.battery_page.now_tile.texts, ("Now", "76%", "3.90 V · 25 °C"))
        self.assertIn(left, app.tray.update.call_args[0][3])          # tooltip
        self.assertIn(left, app._build_tray_menu_spec().status_text)
        path = os.path.join(os.environ["APPDATA"], "PulsefireSagaProControl", "battery_history.json")
        self.assertTrue(os.path.exists(path))

    # ---- battery notifications ----

    def show_battery(self, app: A.SagaProApp, level: int, charge: ChargeStatus) -> None:
        app.battery = BatteryInfo(level=level, charge=charge, temperature_c=25, voltage_mv=3700)
        app._sync_ui_from_state(silent=True)

    def test_a_bogus_zero_after_plugging_in_is_asked_again(self):
        """Plugged in again, the mouse said "0 %, not charging" once: a notification, and the
        charge cut in two."""
        mouse = FakeMouse()
        app = self.start(mouse)
        self.wait_idle(app)
        level = [0]
        mouse.read_battery = lambda: BatteryInfo(level=level[0], charge=ChargeStatus.NOT_CHARGING,
                                                 temperature_c=25, voltage_mv=0 if level[0] == 0 else 3900)
        with mock.patch.object(A, "NO_REPLY_RETRY_MS", 100):
            app.refresh_async(silent=True)
            pump(app.root, 0.05)
            self.wait_idle(app)
            self.assertEqual(app.battery.level, 76)                   # what was known stays
            level[0] = 75
            self.assertTrue(pump(app.root, 3, until=lambda: app.battery.level == 75))   # asked again
        app.tray.notify.assert_not_called()
        self.assertEqual([e[1] for e in app.battery_history.entries()], [76, 75])

    def test_low_battery_notification(self):
        app = self.start(FakeMouse())
        log = self.start_log()
        app.tray.notify.assert_not_called()                           # 76 %: nothing to say
        self.assertEqual(app.settings_page.alert_var.get(), 10)       # default
        self.show_battery(app, 11, ChargeStatus.NOT_CHARGING)
        app.tray.notify.assert_not_called()
        self.show_battery(app, 10, ChargeStatus.NOT_CHARGING)
        self.show_battery(app, 10, ChargeStatus.NOT_CHARGING)
        app.tray.notify.assert_called_once()
        title, text = app.tray.notify.call_args[0]
        self.assertEqual(title, "Mouse battery low: 10%")
        self.assertTrue(text.endswith("Plug in the cable to charge."), text)
        self.assertTrue(app.tray.notify.call_args.kwargs.get("warning"))
        self.assertIn("Battery notification: low at 10%", self.read_log(log))

    def fake_click_filter(self):
        """Stand-in for the filter process (no real mouse hook in the window tests)."""
        made = []

        class FakeFilter:
            def __init__(self, on_ready, on_blocked, on_exit, python=None):
                self.on_ready, self.on_blocked, self.on_exit = on_ready, on_blocked, on_exit
                self.starts = self.stops = 0
                made.append(self)

            def start(self):
                self.starts += 1

            def stop(self):
                self.stops += 1

        patcher = mock.patch.object(A, "ClickFilterProcess", FakeFilter)
        patcher.start()
        self.addCleanup(patcher.stop)
        return made

    def test_double_click_filter_switch(self):
        made = self.fake_click_filter()
        app = self.start(FakeMouse())
        flt = made[0]
        self.assertEqual(flt.starts, 0)                               # off by default
        self.assertFalse(app._build_tray_menu_spec().click_filter)
        self.assertIsNotNone(A.WindowsTrayIcon.call_args.kwargs.get("on_toggle_click_filter"))
        app.click_filter_var.set(True)                                # the switch in the window
        app._on_click_filter_switch()
        self.assertEqual(flt.starts, 1)
        self.assertTrue(app._build_tray_menu_spec().click_filter)
        self.assertIn("Double-click filter on", self.status(app))
        flt.on_ready()
        flt.on_blocked(2)
        flt.on_blocked(5)
        pump(app.root, 0.1)
        today = time.strftime("%d %b").lstrip("0")
        self.assertIn(f"blocked since {today}: 5 · last today ", app._click_filter_tip())
        path = os.path.join(os.environ["APPDATA"], "PulsefireSagaProControl", "settings.json")
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertTrue(saved["click_filter"])
        self.assertEqual(saved["clicks_blocked"], 5)                  # saved at once, kept if the app is killed
        self.assertGreater(saved["clicks_blocked_since"], 0)
        self.assertGreaterEqual(saved["clicks_blocked_last"], saved["clicks_blocked_since"])
        app.toggle_click_filter()                                     # tray menu
        self.assertEqual(flt.stops, 1)
        self.assertFalse(app.click_filter_var.get())
        self.assertNotIn("blocked since", app._click_filter_tip())

    def test_double_click_filter_count_is_kept_across_restarts(self):
        from saga_pro import settings as app_settings
        made = self.fake_click_filter()
        app = self.start(FakeMouse())
        app.toggle_click_filter()
        made[0].on_blocked(2)
        pump(app.root, 0.1)
        saved = app_settings.Settings(app.settings.path)             # what the next start reads
        self.assertEqual(saved.get("clicks_blocked"), 2)
        since = saved.get("clicks_blocked_since")
        app.quit_app()
        # The next start (the file as it was left): on again, the total and its start date kept
        with mock.patch.dict(app_settings.DEFAULTS, {"click_filter": True, "clicks_blocked": 2,
                                                     "clicks_blocked_since": since}):
            app = self.start(FakeMouse())
            flt = made[-1]
            self.assertEqual(flt.starts, 1)
            self.assertNotIn("last", app.clicks_blocked_text())     # none dropped yet: no time to show
            flt.on_blocked(1)                                        # the new process counts from 0
            pump(app.root, 0.1)
            self.assertEqual(app._clicks_blocked, 1)
            self.assertEqual(app.settings.get("clicks_blocked"), 3)
            self.assertEqual(app.settings.get("clicks_blocked_since"), since)
            self.assertIn(": 3 · last today", app.clicks_blocked_text())

    def test_double_click_filter_on_at_start_and_started_again(self):
        made = self.fake_click_filter()
        from saga_pro import settings as app_settings
        # Switched on last time (settings.json): on again at the start.
        with mock.patch.dict(app_settings.DEFAULTS, {"click_filter": True}), \
                mock.patch.object(A, "CLICK_FILTER_RESTART_MS", 20):
            app = self.start(FakeMouse())
            flt = made[0]
            self.assertEqual(flt.starts, 1)
            for i in range(A.CLICK_FILTER_RESTARTS):
                flt.on_exit(1, "Traceback...\nOSError: something")
                self.assertTrue(pump(app.root, 1, until=lambda: flt.starts == i + 2))
            flt.on_exit(1, "")
            pump(app.root, 0.2)
            self.assertEqual(flt.starts, A.CLICK_FILTER_RESTARTS + 1)   # then it gives up and says so
            self.assertIn("double-click filter stopped", self.status(app))
            self.assertTrue(self.status_is_error(app))

    def test_alert_level_chosen_in_the_window_is_kept(self):
        app = self.start(FakeMouse())
        page = app.settings_page                                      # Settings, Battery notifications
        self.assertEqual([t for _, t in page.alert_seg._opts], ["Off", "5%", "10%", "15%"])
        self.assertEqual((page.alert_var.get(), page.full_var.get()), (10, True))
        page.alert_seg._select(3)                                     # 15 %, as a click on it
        self.assertEqual(page.alert_var.get(), 15)
        self.assertEqual(app._build_tray_menu_spec().low_alert, 15)
        self.show_battery(app, 15, ChargeStatus.NOT_CHARGING)
        self.assertEqual(app.tray.notify.call_args[0][0], "Mouse battery low: 15%")
        path = os.path.join(os.environ["APPDATA"], "PulsefireSagaProControl", "settings.json")
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["low_battery_alert"], 15)

    def test_alerts_off(self):
        app = self.start(FakeMouse())
        app.set_low_alert(0)                                          # as from the tray menu
        self.assertEqual(app.settings_page.alert_var.get(), 0)        # the Settings page follows
        self.assertEqual(app.settings_page.alert_seg._selected_index(), 0)
        self.show_battery(app, 3, ChargeStatus.NOT_CHARGING)
        app.tray.notify.assert_not_called()

    def test_fully_charged_notification_and_switch(self):
        app = self.start(FakeMouse())
        self.show_battery(app, 99, ChargeStatus.CHARGING)
        self.show_battery(app, 100, ChargeStatus.FULLY_CHARGED)
        app.tray.notify.assert_called_once_with("Mouse fully charged", "100% · you can unplug the cable.")
        app.toggle_full_alert()
        self.assertFalse(app._build_tray_menu_spec().full_alert)
        self.assertFalse(app.settings_page.full_var.get())
        self.show_battery(app, 98, ChargeStatus.NOT_CHARGING)
        self.show_battery(app, 99, ChargeStatus.CHARGING)
        self.show_battery(app, 100, ChargeStatus.FULLY_CHARGED)
        self.assertEqual(app.tray.notify.call_count, 1)
        kwargs = A.WindowsTrayIcon.call_args.kwargs
        self.assertIsNotNone(kwargs.get("on_set_low_alert"))
        self.assertIsNotNone(kwargs.get("on_toggle_full_alert"))

    # ---- on-screen DPI indicator ----

    def offscreen_overlay(self, app: A.SagaProApp) -> None:
        patcher = mock.patch("saga_pro.ui.dpi_overlay.work_area_at_pointer",
                             lambda root: (-30000, -30000, -29000, -29000))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_dpi_button_shows_the_new_dpi_on_screen(self):
        app = self.start(FakeMouse())
        self.offscreen_overlay(app)
        app._on_dpi_stage_event(2, 1600)                              # from the watcher thread
        self.assertTrue(pump(app.root, 1, until=lambda: app.dpi_overlay.visible))
        self.assertEqual(app.dpi_overlay.shown, (2, 1600))
        # The re-read that follows says stage 2 (800 DPI) after all: the indicator follows the mouse
        self.assertTrue(pump(app.root, 3, until=lambda: app.dpi_overlay.shown == (1, 800)))
        self.assertTrue(pump(app.root, 4, until=lambda: not app.dpi_overlay.visible))   # gone by itself

    def test_event_without_dpi_uses_the_stages_read(self):
        app = self.start(FakeMouse())
        self.offscreen_overlay(app)
        app._dpi_button_pressed(3, None)
        self.assertEqual(app.dpi_overlay.shown, (3, 3200))

    def test_tray_dpi_choice_shows_on_screen(self):
        app = self.start(FakeMouse())
        self.offscreen_overlay(app)
        app.quick_set_dpi_stage(0)
        self.assertEqual(app.dpi_overlay.shown, (0, 400))
        self.wait_idle(app)

    def test_quick_tray_clicks_collapse_into_one_save(self):
        mouse = FakeMouse()
        app = self.start(mouse)
        self.offscreen_overlay(app)
        self.wait_idle(app)
        gate = threading.Event()
        write = mouse.write_dpi_table

        def slow_write(table, save_to_onboard=True):      # the mouse busy saving to its memory
            gate.wait(5)
            return write(table, save_to_onboard)

        mouse.write_dpi_table = slow_write
        before = mouse.writes.count(("dpi", True))
        app.quick_set_dpi_stage(1)                        # being written...
        app.quick_set_dpi_stage(2)                        # ...these wait, and only the last
        app.quick_set_polling(500)                        # one is written (keeping stage 3)
        app.quick_set_dpi_stage(3)
        gate.set()
        self.wait_idle(app)
        self.assertEqual(mouse.writes.count(("dpi", True)) - before, 2)
        self.assertEqual((mouse.table.active_stage, mouse.table.polling_rate), (3, 500))
        self.assertEqual(app.dpi_table.active_stage, 3)

    def test_on_screen_dpi_can_be_switched_off(self):
        app = self.start(FakeMouse())
        self.offscreen_overlay(app)
        self.assertTrue(app.dpi_overlay_var.get())
        self.assertTrue(app._build_tray_menu_spec().dpi_overlay)
        app.toggle_dpi_overlay()                                      # tray menu or the window's label
        self.assertFalse(app.dpi_overlay_var.get())
        self.assertFalse(app._build_tray_menu_spec().dpi_overlay)
        app._dpi_button_pressed(2, 1600)
        self.assertFalse(app.dpi_overlay.visible)
        app.dpi_overlay_var.set(True)                                 # the switch in the window
        app._on_dpi_overlay_switch()
        self.assertTrue(app.settings.get("dpi_overlay"))
        self.assertTrue(app.dpi_overlay.visible)                      # a preview as it comes on
        self.assertEqual(app.dpi_overlay.shown[0], app.dpi_table.active_stage)
        self.assertIsNotNone(A.WindowsTrayIcon.call_args.kwargs.get("on_toggle_dpi_overlay"))

    # ---- diagnostics log and self-repairs ----

    def start_log(self) -> str:
        path = os.path.join(os.environ["APPDATA"], "test-diagnostics.log")
        A.diagnostics.start(path)
        self.addCleanup(A.diagnostics.stop)
        return path

    def read_log(self, path: str) -> str:
        if not os.path.exists(path):
            return ""
        with open(path, encoding="utf-8") as f:
            return f.read()

    def refresh_now(self, app: A.SagaProApp) -> None:
        app.refresh_async(silent=True)
        self.assertTrue(pump(app.root, 3, until=lambda: not app._refresh_inflight))

    def test_mouse_states_are_logged_when_they_change(self):
        app = self.start(FakeMouse())
        log = self.start_log()
        self.refresh_now(app)
        self.refresh_now(app)
        self.assertEqual(self.read_log(log), "")                     # still answering: nothing new
        self.mouse.link = False
        self.refresh_now(app)
        self.mouse.connected = False
        self.refresh_now(app)
        text = self.read_log(log)
        self.assertIn("Mouse: asleep (Wired USB-C)  (previous state seen 3 times)", text)
        self.assertIn("Mouse: not connected", text)

    def test_window_shrunk_to_a_title_bar_is_put_back(self):
        app = self.start(FakeMouse())
        log = self.start_log()
        app.show_window(refresh=False)
        pump(app.root, 0.3)
        want = (app.root.winfo_reqwidth(), app.root.winfo_reqheight())
        app.root.geometry("140x40")
        self.assertTrue(pump(app.root, 2, until=lambda: (app.root.winfo_width(), app.root.winfo_height()) == want),
                        (app.root.winfo_width(), app.root.winfo_height(), want))
        self.assertIn("Window was 140x40", self.read_log(log))
        self.assertIn("size restored", self.read_log(log))

    def test_regular_reads_survive_a_failure_to_start_one(self):
        app = self.start(FakeMouse())
        log = self.start_log()
        with mock.patch.object(app, "refresh_async", side_effect=RuntimeError("can't start new thread")):
            app._poll_tick()
        self.assertIsNotNone(app._poll_job)                           # the next one is scheduled
        self.assertIn("Regular read of the mouse failed to start", self.read_log(log))
        self.assertIn("RuntimeError: can't start new thread", self.read_log(log))

    def test_stuck_read_is_given_up_and_logged(self):
        app = self.start(FakeMouse())
        log = self.start_log()
        app._refresh_inflight = True                                  # a read that never ends...
        app._refresh_started = time.monotonic() - A.REFRESH_STUCK_S - 1
        stuck_gen = app._refresh_gen
        app._poll_tick()                                              # ...is replaced by a new one
        self.assertIn("starting over", self.read_log(log))
        self.assertIn("Thread MainThread:", self.read_log(log))
        self.assertTrue(pump(app.root, 3, until=lambda: not app._refresh_inflight))
        app._refresh_inflight = True
        app._refresh_done(True, stuck_gen)                            # the stuck one ends late:
        self.assertTrue(app._refresh_inflight)                        # it changes nothing
        app._refresh_inflight = False

    def test_battery_history_problem_never_stops_the_reading(self):
        app = self.start(FakeMouse())
        log = self.start_log()
        with mock.patch.object(app.battery_history, "record", side_effect=ValueError("broken")):
            app.battery = None
            self.refresh_now(app)
        self.assertEqual(app.battery.level, 76)
        self.assertIn("Recording the battery reading failed", self.read_log(log))

    def test_open_log_from_the_tray(self):
        app = self.start(FakeMouse())
        log = self.start_log()
        with mock.patch.object(A.os, "startfile", create=True) as startfile:
            app.open_log()
        startfile.assert_called_once_with(log)
        self.assertIn("Log opened from the tray menu", self.read_log(log))
        self.assertIsNotNone(A.WindowsTrayIcon.call_args.kwargs.get("on_open_log"))

    def test_save_dpi_writes_live_and_onboard(self):
        app = self.start(FakeMouse())
        app.apply_settings_async(save_onboard=True)
        self.assertTrue(pump(app.root, 5, until=lambda: self.status(app).startswith("Saved to mouse")),
                        self.status(app))
        self.assertIn(("dpi", True), self.mouse.writes)

    def test_lighting_save_uploads_both_slots(self):
        app = self.start(FakeMouse())
        app.page_var.set(A.PAGE_LIGHTING)
        app._on_page_change(A.PAGE_LIGHTING)
        pump(app.root, 0.2)
        app.lighting_apply(save=True)
        self.assertTrue(pump(app.root, 5, until=lambda: self.status(app).startswith("Saved to mouse")),
                        self.status(app))
        slots = [w[1] for w in self.mouse.writes if w[0] == "frames"]
        self.assertEqual(slots, [LIVE_SLOT, SAVED_SLOT])
        self.assertEqual({w[1] for w in self.mouse.writes if w[0] == "brightness"}, {LIVE_SLOT, SAVED_SLOT})
        app.page_var.set(A.PAGE_DASHBOARD)
        app._on_page_change(A.PAGE_DASHBOARD)
        pump(app.root, 0.1)

    def test_disconnected_mouse(self):
        app = self.start(FakeMouse(connected=False))
        self.assertEqual(app.conn_label, "Not Connected")
        self.assertIn("not connected", self.status(app).lower())
        app._build_tray_menu_spec()
        app.page_var.set(A.PAGE_LIGHTING)
        app._on_page_change(A.PAGE_LIGHTING)
        pump(app.root, 0.2)

    # ---- Apply now / Save to mouse only when they would change something ----------------
    def test_dpi_buttons_follow_the_changes(self):
        app = self.start(FakeMouse())
        self.assertFalse(app.apply_live_btn.enabled)        # the window shows what the mouse uses
        self.assertTrue(app.save_btn.enabled)               # nothing saved by the app yet: unknown
        app.stage_rows[0].set_dpi(1200)
        pump(app.root)
        self.assertTrue(app.apply_live_btn.enabled)
        self.assertEqual(app._tips["dpi_apply"], A.TIPS["dpi_apply"])
        app.stage_rows[0].set_dpi(400)                       # back to what the mouse has
        pump(app.root)
        self.assertFalse(app.apply_live_btn.enabled)
        self.assertEqual(app._tips["dpi_apply"], A.TIPS["dpi_apply_same"])

        app.stage_rows[0].set_dpi(1200)
        app.apply_settings_async(save_onboard=False)
        self.assertFalse(app.apply_live_btn.enabled)        # while writing
        self.wait_idle(app)
        self.assertFalse(app.apply_live_btn.enabled)
        self.assertTrue(app.save_btn.enabled)
        app.apply_settings_async(save_onboard=True)
        self.wait_idle(app)
        self.assertFalse(app.apply_live_btn.enabled)
        self.assertFalse(app.save_btn.enabled)
        self.assertEqual(app._tips["dpi_save"], A.TIPS["dpi_save_same"])
        # the saved table is remembered for the next start
        self.assertTrue(A.MouseMemory().matches("dpi_saved", A.table_fingerprint(self.mouse.table)))

        app.polling_var.set(4000)
        app.dpi_ui_changed()
        pump(app.root)
        self.assertTrue(app.apply_live_btn.enabled and app.save_btn.enabled)

    def test_unsaved_changes_are_shown_and_can_be_reset(self):
        app = self.start(FakeMouse())
        perf, page = app.performance_page, app.lighting_page
        nav = {item.page_index: item for item in app.sidebar.items}
        app.select_page(A.PAGE_PERFORMANCE)
        pump(app.root)
        self.assertFalse(perf.reset_btn.winfo_manager())
        app.stage_rows[0].set_dpi(1200)
        pump(app.root)
        self.assertEqual(app._status, (A.UNSAVED, "warn"))        # not "Synced" any more
        self.assertTrue(perf.reset_btn.winfo_manager())
        self.assertFalse(nav[A.PAGE_PERFORMANCE].pending)          # its page is the one open
        app.select_page(A.PAGE_LIGHTING)
        pump(app.root)
        self.assertTrue(nav[A.PAGE_PERFORMANCE].pending)           # left with changes: amber dot
        self.assertNotEqual(app._status[0], A.UNSAVED)
        app.select_page(A.PAGE_PERFORMANCE)
        pump(app.root)
        self.assertEqual(app._status[0], A.UNSAVED)
        app.reset_dpi_ui()
        pump(app.root)
        self.assertEqual(app.stage_rows[0].dpi, 400)                # as the mouse has it
        self.assertFalse(app._dpi_dirty or perf.reset_btn.winfo_manager() or nav[A.PAGE_PERFORMANCE].pending)
        self.assertTrue(app._status[0].startswith("Synced"))
        # an error is not covered by the notice
        app.stage_rows[0].set_dpi(1200)
        app._set_status("Write failed: test", kind="error")
        app._update_actions()
        self.assertEqual(app._status[1], "error")
        app.reset_dpi_ui()

        # Lighting: Reset puts back the effect last seen on the mouse, even a deleted preset
        app.lighting_apply(save=False)
        self.wait_idle(app)
        app.select_page(A.PAGE_LIGHTING)
        pump(app.root)
        self.assertFalse(page.reset_btn.winfo_manager())
        before = app.light_cfg.active.copy()
        page._on_effect("breathing" if before.effect != "breathing" else "wave")
        pump(app.root)
        self.assertTrue(app._light_dirty and page.reset_btn.winfo_manager())
        app.reset_lighting()
        pump(app.root)
        self.assertEqual(app.light_cfg.active.signature(), before.signature())
        self.assertFalse(app._light_dirty or page.reset_btn.winfo_manager())
        other = next(p for p in app.light_cfg.presets if p.id != before.id)
        page.select_preset(other.id)
        page.delete_preset(before.id)
        pump(app.root)
        app.reset_lighting()
        pump(app.root)
        self.assertEqual(app.light_cfg.active_id, before.id)
        self.assertEqual(app.light_cfg.active.signature(), before.signature())

    def test_buttons_are_disabled_without_a_mouse(self):
        app = self.start(FakeMouse(connected=False))
        self.assertFalse(app.apply_live_btn.enabled or app.save_btn.enabled)
        self.assertFalse(app.lighting_page.apply_btn.enabled or app.lighting_page.save_btn.enabled)
        self.assertEqual(app._tips["dpi_save"], "Connect the mouse first.")

    def test_silent_refresh_shows_a_stage_switched_on_the_mouse(self):
        app = self.start(FakeMouse())
        self.mouse.table.active_stage = 3                   # DPI button pressed on the mouse
        app.refresh_async(silent=True)
        self.wait_idle(app)
        self.assertEqual(app.active_stage_var.get(), 3)
        self.assertFalse(app.apply_live_btn.enabled)
        # ...but never over edits that are not applied yet
        app.stage_rows[0].set_dpi(1500)
        self.mouse.table.active_stage = 0
        app.refresh_async(silent=True)
        self.wait_idle(app)
        self.assertEqual(app.stage_rows[0].dpi, 1500)
        self.assertEqual(app.active_stage_var.get(), 3)

    def test_lighting_buttons_follow_the_changes(self):
        app = self.start(FakeMouse())
        page = app.lighting_page
        self.assertTrue(page.apply_btn.enabled)              # what the mouse plays is not known yet
        app.lighting_apply(save=False)
        self.wait_idle(app)
        self.assertFalse(page.apply_btn.enabled)
        self.assertTrue(page.save_btn.enabled)
        app.lighting_apply(save=True)
        self.wait_idle(app)
        self.assertFalse(page.apply_btn.enabled or page.save_btn.enabled)
        self.assertEqual(page._tips["save"], A.TIPS["light_save_same"])
        # brightness is written live while dragging: Apply stays off, Save comes back
        app.light_cfg.brightness = 40
        app.lighting_changed("brightness_final")
        self.wait_idle(app)
        self.assertFalse(page.apply_btn.enabled)
        self.assertTrue(page.save_btn.enabled)
        # another effect: both again
        page._on_effect("breathing" if app.light_cfg.active.effect != "breathing" else "wave")
        pump(app.root)
        self.assertTrue(page.apply_btn.enabled and page.save_btn.enabled)

    def test_lighting_effect_is_recognized_after_a_restart(self):
        app = self.start(FakeMouse())
        app.lighting_apply(save=True)
        self.wait_idle(app)
        app.light_cfg.brightness = 100                      # what FakeMouse.read_lighting reports
        live = A.lighting_target(app.light_cfg)
        app._set_light_live(None)
        app._reconcile_light_live(LightingState(mode=LIGHT_MODE_FRAMES, speed=live["speed"], brightness=100))
        self.assertEqual(A.lighting_key(app._light_live), A.lighting_key(live))
        app._reconcile_light_live(LightingState(mode=0, speed=0, brightness=0))
        self.assertEqual(app._light_live, {"on": False})

    # ---- 2.4 GHz link events, and no error when the dongle does not answer -----------------
    def test_link_lost_shows_asleep_without_asking_the_mouse(self):
        with mock.patch.object(A, "LINK_LOST_GRACE_MS", 60), mock.patch.object(A, "LINK_BACK_DELAY_MS", 30):
            app = self.start(FakeMouse(wireless=True))
            self.assertFalse(app.asleep)
            mark = len(self.mouse.calls)
            threading.Thread(target=app._on_link_event, args=(False,)).start()    # from the watcher thread
            self.assertTrue(pump(app.root, 2, until=lambda: app.asleep))
            self.assertEqual(self.mouse.calls_since(mark), [])                    # nothing sent to the mouse
            self.assertTrue(app.conn_label.endswith("(Asleep)"))
            self.assertFalse(app.save_btn.enabled)
            self.assertIn("asleep", app._tips["dpi_save"])
            app.tray.update.assert_called_with(None, False, True, mock.ANY)       # tray shows zZ
            app._on_link_event(True)
            self.assertTrue(pump(app.root, 2, until=lambda: not app.asleep))
            self.assertIn("read_battery", self.mouse.calls_since(mark))
            self.assertFalse(self.status_is_error(app))

    def test_a_short_link_drop_changes_nothing(self):
        with mock.patch.object(A, "LINK_LOST_GRACE_MS", 300), mock.patch.object(A, "LINK_BACK_DELAY_MS", 20):
            app = self.start(FakeMouse(wireless=True))
            app._link_changed(False)
            pump(app.root, 0.1)
            app._link_changed(True)                         # back within the grace time (re-sync)
            pump(app.root, 0.5)
            self.wait_idle(app)
            self.assertFalse(app.asleep)

    def test_no_reply_is_retried_quietly(self):
        with mock.patch.object(A, "NO_REPLY_RETRY_MS", 30):
            app = self.start(FakeMouse(wireless=True))
            self.mouse.link_script = [None, None]            # re-syncing for two tries
            mark = len(self.mouse.calls)
            app.refresh_async(silent=True)
            self.assertTrue(pump(app.root, 3, until=lambda: self.mouse.calls_since(mark).count("link_state") >= 3
                                 and not app._refresh_inflight))
            self.wait_idle(app)
            self.assertFalse(self.status_is_error(app), self.status(app))
            self.assertNotIn("No reply", self.status(app))
            self.assertFalse(app.asleep)
            self.assertEqual(app._no_reply_count, 0)

    def test_a_mouse_that_never_answers_shows_as_asleep_not_as_an_error(self):
        with mock.patch.object(A, "NO_REPLY_RETRY_MS", 20):
            app = self.start(FakeMouse(wireless=True))
            self.mouse.link = None
            app.refresh_async(silent=False)
            self.assertTrue(pump(app.root, 3, until=lambda: app.asleep), self.status(app))
            self.assertFalse(self.status_is_error(app), self.status(app))
            self.assertIn("not answering", self.status(app))

    def test_asleep_mouse_is_only_asked_whether_it_is_awake(self):
        # The dongle answers that question itself; battery or settings reads would wake the mouse.
        app = self.start(FakeMouse(wireless=True))
        self.mouse.link = False
        mark = len(self.mouse.calls)
        for _ in range(3):
            app.refresh_async(silent=True)
            self.wait_idle(app)
        self.assertTrue(app.asleep)
        self.assertEqual(set(self.mouse.calls_since(mark)), {"ensure_connected", "link_state"})

    def test_stage_color_uses_the_dark_picker(self):
        app = self.start(FakeMouse())
        app.show_window(refresh=False)
        pump(app.root, 0.2)
        row = app.stage_rows[2]
        row._pick_color()
        pump(app.root, 0.1)
        pop = color_picker.current_popover()
        self.assertIsNotNone(pop)
        pop.set_color("#00FFAA")
        pump(app.root)
        self.assertEqual(row.color, (0, 255, 170))
        self.assertTrue(app.apply_live_btn.enabled)
        pop.close(keep=True)
        pump(app.root)
        self.assertEqual(app.light_cfg.recent_colors[0], "#00FFAA")
        app.hide_window()

    def test_settings_go_to_the_temporary_folder(self):
        app = self.start(FakeMouse())
        self.assertTrue(os.environ["APPDATA"].startswith(tempfile.gettempdir()))
        app.light_cfg.brightness = 42
        app._save_light_cfg()
        path = os.path.join(os.environ["APPDATA"], "PulsefireSagaProControl", "lighting.json")
        self.assertTrue(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()
