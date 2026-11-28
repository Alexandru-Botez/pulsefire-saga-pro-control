"""Lighting effects, presets and their storage (in a temporary folder, never the real %APPDATA%)."""

import json
import os
import tempfile
import unittest
from unittest import mock

from saga_pro import lighting as L
from saga_pro.lighting import EFFECTS, Preset
from saga_pro.device.protocol import MAX_FRAMES


def all_effects():
    stops = [(0.0, "#FF0000"), (0.5, "#00FF00"), (1.0, "#0000FF")]
    return [Preset(e.name, e.key, list(stops), speed=50, seed=3) for e in EFFECTS]


class ColorMathTests(unittest.TestCase):
    def test_gradient_hits_its_stops(self):
        stops = [(0.0, "#FF0000"), (0.5, "#00FF00"), (1.0, "#0000FF")]
        self.assertEqual(L.gradient_at(stops, 0.0), (255, 0, 0))
        self.assertEqual(L.gradient_at(stops, 0.5), (0, 255, 0))
        self.assertEqual(L.gradient_at(stops, 0.25), (127, 127, 0))

    def test_gradient_wraps_back_to_the_first_color(self):
        stops = [(0.2, "#FF0000"), (0.6, "#0000FF")]
        self.assertEqual(L.gradient_at(stops, 0.1, wrap=False), (255, 0, 0))
        self.assertEqual(L.gradient_at(stops, 0.9, wrap=False), (0, 0, 255))
        # Wrapping blends from the last stop (0.6) round to the first (0.2): 0.9 is halfway.
        self.assertEqual(L.gradient_at(stops, 0.9), (127, 0, 127))
        self.assertEqual(L.gradient_at(stops, 0.0), (170, 0, 85))      # two thirds of the way

    def test_every_effect_returns_valid_colors_for_a_whole_loop(self):
        for preset in all_effects():
            for i in range(101):
                color = L.color_at(preset, i / 100)
                self.assertEqual(len(color), 3, preset.effect)
                self.assertTrue(all(isinstance(c, int) and 0 <= c <= 255 for c in color), (preset.effect, color))

    def test_effects_loop_seamlessly(self):
        for preset in all_effects():
            self.assertEqual(L.color_at(preset, 0.0), L.color_at(preset, 1.0), preset.effect)

    def test_solid_and_breathing(self):
        p = Preset("x", "solid", [(0.0, "#123456"), (1.0, "#FFFFFF")])
        self.assertEqual({L.color_at(p, t / 10) for t in range(10)}, {(0x12, 0x34, 0x56)})
        b = p.copy(effect="breathing")
        self.assertEqual(L.color_at(b, 0.0), (0, 0, 0))
        self.assertEqual(L.color_at(b, 0.5), (0x12, 0x34, 0x56))

    def test_alternating_hard_switch(self):
        p = Preset("x", "alternating", [(0.0, "#FF0000"), (1.0, "#0000FF")], smooth=False)
        self.assertEqual(L.color_at(p, 0.1), (255, 0, 0))
        self.assertEqual(L.color_at(p, 0.6), (0, 0, 255))

    def test_confetti_depends_on_the_seed_only(self):
        a = Preset("x", "confetti", seed=1)
        self.assertEqual(L.frames_for(a), L.frames_for(a.copy(name="y")))
        self.assertNotEqual(L.frames_for(a), L.frames_for(a.copy(seed=2)))

    def test_frames_for_static_and_animated(self):
        self.assertEqual(len(L.frames_for(Preset("x", "solid"))), 1)
        for preset in all_effects():
            if preset.spec.animated:
                self.assertEqual(len(L.frames_for(preset)), MAX_FRAMES, preset.effect)

    def test_loop_seconds(self):
        self.assertAlmostEqual(L.loop_seconds(1), 8.0)
        self.assertAlmostEqual(L.loop_seconds(100), 8.0 * 0.5 ** 3)
        self.assertEqual(L.loop_seconds(-10), L.loop_seconds(1))
        self.assertEqual(L.loop_seconds(1000), L.loop_seconds(100))
        speeds = [L.loop_seconds(s) for s in range(1, 101)]
        self.assertEqual(speeds, sorted(speeds, reverse=True))         # faster speed, shorter loop


class PresetTests(unittest.TestCase):
    def test_normalized_repairs_bad_values(self):
        p = Preset("   ", "nonsense", [(1.7, "#abc123")], speed=900).normalized()
        self.assertEqual(p.name, "Preset")
        self.assertEqual(p.effect, "solid")
        self.assertEqual(p.speed, L.SPEED_MAX)
        self.assertGreaterEqual(len(p.stops), L.MIN_STOPS)
        self.assertEqual(p.stops[0], (1.0, "#ABC123"))

    def test_normalized_caps_stops_and_name(self):
        stops = [(i / 10, "#FFFFFF") for i in range(10)]
        p = Preset("n" * 50, "wave", stops).normalized()
        self.assertEqual(len(p.stops), L.MAX_STOPS)
        self.assertEqual(len(p.name), 32)

    def test_copy_is_independent(self):
        p = Preset("x", "wave")
        q = p.copy(speed=10)
        q.stops.append((0.5, "#000000"))
        self.assertEqual(p.speed, L.SPEED_DEFAULT)
        self.assertEqual(len(p.stops), 2)
        self.assertEqual(p.id, q.id)

    def test_signature_ignores_the_name(self):
        p = Preset("a", "wave")
        self.assertEqual(p.signature(), p.copy(name="b").signature())
        self.assertNotEqual(p.signature(), p.copy(speed=1).signature())

    def test_default_presets_are_valid(self):
        presets = L.default_presets()
        self.assertEqual(len({p.id for p in presets}), len(presets))
        for p in presets:
            self.assertIn(p.effect, L.EFFECTS_BY_KEY)
            self.assertEqual(p.normalized().stops, sorted(p.stops))


class StorageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"APPDATA": self._tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.path = os.path.join(self._tmp.name, "PulsefireSagaProControl", "lighting.json")

    def test_missing_file_gives_defaults(self):
        cfg = L.load_config()
        self.assertTrue(cfg.enabled)
        self.assertEqual(cfg.brightness, 100)
        self.assertEqual(cfg.active.id, cfg.presets[0].id)

    def test_save_and_load_round_trip(self):
        cfg = L.load_config()
        cfg.brightness, cfg.enabled, cfg.preview_on_mouse = 35, False, False
        cfg.presets.append(Preset("Mine", "alternating", [(0.0, "#010203"), (1.0, "#0A0B0C")], speed=7, smooth=False))
        cfg.active_id = cfg.presets[-1].id
        self.assertIsNone(L.save_config(cfg))
        back = L.load_config()
        self.assertEqual((back.brightness, back.enabled, back.preview_on_mouse), (35, False, False))
        self.assertEqual(back.active, cfg.presets[-1])
        self.assertEqual(len(back.presets), len(cfg.presets))
        self.assertFalse(os.path.exists(self.path + ".tmp"))

    def test_recent_colors_are_kept_and_cleaned(self):
        cfg = L.load_config()
        cfg.recent_colors = ["#00ffaa", "#123456"]
        self.assertIsNone(L.save_config(cfg))
        self.assertEqual(L.load_config().recent_colors, ["#00FFAA", "#123456"])
        with open(self.path, encoding="utf-8") as f:
            data = json.load(f)
        data["recent_colors"] = ["#00FFAA", "nope", "#00ffaa", 7, "#ABCDEF"] + ["#0000%02X" % i for i in range(10)]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        recents = L.load_config().recent_colors
        self.assertEqual(recents[:2], ["#00FFAA", "#ABCDEF"])
        self.assertEqual(len(recents), 8)

    def test_corrupt_file_gives_defaults(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{ not json")
        self.assertEqual(len(L.load_config().presets), len(L.default_presets()))

    def test_bad_presets_are_skipped_and_values_clamped(self):
        os.makedirs(os.path.dirname(self.path))
        data = {"brightness": 400, "active_id": "missing", "presets": [
            {"name": "ok", "effect": "wave", "stops": [[0, "#FF0000"], [1, "#00FF00"]], "id": "a1"},
            {"name": "bad color", "stops": [[0, "red"]]},
            {"name": "bad stops", "stops": "nope"},
            {"name": "extra keys are ignored", "effect": "solid", "unknown": 1, "id": "b2"},
        ]}
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        cfg = L.load_config()
        self.assertEqual(cfg.brightness, 100)
        self.assertEqual([p.id for p in cfg.presets], ["a1", "b2"])
        self.assertEqual(cfg.active_id, "a1")                        # unknown id falls back to the first


if __name__ == "__main__":
    unittest.main()
