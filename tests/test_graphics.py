"""The pure-Python rasterizer, PNG/ICO encoders, tray badge and bundled assets."""

import glob
import os
import struct
import unittest
import zlib
from collections import Counter

from saga_pro.ui import gfx, icons, theme

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def read_png(data: bytes):
    """Minimal PNG reader for 8-bit RGB/RGBA without filters (what gfx writes) -> (w, h, channels, rows).
    Also checks every chunk's CRC. Rows are None for PNGs that use filters (other encoders)."""
    assert data.startswith(PNG_SIGNATURE), "not a PNG"
    pos, idat, ihdr = 8, b"", None
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        tag, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + length]
        (crc,) = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])
        assert zlib.crc32(tag + body) & 0xFFFFFFFF == crc, f"bad CRC in {tag!r}"
        if tag == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", body)
        elif tag == b"IDAT":
            idat += body
        pos += 12 + length
    w, h, depth, color_type = ihdr[:4]
    channels = {2: 3, 6: 4}.get(color_type)
    raw = zlib.decompress(idat)
    if depth != 8 or channels is None:
        return w, h, channels, None
    stride = w * channels + 1
    lines = [raw[y * stride:(y + 1) * stride] for y in range(h)]
    rows = None if any(line[0] != 0 for line in lines) else [line[1:] for line in lines]
    return w, h, channels, rows


def inked_colors(img: gfx.Image) -> Counter:
    """Colors of every visible pixel (straight alpha: an edge keeps the color of its shape)."""
    data = img.rgba_bytes()
    return Counter(tuple(data[i:i + 3]) for i in range(0, len(data), 4) if data[i + 3] > 0)


def opaque_colors(img: gfx.Image) -> Counter:
    data = img.rgba_bytes()
    return Counter(tuple(data[i:i + 3]) for i in range(0, len(data), 4) if data[i + 3] == 255)


class ColorTests(unittest.TestCase):
    def test_hex_round_trip(self):
        self.assertEqual(gfx.hex_to_rgb("#E31837"), (0xE3, 0x18, 0x37))
        self.assertEqual(gfx.hex_to_rgb("3bb8ff"), (0x3B, 0xB8, 0xFF))
        self.assertEqual(gfx.rgb_to_hex((300, -4, 15.6)), "#FF0010")
        self.assertEqual(gfx.mix("#000000", "#FFFFFF", 0.5), (128, 128, 128))

    def test_battery_colors(self):
        self.assertEqual(theme.battery_color(None), theme.MUTED)
        self.assertEqual(theme.battery_color(5, charging=True), theme.INFO)
        self.assertEqual(theme.battery_color(theme.GOOD_BATTERY_PCT), theme.SUCCESS)
        self.assertEqual(theme.battery_color(theme.LOW_BATTERY_PCT), theme.WARNING)
        self.assertEqual(theme.battery_color(theme.LOW_BATTERY_PCT - 1), theme.DANGER)


class EncoderTests(unittest.TestCase):
    def test_png_round_trip(self):
        raw = bytes(range(2 * 3 * 4))
        w, h, ch, rows = read_png(gfx.encode_png(2, 3, raw, 4))
        self.assertEqual((w, h, ch), (2, 3, 4))
        self.assertEqual(b"".join(rows), raw)
        w, h, ch, rows = read_png(gfx.encode_png(4, 1, bytes(12), 3))
        self.assertEqual((w, h, ch, rows), (4, 1, 3, [bytes(12)]))

    def test_rasterized_circle(self):
        img = gfx.Image(21, 21)
        img.fill(gfx.sd_circle(10.5, 10.5, 8), "#E31837")
        w, h, ch, rows = read_png(img.png())
        self.assertEqual((w, h, ch), (21, 21, 4))
        center = rows[10][10 * 4:11 * 4]
        corner = rows[0][0:4]
        self.assertEqual(tuple(center), (0xE3, 0x18, 0x37, 255))
        self.assertEqual(corner[3], 0)
        self.assertTrue(any(0 < rows[10][x * 4 + 3] < 255 for x in range(21)), "edge is not anti-aliased")

    def test_app_icon_ico_structure(self):
        data = icons.app_icon_ico()
        reserved, kind, count = struct.unpack("<HHH", data[:6])
        self.assertEqual((reserved, kind, count), (0, 1, len(icons.APP_ICON_SIZES)))
        for i, size in enumerate(icons.APP_ICON_SIZES):
            w, h, _, _, planes, bpp, length, offset = struct.unpack("<BBBBHHII", data[6 + 16 * i:22 + 16 * i])
            self.assertEqual(w, 0 if size >= 256 else size)
            self.assertEqual(h, w)
            self.assertEqual((planes, bpp), (1, 32))
            self.assertLessEqual(offset + length, len(data))
            blob = data[offset:offset + length]
            if size >= 256:
                self.assertTrue(blob.startswith(PNG_SIGNATURE))
            else:
                self.assertEqual(struct.unpack("<I", blob[:4])[0], 40)        # BITMAPINFOHEADER


class TrayBadgeTests(unittest.TestCase):
    SIZES = (16, 20, 24, 32, 40, 48)            # tray icon sizes from 100 % to 300 % scaling

    @staticmethod
    def solid_and_faint(img: gfx.Image):
        """Pixel counts: fully opaque, and see-through (the empty part of the mouse)."""
        alphas = img.rgba_bytes()[3::4]
        return sum(1 for a in alphas if a == 255), sum(1 for a in alphas if 40 <= a <= 110)

    def test_badge_size_and_ink(self):
        cases = [
            (100, False, False, theme.TRAY_DARK["ink"]),
            (55, False, True, theme.TRAY_LIGHT["ink"]),
            (theme.LOW_BATTERY_PCT - 1, False, False, theme.TRAY_DARK["low"]),
            (7, True, False, theme.TRAY_DARK["charging"]),
            (0, False, False, theme.TRAY_DARK["low"]),
        ]
        for size in self.SIZES:
            for level, charging, light, ink in cases:
                with self.subTest(size=size, level=level, charging=charging, light=light):
                    img = icons.tray_badge(size, level, charging=charging, light=light)
                    self.assertEqual((img.w, img.h), (size, size))
                    colors = inked_colors(img)
                    self.assertTrue(colors, "badge is empty")
                    self.assertEqual(colors.most_common(1)[0][0], gfx.hex_to_rgb(ink))

    def test_the_mouse_fills_up_with_the_charge(self):
        for size in self.SIZES:
            solid = [self.solid_and_faint(icons.tray_badge(size, level))[0] for level in (0, 25, 50, 75, 100)]
            with self.subTest(size=size):
                self.assertEqual(solid[0], 0)                          # empty: only the faint mouse
                self.assertEqual(solid, sorted(solid))
                self.assertGreater(solid[2], solid[1])
                self.assertGreater(solid[4], solid[3])
                full_solid, full_faint = self.solid_and_faint(icons.tray_badge(size, 100))   # faint = edges
                half_solid, half_faint = self.solid_and_faint(icons.tray_badge(size, 50))
                self.assertGreater(half_faint, full_faint * 2)          # the empty half is see-through
                self.assertLess(abs(half_solid - full_solid / 2), full_solid * 0.15)    # about half solid

    def test_the_button_split_is_a_crisp_gap(self):
        for size in self.SIZES:
            img = icons.tray_badge(size, 100)
            alpha = img.rgba_bytes()[3::4]
            row = [alpha[(size // 6) * size + x] for x in range(size)]
            inside = [a for a in row if a > 0]
            self.assertIn(0, row[row.index(255):len(row) - row[::-1].index(255)], (size, row))
            self.assertTrue(inside)

    def test_asleep_and_disconnected_are_grey(self):
        for size in self.SIZES:
            asleep, off = icons.tray_badge(size, None, asleep=True), icons.tray_badge(size, None)
            for img in (asleep, off):
                colors = inked_colors(img)
                self.assertTrue(colors)
                self.assertEqual(colors.most_common(1)[0][0], gfx.hex_to_rgb(theme.TRAY_DARK["muted"]))
            self.assertGreater(self.solid_and_faint(asleep)[0], 0)           # asleep: solid grey
            self.assertEqual(self.solid_and_faint(off)[0], 0)                # disconnected: faint


class AssetTests(unittest.TestCase):
    def test_bundled_pngs_are_valid(self):
        paths = glob.glob(os.path.join(ROOT, "assets", "*.png"))
        self.assertTrue(paths)
        for path in paths:
            with open(path, "rb") as f:
                w, h, _, _ = read_png(f.read())
            self.assertGreater(w * h, 0, path)

    def test_header_mouse_pictures_cover_every_scale(self):
        heights = sorted(int(os.path.basename(p)[len("header_mouse_"):-4])
                         for p in glob.glob(os.path.join(ROOT, "assets", "header_mouse_*.png")))
        self.assertTrue(heights, "no header_mouse_<h>.png")
        for path in glob.glob(os.path.join(ROOT, "assets", "header_mouse_*.png")):
            with open(path, "rb") as f:
                _, h, _, _ = read_png(f.read())
            self.assertEqual(h, int(os.path.basename(path)[len("header_mouse_"):-4]), path)

    def test_app_ico_lists_every_size(self):
        with open(os.path.join(ROOT, "assets", "app.ico"), "rb") as f:
            data = f.read()
        count = struct.unpack("<H", data[4:6])[0]
        sizes = sorted(data[6 + 16 * i] or 256 for i in range(count))
        self.assertEqual(sizes, sorted(icons.APP_ICON_SIZES))


if __name__ == "__main__":
    unittest.main()
