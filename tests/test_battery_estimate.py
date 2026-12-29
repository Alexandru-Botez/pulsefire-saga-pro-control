"""Battery time left and time to full, learned from readings (in a temporary folder)."""

import json
import os
import tempfile
import unittest
from unittest import mock

from saga_pro import battery_estimate as B
from saga_pro import diagnostics
from saga_pro.device.protocol import BatteryInfo, ChargeStatus

D, C, F = ChargeStatus.NOT_CHARGING, ChargeStatus.CHARGING, ChargeStatus.FULLY_CHARGED
H = 3600.0
T0 = 1_800_000_000.0


class Feed:
    """Readings every 30 s, like the app's poll, with a level changing at a given speed."""

    def __init__(self, hist, t=T0):
        self.hist, self.t = hist, t

    def run(self, start, end, seconds_per_pct, charge, step=30.0):
        level, direction = start, (1 if end > start else -1)
        next_change = self.t + seconds_per_pct
        while True:
            self.hist.record(level, charge, self.t)
            if level == end:
                return
            self.t += step
            if self.t >= next_change:
                level += direction
                next_change += seconds_per_pct

    def wait(self, seconds):
        self.t += seconds          # no readings: app closed or mouse asleep


class BatteryEstimateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "battery_history.json")
        self.hist = B.BatteryHistory(self.path)
        self.feed = Feed(self.hist)

    def test_hyperx_rating_until_there_is_data(self):
        self.hist.record(80, D, T0)
        est = self.hist.estimate(80, D, 1000, now=T0)
        self.assertEqual((est.kind, est.source), ("left", "rated"))
        self.assertAlmostEqual(est.seconds, 0.8 * 90 * H)
        self.assertEqual(est.text(), "~72 h of use left (rated)")
        self.assertAlmostEqual(self.hist.estimate(80, D, 4000, now=T0).seconds, 0.8 * 30 * H)
        self.assertAlmostEqual(B.rated_hours(2000), 70.0)

    def test_time_left_from_your_use(self):
        self.feed.run(90, 80, 1 * H, D)             # 1 % per hour
        est = self.hist.estimate(80, D, 1000, now=self.feed.t)
        self.assertEqual(est.source, "use")
        self.assertAlmostEqual(est.seconds, 80 * H, delta=2 * H)
        self.assertEqual(est.text(), "~3.5 days left")

    @mock.patch.object(B, "HALF_LIFE_S", float("inf"))        # every day counts the same here
    def test_time_asleep_and_app_closed_count(self):
        self.feed.run(90, 85, 1 * H, D)
        self.feed.wait(20 * H)                      # a night with the app closed: 85 -> 83
        self.feed.run(83, 80, 1 * H, D)
        per_pct = self.hist.estimate(80, D, now=self.feed.t).seconds / 80
        self.assertAlmostEqual(per_pct, (5 + 20 + 3) * H / 10, delta=0.2 * H)   # 10 % in 28 h

    def test_history_is_kept_between_runs(self):
        self.feed.run(90, 80, 1 * H, D)
        again = B.BatteryHistory(self.path)
        self.assertEqual(again.estimate(80, D, now=self.feed.t).source, "use")
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)["entries"]), 11)     # one line per change only

    def test_the_settings_of_now_count_the_most(self):
        """Lights off: 1 % every 3 h; lights on: 1 % an hour. Each estimate follows the
        settings of now, not the mix of the two."""
        self.hist.profile = B.usage_profile(False, 30, 1000)
        self.feed.run(90, 70, 3 * H, D)                 # 60 h with the lights off
        self.hist.profile = B.usage_profile(True, 100, 1000)
        self.feed.run(70, 64, 1 * H, D)                 # then 6 h with them on
        on = self.hist.estimate(64, D, 1000, now=self.feed.t).seconds / 64
        self.assertAlmostEqual(on, 1 * H, delta=0.35 * H)
        self.hist.profile = B.usage_profile(False, 30, 1000)                  # off again
        off = self.hist.estimate(64, D, 1000, now=self.feed.t).seconds / 64
        self.assertAlmostEqual(off, 3 * H, delta=0.4 * H)
        self.assertEqual(B.BatteryHistory(self.path).entries()[-1][4], "bright/std")   # kept on disk

    def test_recent_days_count_more_than_old_ones(self):
        self.feed.run(90, 80, 3 * H, D)                 # three weeks ago: slow
        self.hist.record(80, C, self.feed.t)            # charged, put away
        self.feed.wait(21 * 86400)
        self.feed.run(80, 70, 1 * H, D)                 # now: fast
        per_pct = self.hist.estimate(70, D, now=self.feed.t).seconds / 70
        self.assertLess(per_pct, 1.6 * H)               # the flat average would be ~ 50 h / 20 %

    def test_older_history_without_settings_still_counts(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "entries": [[T0 + i * H, 90 - i, "d", 1] for i in range(11)]}, f)
        hist = B.BatteryHistory(self.path)
        hist.profile = B.usage_profile(False, 0, 1000)
        est = hist.estimate(80, D, now=T0 + 10 * H)
        self.assertEqual(est.source, "use")
        self.assertAlmostEqual(est.seconds / 80, 1 * H, delta=60)
        # never put down to the lights on or off: no bars, no monthly drain for a setting
        self.assertEqual(hist.drain_by_profile(now=T0 + 10 * H), {})
        self.assertTrue(all(v is None for _t, v in hist.drain_by_month(T0 + 10 * H, "off/std", 1)))

    def test_five_years_are_kept(self):
        self.hist.record(90, D, T0)
        self.hist.record(89, D, T0 + 4 * 365 * 86400)   # 4 years later: still there
        self.assertEqual(len(B.BatteryHistory(self.path).entries()), 2)
        self.hist.record(88, D, T0 + 5 * 365 * 86400 + 86400)   # over 5 years: the first one goes
        self.assertEqual([e[1] for e in B.BatteryHistory(self.path).entries()], [89, 88])

    def test_worked_out_once_for_each_reading(self):
        """Five years of readings take a while to go through: the drain is worked out again
        only when a reading comes, and time going on alone does not change it."""
        self.hist.profile = B.usage_profile(False, 0, 1000)
        self.feed.run(100, 80, 3 * H, D)                # 8 % a day
        self.hist.profile = B.usage_profile(True, 100, 1000)
        self.feed.run(80, 50, 1 * H, D)                 # lights on: 24 % a day
        t = self.feed.t
        steps = self.hist._drain_steps(self.hist.entries())
        later = t + 3 * 86400
        for now in (t, later):                          # as worked out from scratch, at either time
            self.assertAlmostEqual(self.hist.estimate(50, D, now=now).seconds,
                                   50 * self.hist._per_pct(steps, now, self.hist.profile), delta=1)
            by = self.hist.drain_by_profile(now=now)
            for prof, rate in self.hist._by_profile(steps, now).items():
                self.assertAlmostEqual(by[prof], rate, places=6)
        with mock.patch.object(self.hist, "_drain_steps", side_effect=AssertionError("worked out again")):
            self.hist.estimate(50, D, now=later)        # nothing new: from what was kept
            self.hist.drain_per_day(later)
            self.hist.drain_by_profile(later)
            self.hist.charges()
        before = self.hist.drain_by_profile(later)
        before["off/std"] = 0                           # a copy each time
        self.assertNotEqual(self.hist.drain_by_profile(later)["off/std"], 0)
        copy = self.hist.entries()
        copy.append([later, 1, "d", 1])                 # a copy of the list
        self.assertEqual(len(self.hist.entries()), len(copy) - 1)
        rate = self.hist.drain_by_profile(later)["bright/std"]
        self.feed.run(50, 40, 0.5 * H, D)               # a new reading: worked out again
        self.assertGreater(self.hist.drain_by_profile(self.feed.t)["bright/std"], rate)

    def test_drain_for_each_setting(self):
        self.hist.profile = B.usage_profile(False, 0, 1000)
        self.feed.run(100, 80, 3 * H, D)                # lights off: 8 % a day
        self.hist.profile = B.usage_profile(True, 100, 1000)
        self.feed.run(80, 60, 1 * H, D)                 # lights on: 20 % in 20 h, not a day yet
        self.assertEqual(self.hist.drain_by_profile(now=self.feed.t)["bright/std"], None)
        self.feed.run(60, 50, 1 * H, D)                 # 30 % in 30 h: 24 % a day
        by = self.hist.drain_by_profile(now=self.feed.t)
        self.assertAlmostEqual(by["off/std"], 8, delta=0.5)
        self.assertAlmostEqual(by["bright/std"], 24, delta=1.5)
        self.hist.profile = B.usage_profile(True, 30, 1000)
        self.feed.run(50, 49, 1 * H, D)                 # too little with the lights dim yet: used, no value
        by = self.hist.drain_by_profile(now=self.feed.t)
        self.assertIn("dim/std", by)
        self.assertIsNone(by["dim/std"])
        self.feed.run(49, 41, 30 * 60, D)               # 9 % in 5 h: still too little...
        self.assertIsNone(self.hist.drain_by_profile(now=self.feed.t)["dim/std"])
        self.feed.run(41, 33, 3 * H, D)                 # ...17 % over 30 h: enough
        self.assertIsNotNone(self.hist.drain_by_profile(now=self.feed.t)["dim/std"])

    def test_drain_month_by_month(self):
        self.feed.run(100, 90, 2 * H, D)                # two months ago: 12 % a day
        self.hist.record(90, C, self.feed.t)
        self.feed.wait(60 * 86400)
        self.feed.run(90, 80, 1 * H, D)                 # now: 24 % a day
        months = self.hist.drain_by_month(now=self.feed.t, months=3)
        self.assertEqual(len(months), 3)
        self.assertAlmostEqual(months[0][1], 12, delta=0.5)
        self.assertIsNone(months[1][1])                 # nothing that month
        self.assertAlmostEqual(months[2][1], 24, delta=1)

    def test_drain_week_by_week(self):
        self.hist.profile = "off/std"
        self.feed.run(100, 90, 3 * H, D)                # 8 % a day
        self.feed.run(90, 100, 60, C)
        self.feed.wait(7 * 86400)
        self.feed.run(100, 90, 2 * H, D)                # a week later: 12 % a day
        weeks = self.hist.drain_by_period(now=self.feed.t, profile="off/std", days=7, count=3)
        self.assertEqual(len(weeks), 3)
        self.assertIsNone(weeks[0][1])                  # before the history
        self.assertAlmostEqual(weeks[1][1], 8, delta=0.5)
        self.assertAlmostEqual(weeks[2][1], 12, delta=0.5)
        self.assertEqual(self.hist.drain_by_period(self.feed.t, "dim/std", 7, 3), [(w[0], None) for w in weeks])

    def test_charge_cycles_add_up_the_percent_charged(self):
        self.assertEqual(self.hist.charge_cycles(), 0)
        for low in (50, 40):                            # 50 % and then 60 % charged: 1.1 cycles
            self.feed.run(100, low, 1 * H, D)
            self.feed.run(low, 100, 60, C)
        self.assertAlmostEqual(self.hist.charge_cycles(), 1.1, places=2)

    def test_level_curve_low_to_high_by_column(self):
        self.feed.run(90, 60, 1 * H, D)                 # 30 h: 90 -> 60
        self.feed.run(60, 80, 60, C)                    # then charged to 80
        now = self.feed.t
        days = self.hist.level_curve(now - 3 * 86400, now, 3)      # a column a day, ending now
        self.assertEqual([(d[1], d[2], d[3]) for d in days[:1]], [(None, None, None)])   # before the history
        self.assertEqual((round(days[1][2]), round(days[1][3]), days[1][4]), (84, 90, False))
        self.assertEqual((round(days[2][2]), round(days[2][3]), days[2][4]), (60, 84, True))   # charged back
        self.assertEqual(self.hist.level_curve(now - 3600, now, 1)[0][3], 80)

    def test_level_curve_is_straight_between_readings(self):
        self.hist.record(80, D, T0)
        self.hist.record(70, D, T0 + 10 * H)            # asleep in between: no readings
        cols = self.hist.level_curve(T0 - 2 * H, T0 + 12 * H, 7)   # a column every 2 h
        self.assertIsNone(cols[0][1])                   # before the first reading
        self.assertAlmostEqual(cols[1][1], 79)          # 1 h after it (the column's middle): 1 % down
        self.assertAlmostEqual(cols[3][1], 75)          # 5 h after
        self.assertEqual(cols[6][1], 70)                # the last level held
        self.assertFalse(any(c[4] for c in cols))
        self.assertEqual(self.hist.level_curve(T0, T0, 5), [])

    def test_settings_classes(self):
        self.assertEqual(B.usage_profile(False, 100, 1000), "off/std")
        self.assertEqual(B.usage_profile(True, 30, 4000), "dim/fast")
        self.assertEqual(B.usage_profile(True, 80, None), "bright/std")
        self.assertEqual(B.profile_label("off/std"), "Lights off")
        self.assertEqual(B.profile_label("bright/fast"), "Lights on · fast polling")
        self.assertEqual(B.profile_label(None), "Your use")

    def test_lowest_level_of_the_discharge_going_on(self):
        self.assertIsNone(self.hist.discharge_min())
        self.feed.run(20, 9, 0.5 * H, D)
        self.feed.run(10, 30, 60, C)                                # a charge...
        self.assertIsNone(B.BatteryHistory(self.path).discharge_min())
        self.feed.run(30, 22, 0.5 * H, D)                           # ...then this discharge
        self.assertEqual(B.BatteryHistory(self.path).discharge_min(), 22)   # read back by the next run

    def test_time_to_full_from_this_charge(self):
        self.assertIsNone(self.hist.estimate(40, C, now=T0).seconds)        # just plugged in
        self.feed.run(40, 45, 60, C)                                # 1 min per %
        est = self.hist.estimate(45, C, now=self.feed.t)
        expected = (35 + 10 * 1.5 + sum(B.TOP_SHAPE)) * 60         # slower after 80 %, a lot after 90 %
        self.assertAlmostEqual(est.seconds, expected, delta=120)
        self.assertTrue(est.text().startswith("Full in ~3"), est.text())

    def test_time_to_full_learns_from_past_charges(self):
        self.feed.run(20, 100, 60, C)                               # steady 1 min per %...
        self.hist.record(100, F, self.feed.t)
        self.feed.run(100, 60, 1 * H, D)
        self.hist.record(60, C, self.feed.t)                        # plugged in again
        est = self.hist.estimate(60, C, now=self.feed.t)
        self.assertAlmostEqual(est.seconds, 40 * 60, delta=60)     # ...known right away

    def test_time_to_full_counts_the_slow_last_percents(self):
        """99 to 100 % takes over an hour: it was thrown away, and 2 h were promised out of 4.5."""
        self.feed.run(30, 90, 70, C)
        self.feed.run(90, 99, 10 * 60, C)
        self.feed.t += 100 * 60 - 30
        self.hist.record(99, C, self.feed.t)                        # (read all along, as by the poll)
        self.feed.t += 30
        self.hist.record(100, F, self.feed.t)
        self.feed.run(100, 60, 1 * H, D)
        self.hist.record(60, C, self.feed.t)
        est = self.hist.estimate(60, C, now=self.feed.t)
        self.assertAlmostEqual(est.seconds, 30 * 70 + 9 * 600 + 100 * 60, delta=400)
        # In the last percent, the time it has been going on already is taken off
        self.feed.run(60, 90, 70, C)
        self.feed.run(90, 99, 10 * 60, C)
        at99 = self.hist.estimate(99, C, now=self.feed.t).seconds
        later = self.hist.estimate(99, C, now=self.feed.t + 30 * 60).seconds
        self.assertAlmostEqual(at99 - later, 30 * 60, delta=1)
        self.assertGreater(self.hist.estimate(99, C, now=self.feed.t + 9 * H).seconds, 0)

    def test_a_reading_before_the_mouse_measured_is_not_believed(self):
        def bat(level, charge=C, mv=3900):
            return BatteryInfo(level=level, charge=charge, temperature_c=20, voltage_mv=mv)
        check = B.ReadingCheck()
        self.assertFalse(check.believable(bat(0, D, 0), T0))         # just switched on
        self.assertTrue(check.believable(bat(32), T0 + 10))
        self.assertFalse(check.believable(bat(0, D), T0 + 70))       # the cable plugged in again
        self.assertFalse(check.believable(bat(60), T0 + 72))         # no battery jumps that far
        self.assertTrue(check.believable(bat(33), T0 + 80))
        self.assertTrue(check.believable(bat(80), T0 + 80 + 3 * H))  # charged with the PC off
        # What it says for a minute is true, however odd
        self.assertFalse(check.believable(bat(50), T0 + 3 * H + 120))
        self.assertTrue(check.believable(bat(50), T0 + 3 * H + 182))

    def test_a_bogus_reading_in_the_history_is_dropped(self):
        """0 % for ten seconds in the middle of a charge, stored by 2.2, cut it in two."""
        entries = [[T0 + 60 * k, 9 + k, "c", 1] for k in range(24)]
        bogus = [T0 + 60 * 23 + 50, 0, "d", 1]
        after = [[T0 + 60 * (24 + k), 33 + k, "c", 1] for k in range(3)]
        real = [[T0 + 1 * H + 60, 34, "d", 1], [T0 + 12 * H, 5, "d", 0], [T0 + 12 * H + 60, 6, "c", 1]]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "entries": entries + [bogus] + after + real}, f)
        hist = B.BatteryHistory(self.path)
        self.assertEqual(hist.entries(), entries + after + real)     # a night unseen stays
        self.assertEqual([(c.from_level, c.to_level) for c in hist.charges()], [(6, 6), (9, 35)])

    def test_full_and_other_states(self):
        self.assertEqual(self.hist.estimate(100, F).text(), "Fully charged")
        self.assertIsNone(self.hist.estimate(50, ChargeStatus.CHARGER_ERROR))
        self.assertEqual(B.Estimate("to_full", 60).text(), "Almost full")
        self.assertEqual(B.Estimate("left", None).text(), "Estimating battery life...")

    def test_durations_are_rounded(self):
        cases = [(45 * 60, False, "~45 min"), (7.3 * H, False, "~7 h"), (30 * H, False, "~1 day 6 h"),
                 (24 * H, False, "~1 day"), (85 * H, False, "~3.5 days"),
                 (23 * 60, True, "~25 min"), (82 * 60, True, "~1 h 20 min"), (2 * H, True, "~2 h")]
        for seconds, fine, text in cases:
            self.assertEqual(B.format_duration(seconds, fine), text, seconds)

    def test_failed_save_is_tried_again_and_logged(self):
        log = os.path.join(os.path.dirname(self.path), "diagnostics.log")
        diagnostics.start(log)
        self.addCleanup(diagnostics.stop)
        os.makedirs(self.path + ".tmp")                             # blocks the save
        self.hist.record(80, D, T0)
        self.hist.record(80, D, T0 + 30)                            # same reading, still failing
        self.assertFalse(os.path.exists(self.path))
        os.rmdir(self.path + ".tmp")
        self.hist.record(80, D, T0 + 60)                            # same reading: saved now
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)["entries"]), 1)
        with open(log, encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text.count("Could not save the battery history"), 1)      # logged once
        self.assertIn("Battery history saved again", text)

    def test_short_values_for_the_tiles(self):
        cases = [(B.Estimate("full", None), "Full"), (B.Estimate("left", None), "--"),
                 (B.Estimate("to_full", 25 * 60, "use"), "~25 min"),
                 (B.Estimate("left", 30 * H, "use"), "~30 h"),
                 (B.Estimate("left", 85 * H, "use"), "~3.5 d"),
                 (B.Estimate("left", 68 * H, "rated"), "~68 h")]          # hours of use, not days
        for est, text in cases:
            self.assertEqual(est.short(), text, est)

    def test_level_curve_plugged_in_is_charging(self):
        self.feed.run(90, 80, 1 * H, D)                 # 10 h, from T0
        self.hist.record(80, C, self.feed.t)
        self.feed.run(80, 100, 60, C)
        self.hist.record(100, F, self.feed.t)
        now = T0 + 2 * 86400
        cols = self.hist.level_curve(now - 3 * 86400, now, 12)      # 6 h columns
        self.assertEqual([c[1] for c in cols[:4]], [None] * 4)      # before the history
        day = cols[4:8]                                             # T0 .. T0 + 24 h
        self.assertAlmostEqual(day[0][1], 87, delta=0.5)            # 3 h in: ~87 %
        self.assertFalse(day[0][4])
        self.assertEqual((day[1][3], day[1][4]), (100, True))       # charged in that column
        self.assertEqual(cols[-1][1:4], (100, 100, 100))            # full since, still plugged in
        self.assertTrue(cols[-1][4])

    def test_level_curve_night_before_a_charge_is_on_battery(self):
        self.hist.record(20, D, T0)                     # 20 % at night, then nothing for 12 h
        self.hist.record(20, C, T0 + 12 * H)            # the next reading: already on the cable
        self.hist.record(30, C, T0 + 12 * H + 600)
        cols = self.hist.level_curve(T0, T0 + 12 * H, 12)            # an hour a column
        self.assertFalse(any(c[4] for c in cols))                   # the night: on battery
        cols = self.hist.level_curve(T0 + 12 * H, T0 + 12 * H + 600, 2)
        self.assertTrue(all(c[4] for c in cols))                    # from the reading on the cable: charging

    def test_drain_per_day_and_last_full(self):
        self.assertIsNone(self.hist.drain_per_day(T0))
        self.assertIsNone(self.hist.last_full())
        self.feed.run(90, 80, 1 * H, D)
        self.assertAlmostEqual(self.hist.drain_per_day(self.feed.t), 24.0, delta=0.5)
        self.hist.record(80, C, self.feed.t)
        self.feed.run(80, 100, 60, C)
        self.assertEqual(self.hist.last_full(), self.feed.t)

    def test_charges_newest_first(self):
        self.feed.run(30, 32, 1 * H, D)
        start1 = self.feed.t
        self.feed.run(32, 100, 60, C)                    # plugged in at 32 %: 68 min
        self.feed.t += 30
        self.hist.record(100, F, self.feed.t)
        self.feed.t += 30
        unplugged = self.feed.t
        self.feed.run(100, 95, 1 * H, D)                # 5 h on battery
        start2 = self.feed.t + 30
        self.feed.t = start2
        self.feed.run(95, 97, 60, C)                    # still charging
        first, second = self.hist.charges()[1], self.hist.charges()[0]
        self.assertEqual((first.start, first.from_level, first.to_level), (start1, 32, 100))
        self.assertAlmostEqual(first.took, 68 * 60, delta=60)
        self.assertEqual(first.unplugged, unplugged)
        self.assertAlmostEqual(first.lasted, start2 - unplugged)
        self.assertEqual((second.from_level, second.to_level), (95, 97))
        self.assertIsNone(second.took)                   # not done yet
        self.assertIsNone(second.lasted)
        self.assertEqual(len(self.hist.charges(limit=1)), 1)

    def test_a_charge_that_ended_with_the_pc_off_has_no_duration(self):
        self.feed.run(10, 19, 60, C)
        self.feed.wait(11 * H)                           # PC off; found full when it is on again
        self.hist.record(100, F, self.feed.t)
        self.feed.t += 60
        self.hist.record(100, D, self.feed.t)
        charge = self.hist.charges()[0]
        self.assertEqual((charge.from_level, charge.to_level, charge.took), (10, 100, None))
        self.assertEqual(charge.done_by, self.feed.t - 60)

    def test_a_day_without_readings_is_a_gap(self):
        """The PC off for three days at 41 %, the mouse found full: a slow charge on the chart."""
        self.feed.run(43, 41, 1 * H, D)
        for _ in range(60):                              # still 41 % for half an hour
            self.feed.t += 30
            self.hist.record(41, D, self.feed.t)
        off = self.feed.t
        self.feed.t += 83 * H
        hist = B.BatteryHistory(self.path)               # started again
        hist.alive(self.feed.t - 60)
        hist.record(100, F, self.feed.t)
        gap, = hist.gaps()
        self.assertAlmostEqual(gap.start, off, delta=B.SEEN_SAVE_S)
        self.assertEqual((gap.end, gap.kind), (self.feed.t, B.PC_OFF))
        cols = hist.level_curve(off - 2 * H, self.feed.t + 2 * H, 87)          # an hour a column
        self.assertFalse(any(c[4] for c in cols[:-2]))                          # nothing charging
        self.assertEqual([c[1] for c in cols[3:84]], [None] * 81)
        self.assertAlmostEqual(cols[1][1], 41, delta=0.1)                       # held until the gap
        self.assertEqual(cols[-1][1], 100)
        charge, = hist.charges()
        self.assertTrue(charge.unseen)
        self.assertEqual((charge.from_level, charge.to_level, charge.took, charge.done_by),
                         (41, 100, None, self.feed.t))
        self.assertAlmostEqual(hist.charge_cycles(), 0.59)
        again = B.BatteryHistory(self.path)                                     # and it is kept
        self.assertEqual((again.gaps(), again.entries()), (hist.gaps(), hist.entries()))

    def test_a_night_is_not_a_gap_even_at_the_same_level_for_days(self):
        self.hist.record(100, F, T0)
        for k in range(1, 12 * 48):                      # full on the cable for two days
            self.hist.record(100, F, T0 + k * 300)
        t = T0 + 12 * 48 * 300 + 11 * H                  # then a night with the PC off
        hist = B.BatteryHistory(self.path)
        hist.record(99, D, t)
        self.assertEqual(hist.gaps(), [])
        self.assertEqual(B.BatteryHistory(self.path).gaps(), [])

    def test_the_mouse_off_with_the_pc_on(self):
        self.hist.record(60, D, T0)
        for k in range(1, 30):
            self.hist.alive(T0 + k * H)                  # the app runs, the mouse doesn't answer
        gap, = self.hist.gaps()
        self.assertEqual((gap.start, gap.end, gap.kind), (T0, float("inf"), B.MOUSE_OFF))    # going on
        self.assertIsNone(self.hist.level_curve(T0 + 28 * H, T0 + 29 * H, 1)[0][1])
        self.hist.record(60, D, T0 + 30 * H)             # back at the same level
        self.hist.record(59, D, T0 + 31 * H)
        gap, = self.hist.gaps()
        self.assertEqual((gap.start, gap.end, gap.kind), (T0, T0 + 30 * H, B.MOUSE_OFF))
        self.assertAlmostEqual(self.hist.level_curve(T0 + 30 * H, T0 + 31 * H, 1)[0][1], 59.5)

    def test_gaps_of_an_older_history(self):
        """Written before gaps were: found from the readings; a broken list loses no readings."""
        entries = [[T0, 41, "d", 1], [T0 + 84 * H, 100, "f", 0], [T0 + 85 * H, 100, "d", 1],
                   [T0 + 95 * H, 92, "d", 0]]
        for extra in ({}, {"gaps": "?"}, {"gaps": [[1]]}):
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "entries": entries, **extra}, f)
            hist = B.BatteryHistory(self.path)
            self.assertEqual(hist.entries(), entries)
            self.assertEqual(hist.gaps(), [B.Gap(T0, T0 + 84 * H, B.PC_OFF)])

    def test_charged_and_unplugged_with_the_pc_off(self):
        entries = [[T0, 90, "c", 1], [T0 + 60, 91, "c", 1], [T0 + 120, 91, "d", 1], [T0 + 50 * H, 40, "d", 1],
                   [T0 + 60 * H, 98, "d", 0], [T0 + 61 * H, 99, "d", 0]]        # +1 %: only the battery at rest
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "entries": entries}, f)
        new, old = B.BatteryHistory(self.path).charges()
        self.assertEqual((new.from_level, new.to_level, new.unplugged, new.unseen), (40, 98, T0 + 60 * H, True))
        self.assertAlmostEqual(old.lasted, 50 * H - 120)                        # until last seen on battery

    def test_how_long_a_full_battery_lasts(self):
        """A top-up from 10 to 11 % that lasted 4 h, averaged with whole charges, halved the value."""
        self.assertIsNone(self.hist.full_lasts())
        entries = [[T0, 90, "c", 1], [T0 + H, 100, "c", 1], [T0 + 2 * H, 100, "d", 1],
                   [T0 + 182 * H, 10, "d", 1], [T0 + 182 * H + 60, 10, "c", 1], [T0 + 182 * H + 120, 11, "c", 1],
                   [T0 + 182 * H + 180, 11, "d", 1], [T0 + 186 * H, 8, "d", 1], [T0 + 186 * H + 60, 8, "c", 1],
                   [T0 + 190 * H, 100, "c", 1], [T0 + 191 * H, 100, "d", 1], [T0 + 291 * H, 50, "d", 1]]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "entries": entries}, f)
        hist = B.BatteryHistory(self.path)
        self.assertEqual([c.used for c in hist.charges()], [None, 3, 90])       # the last still in use
        self.assertAlmostEqual(hist.full_lasts() / H, 200, delta=0.1)           # 90 % in 180 h
        hist.record(50, C, T0 + 291 * H + 60)                                   # now 50 % in 100 h too
        self.assertAlmostEqual(hist.full_lasts() / H, 200, delta=0.1)

    def test_bad_file_is_ignored(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertEqual(B.BatteryHistory(self.path).estimate(50, D, now=T0).source, "rated")


if __name__ == "__main__":
    unittest.main()
