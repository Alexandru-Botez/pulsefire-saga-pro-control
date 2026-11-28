"""The real windows driven with Tk events, against a fake mouse (no hardware, no tray icon,
settings in a temporary folder). Any exception inside a Tk callback fails the test."""

import copy
import os
import tempfile
import time
import tkinter as tk
import traceback
import unittest
from unittest import mock

import app as A
from hid_win32 import DetectedDevice, DeviceNotFoundError, LightingState
from lighting import QUICK_COLORS, LightingConfig
from lighting_page import PREVIEW_IMAGE_HEIGHT, LightingPage
from protocol import DpiStage, DpiTable, BatteryInfo, ChargeStatus, LIGHT_MODE_FRAMES, LIVE_SLOT, SAVED_SLOT
from widgets import Ui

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
        self.page = LightingPage(self.root, self.ui, self.ctl, self.cfg, photo, A.LEFT_WIDTH, A.RIGHT_WIDTH,
                                 A.COLUMN_GAP, A.CARD_PAD_X, A.ACTIONS_LIVE_WIDTH, A.SECTION_GAP)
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
        return x + d / 2, self.ui.px(17)

    def test_clicking_a_quick_color_sets_it(self):
        # Regression: this click closed the app (ColorEditor overwrote Tk's _root).
        self.select("Crimson")
        click(self.page.colors, *self.swatch("quick", 1))
        pump(self.root)
        self.assertEqual(self.cfg.active.colors[0], QUICK_COLORS[1])
        self.assertIn("preset", self.ctl.changes)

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
    """Stands in for SagaProDevice: answers like a wired Saga Pro and records every write."""

    def __init__(self, connected: bool = True) -> None:
        self.connected = connected
        self.writes = []
        self.table = DpiTable(1000, 1, [DpiStage(400, (255, 0, 0)), DpiStage(800, (0, 0, 255)),
                                        DpiStage(1600, (255, 255, 0)), DpiStage(3200, (0, 255, 0)),
                                        DpiStage(6400, (255, 255, 255), enabled=False)])

    def _check(self) -> None:
        if not self.connected:
            raise DeviceNotFoundError("no mouse (test)")

    def ensure_connected(self) -> DetectedDevice:
        self._check()
        return DetectedDevice("test", 0x03F0, 0x04BF, "Pulsefire Saga Pro", 0xFF13, 64, 64)

    def is_awake(self) -> bool:
        self._check()
        return True

    def read_battery(self) -> BatteryInfo:
        self._check()
        return BatteryInfo(level=76, charge=ChargeStatus.NOT_CHARGING, temperature_c=25, voltage_mv=3900)

    def read_dpi_table(self, slot: int = LIVE_SLOT) -> DpiTable:
        self._check()
        return copy.deepcopy(self.table)

    def write_dpi_table(self, table: DpiTable, save_to_onboard: bool = True) -> DpiTable:
        self._check()
        self.writes.append(("dpi", save_to_onboard))
        self.table = copy.deepcopy(table)
        return copy.deepcopy(table)

    def read_lighting(self, slot: int = LIVE_SLOT) -> LightingState:
        self._check()
        return LightingState(mode=LIGHT_MODE_FRAMES, speed=50, brightness=100)

    def upload_frames(self, frames, speed, slot=LIVE_SLOT, progress=None) -> None:
        self._check()
        for i in range(len(frames)):
            if progress is not None:
                progress((i + 1) / len(frames))
        self.writes.append(("frames", slot, len(frames), speed))

    def write_brightness(self, percent: int, slot: int = LIVE_SLOT) -> None:
        self._check()
        self.writes.append(("brightness", slot, percent))

    def lights_off(self, slot: int = LIVE_SLOT) -> None:
        self._check()
        self.writes.append(("off", slot))

    def send_live_color(self, color) -> None:
        self._check()

    def close(self) -> None:
        pass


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

    def test_settings_go_to_the_temporary_folder(self):
        app = self.start(FakeMouse())
        self.assertTrue(os.environ["APPDATA"].startswith(tempfile.gettempdir()))
        app.light_cfg.brightness = 42
        app._save_light_cfg()
        path = os.path.join(os.environ["APPDATA"], "PulsefireSagaProControl", "lighting.json")
        self.assertTrue(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()
