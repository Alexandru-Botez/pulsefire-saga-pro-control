"""What the app remembers having written to the mouse (mouse_memory.py), and the fingerprints
that decide whether Apply live / Save to mouse would change anything."""

import json
import os
import tempfile
import unittest

from saga_pro import app as A
from saga_pro.lighting import LightingConfig, Preset
from saga_pro.mouse_memory import MouseMemory, fingerprint
from saga_pro.device.protocol import DpiStage, DpiTable


class MouseMemoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "sub", "mouse_memory.json")

    def test_round_trip(self):
        m = MouseMemory(self.path)
        self.assertIsNone(m.get("dpi_saved"))
        self.assertFalse(m.matches("dpi_saved", [1, 2]))
        m.set("dpi_saved", (1000, [400, (255, 0, 0)]))
        m.set("lighting_live", {"on": False})
        back = MouseMemory(self.path)
        self.assertEqual(back.get("dpi_saved"), [1000, [400, [255, 0, 0]]])   # plain JSON, tuples become lists
        self.assertTrue(back.matches("dpi_saved", [1000, (400, [255, 0, 0])]))
        self.assertEqual(back.get("lighting_live"), {"on": False})
        self.assertFalse(os.path.exists(self.path + ".tmp"))

    def test_none_is_a_value(self):
        m = MouseMemory(self.path)
        m.set("lighting_live", None)
        self.assertTrue(MouseMemory(self.path).matches("lighting_live", None))

    def test_unchanged_values_are_not_rewritten(self):
        m = MouseMemory(self.path)
        m.set("dpi_saved", [1, 2, 3])
        stamp = os.stat(self.path).st_mtime_ns
        os.utime(self.path, ns=(stamp - 10_000_000_000, stamp - 10_000_000_000))
        m.set("dpi_saved", (1, 2, 3))
        self.assertEqual(os.stat(self.path).st_mtime_ns, stamp - 10_000_000_000)

    def test_corrupt_or_foreign_files_are_ignored(self):
        os.makedirs(os.path.dirname(self.path))
        for content in ("{ nope", "[1, 2]", json.dumps({"areas": "x"})):
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(content)
            self.assertIsNone(MouseMemory(self.path).get("dpi_saved"))

    def test_unwritable_folder_is_not_an_error(self):
        blocker = os.path.join(os.path.dirname(os.path.dirname(self.path)), "file")
        with open(blocker, "w") as f:
            f.write("x")
        m = MouseMemory(os.path.join(blocker, "mouse_memory.json"))      # its folder is a file
        m.set("dpi_saved", [1])
        self.assertTrue(m.matches("dpi_saved", [1]))                       # still known while running

    def test_fingerprint_is_canonical(self):
        self.assertEqual(fingerprint({"b": 1, "a": (1, 2)}), fingerprint({"a": [1, 2], "b": 1}))


class FingerprintTests(unittest.TestCase):
    def table(self, **kw):
        stages = [DpiStage(400, (255, 0, 0)), DpiStage(800, (0, 0, 255), enabled=False)]
        return DpiTable(kw.get("rate", 1000), kw.get("active", 0), stages)

    def test_dpi_table(self):
        self.assertEqual(A.table_fingerprint(self.table()), A.table_fingerprint(self.table()))
        self.assertNotEqual(A.table_fingerprint(self.table()), A.table_fingerprint(self.table(rate=2000)))
        self.assertNotEqual(A.table_fingerprint(self.table()), A.table_fingerprint(self.table(active=1)))

    def test_lighting_target_follows_what_the_mouse_shows(self):
        cfg = LightingConfig(presets=[Preset("A", "solid", [(0.0, "#FF0000"), (1.0, "#00FF00")], speed=10)])
        key = A.lighting_key(A.lighting_target(cfg))
        renamed = LightingConfig(presets=[cfg.presets[0].copy(name="B", speed=90)])
        self.assertEqual(A.lighting_key(A.lighting_target(renamed)), key)    # name, and speed of a still color
        recolored = LightingConfig(presets=[cfg.presets[0].copy(stops=[(0.0, "#0000FF"), (1.0, "#00FF00")])])
        self.assertNotEqual(A.lighting_key(A.lighting_target(recolored)), key)
        wave = LightingConfig(presets=[Preset("W", "wave", speed=10)])
        faster = LightingConfig(presets=[Preset("W", "wave", speed=60)])
        self.assertNotEqual(A.lighting_key(A.lighting_target(wave)), A.lighting_key(A.lighting_target(faster)))
        dimmer = LightingConfig(brightness=30, presets=list(cfg.presets))
        self.assertNotEqual(A.lighting_key(A.lighting_target(dimmer)), key)
        off = LightingConfig(enabled=False, presets=list(cfg.presets))
        self.assertEqual(A.lighting_key(A.lighting_target(off)), "off")
        self.assertIsNone(A.lighting_key(None))


if __name__ == "__main__":
    unittest.main()
