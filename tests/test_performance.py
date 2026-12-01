"""
Resource use, measured: start-up time, memory, drawing speed, and what the app costs while it
waits in the tray (CPU, threads, requests to the mouse, the mouse's battery).

Budgets are generous on purpose (CI machines are slow and shared): they catch regressions such
as a leak, a busy loop or a forgotten poll, not small changes. Every measurement is printed,
and on GitHub Actions also written to the job summary as a table.
"""

import ctypes
import gc
import os
import sys
import threading
import time
import tkinter as tk
import tracemalloc
import unittest
from ctypes import wintypes
from unittest import mock

from saga_pro import app as A
from saga_pro.ui import color_picker, icons
from saga_pro.lighting import EFFECTS, Preset, frames_for
from tests.test_ui import HAVE_TK, FakeMouse, TkErrors, pump

# Requests that reach the mouse or the dongle (ensure_connected only lists Windows' devices).
MOUSE_TRAFFIC = {"link_state", "read_battery", "read_dpi_table", "read_lighting", "write_dpi_table",
                 "upload_frames", "write_brightness", "lights_off", "send_live_color"}
WRITES = {"write_dpi_table", "upload_frames", "write_brightness", "lights_off"}
REAL_POLL_MS = A.POLL_INTERVAL_MS

RESULTS = []      # (what, measured, budget, unit)


def record(what: str, value: float, budget: float, unit: str) -> float:
    RESULTS.append((what, value, budget, unit))
    print(f"\n    {what}: {value:.4g} {unit} (budget {budget:g})", end="")
    return value


def tearDownModule():
    if not RESULTS:
        return
    lines = ["### Performance and resource use", "", "| Measurement | Result | Budget |", "|---|---:|---:|"]
    lines += [f"| {w} | {v:.4g} {u} | {b:g} {u} |" for w, v, b, u in RESULTS]
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n\n")


# --------------------------------------------------------------------------- process counters

class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


def memory_mb():
    """(working set, private bytes) of this process in MB."""
    k32 = ctypes.WinDLL("kernel32")
    psapi = ctypes.WinDLL("psapi")
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
    c = PROCESS_MEMORY_COUNTERS()
    c.cb = ctypes.sizeof(c)
    if not psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb):
        raise OSError("GetProcessMemoryInfo failed")
    return c.WorkingSetSize / 2 ** 20, c.PagefileUsage / 2 ** 20


def idle(root: tk.Misc, seconds: float) -> None:
    """Run the main loop with nothing of the test's own in it (pump() checks every 10 ms)."""
    root.after(int(seconds * 1000), root.quit)
    root.mainloop()


def wait_frames(thread: threading.Thread):
    """The innermost threading wait() a thread is blocked in, and its timeout (None = forever)."""
    frame = sys._current_frames().get(thread.ident)
    while frame is not None:
        if frame.f_code.co_name == "wait" and frame.f_code.co_filename.endswith("threading.py"):
            return frame.f_locals.get("timeout", "?")
        frame = frame.f_back
    return "not waiting"


def ms(fn, repeat: int) -> float:
    t0 = time.perf_counter()
    for _ in range(repeat):
        fn()
    return (time.perf_counter() - t0) / repeat * 1000


# --------------------------------------------------------------------------- drawing, no window

class DrawingSpeedTests(unittest.TestCase):
    def test_tray_badge(self):
        # Redrawn whenever the battery level changes, at the taskbar's icon size.
        for n in (16, 24, 32):
            t = ms(lambda: icons.tray_badge(n, 76), 5)
            record(f"Tray badge {n} px", t, 150, "ms")
            self.assertLess(t, 150)

    def test_effect_frames(self):
        # Built for every upload (80 colors per loop).
        worst = max(ms(lambda e=e: frames_for(Preset("x", e.key, speed=50, seed=3)), 5) for e in EFFECTS)
        record("Effect loop (80 colors), slowest effect", worst, 30, "ms")
        self.assertLess(worst, 30)

    def test_apply_save_check(self):
        # Runs after every change in the window; cached per effect.
        cfg = A.LightingConfig()
        A._effect_digest.cache_clear()
        first = ms(lambda: A.lighting_target(cfg), 1)
        again = ms(lambda: A.lighting_target(cfg), 200)
        record("Apply/Save check, new effect", first, 40, "ms")
        record("Apply/Save check, known effect", again, 1, "ms")
        self.assertLess(first, 40)
        self.assertLess(again, 1)


# --------------------------------------------------------------------------- the whole app

@unittest.skipUnless(HAVE_TK and sys.platform == "win32", "needs Tk on Windows")
class AppResourceTests(unittest.TestCase):
    def start(self, mouse: FakeMouse, **patches) -> A.SagaProApp:
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for patcher in [mock.patch.dict(os.environ, {"APPDATA": tmp.name}),
                        mock.patch.object(A, "SagaProDevice", lambda: mouse),
                        mock.patch.object(A, "WindowsTrayIcon")] + \
                       [mock.patch.object(A, k, v) for k, v in patches.items()]:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.mouse = mouse
        # Free the windows of earlier tests here, on the main thread. Otherwise the garbage
        # collector may run inside the refresh thread, and each of their images then waits
        # 1 s for a main loop that will never run again (the refresh misses its deadline).
        gc.collect()
        t0 = time.perf_counter()
        app = A.SagaProApp(start_minimized=True)
        self.addCleanup(app.quit_app)
        self.tk_errors = TkErrors(app.root)
        self.assertTrue(pump(app.root, 5, until=lambda: not app._refresh_inflight and app.battery is not None
                             or app.asleep))
        self.startup_s = time.perf_counter() - t0
        return app

    def tearDown(self):
        errors = getattr(self, "tk_errors", None)
        self.assertEqual(errors.errors if errors else [], [], "exception in a Tk callback")

    def traffic(self, mark: int):
        return [c for c in self.mouse.calls_since(mark) if c in MOUSE_TRAFFIC]

    def test_startup_time_and_memory(self):
        gc.collect()
        ws0, priv0 = memory_mb()
        app = self.start(FakeMouse())
        ws1, priv1 = memory_mb()
        record("Start-up to first reading", self.startup_s * 1000, 3000, "ms")
        record("Memory of the app (working set growth)", ws1 - ws0, 80, "MB")
        record("Memory of the whole process (working set)", ws1, 200, "MB")
        self.assertLess(self.startup_s, 3.0)
        self.assertLess(ws1 - ws0, 80)
        t0 = time.perf_counter()
        app.show_window(refresh=False)
        pump(app.root, 0.01)
        record("Opening the window the first time", (time.perf_counter() - t0) * 1000, 1500, "ms")
        app.hide_window()

    def test_waiting_in_the_tray_costs_nothing(self):
        app = self.start(FakeMouse(wireless=True))
        # the Lighting page selected while hidden must not start the live preview
        app.page_var.set(A.PAGE_LIGHTING)
        app._on_page_change(A.PAGE_LIGHTING)
        pump(app.root, 0.2)
        mark = len(self.mouse.calls)
        threads0 = threading.active_count()
        cpu0, t0 = time.process_time(), time.perf_counter()
        idle(app.root, 2.0)
        cpu = (time.process_time() - cpu0) / (time.perf_counter() - t0) * 100
        record("CPU while waiting in the tray", cpu, 3, "% of a core")
        self.assertLess(cpu, 3)
        self.assertFalse(app.ambient.running, "the LED breathing clock runs with the window hidden")
        self.assertEqual(self.mouse.calls_since(mark), [], "the app talked to the mouse between polls")
        self.assertEqual(threading.active_count(), threads0)
        # the background threads sleep until there is work: no timed wake-ups
        for t in threading.enumerate():
            if t.name in ("lighting", "live-preview"):
                self.assertIsNone(wait_frames(t), f"thread {t.name} wakes up on a timer")
        app.page_var.set(A.PAGE_DASHBOARD)
        app._on_page_change(A.PAGE_DASHBOARD)

    def test_requests_to_the_mouse_per_minute(self):
        # What one 30-second poll sends, scaled to a minute. While the mouse sleeps only the
        # dongle is asked (it answers itself), so the mouse's radio is never woken.
        app = self.start(FakeMouse(wireless=True))
        for asleep in (False, True):
            self.mouse.link = not asleep
            mark = len(self.mouse.calls)
            app._poll_tick()                                  # what the poll timer runs
            self.assertTrue(pump(app.root, 2, until=lambda: not app._refresh_inflight))
            per_min = len(self.traffic(mark)) * 60000 / REAL_POLL_MS
            budget = 2 if asleep else 6
            record(f"Requests to the mouse per minute ({'asleep' if asleep else 'awake'})", per_min, budget, "")
            self.assertLessEqual(per_min, budget)
            if asleep:
                self.assertEqual(set(self.traffic(mark)), {"link_state"})
        self.assertEqual([c for c in self.mouse.calls if c in WRITES], [], "the app changed the mouse by itself")

    def test_poll_interval(self):
        # At most two readings a minute: the mouse's radio stays idle in between.
        self.assertGreaterEqual(REAL_POLL_MS, 30000)

    def test_live_preview_rate_and_stop(self):
        app = self.start(FakeMouse())
        app.show_window(refresh=False)
        app.page_var.set(A.PAGE_LIGHTING)
        app._on_page_change(A.PAGE_LIGHTING)
        # measure only once the window is really shown and the preview is running
        self.assertTrue(pump(app.root, 3, until=lambda: app._window_visible() and app._stream_src is not None),
                        f"the preview did not start (window {app.root.state()})")
        pump(app.root, 0.3)
        mark = len(self.mouse.calls)
        cpu0, t0 = time.process_time(), time.perf_counter()
        idle(app.root, 1.0)
        elapsed = time.perf_counter() - t0
        state = app.root.state()
        cpu = (time.process_time() - cpu0) / elapsed * 100
        rate = self.mouse.calls_since(mark).count("send_live_color") / elapsed
        record("Live preview: colors sent per second", rate, A.LIVE_PREVIEW_FPS + 3, "/s")
        record("CPU with the Lighting page open (animation + live preview)", cpu, 50, "% of a core")
        self.assertLessEqual(rate, A.LIVE_PREVIEW_FPS + 3)
        self.assertGreater(rate, A.LIVE_PREVIEW_FPS / 3, f"window {state} while measuring")
        self.assertLess(cpu, 50)
        # minimized: the animation and the preview pause...
        app.root.iconify()
        pump(app.root, 0.3)
        mark = len(self.mouse.calls)
        cpu0, t0 = time.process_time(), time.perf_counter()
        idle(app.root, 1.0)
        cpu = (time.process_time() - cpu0) / (time.perf_counter() - t0) * 100
        record("CPU with the window minimized on the Lighting page", cpu, 3, "% of a core")
        self.assertEqual(self.mouse.calls_since(mark), [], "the live preview kept running while minimized")
        self.assertLess(cpu, 3)
        # ...and resume when it is restored
        app.root.deiconify()
        pump(app.root, 0.5)
        self.assertIn("send_live_color", self.mouse.calls_since(mark))
        app.hide_window()
        pump(app.root, 0.3)
        mark = len(self.mouse.calls)
        pump(app.root, 0.5)
        self.assertEqual(self.mouse.calls_since(mark), [], "the live preview kept running with the window hidden")

    def test_no_leaks_when_using_the_window(self):
        app = self.start(FakeMouse())
        app.show_window(refresh=False)
        page = app.lighting_page
        presets = [p.id for p in app.light_cfg.presets]

        def cycle(i: int) -> None:
            app.page_var.set(A.PAGE_LIGHTING)
            app._on_page_change(A.PAGE_LIGHTING)
            page.select_preset(presets[i % len(presets)])
            page._on_effect(EFFECTS[i % len(EFFECTS)].key)
            app.stage_rows[i % 5].set_dpi(400 + 50 * (i % 7))
            if i % 4 == 0 and page.preset.spec.colors in ("one", "two"):
                page.colors._pick(0, "well:0")
                pop = color_picker.current_popover()
                if pop is not None:
                    pop.set_color("#%02X8040" % (i * 13 % 256))
                    pop.close(keep=False)
            app.page_var.set(A.PAGE_DASHBOARD)
            app._on_page_change(A.PAGE_DASHBOARD)
            pump(app.root, 0.01)

        for i in range(8):                     # warm-up: fills the image caches
            cycle(i)
        gc.collect()
        images0 = len(app.root.tk.call("image", "names"))
        cached0 = len(app.ui._images)
        threads0 = threading.active_count()
        _ws0, priv0 = memory_mb()
        tracemalloc.start()
        snap0 = tracemalloc.take_snapshot()
        t0 = time.perf_counter()
        n = 40
        for i in range(n):
            cycle(i)
        per_cycle = (time.perf_counter() - t0) / n * 1000
        gc.collect()
        grown = sum(s.size_diff for s in tracemalloc.take_snapshot().compare_to(snap0, "filename")) / 1024
        tracemalloc.stop()
        _ws1, priv1 = memory_mb()
        images1 = len(app.root.tk.call("image", "names"))
        cached1 = len(app.ui._images)
        record("Window use: one round of page, preset, effect and color changes", per_cycle, 800, "ms")
        record(f"Python memory kept after {n} rounds", grown, 512, "KB")
        record(f"Process memory kept after {n} rounds", priv1 - priv0, 12, "MB")
        record(f"Permanent images added after {n} rounds", cached1 - cached0, 5, "")
        record(f"Tk images added after {n} rounds (picked colors, capped at {app.ui.VOLATILE_MAX})",
               images1 - images0, app.ui.VOLATILE_MAX, "")
        self.assertLess(grown, 512)
        self.assertLess(priv1 - priv0, 12)
        # a state seen for the first time may still add one; a leak adds one every round
        self.assertLessEqual(cached1 - cached0, 5, "images of fixed colors keep being added")
        self.assertLessEqual(images1 - images0, app.ui.VOLATILE_MAX)
        self.assertLessEqual(threading.active_count(), threads0 + 1)
        app.hide_window()

    def test_picked_colors_do_not_fill_the_image_cache(self):
        app = self.start(FakeMouse())
        app.show_window(refresh=False)
        row = app.stage_rows[0]
        original = row.color
        row._pick_color()
        pop = color_picker.current_popover()
        self.assertIsNotNone(pop)
        images0 = len(app.root.tk.call("image", "names"))
        for i in range(400):                    # a long drag through 400 shades
            pop.set_color("#%02X%02X40" % (i % 256, (i * 7) % 256))
            app.root.update()
        pop.close(keep=False)
        pump(app.root, 0.05)
        gc.collect()
        added = len(app.root.tk.call("image", "names")) - images0
        record("Tk images added by a 400-shade color drag", added, app.ui.VOLATILE_MAX, "")
        self.assertLessEqual(added, app.ui.VOLATILE_MAX)
        self.assertEqual(row.color, original)          # Esc put the color back
        app.hide_window()

    def test_threads_do_not_pile_up(self):
        app = self.start(FakeMouse())
        base = threading.active_count()
        for _ in range(20):
            app.refresh_async(silent=True)
            pump(app.root, 2, until=lambda: not app._refresh_inflight)
        pump(app.root, 0.1)
        record("Threads after 20 refreshes (extra)", threading.active_count() - base, 1, "")
        self.assertLessEqual(threading.active_count(), base + 1)

    def test_ui_reaction_times(self):
        app = self.start(FakeMouse())
        app.show_window(refresh=False)
        page = app.lighting_page
        app.page_var.set(A.PAGE_LIGHTING)
        app._on_page_change(A.PAGE_LIGHTING)
        pump(app.root, 0.1)
        page.select_preset(next(p.id for p in app.light_cfg.presets if p.effect == "solid"))
        t_open = ms(lambda: (page.colors._pick(0, "well:0"), pump(app.root, 0.001)), 1)
        pop = color_picker.current_popover()
        self.assertIsNotNone(pop)
        w, h = pop.sv.winfo_width(), pop.sv.winfo_height()
        k = {"i": 0}

        def drag_step():
            k["i"] += 1
            pop.sv.event_generate("<B1-Motion>", x=int(w * (k["i"] % 10) / 10), y=int(h / 2), state=0x100)
            app.root.update()

        t_drag = ms(drag_step, 20)
        pop.close(keep=False)
        t_effect = ms(lambda: (page._on_effect("wave" if page.preset.effect != "wave" else "solid"),
                               app.root.update()), 6)
        record("Opening the color picker", t_open, 600, "ms")
        record("Dragging in the color picker (mouse + preview follow)", t_drag, 60, "ms per move")
        record("Switching the effect", t_effect, 150, "ms")
        self.assertLess(t_open, 600)
        self.assertLess(t_drag, 60)
        self.assertLess(t_effect, 150)
        app.hide_window()


if __name__ == "__main__":
    unittest.main()
