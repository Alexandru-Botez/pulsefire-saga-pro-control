"""The window's sidebar and pages, the DPI scale and the tray panel (with a fake mouse)."""

import time
import types
import tkinter as tk
import unittest
from unittest import mock

from saga_pro import app as A
from saga_pro.battery_estimate import BatteryHistory
from saga_pro.device.protocol import ChargeStatus
from saga_pro.ui import motion
from saga_pro.ui import tray_panel as TP
from saga_pro.ui import battery_page as BP
from saga_pro.ui.dpi_scale import DpiScale
from saga_pro.ui.widgets import Ui
from tests import test_ui
from tests.test_ui import HAVE_TK, FakeMouse, TkErrors, click, drag, pump

# The app harness of test_ui (its class itself is not imported, or its tests would run twice)
APP_HARNESS = dict(start=test_ui.AppTests.start, tearDown=test_ui.AppTests.tearDown,
                   wait_idle=test_ui.AppTests.wait_idle)


@unittest.skipUnless(HAVE_TK, "Tk is not available")
class DpiScaleTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.errors = TkErrors(self.root)
        self.ui = Ui(self.root)
        self.changes = []
        self.scale = DpiScale(self.root, self.ui, 700, lambda i, d, final: self.changes.append((i, d, final)))
        self.scale.pack()
        self.stages = [(400, "#FF0000", True), (800, "#0000FF", True), (1600, "#FFFF00", True),
                       (3200, "#00FF00", True), (6400, "#FFFFFF", False)]
        self.scale.set_stages(self.stages, 1)
        pump(self.root, 0.1)

    def tearDown(self):
        self.assertEqual(self.errors.errors, [])

    def test_markers_sit_on_a_log_scale(self):
        xs = [self.scale.marker_x(i) for i in range(5)]
        steps = [b - a for a, b in zip(xs, xs[1:])]
        for s in steps:                                   # each stage doubles: equal steps
            self.assertAlmostEqual(s, steps[0], delta=1.0)
        self.assertEqual(self.scale._dpi(xs[2]), 1600)

    def test_dragging_a_marker_changes_that_stage_only(self):
        y = self.ui.px(44)
        drag(self.scale, self.scale.marker_x(3), y, self.scale.marker_x(3) + self.ui.px(40))
        self.assertTrue(self.changes)
        self.assertTrue(all(i == 3 for i, _, _ in self.changes))
        self.assertTrue(self.changes[-1][2])                         # the release is final
        self.assertGreater(self.changes[-1][1], 3200)
        self.assertEqual(self.scale._dpi(self.scale.marker_x(3)), self.changes[-1][1])
        self.assertEqual(self.scale._active, 1)                      # still the active stage

    def test_a_click_on_a_marker_makes_it_active(self):
        activated = []
        self.scale._on_activate = activated.append
        y = self.ui.px(44)
        x = self.scale.marker_x(2)
        drag(self.scale, x, y, x + self.ui.px(2), steps=2)          # a click, the hand shaking a little
        self.assertEqual(activated, [2])
        self.assertEqual(self.changes, [])                           # its DPI stays as it was
        click(self.scale, self.scale.marker_x(2), self.ui.px(100))  # under the ticks: not on a marker
        self.assertEqual(activated, [2])
        self.scale._focus_idx = 3
        self.scale._activate(self.scale._focus_idx)                  # Enter
        self.assertEqual(activated, [2, 3])

    def test_ticks_light_up_in_a_wave_for_changes_from_outside(self):
        motion.set_animations(True)
        self.addCleanup(motion.set_animations, None)
        stages = list(self.stages)
        stages[1] = (1600, "#0000FF", True)              # typed in the chip, or a quick-set button
        self.scale.set_stages(stages, 1)
        self.assertTrue(self.scale.waving)
        pump(self.root, 0.8)
        self.assertFalse(self.scale.waving)
        self.scale.set_stages(stages, 2)                 # another stage becomes active
        self.assertTrue(self.scale.waving)
        pump(self.root, 0.8)
        high = self.scale._active_pos()
        self.scale.set_stages(stages, 0)                 # down to stage 1: the lit part shrinks back
        low = self.scale._active_pos()
        seen = []
        pump(self.root, 0.8, until=lambda: seen.append(self.scale._lit) or not self.scale.waving)
        seen = [p for p in seen if p is not None]
        self.assertTrue(seen)
        self.assertTrue(all(low - 1e-9 <= p <= high + 1e-9 for p in seen), seen)   # never from the left again
        self.assertEqual(seen, sorted(seen, reverse=True))
        self.scale.set_stages(stages, 2)
        pump(self.root, 0.8)
        y = self.ui.px(44)                               # dragging the active marker: no wave
        drag(self.scale, self.scale.marker_x(2), y, self.scale.marker_x(2) + self.ui.px(30))
        dpi = self.changes[-1][1]
        stages[2] = (dpi, "#FFFF00", True)
        self.scale.set_stages(stages, 2)                 # the page draws the same value back
        self.assertFalse(self.scale.waving)

    def test_ticks_are_brightest_at_the_active_value(self):
        self.scale._paint_ticks()
        styles = self.scale._tick_style
        act = round(self.scale._active_pos() * 120)
        colors = [c for c, _h in styles]
        self.assertEqual(colors[act], "#F2F2F5")
        lum = lambda c: sum(int(c[i:i + 2], 16) for i in (1, 3, 5))
        self.assertGreater(lum(colors[act - 1]), lum(colors[act - 10]))   # fades out to the left
        self.assertGreater(styles[act + 1][1], styles[act + 5][1])        # taller right at the value

    def test_a_press_away_from_the_markers_does_nothing(self):
        x = (self.scale.marker_x(1) + self.scale.marker_x(2)) / 2
        click(self.scale, x, self.ui.px(44))
        self.assertEqual(self.changes, [])

    def test_keyboard_moves_the_active_marker(self):
        self.scale.focus_force()
        pump(self.root, 0.05)
        self.scale._nudge(1)
        self.assertEqual(self.changes[-1], (1, 850, True))
        self.scale._nudge(-10)
        self.assertEqual(self.changes[-1], (1, 350, True))
        self.scale._cycle(1)                    # Up: the next marker by DPI (stage 1 is at 400 now)
        self.scale._nudge(1)
        self.assertEqual(self.changes[-1], (0, 450, True))

    def test_close_labels_go_on_two_rows(self):
        self.scale.set_stages([(800, "#FF0000", True), (850, "#0000FF", True), (1600, "#FFFF00", True),
                               (3200, "#00FF00", True), (6400, "#FFFFFF", True)], 0)
        rows = self.scale._label_rows()
        self.assertNotEqual(rows[0], rows[1])


@unittest.skipUnless(HAVE_TK, "Tk is not available")
class WindowPagesTests(unittest.TestCase):
    start = APP_HARNESS["start"]
    tearDown = APP_HARNESS["tearDown"]
    wait_idle = APP_HARNESS["wait_idle"]

    def test_sidebar_switches_pages(self):
        app = self.start(FakeMouse())
        app.show_window(refresh=False)
        pump(app.root, 0.2)
        self.assertTrue(app.sidebar.items[0].selected)
        click(app.sidebar.items[2], 20, 10)                          # Battery
        pump(app.root, 0.05)
        self.assertEqual(app.page_var.get(), A.PAGE_BATTERY)
        self.assertTrue(app.sidebar.items[2].selected and not app.sidebar.items[0].selected)
        app.root.event_generate("<Control-Key-2>")
        pump(app.root, 0.05)
        self.assertEqual(app.page_var.get(), A.PAGE_LIGHTING)
        self.assertTrue(app.lighting_page._visible)
        app.select_page(A.PAGE_SETTINGS)
        self.assertFalse(app.lighting_page._visible)                 # the animation stops
        # The Battery and DPI tiles open their pages
        click(app.sidebar.batt_tile, 20, 20)
        self.assertEqual(app.page_var.get(), A.PAGE_BATTERY)
        click(app.sidebar.dpi_tile, 20, 20)
        self.assertEqual(app.page_var.get(), A.PAGE_DASHBOARD)
        self.assertEqual(app.sidebar.batt_tile.cget("cursor"), "hand2")
        app.hide_window()

    def test_sidebar_shows_the_mouse(self):
        app = self.start(FakeMouse())
        self.assertEqual(app.sidebar.conn_chip.text, "USB-C · wired")
        self.assertEqual(app.sidebar.batt_tile.value, "76%")
        self.assertEqual(app.sidebar.dpi_tile.value, "800")
        self.assertIn(app.sidebar.dpi_tile.sub, ("Stage 2 of 5", "Stage 2"))
        self.assertEqual([i.itemcget(i._text, "text") for i in app.sidebar.items],
                         ["Performance", "Lighting", "Battery", "Settings"])

    def test_connection_names(self):
        from saga_pro.ui.sidebar import short_connection
        self.assertEqual(short_connection("Wired USB-C"), "USB-C · wired")
        self.assertEqual(short_connection("2.4 GHz Wireless"), "2.4 GHz · connected")
        self.assertEqual(short_connection("2.4 GHz Wireless (Asleep)"), "2.4 GHz · asleep")
        self.assertEqual(short_connection("Not Connected"), "Not connected")
        self.assertEqual(short_connection("Searching..."), "Searching")

    def test_sidebar_battery_arrow_and_time(self):
        app = self.start(FakeMouse())
        tile = app.sidebar.batt_tile
        self.assertEqual((tile.arrow, tile.sub), ("▼", "~68 h left"))          # rated, no history yet
        show = test_ui.AppTests.show_battery
        show(self, app, 40, ChargeStatus.CHARGING)
        self.assertEqual((tile.value, tile.arrow, tile.sub), ("40%", "▲", "Charging"))   # just plugged in
        now = time.time()
        with app.battery_history._lock:
            app.battery_history._entries = [[now - (20 - k) * 60, 20 + k, "c", 1] for k in range(21)]
        show(self, app, 40, ChargeStatus.CHARGING)
        self.assertEqual(tile.arrow, "▲")
        self.assertTrue(tile.sub.startswith("Full in ~") or tile.sub.startswith("~"), tile.sub)
        show(self, app, 100, ChargeStatus.FULLY_CHARGED)
        self.assertEqual(tile.arrow, "")
        self.assertIn(tile.sub, ("Fully charged", "Charged"))              # the longest that fits
        with app.state_lock:
            app.asleep = True
        app._sync_ui_from_state(silent=True)
        self.assertEqual((tile.value, tile.arrow, tile.sub), ("zZ", "", ""))

    def test_sidebar_battery_time_fits_the_tile(self):
        from saga_pro.battery_estimate import Estimate
        from saga_pro.ui.sidebar import battery_times
        app = self.start(FakeMouse())
        tile = app.sidebar.batt_tile
        cases = [(ChargeStatus.NOT_CHARGING, Estimate("left", 85 * 3600, "use"), ("~3.5 d left", "~3.5 d")),
                 (ChargeStatus.CHARGING, Estimate("to_full", 25 * 60, "use"), ("Full in ~25 min", "~25 min")),
                 (ChargeStatus.CHARGER_ERROR, None, ("Charger error",))]
        for charge, est, options in cases:
            self.assertEqual(battery_times(charge, est), options)
            tile.set("50%", sub=options)
            self.assertIn(tile.sub, [o[:len(tile.sub)] for o in options])
            self.assertLessEqual(app.ui.measure(tile.sub, "label"), tile._room)

    def test_lighting_editor_fits_and_says_when_colors_are_built_in(self):
        app = self.start(FakeMouse())
        app.show_window(refresh=False)
        app.select_page(A.PAGE_LIGHTING)
        pump(app.root, 0.3)
        page = app.lighting_page
        for key in ("solid", "alternating", "wave", "spectrum", "confetti", "sunrise"):
            page._on_effect(key)
            pump(app.root, 0.1)
            slider = page.speed_slider
            self.assertEqual(slider.winfo_height(), slider.winfo_reqheight(), key)      # not cut off
            self.assertLessEqual(slider.winfo_y() + slider.winfo_height(), page.right_box.winfo_height(), key)
            texts = [page.colors.itemcget(i, "text") for i in page.colors.find_all()
                     if page.colors.type(i) == "text"]
            built_in = key in ("spectrum", "confetti", "sunrise")
            self.assertEqual("Built in" in texts, built_in, key)
        app.hide_window()

    def test_scale_and_chips_edit_the_same_stage(self):
        app = self.start(FakeMouse())
        page = app.performance_page
        page.flush()
        self.assertEqual(page.hero_dpi.text, "800")
        page._on_scale(1, 1200, True)                                # as a drag of stage 2's marker
        page.flush()
        self.assertEqual(app.stage_rows[1].dpi, 1200)
        self.assertEqual(app.stage_rows[1].dpi_text.get(), "1200")
        self.assertEqual(page.hero_dpi.text, "1,200")
        pump(app.root)
        self.assertTrue(app.apply_live_btn.enabled)
        app.stage_rows[3].set_dpi(4000)                              # typed in the chip
        page.flush()
        self.assertEqual(page.scale._stages[3][0], 4000)
        app.stage_rows[3]._pick_active()                             # a click on the chip
        page.flush()
        self.assertEqual(app.active_stage_var.get(), 3)
        self.assertEqual(page.hero_stage.cget("text"), "DPI · Stage 4 of 5")

    def test_a_typed_dpi_that_is_changed_says_why(self):
        from saga_pro.ui import performance_page as PP, theme
        app = self.start(FakeMouse())
        chip = app.stage_rows[1]
        chip.dpi_text.set("825")                                     # not a step of 50
        chip._on_field_commit()
        self.assertEqual(chip.dpi, 850)
        self.assertEqual(chip.field.flashing, theme.WARNING)         # an amber outline for a moment
        self.assertIn("825 DPI → 850", app.status_text.cget("text"))
        self.assertIn("steps of 50", app.status_text.cget("text"))
        chip.field._end_flash()
        chip.dpi_text.set("30000")                                   # over the top
        chip._on_field_commit()
        self.assertEqual(chip.dpi, 26000)
        self.assertIn("30,000 DPI → 26,000", app.status_text.cget("text"))
        chip.field._end_flash()
        chip.dpi_text.set("1600")                                    # a good value: nothing to say
        chip._on_field_commit()
        self.assertIsNone(chip.field.flashing)
        self.assertEqual(PP.DPI_RANGE_HINT, "200–26,000 in steps of 50 · wheel or ↑/↓ to step it")

    def test_stage_menu_and_its_shortcuts(self):
        app = self.start(FakeMouse())
        chip = app.stage_rows[2]
        self.assertEqual([label for _g, label, _k, _c, _d in chip.menu_items()],
                         ["Make active", "Change color…", "Copy DPI", "Turn this stage off"])
        chip.copy_dpi()
        self.assertEqual(app.root.clipboard_get(), "1600")
        self.assertIn("Copied 1600 DPI", app.status_text.cget("text"))
        chip.toggle_enabled()                                        # Del
        self.assertFalse(chip.enabled_var.get())
        self.assertEqual(chip.menu_items()[-1][1], "Turn this stage on")
        chip.toggle_enabled()
        chip._pick_active()                                          # Enter
        self.assertEqual(app.active_stage_var.get(), 2)
        app.show_window(refresh=False)
        pump(app.root, 0.1)
        chip.open_menu()                                             # Shift+F10 / Menu key
        self.assertTrue(chip.menu.is_open)
        chip.menu.close()
        self.assertFalse(chip.menu.is_open)
        app.hide_window()

    def test_the_active_outline_stays_visible_with_a_dark_color(self):
        from saga_pro.ui import theme
        from saga_pro.ui.gfx import contrast, readable
        self.assertLess(contrast("#0000FF", theme.SURFACE_2), 3)
        lifted = readable("#0000FF", theme.SURFACE_2)
        self.assertGreaterEqual(contrast(lifted, theme.SURFACE_2), 3)
        r, g, b = int(lifted[1:3], 16), int(lifted[3:5], 16), int(lifted[5:7], 16)
        self.assertTrue(b > r and b > g)                             # still blue
        self.assertEqual(readable("#FFFF00", theme.SURFACE_2), "#FFFF00")   # bright ones stay as they are
        app = self.start(FakeMouse())
        self.assertEqual(app.stage_rows[1].color, (0, 0, 255))      # the mouse keeps the real color

    def test_save_to_mouse_says_saved(self):
        app = self.start(FakeMouse())
        app.stage_rows[0].set_dpi(450)
        pump(app.root)
        self.assertTrue(app.save_btn.enabled)
        app.save_btn._on_key()                                       # Space or Enter on the button
        self.wait_idle(app)
        self.assertEqual(self.mouse.writes.count(("dpi", True)), 1)
        self.assertEqual(app.save_btn.flash_text, "Saved")            # the button says so for a moment
        self.assertEqual(app.save_btn.text, "Save to mouse")
        self.assertFalse(app.save_btn.enabled)

    def test_ambient_clock_sleeps_with_the_window(self):
        motion.set_animations(True)             # whatever Windows' Animation effects say on this PC
        self.addCleanup(motion.set_animations, None)
        app = self.start(FakeMouse())
        self.assertFalse(app.ambient.running)
        app.show_window(refresh=False)
        pump(app.root, 0.3)
        self.assertTrue(app.ambient.running)
        app.hide_window()
        self.assertFalse(app.ambient.running)
        motion.set_animations(False)            # Animation effects off: no breathing at all
        app.show_window(refresh=False)
        pump(app.root, 0.3)
        self.assertFalse(app.ambient.running)
        app.hide_window()

    def test_polling_interval(self):
        app = self.start(FakeMouse())
        page = app.performance_page
        self.assertEqual(page.interval_label.cget("text"), "1 report every 1 ms")
        page.polling_seg._select(5)                                  # 4000 Hz
        self.assertEqual(page.interval_label.cget("text"), "1 report every 0.25 ms")
        pump(app.root)
        self.assertTrue(app.apply_live_btn.enabled)

    def test_battery_page_history(self):
        app = self.start(FakeMouse())
        now = time.time()
        hist = app.battery_history
        with hist._lock:
            hist._entries = [[now - 3 * 86400 + 60 + k * 3600, 90 - k, "d", 1] for k in range(40)]
            t = now - 3 * 86400 + 40 * 3600
            hist._entries += [[t + k * 60, 50 + k, "c", 1] for k in range(51)]
            hist._entries += [[t + 51 * 60, 100, "f", 1], [t + 2 * 3600, 100, "d", 1], [now - 600, 76, "d", 1]]
        app.select_page(A.PAGE_BATTERY)
        page = app.battery_page
        self.assertEqual(page.state_label.cget("text"), "▼ Discharging")
        self.assertEqual(page.drain_tile.texts[1], "22 %/d")          # 63 % in 69 h
        chart = page.chart                                           # 14 days, the line from 3 days ago
        self.assertAlmostEqual(chart.first_data, now - 3 * 86400, delta=86400 / 25)
        self.assertGreater(chart.points, 50)
        today = str(time.localtime(now).tm_mday)
        self.assertIn(today, chart.axis_texts)                       # the calendar: today's number...
        self.assertIn(time.strftime("%b", time.localtime(now)), chart.axis_rows)   # ...and its month
        chart.show_at(chart._x(now - 86400))                         # pointing at yesterday
        self.assertRegex(chart.hover_text, r"^\w{3} \d{1,2} \w{3} · \d\d:\d\d · \d{1,3}%$")
        chart.show_at(chart._x(now - 5 * 86400))                     # before the history: nothing
        self.assertEqual(chart.hover_text, "")
        self.assertEqual(page.tab, "charges")                        # the card under the chart opens on it
        self.assertEqual(page.tab_seg._selected_index(), 1)
        self.assertEqual(len(page.charge_rows), 1)
        date, charge, took, lasted = page.charge_rows[0]
        self.assertEqual((charge, took), ("50% → 100%", "took 50 min"))
        self.assertTrue(lasted.endswith("so far"))
        page.range_seg._select(0)                                    # 7 days
        self.assertEqual(page.chart_title.cget("text"), "Level · last 7 days")

    def check_year(self, page, t, est, day):
        """A year: 12 months folded into 4 rows of 3, this one last with the forecast in the rest
        of it; a click on a row with data opens its months, "1 year" again goes back."""
        page.range_seg._select(4)
        chart = page.chart
        self.assertEqual(page.chart_title.cget("text"), "Level · last year · click a row to open it")
        self.assertEqual(len(chart._rows), 4)
        first = BP._month_start(t, -11)
        self.assertEqual(chart.axis_texts[0], time.strftime("%b %Y", time.localtime(first)))   # 'Jan 2026'
        self.assertEqual(len(chart.axis_texts), 12)
        self.assertTrue(chart.axis_texts[-1].startswith(time.strftime("%b", time.localtime(t))))
        self.assertEqual([r[0] for r in chart._rows], [BP._month_start(first, 3 * k) for k in range(4)])
        self.assertEqual(chart._rows[-1][1], BP._month_start(t, 1))
        self.assertGreater(chart.points, 0)
        with_data = sum(any(c[1] is not None for c in row[4]) for row in chart._rows)
        self.assertEqual(len(chart.find_withtag("open_hint")), with_data)   # a › on the rows that open
        self.assertEqual(chart.forecast, ("left", t + est.seconds <= BP._month_start(t, 1), day))
        last = chart._rows[3]
        x = last[5](t - 86400)                                       # pointing at yesterday, in the last row
        chart.show_at(x, (last[2] + last[3]) / 2)
        self.assertEqual(chart.hover_row, 3)
        self.assertRegex(chart.hover_text, r"^\w{3} \d{1,2} \w{3} · \d\d:\d\d · \d{1,3}%$")
        self.assertEqual(chart.cget("cursor"), "hand2")
        top = chart._rows[0]
        chart.show_at(x, (top[2] + top[3]) / 2)                      # the first row: no data, no click
        self.assertEqual((chart.hover_row, chart.hover_text, chart.cget("cursor")), (0, "", ""))
        chart.open_row(0)
        self.assertIsNone(page.months)
        click = types.SimpleNamespace(x=x, y=(last[2] + last[3]) / 2)
        self.assertIn("_on_click", chart.bind("<Button-1>"))
        chart._on_click(click)                                       # a click on the last row
        self.assertEqual(page.months, last[:2])
        self.assertEqual(page.chart_title.cget("text"), "Level · " + BP.months_label(*last[:2]))
        self.assertEqual(page.back_link.winfo_manager(), "pack")
        self.assertEqual(chart._rows, [])                            # the line, like the 90 days
        self.assertEqual(chart.forecast, ("left", True, f"Empty {day}"))
        seg = page.range_seg                                         # "1 year" clicked again: the year
        self.assertIn("_range_clicked", seg.bind("<Button-1>"))
        click = types.SimpleNamespace(x=seg._x(4) + 5, y=5)
        seg._on_click(click)
        page._range_clicked(click)
        self.assertIsNone(page.months)
        self.assertEqual(len(chart._rows), 4)
        self.assertEqual(page.back_link.winfo_manager(), "")
        chart.open_row(3)
        self.assertIsNotNone(page.months)
        page.back_to_year()                                          # or "← Year"
        self.assertIsNone(page.months)
        chart.open_row(3)
        page.range_seg._select(1)                                    # another range: its days
        self.assertEqual(page.chart_title.cget("text"), "Level · last 14 days")
        page.range_seg._select(4)
        self.assertEqual(len(chart._rows), 4)

    def test_battery_page_bars_forecast_and_health(self):
        app = self.start(FakeMouse())
        now = time.time()
        hist = app.battery_history
        h = 3600
        with hist._lock:      # 4 days ago: lights on, 1 % an hour; since then off, 1 % every 3 h
            hist._entries = [[now - 4 * 86400 + k * h, 100 - k, "d", 1, "bright/std"] for k in range(30)]
            t = now - 4 * 86400 + 30 * h
            hist._entries += [[t + k * 3 * h, 70 - k, "d", 1, "off/std"] for k in range(1, 20)]
            hist._entries += [[t + 57 * h + k * h, 51 - k, "d", 1, "dim/std"] for k in range(1, 3)]
        hist.profile = "off/std"
        app.select_page(A.PAGE_BATTERY)
        page = app.battery_page
        show = test_ui.AppTests.show_battery
        show(self, app, 61, ChargeStatus.NOT_CHARGING)
        page.refresh()                                               # the window is not shown here
        bars = {key: (rate, now_) for key, rate, now_ in page.drain_bars}
        self.assertAlmostEqual(bars["off"][0], 8, delta=0.5)        # 1 % every 3 h
        self.assertAlmostEqual(bars["bright"][0], 24, delta=1.5)    # 1 % an hour
        self.assertEqual((bars["dim"], bars["off"][1], bars["bright"][1]), ((None, False), True, False))
        t = page.drain_tile                                          # a row each: name, bar, %/day or "not yet"
        texts = [t.itemcget(i, "text") for i in t.find_withtag("bars") if t.type(i) == "text"]
        self.assertEqual(texts, ["Off", "8 %/d", "Dim", "learning", "On", "24 %/d"])   # dim: 2 % so far
        self.assertEqual(page.drain_tile.texts[2], "")               # the setting of now: its row, in color
        bars = [i for i in t.find_withtag("bars") if t.type(i) == "image"]
        self.assertEqual(len(bars), 3 + 2)                           # 3 tracks, 2 bars
        widths = [t.bbox(i)[2] - t.bbox(i)[0] for i in bars]
        track = widths[0]
        self.assertAlmostEqual(widths[1] / track, 8 / 30, delta=0.05)     # 0-30 %/day, one bar does not fill it
        self.assertAlmostEqual(widths[4] / track, 24 / 30, delta=0.05)
        self.assertIn("Lights on: 24 %/day", page._drain_tip())
        # ~7.6 days to empty, on the same time scale as the past: past the 35 % of the width a
        # 7-day chart has for it, the line leaves the chart; 30 days fit it, to 0 % and the day
        t = time.time()
        est = hist.estimate(61, ChargeStatus.NOT_CHARGING, app.dpi_table.polling_rate, now=t)
        self.assertAlmostEqual(est.seconds / (61 * 3 * h), 1, delta=0.15)   # 1 % every 3 h, from 61 %
        day = BP.future_label(t + est.seconds, t)
        page.range_seg._select(0)
        self.assertEqual(page.chart.forecast, ("left", False, f"Empty {day} →"))
        page.range_seg._select(2)
        self.assertEqual(page.chart.forecast, ("left", True, f"Empty {day}"))   # the line fading out
        labels = page.chart.find_withtag("forecast_label")              # the day, in the calendar
        self.assertEqual([page.chart.itemcget(i, "text") for i in labels], [day])
        self.assertGreater(page.chart.coords(labels[0])[1], page.chart._plot_h)
        self.assertEqual(page.left_tile.texts[2], f"Empty {day}")       # and under the time left
        self.assertFalse(page.chart._zoomed)
        page.range_seg._select(3)                                    # 90 days: the forecast zoomed in
        self.assertEqual(page.chart_title.cget("text"), "Level · last 90 days")
        self.assertGreater(page.chart.points, 0)
        self.assertEqual(page.chart.forecast, ("left", True, f"Empty {day}"))
        self.assertTrue(page.chart._zoomed)
        self.assertIn(time.strftime("%b", time.localtime(t)), page.chart.axis_rows)   # weeks, the months
        self.check_year(page, t, est, day)
        show(self, app, 61, ChargeStatus.CHARGING)                   # no charge speed known yet
        page.refresh()
        self.assertIsNone(page.chart.forecast)
        # Health, under the chart: no charge yet, the drain with these settings this week only
        page.tab_seg._select(0)                                      # as a click on the switch
        self.assertEqual(page.tab, "health")
        self.assertEqual(page.health_texts, {"cycles": "0.0", "lasts": "--", "trend": "8 %/d",
                                             "caption": "The line fills in week by week"})
        texts = [page.info.itemcget(i, "text") for i in page.info.find_all() if page.info.type(i) == "text"]
        self.assertIn("Charge cycles", texts)
        self.assertIn("Same settings", texts)
        page.show_tab("charges")
        self.assertEqual(page.charge_rows, [])
        texts = [page.info.itemcget(i, "text") for i in page.info.find_all() if page.info.type(i) == "text"]
        self.assertIn("Last charges", texts)
        self.assertNotIn("Charge cycles", texts)                      # one at a time
        page.show_tab("health")
        self.assertEqual(page.tab_seg._selected_index(), 0)

    def test_battery_page_health_line_week_by_week(self):
        app = self.start(FakeMouse())
        now = time.time()
        hist = app.battery_history
        h = 3600
        with hist._lock:      # lights off three weeks: 8 % a day, then 12, then 16; a charge between
            hist._entries = []
            for week, per_pct in enumerate((3 * h, 2 * h, 1.5 * h)):
                t0 = now - (3 - week) * 7 * 86400 + 3600
                hist._entries += [[t0 + k * per_pct, 100 - k, "d", 1, "off/std"] for k in range(30)]
                hist._entries += [[t0 + 30 * per_pct + 60, 100, "f", 1, "off/std"]]
        hist.profile = "off/std"
        app.select_page(A.PAGE_BATTERY)
        page = app.battery_page
        page.show_tab("health")
        self.assertEqual(page.health_texts["caption"], "Too early to tell wear · 3 of 8 weeks")
        box = page.info.bbox("caption")                              # whole: its bottom was cut off
        self.assertLessEqual(box[3], int(page.info.cget("height")) + 1)
        self.assertEqual(page.health_texts["trend"], "8 → 16 %/d")
        self.assertEqual(len(page._spark), 3)                         # a point a week, drawn smooth
        self.assertTrue([i for i in page.info.find_all() if page.info.type(i) == "image"])
        from saga_pro.ui import theme
        self.assertEqual(page.info.itemcget("spark_dot", "fill"), theme.INFO)      # 8 → 16, but only three weeks: no warning
        x, y, t, v = page._spark[1]
        page._on_info_motion(types.SimpleNamespace(x=int(x), y=int(y)))   # pointing at the second week
        self.assertEqual(page.health_hover, "Week of " + time.strftime("%d %b", time.localtime(t)).lstrip("0")
                         + f" · {v:.0f} %/d")
        self.assertEqual(page._info_tip(), "")                       # no hint over the value
        page._show_spark_point(None)
        self.assertEqual(page.info.itemcget("caption", "text"), page.health_texts["caption"])

    def test_battery_page_health_warns_after_eight_weeks(self):
        from saga_pro.ui import theme
        app = self.start(FakeMouse())
        now = time.time()
        hist = app.battery_history
        with hist._lock:      # eight weeks, each using a little more than the one before
            hist._entries = []
            for week in range(8):
                t0, per_pct = now - (8 - week) * 7 * 86400 + 3600, (3 - 0.2 * week) * 3600
                hist._entries += [[t0 + k * per_pct, 100 - k, "d", 1, "off/std"] for k in range(30)]
                hist._entries += [[t0 + 30 * per_pct + 60, 100, "f", 1, "off/std"]]
        hist.profile = "off/std"
        app.select_page(A.PAGE_BATTERY)
        page = app.battery_page
        page.show_tab("health")
        self.assertEqual(page.health_texts["caption"], "Weekly drain with your settings · lower is better")
        self.assertEqual(page.info.itemcget("spark_dot", "fill"), theme.WARNING)

    def test_battery_line_a_short_charge_is_blue_all_the_way_up(self):
        from saga_pro.ui import theme
        from saga_pro.ui.battery_page import LevelChart

        class Layer:
            def __init__(self):
                self.lines = []

            def polyline(self, pts, color, width):
                self.lines.append((color, pts))

        # 6 % on battery, a charge in two columns (45 %, 100 %), then on battery again
        run = [(0, 94, 6, 6, False), (1, 94, 6, 6, False), (2, 55, 6, 60, True),
               (3, 0, 60, 100, True), (4, 0, 100, 100, False), (5, 3, 97, 100, False)]
        layer = Layer()
        LevelChart._stroke(layer, [run], 2)
        self.assertEqual([c for c, _ in layer.lines], [theme.SUCCESS, theme.INFO, theme.SUCCESS])
        self.assertEqual(layer.lines[0][1], [(0, 94), (1, 94)])              # the flat 6 %
        self.assertEqual(layer.lines[1][1], [(1, 94), (2, 55), (3, 0)])      # the whole rise
        self.assertEqual(layer.lines[2][1], [(3, 0), (4, 0), (5, 3)])        # flat at the top, then down

    def test_battery_chart_shows_a_charge_just_begun(self):
        """On 14 days a column is an hour: a 25-minute charge fits in the last one, which stood at
        its middle: the line stopped at 9 % and the forecast started at 34 %."""
        show = test_ui.AppTests.show_battery
        app = self.start(FakeMouse())
        app.show_window(refresh=False)
        now = time.time()
        day = 86400.0
        entries = [[now - 12 * day, 10, "c", 1]]
        entries += [[now - 12 * day + 60 * k, 10 + k, "c", 1] for k in range(1, 90)]
        entries += [[now - 12 * day + 3 * 3600, 100, "f", 1], [now - 12 * day + 4 * 3600, 100, "d", 1]]
        entries += [[now - 11.8 * day + k * 0.12 * day, 99 - k, "d", 1] for k in range(91)]
        entries += [[now - 1500 + 60 * k, 9 + k, "c", 1] for k in range(26)]
        with app.battery_history._lock:
            app.battery_history._entries = entries
        show(self, app, 34, ChargeStatus.CHARGING)
        app.select_page(A.PAGE_BATTERY)
        page = app.battery_page
        for i in range(5):                                           # 7 days to a year
            page.range_seg._select(i)
            pump(app.root, 0.1)
            chart = page.chart
            cols = chart._rows[-1][4] if chart._view is None else chart._view[3]
            self.assertAlmostEqual(cols[-1][1], 34, delta=0.1)       # the line ends at the level now...
            self.assertTrue(cols[-1][4])                             # ...charging
            self.assertEqual(chart.forecast[0], "to_full")           # and goes on from there
        self.assertEqual(page.full_tile.texts[2], "3 h 00 to charge")   # the charge that filled it, not this one
        app.hide_window()

    def test_battery_page_a_charge_that_ended_with_the_pc_off(self):
        """Seen at 19 %, then full 11 hours later: "11 h 15 to charge" was the time the PC was off."""
        app = self.start(FakeMouse())
        app.show_window(refresh=False)
        now = time.time()
        full = now - 7200
        with app.battery_history._lock:
            app.battery_history._entries = [[full - 40000, 18, "c", 1], [full - 39940, 19, "c", 1],
                                            [full, 100, "f", 0], [full + 60, 100, "d", 1]]
        app.select_page(A.PAGE_BATTERY)
        pump(app.root, 0.1)
        page = app.battery_page
        at = time.strftime("%H:%M", time.localtime(full))
        self.assertEqual(page.full_tile.texts[2], f"Full by {at}")
        page.tab_seg._select(1)
        self.assertEqual(page.charge_rows[0][2], f"full by {at}")
        self.assertEqual(page.charge_tags, ["Charged"])              # the app saw it begin
        app.hide_window()

    def test_battery_page_days_with_the_pc_off(self):
        """41 %, the PC off for three and a half days, then full: hatched and named, not a charge."""
        app = self.start(FakeMouse())
        app.show_window(refresh=False)
        now = time.time()
        off, back = now - 85 * 3600, now - 2 * 3600
        hist = app.battery_history
        with hist._lock:
            hist._entries = [[off - k * 5000, 41 + k, "d", 1] for k in range(50, -1, -1)] + [
                [back, 100, "f", 0], [back + 600, 100, "d", 1]]
            hist._gaps = [[off, back, "pc"]]
        app.select_page(A.PAGE_BATTERY)
        page = app.battery_page
        chart = page.chart
        for i in range(5):                                           # 7 days to a year
            page.range_seg._select(i)
            pump(app.root, 0.1)
            cols = [c for row in chart._rows for c in row[4]] if chart._rows else chart._view[3]
            self.assertFalse(any(c[4] for c in cols if c[0] < back - 86400 / 2))    # no charge drawn
            self.assertTrue(any(c[1] is None for c in cols if off < c[0] < back))
            self.assertTrue(chart.gap_labels)
        page.range_seg._select(0)
        pump(app.root, 0.1)
        self.assertEqual(chart.gap_labels, ["PC off · 3 d 11 h"])
        for shift in range(0, 1500, 150):                            # both dots, wherever a column falls
            chart.set_view(hist.level_curve, now - 7 * 86400 + shift, now, now, gaps=hist.gaps())
            self.assertEqual(chart.gap_dots, 2)
        chart.show_at(chart._x(now - 40 * 3600))                     # pointing at it
        self.assertEqual(chart.hover_text, f"PC off 3 d 11 h · {BP.when_label(off)} – {BP.when_label(back)}")
        at = time.strftime("%H:%M", time.localtime(back))
        self.assertEqual(page.full_tile.texts[2], f"Full by {at}")
        self.assertEqual(page.charge_rows[0][1:3], ("41% → 100%", f"full by {at}"))
        self.assertEqual(page.charge_tags, ["PC off"])
        with hist._lock:                                             # a view that starts inside the gap
            hist._entries = [[now - 200 * 3600, 41, "d", 1], [back, 40, "d", 0]]
            hist._gaps = [[now - 200 * 3600, back, "mouse"]]
        page.refresh()
        self.assertTrue(chart.gap_labels[0].startswith("Mouse off · 8 d 6 h"))
        texts = [chart.itemcget(i, "text") for i in chart.find_withtag("plot") if chart.type(i) == "text"]
        self.assertFalse([t for t in texts if t.startswith("No data")])
        app.hide_window()

    def test_battery_page_catches_up_when_the_window_comes_back(self):
        from saga_pro.device.protocol import BatteryInfo
        app = self.start(FakeMouse())
        app.show_window(refresh=False)
        app.select_page(A.PAGE_BATTERY)
        pump(app.root, 0.2)
        page = app.battery_page
        level = lambda: page.now_tile.itemcget(page.now_tile._value, "text")
        app.root.iconify()                                           # minimized...
        pump(app.root, 0.2)
        with app.state_lock:                                         # ...while the level drops
            app.battery = BatteryInfo(level=34, charge=ChargeStatus.NOT_CHARGING, temperature_c=20, voltage_mv=3780)
        app._sync_ui_from_state(silent=True)
        self.assertEqual(app.sidebar.batt_tile.value, "34%")
        self.assertNotEqual(level(), "34%")                          # the page, not seen, waits
        app.root.deiconify()                                         # back from the taskbar
        pump(app.root, 0.3, until=lambda: level() == "34%")
        self.assertEqual(level(), "34%")
        app.hide_window()

    def test_battery_page_goes_through_all_the_charges(self):
        from saga_pro.battery_estimate import Charge
        app = self.start(FakeMouse())
        app.select_page(A.PAGE_BATTERY)
        page = app.battery_page
        page.show_tab("charges")
        now = time.time()
        charges = [Charge(start=now - (k + 1) * 86400, from_level=20, to_level=100, took=3600.0,
                          unplugged=now - (k + 1) * 86400 + 3600, lasted=80000.0) for k in range(7)]
        page._charges, page._now = charges, now
        page._draw_charges(charges, now)
        self.assertEqual(len(page.charge_rows), 3)
        self.assertEqual(page.charge_pager, "1–3 of 7")
        page.scroll_charges(3)                                       # ›
        self.assertEqual(page.charge_pager, "4–6 of 7")
        page.scroll_charges(3)
        self.assertEqual(page.charge_pager, "5–7 of 7")              # the last three
        page._on_info_wheel(types.SimpleNamespace(delta=120))        # wheel up: one newer
        self.assertEqual(page.charge_pager, "4–6 of 7")
        page.scroll_charges(-10)
        self.assertEqual(page.charge_pager, "1–3 of 7")

    def test_battery_page_charge_tags(self):
        """Each kind of charge has its tag, and the longest texts stay clear of each other."""
        from saga_pro.battery_estimate import Charge, Gap
        app = self.start(FakeMouse())
        app.select_page(A.PAGE_BATTERY)
        page = app.battery_page
        page.show_tab("charges")
        now = time.time()
        page._gaps = [Gap(now - 5 * 86400, now - 86000, "mouse")]
        found = now - 86000
        page._draw_charges([Charge(now - 600, 40, 50, None, None, None),
                            Charge(found, 10, 100, None, found, None, found, True),
                            Charge(now - 9 * 86400, 10, 100, None, now - 8 * 86400, 86400.0, now - 8 * 86400, True)],
                           now)
        self.assertEqual(page.charge_tags, ["Charging", "Mouse off", "PC off"])
        c = page.info
        boxes = [c.bbox(i) for i in c.find_all() if c.type(i) == "text" and c.itemcget(i, "text")]
        for y in (30, 54, 78):
            row = sorted(b for b in boxes if app.ui.px(y) <= (b[1] + b[3]) / 2 < app.ui.px(y + 24))
            self.assertGreaterEqual(len(row), 3)
            for a, b in zip(row, row[1:]):
                self.assertLess(a[2], b[0])

    def test_battery_page_rated_estimate_has_no_forecast(self):
        app = self.start(FakeMouse())                                # no history: HyperX's rating
        app.select_page(A.PAGE_BATTERY)
        self.assertEqual(app.battery_page.left_tile.texts[2], "Rated · continuous use")
        self.assertIsNone(app.battery_page.chart.forecast)
        self.assertEqual(app.battery_page.drain_bars, [])

    def test_settings_page_texts(self):
        """No lines under the titles: the DPI indicator, the filter and the log explain themselves
        when pointed at; the version is under the card."""
        app = self.start(FakeMouse())
        page = app.settings_page
        texts = []

        def walk(w):
            if isinstance(w, tk.Label):
                texts.append(w.cget("text"))
            for child in w.winfo_children():
                walk(child)
        walk(page.card)
        for title in ("Start with Windows", "Show DPI on screen", "Low battery notifications",
                      "Notify when fully charged", "Double-click filter", "Diagnostics log"):
            self.assertIn(title, texts)
        self.assertNotIn("Battery notifications", texts)
        for gone in ("Start minimized", "the level on the right", "worn switch", "What the app did",
                     "Pulsefire Saga Pro Control", "new DPI"):
            self.assertFalse([t for t in texts if gone in t], gone)
        self.assertIn("worn switch", page.filter_tip)
        self.assertIn("errors", page.log_tip)
        self.assertEqual(len(page.tiles), 6)                        # an icon for each setting
        self.assertEqual(len(page.info_icons), 4)                   # (i) after the titles with a hint
        perf = []

        def walk_perf(w):
            if isinstance(w, tk.Label):
                perf.append(w.cget("text"))
            for child in w.winfo_children():
                walk_perf(child)
        walk_perf(app.performance_page.frame)
        self.assertFalse([t for t in perf if "on screen" in t])     # only in Settings and the tray now
        self.assertEqual(page.version_label.master, page.frame)
        self.assertTrue(page.version_label.cget("text").startswith("Pulsefire Saga Pro Control "))

    def test_settings_page_shows_the_filter_count(self):
        app = self.start(FakeMouse())
        app.show_window(refresh=False)
        app.select_page(A.PAGE_SETTINGS)
        page = app.settings_page
        self.assertFalse(page.filter_count.winfo_manager())          # filter off
        with mock.patch.object(app.click_filter, "start"):
            app.toggle_click_filter()
        app._click_filter_blocked(3)
        self.assertIn("3", page.filter_count.cget("text"))
        page.frame.update_idletasks()                                # every row fits, the count shown too
        self.assertLessEqual(page.card.winfo_y() + page.card.winfo_reqheight(), page.frame.winfo_height())
        with mock.patch.object(app.click_filter, "stop"):
            app.toggle_click_filter()
        self.assertFalse(page.filter_count.winfo_manager())
        app.hide_window()


@unittest.skipUnless(HAVE_TK, "Tk is not available")
class TrayPanelTests(unittest.TestCase):
    start = APP_HARNESS["start"]
    tearDown = APP_HARNESS["tearDown"]
    wait_idle = APP_HARNESS["wait_idle"]

    def open_panel(self, app):
        # Leave the test runner's focus alone, and do not close the panel when the focus moves on
        # the desktop while the tests run (as it does when someone uses the PC meanwhile)
        with mock.patch.object(tk.Misc, "focus_force"), mock.patch.object(app.tray_panel, "_check_focus"):
            app.tray_panel.toggle()
            pump(app.root, 0.1)
        app.tray_panel._focus_job = None
        self.assertTrue(app.tray_panel.visible)
        return app.tray_panel

    def test_click_opens_and_double_click_opens_the_window(self):
        app = self.start(FakeMouse())
        kwargs = A.WindowsTrayIcon.call_args.kwargs
        with mock.patch.object(tk.Misc, "focus_force"):
            kwargs["on_click"]()
            pump(app.root, 0.1)
            self.assertTrue(app.tray_panel.visible)
            kwargs["on_open"]()                                      # the double click that follows
            pump(app.root, 0.3)
        self.assertFalse(app.tray_panel.visible)
        self.assertTrue(app._window_visible())
        app.hide_window()

    def test_panel_shows_the_mouse(self):
        app = self.start(FakeMouse())
        panel = self.open_panel(app)
        self.assertEqual(panel.level_label.cget("text"), "76%")
        self.assertEqual(panel.cells.lit, 15)
        self.assertEqual([c.text for c in panel.stages], ["400", "800", "1600", "3200"])     # 5 is off
        self.assertEqual(sum(c.winfo_reqwidth() for c in panel.stages) + 3 * app.ui.px(TP.STAGE_GAP),
                         app.ui.px(TP.INNER))                          # the 4 share the whole width
        self.assertEqual(panel.poll_var.get(), 1000)
        self.assertEqual(panel.filter_hint.cget("text"), "Off")
        panel.hide()

    def test_a_stage_that_is_off_is_not_switched_on_from_the_tray(self):
        app = self.start(FakeMouse())
        panel = self.open_panel(app)
        before = list(self.mouse.writes)
        app.quick_set_dpi_stage(4)                                   # stage 5 is off
        self.wait_idle(app)
        self.assertEqual(self.mouse.writes, before)
        self.assertFalse(self.mouse.table.stages[4].enabled)
        self.mouse.table.stages[4].enabled = True                    # switched on in the window
        app.refresh_async()
        self.wait_idle(app)
        self.assertEqual([c.text for c in panel.stages], ["400", "800", "1600", "3200", "6400"])
        panel.hide()

    def test_stage_and_polling_are_written_and_saved(self):
        app = self.start(FakeMouse())
        panel = self.open_panel(app)
        panel._pick_stage(2)
        self.wait_idle(app)
        self.assertEqual(self.mouse.writes[-1], ("dpi", True))
        self.assertEqual(self.mouse.table.active_stage, 2)
        self.assertEqual(panel.stages[2]._state[3], True)            # the panel follows
        panel.poll_seg._select(4)                                    # 2000 Hz
        self.wait_idle(app)
        self.assertEqual(self.mouse.table.polling_rate, 2000)
        panel.hide()

    def test_lights_switch_saves_to_the_mouse(self):
        app = self.start(FakeMouse())
        panel = self.open_panel(app)
        panel.lights_var.set(False)
        panel._on_lights()
        self.wait_idle(app)
        self.assertIn(("off", A.SAVED_SLOT), self.mouse.writes)
        self.assertFalse(app.light_cfg.enabled)
        self.assertFalse(app.lighting_page.enabled_var.get())
        self.assertEqual(panel.lights_hint.cget("text"), "Off")
        panel.hide()

    def test_status_line_says_how_a_change_went(self):
        app = self.start(FakeMouse())
        panel = self.open_panel(app)
        self.assertEqual(panel.note, (TP.REST_TEXT, "rest"))
        self.assertIn("lights", TP.REST_TEXT)                       # the lights switch saves to the mouse too
        panel._pick_polling(500)
        self.assertEqual(panel.note, ("Saving...", "busy"))
        self.wait_idle(app)
        self.assertEqual(panel.note, ("Saved to the mouse", "ok"))
        app._set_status("Synced · 800 DPI · 500 Hz", kind="ok")     # not a result of a change made here
        self.assertEqual(panel.note, ("Saved to the mouse", "ok"))
        panel._begin()
        app._set_status("Write failed: the mouse is asleep · move it to wake it, then try again", kind="error")
        self.assertEqual(panel.note, ("The mouse is asleep · move it to wake it", "error"))
        with mock.patch.object(TP, "ERROR_MS", 30):
            panel._begin()
            app._set_status("Lighting failed: no answer", kind="error")
            pump(app.root, 0.3)
        self.assertEqual(panel.note, (TP.REST_TEXT, "rest"))        # back after a moment
        panel.hide()

    def test_controls_are_off_while_the_mouse_cannot_be_reached(self):
        app = self.start(FakeMouse())
        panel = self.open_panel(app)
        self.assertTrue(all(c.usable for c in panel.stages) and panel.poll_seg.enabled and panel.lights_toggle.enabled)
        with app.state_lock:
            app.asleep = True
        panel.refresh()
        self.assertFalse(any(c.usable for c in panel.stages) or panel.poll_seg.enabled
                         or panel.lights_toggle.enabled)
        with mock.patch.object(app, "quick_set_polling") as polling, mock.patch.object(app, "set_lights") as lights:
            panel.poll_seg._step(1)                                  # keys and clicks do nothing
            panel.poll_seg._on_click(types.SimpleNamespace(x=5, y=5))
            panel.lights_toggle._on_click()
        polling.assert_not_called()
        lights.assert_not_called()
        self.assertEqual(panel.poll_var.get(), 1000)
        self.assertTrue(app.light_cfg.enabled)
        with app.state_lock:
            app.asleep = False
        panel.refresh()
        self.assertTrue(all(c.usable for c in panel.stages) and panel.poll_seg.enabled)
        panel.hide()

    def test_closes_on_escape_and_a_click_on_the_icon_does_not_reopen_it(self):
        app = self.start(FakeMouse())
        panel = self.open_panel(app)
        self.assertTrue(panel.top.bind("<Escape>"))
        panel.hide()                                                 # what Esc and a lost focus do
        self.assertFalse(panel.visible)
        panel.toggle()                                               # the click that closed it
        self.assertFalse(panel.visible)
        panel._closed_at -= 1
        self.open_panel(app)
        panel.hide()

    def test_tray_icon_click_and_double_click(self):
        from saga_pro.ui import tray_icon as T
        calls = []
        tray = T.WindowsTrayIcon(on_open=lambda: calls.append("open"), on_refresh=lambda: None,
                                 on_select_dpi=lambda i: None, on_select_polling=lambda r: None,
                                 on_toggle_startup=lambda: None, on_exit=lambda: None, get_menu_spec=lambda: None,
                                 on_click=lambda: calls.append("click"))
        for event in (T.WM_LBUTTONUP, T.WM_LBUTTONDBLCLK, T.WM_LBUTTONUP, T.WM_LBUTTONUP):
            tray._wndproc(1, T.WM_TRAY, 0, event)
        self.assertEqual(calls, ["click", "open", "click"])         # the up that ends the double click is skipped


if __name__ == "__main__":
    unittest.main()
