"""Double-click filter: which mouse button events reach Windows, the hook function, the filter
process, the setting and the tray menu item."""

import ctypes
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from saga_pro import click_filter as CF
from saga_pro import settings as S
from saga_pro.click_filter import LEFT, RIGHT, BACK, FORWARD, Debouncer


def run(deb, events):
    """Feed (button, 'd'/'u', ms) events; return the ones that went through."""
    return [(b, k, t) for b, k, t in events if deb.event(b, k == "d", t)]


class DebouncerTests(unittest.TestCase):
    def test_normal_clicks_all_go_through(self):
        deb = Debouncer()
        events = []
        t = 0.0
        for _ in range(20):                       # 9 clicks a second, held 60 ms
            events += [(LEFT, "d", t), (LEFT, "u", t + 60)]
            t += 110
        self.assertEqual(run(deb, events), events)
        self.assertEqual(deb.blocked, 0)

    def test_a_fast_human_double_click_goes_through(self):
        deb = Debouncer()
        events = [(LEFT, "d", 0), (LEFT, "u", 45), (LEFT, "d", 85), (LEFT, "u", 130)]
        self.assertEqual(run(deb, events), events)

    def test_bounce_when_pressed_gives_one_click_held_down(self):
        # The switch closes, opens and closes again within a millisecond, then stays down.
        deb = Debouncer()
        out = run(deb, [(LEFT, "d", 0), (LEFT, "u", 0.3), (LEFT, "d", 0.6), (LEFT, "u", 0.8),
                        (LEFT, "d", 1.1), (LEFT, "u", 300)])
        self.assertEqual(out, [(LEFT, "d", 0), (LEFT, "u", 300)])
        self.assertEqual(deb.blocked, 2)
        self.assertEqual(deb.due(1000), [])        # nothing left to send

    def test_bounce_when_released_gives_one_click(self):
        deb = Debouncer()
        out = run(deb, [(LEFT, "d", 0), (LEFT, "u", 90), (LEFT, "d", 90.5), (LEFT, "u", 91)])
        self.assertEqual(out, [(LEFT, "d", 0), (LEFT, "u", 90)])
        self.assertEqual(deb.blocked, 1)

    def test_the_test_page_case_two_presses_0_6_ms_apart(self):
        deb = Debouncer()
        out = run(deb, [(LEFT, "d", 1000.0), (LEFT, "u", 1000.3), (LEFT, "d", 1000.6), (LEFT, "u", 1080)])
        self.assertEqual([k for _, k, _ in out], ["d", "u"])

    def test_a_very_short_real_press_is_released_a_moment_later(self):
        deb = Debouncer()
        self.assertEqual(run(deb, [(LEFT, "d", 0), (LEFT, "u", 3)]), [(LEFT, "d", 0)])
        self.assertEqual(deb.next_due(), 3 + CF.REPRESS_MS)
        self.assertEqual(deb.due(10), [])
        self.assertEqual(deb.due(3 + CF.REPRESS_MS), [LEFT])     # the button never stays down
        self.assertIsNone(deb.next_due())
        self.assertEqual(run(deb, [(LEFT, "d", 200), (LEFT, "u", 260)]), [(LEFT, "d", 200), (LEFT, "u", 260)])

    def test_buttons_are_independent(self):
        deb = Debouncer()
        out = run(deb, [(LEFT, "d", 0), (LEFT, "u", 50), (RIGHT, "d", 55), (RIGHT, "u", 100),
                        (BACK, "d", 101), (BACK, "u", 150), (FORWARD, "d", 151), (FORWARD, "u", 200)])
        self.assertEqual(len(out), 8)

    def test_a_release_it_never_saw_does_not_eat_the_next_click(self):
        deb = Debouncer()
        run(deb, [(LEFT, "d", 0)])                 # the release went elsewhere (hook not running)
        self.assertTrue(deb.event(LEFT, True, 5000))
        self.assertTrue(deb.event(LEFT, False, 5080))


class HookFunctionTests(unittest.TestCase):
    def setUp(self):
        self.passed = []
        self.deb = Debouncer()
        self.now = [0.0]
        self.proc = CF.make_hook_proc(self.deb, lambda h, c, w, l: self.passed.append(w) or 0, None,
                                      clock=lambda: self.now[0] / 1000.0)
        self.data = CF.MSLLHOOKSTRUCT()

    def send(self, msg, ms, injected=False, xbutton=0):
        self.now[0] = ms
        self.data.flags = CF.LLMHF_INJECTED if injected else 0
        self.data.mouseData = xbutton << 16
        return self.proc(CF.HC_ACTION, msg, ctypes.addressof(self.data))

    def test_drops_the_bounce_and_passes_the_rest(self):
        self.assertEqual(self.send(0x0200, 0), 0)                     # mouse movement
        self.assertEqual(self.send(CF.WM_LBUTTONDOWN, 1), 0)
        self.assertEqual(self.send(CF.WM_LBUTTONUP, 50), 0)
        self.assertEqual(self.send(CF.WM_LBUTTONDOWN, 51), 1)          # 1 ms after the release: dropped
        self.assertEqual(self.send(CF.WM_LBUTTONUP, 52), 1)
        self.assertEqual(self.passed, [0x0200, CF.WM_LBUTTONDOWN, CF.WM_LBUTTONUP])

    def test_side_buttons_and_injected_events(self):
        self.send(CF.WM_XBUTTONDOWN, 0, xbutton=2)
        self.send(CF.WM_XBUTTONUP, 40, xbutton=2)
        self.assertEqual(self.send(CF.WM_XBUTTONDOWN, 41, xbutton=2), 1)     # forward bounces
        self.assertEqual(self.send(CF.WM_XBUTTONDOWN, 42, xbutton=1), 0)     # back is another button
        self.assertEqual(self.send(CF.WM_LBUTTONDOWN, 43, injected=True), 0)
        self.assertEqual(self.send(CF.WM_LBUTTONDOWN, 44, injected=True), 0)  # other programs' clicks pass

    def test_other_hook_codes_pass_untouched(self):
        self.send(CF.WM_LBUTTONDOWN, 0)
        self.send(CF.WM_LBUTTONUP, 30)
        self.assertEqual(self.proc(-1, CF.WM_LBUTTONDOWN, ctypes.addressof(self.data)), 0)
        self.assertEqual(self.passed[-1], CF.WM_LBUTTONDOWN)

    def test_input_structure_size_matches_windows(self):
        self.assertEqual(ctypes.sizeof(CF.INPUT), 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class FilterProcessTests(unittest.TestCase):
    def test_ends_with_the_app(self):
        """The hook process says it is ready and ends by itself when its app ends (crash included)."""
        app = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(2)"])
        self.addCleanup(app.kill)
        child = subprocess.Popen([sys.executable, "-m", "saga_pro.click_filter", "--parent", str(app.pid)],
                                 cwd=CF.PACKAGE_PARENT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 creationflags=CF.CREATE_NO_WINDOW)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        self.assertEqual(child.stdout.readline().strip(), "ready")
        child.communicate(timeout=15)
        self.assertEqual(child.returncode, 0)

    def test_unknown_app_process(self):
        out = subprocess.run([sys.executable, "-m", "saga_pro.click_filter", "--parent", "0"],
                             cwd=CF.PACKAGE_PARENT, capture_output=True, text=True, timeout=30,
                             creationflags=CF.CREATE_NO_WINDOW)
        self.assertEqual(out.returncode, 2)

    def test_start_stop_and_unexpected_exit(self):
        events = []
        p = CF.ClickFilterProcess(lambda: events.append("ready"), lambda n: events.append(n),
                                  lambda code, err: events.append(("exit", code)))
        p.start()
        self.addCleanup(p.stop)
        deadline = time.monotonic() + 15
        while "ready" not in events and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(events, ["ready"])
        self.assertTrue(p.running)
        p.start()                                     # already running: nothing new
        p.stop()
        time.sleep(0.5)
        self.assertFalse(p.running)
        self.assertEqual(events, ["ready"])           # stopped on purpose: no exit callback

        broken = CF.ClickFilterProcess(lambda: None, lambda n: None, lambda code, err: events.append(("exit", code)),
                                       python=sys.executable)
        with mock.patch.object(CF.os, "getpid", return_value=0):     # no such app: ends at once
            broken.start()
        deadline = time.monotonic() + 15
        while events[-1] == "ready" and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(events[-1], ("exit", 2))


class SettingTests(unittest.TestCase):
    def test_off_by_default_and_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "settings.json")
            s = S.Settings(path)
            self.assertFalse(s.get("click_filter"))
            s.set("click_filter", True)
            self.assertTrue(S.Settings(path).get("click_filter"))
            with self.assertRaises(ValueError):
                s.set("click_filter", 1)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class TrayItemTests(unittest.TestCase):
    def test_menu_item_checked_and_calls_back(self):
        from saga_pro.ui import tray_icon as T
        chosen = []
        tray = T.WindowsTrayIcon(on_open=lambda: None, on_refresh=lambda: None, on_select_dpi=lambda i: None,
                                 on_select_polling=lambda r: None, on_toggle_startup=lambda: None,
                                 on_exit=lambda: None,
                                 get_menu_spec=lambda: T.TrayMenuSpec("", [], [], False, click_filter=True),
                                 on_toggle_click_filter=lambda: chosen.append("filter"))
        tray._hwnd = 1
        appended = []
        with mock.patch.object(T.user32, "TrackPopupMenu", return_value=tray.ID_CLICK_FILTER), \
                mock.patch.object(T.user32, "AppendMenuW", side_effect=lambda *a: appended.append(a) or 1), \
                mock.patch.object(T.user32, "SetForegroundWindow"), mock.patch.object(T.user32, "PostMessageW"):
            tray._show_context_menu()
        self.assertEqual(chosen, ["filter"])
        item = [a for a in appended if a[3] == "Double-click filter"]
        self.assertEqual(len(item), 1)
        self.assertTrue(item[0][1] & T.MF_CHECKED)


if __name__ == "__main__":
    unittest.main()
