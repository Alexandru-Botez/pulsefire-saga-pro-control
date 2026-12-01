"""Battery notifications: when they fire, and the settings file that chooses them."""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from saga_pro import settings as S
from saga_pro.battery_alerts import BatteryAlerts
from saga_pro.device.protocol import ChargeStatus

D, C, F = ChargeStatus.NOT_CHARGING, ChargeStatus.CHARGING, ChargeStatus.FULLY_CHARGED


def kinds(alerts, readings, low=10, full=True):
    """The alerts fired by a series of (level, charge) readings."""
    out = []
    for level, charge in readings:
        a = alerts.check(level, charge, low, full)
        if a:
            out.append((a.kind, a.level))
    return out


class LowBatteryTests(unittest.TestCase):
    def test_fires_once_when_the_level_is_reached(self):
        got = kinds(BatteryAlerts(), [(12, D), (11, D), (10, D), (10, D), (9, D), (8, D)])
        self.assertEqual(got, [("low", 10)])

    def test_each_threshold(self):
        for pct in (5, 10, 15):
            readings = [(level, D) for level in range(20, 0, -1)]
            self.assertEqual(kinds(BatteryAlerts(), readings, low=pct), [("low", pct)], pct)

    def test_off_never_fires(self):
        readings = [(level, D) for level in range(20, 0, -1)]
        self.assertEqual(kinds(BatteryAlerts(), readings, low=0), [])

    def test_already_low_when_the_app_starts(self):
        self.assertEqual(kinds(BatteryAlerts(), [(7, D), (7, D)]), [("low", 7)])

    def test_bouncing_reading_does_not_repeat(self):
        got = kinds(BatteryAlerts(), [(11, D), (10, D), (11, D), (10, D), (12, D), (10, D)])
        self.assertEqual(got, [("low", 10)])

    def test_comes_again_after_a_charge(self):
        got = kinds(BatteryAlerts(), [(10, D), (11, C), (30, C), (12, D), (10, D)])
        self.assertEqual(got, [("low", 10), ("low", 10)])

    def test_comes_again_after_going_well_above(self):
        got = kinds(BatteryAlerts(), [(10, D), (14, D), (10, D)])           # 14 > 10 + 3
        self.assertEqual(got, [("low", 10), ("low", 10)])

    def test_charging_at_a_low_level_does_not_fire(self):
        self.assertEqual(kinds(BatteryAlerts(), [(5, C), (6, C)]), [])

    def test_a_restart_does_not_repeat_it(self):
        # the history says this discharge already went down to 10 %: shown before the restart
        self.assertEqual(kinds(BatteryAlerts(discharge_min=10), [(10, D), (9, D), (8, D)]), [])
        # ...but a charge, or going well above, starts over
        got = kinds(BatteryAlerts(discharge_min=10), [(10, D), (40, C), (11, D), (10, D)])
        self.assertEqual(got, [("low", 10)])
        got = kinds(BatteryAlerts(discharge_min=9), [(30, D), (10, D)])         # charged while closed
        self.assertEqual(got, [("low", 10)])

    def test_reached_the_level_only_now(self):
        got = kinds(BatteryAlerts(discharge_min=12), [(11, D), (10, D)])
        self.assertEqual(got, [("low", 10)])
        got = kinds(BatteryAlerts(discharge_min=10), [(5, D)], low=5)          # a lower level chosen
        self.assertEqual(got, [("low", 5)])


class FullChargeTests(unittest.TestCase):
    def test_fires_when_charging_ends(self):
        got = kinds(BatteryAlerts(), [(97, C), (99, C), (100, F), (100, F)])
        self.assertEqual(got, [("full", 100)])

    def test_fires_at_100_while_still_charging_but_only_once(self):
        got = kinds(BatteryAlerts(), [(99, C), (100, C), (100, F)])
        self.assertEqual(got, [("full", 100)])

    def test_already_full_when_the_app_starts(self):
        self.assertEqual(kinds(BatteryAlerts(), [(100, F), (100, F)]), [])
        self.assertEqual(kinds(BatteryAlerts(), [(100, C), (100, C)]), [])
        # At 100 % but still topping up: told when the charge really ends
        self.assertEqual(kinds(BatteryAlerts(), [(100, C), (100, F)]), [("full", 100)])

    def test_next_charge_fires_again(self):
        got = kinds(BatteryAlerts(), [(99, C), (100, F), (99, D), (98, D), (98, C), (100, F)])
        self.assertEqual(got, [("full", 100), ("full", 100)])

    def test_off(self):
        self.assertEqual(kinds(BatteryAlerts(), [(99, C), (100, F)], full=False), [])

    def test_turned_on_after_the_charge_ended_does_not_fire_late(self):
        alerts = BatteryAlerts()
        self.assertEqual(kinds(alerts, [(99, C), (100, F)], full=False), [])
        self.assertEqual(kinds(alerts, [(100, F)], full=True), [])


class SettingsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "sub", "settings.json")

    def test_defaults(self):
        s = S.Settings(self.path)
        self.assertEqual(s.get("low_battery_alert"), 10)
        self.assertTrue(s.get("full_charge_alert"))
        self.assertFalse(os.path.exists(self.path))            # nothing written until a change

    def test_saved_and_read_back(self):
        s = S.Settings(self.path)
        s.set("low_battery_alert", 15)
        s.set("full_charge_alert", False)
        again = S.Settings(self.path)
        self.assertEqual(again.get("low_battery_alert"), 15)
        self.assertFalse(again.get("full_charge_alert"))

    def test_bad_values_are_refused(self):
        s = S.Settings(self.path)
        for key, value in (("low_battery_alert", 7), ("low_battery_alert", True), ("full_charge_alert", 1)):
            with self.assertRaises(ValueError):
                s.set(key, value)

    def test_broken_or_odd_file_falls_back_to_defaults(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"low_battery_alert": 42, "full_charge_alert": "yes", "other": 1}, f)
        s = S.Settings(self.path)
        self.assertEqual(s.get("low_battery_alert"), 10)
        self.assertTrue(s.get("full_charge_alert"))
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertEqual(S.Settings(self.path).get("low_battery_alert"), 10)

    def test_failed_save_keeps_the_value_for_this_run(self):
        s = S.Settings(self.path)
        with mock.patch.object(S.os, "replace", side_effect=OSError("disk full")), \
                mock.patch.object(S.diagnostics, "log") as log:
            s.set("low_battery_alert", 5)
        self.assertEqual(s.get("low_battery_alert"), 5)
        self.assertIn("Could not save settings.json", log.call_args[0][0])


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class TrayNotificationTests(unittest.TestCase):
    def make_tray(self, **kw):
        from saga_pro.ui import tray_icon as T
        args = dict(on_open=lambda: None, on_refresh=lambda: None, on_select_dpi=lambda i: None,
                    on_select_polling=lambda r: None, on_toggle_startup=lambda: None, on_exit=lambda: None,
                    get_menu_spec=lambda: None)
        args.update(kw)
        return T, T.WindowsTrayIcon(**args)

    def test_notify_sends_a_balloon_on_the_tray_thread(self):
        T, tray = self.make_tray()
        tray._hwnd = 1234
        with mock.patch.object(T.user32, "PostMessageW") as post:
            tray.notify("Mouse battery low: 10%", "Plug in the cable to charge.", warning=True)
        post.assert_called_once_with(1234, T.WM_SHOW_BALLOON, 0, 0)
        sent = []
        with mock.patch.object(T.shell32, "Shell_NotifyIconW",
                               side_effect=lambda op, nid: sent.append((op, nid._obj.uFlags, nid._obj.szInfoTitle,
                                                                       nid._obj.szInfo, nid._obj.dwInfoFlags)) or 1):
            self.assertEqual(tray._wndproc(1234, T.WM_SHOW_BALLOON, 0, 0), 0)
            tray._wndproc(1234, T.WM_SHOW_BALLOON, 0, 0)                 # nothing pending: nothing sent
        self.assertEqual(sent, [(T.NIM_MODIFY, T.NIF_INFO, "Mouse battery low: 10%", "Plug in the cable to charge.",
                                 T.NIIF_WARNING | T.NIIF_RESPECT_QUIET_TIME)])

    def test_alert_menu_ids_do_not_clash_with_polling_rates(self):
        T, tray = self.make_tray()
        alert_ids = {tray.ID_ALERT_BASE + p for p in tray.ALERT_CHOICES}
        polling_ids = {tray.ID_POLL_BASE + r for r in (125, 250, 500, 1000, 2000, 4000, 8000)}
        self.assertFalse(alert_ids & polling_ids)
        self.assertEqual(tuple(tray.ALERT_CHOICES), S.LOW_ALERT_CHOICES)

    def test_menu_choices_call_back(self):
        chosen = []
        T, tray = self.make_tray(on_set_low_alert=chosen.append,
                                 on_toggle_full_alert=lambda: chosen.append("full"),
                                 get_menu_spec=lambda: T.TrayMenuSpec("", [], [], False, low_alert=10))
        tray._hwnd = 1
        appended = []
        for cmd in (tray.ID_ALERT_BASE + 15, tray.ID_ALERT_BASE, tray.ID_FULL_ALERT):
            with mock.patch.object(T.user32, "TrackPopupMenu", return_value=cmd), \
                    mock.patch.object(T.user32, "AppendMenuW", side_effect=lambda *a: appended.append(a) or 1), \
                    mock.patch.object(T.user32, "SetForegroundWindow"), mock.patch.object(T.user32, "PostMessageW"):
                tray._show_context_menu()
        self.assertEqual(chosen, [15, 0, "full"])
        labels = [a[3] for a in appended[:20]]
        self.assertIn("Low battery at 10%", labels)
        self.assertIn("No low-battery alert", labels)
        self.assertIn("When fully charged", labels)
        self.assertIn("Battery alerts\t10%", labels)
        checked = [a[3] for a in appended[:20] if a[1] & T.MF_CHECKED]
        self.assertIn("Low battery at 10%", checked)


if __name__ == "__main__":
    unittest.main()
