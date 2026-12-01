"""Battery time left and time to full, learned from readings (in a temporary folder)."""

import json
import os
import tempfile
import unittest

from saga_pro import battery_estimate as B
from saga_pro import diagnostics
from saga_pro.device.protocol import ChargeStatus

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
        expected = (35 + 10 * 1.6 + 10 * 2.6) * 60                 # slower after 80 %
        self.assertAlmostEqual(est.seconds, expected, delta=120)
        self.assertEqual(est.text(), "Full in ~1 h 15 min")

    def test_time_to_full_learns_from_past_charges(self):
        self.feed.run(20, 100, 60, C)                               # steady 1 min per %...
        self.hist.record(100, F, self.feed.t)
        self.feed.run(100, 60, 1 * H, D)
        self.hist.record(60, C, self.feed.t)                        # plugged in again
        est = self.hist.estimate(60, C, now=self.feed.t)
        self.assertAlmostEqual(est.seconds, 40 * 60, delta=60)     # ...known right away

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

    def test_level_series_keeps_the_level_between_readings(self):
        self.feed.run(90, 80, 1 * H, D)                 # 10 h, from T0
        self.hist.record(80, C, self.feed.t)
        self.feed.run(80, 100, 60, C)
        self.hist.record(100, F, self.feed.t)
        now = T0 + 2 * 86400
        series = self.hist.level_series(now, days=3, per_day=4)
        self.assertEqual(len(series), 12)
        self.assertEqual([lvl for _, lvl, _ in series[:4]], [None] * 4)         # before the history
        day = [(lvl, chg) for _, lvl, chg in series[4:8]]                       # T0 .. T0 + 24 h
        self.assertEqual(day[0], (85, False))                                    # 6 h in: 84-85 %
        self.assertEqual(day[1][0], 100)
        self.assertTrue(day[1][1])                                               # charged in that slot
        self.assertEqual(series[-1][1:], (100, False))                          # no change since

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

    def test_bad_file_is_ignored(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertEqual(B.BatteryHistory(self.path).estimate(50, D, now=T0).source, "rated")


if __name__ == "__main__":
    unittest.main()
