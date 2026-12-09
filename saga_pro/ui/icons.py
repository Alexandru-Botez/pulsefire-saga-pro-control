"""
App icon and tray battery badge ("Crimson Core" design), drawn with gfx.py.

Everything here is platform independent: it returns gfx.Image objects that the
Windows tray code turns into HICONs and the settings window turns into Tk images.
"""

from __future__ import annotations

import math
from typing import Optional, Sequence, Tuple

from . import theme
from .gfx import (
    Image,
    encode_ico,
    sd_circle,
    sd_inner_stroke,
    sd_polyline,
    sd_round_rect,
    sd_segment,
    sd_subtract,
    sd_union,
)

APP_ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 256)


# --------------------------------------------------------------------------- app icon

# The heartbeat, on the 64-unit grid: flat, a short spike up, a deep one down, flat again.
PULSE = ((9, 36), (22, 36), (26, 26), (32, 46), (37, 30), (40, 36), (55, 36))


def app_icon(size: int) -> Image:
    """"Pulse": a red heartbeat line running through a white top-down mouse outline, on the
    app's near-black tile with a hairline border. The line cuts the outline with a gap of
    tile color, so the two read apart even at 16 px."""
    n = int(size)
    k = n / 64.0
    img = Image(n, n)
    tile = sd_round_rect(0, 0, n, n, 14 * k)
    img.fill(tile, theme.SURFACE)
    img.fill(sd_inner_stroke(tile, max(1.0, k)), theme.BORDER_STRONG)

    if n <= 20:
        return _app_icon_small(img, n)

    small = n <= 24
    stroke = max(1.3 if small else 1.5, 3.5 * k)
    h = stroke / 2.0
    img.fill(sd_inner_stroke(sd_round_rect(19 * k - h, 8 * k - h, 45 * k + h, 56 * k + h, 13 * k + h), stroke),
             theme.TEXT)
    img.fill(sd_segment(32 * k, 8 * k, 32 * k, 22 * k, h), theme.TEXT)

    line_r = max(1.0 if small else 1.1, 2 * k)
    gap = max(0.9, 3 * k)
    pts = [(x * k, y * k) for x, y in PULSE]
    img.fill(sd_polyline(pts, line_r + gap), theme.SURFACE)
    img.fill(sd_polyline(pts, line_r), theme.ACCENT)
    return img


def _app_icon_small(img: Image, n: int) -> Image:
    """Title bar and taskbar sizes: a wider mouse drawn with 1 px lines on whole pixels (an odd
    width, so the button split falls on one pixel column) and a pulse with a single beat."""
    w = int(round(n * 0.56))
    if w % 2 == 0:
        w -= 1
    x0 = (n - w) // 2
    x1 = x0 + w
    y0, y1 = 1, n - 1
    cx = (x0 + x1) / 2.0
    img.fill(sd_inner_stroke(sd_round_rect(x0, y0, x1, y1, w / 2.0), 1.0), theme.TEXT)
    img.fill(sd_round_rect(cx - 0.5, y0, cx + 0.5, y0 + round(n * 0.3), 0), theme.TEXT)
    mid = n * 0.56
    pts = [(1.5, mid), (cx - n * 0.2, mid), (cx - n * 0.06, mid - n * 0.26),
           (cx + n * 0.08, mid + n * 0.22), (cx + n * 0.2, mid), (n - 1.5, mid)]
    img.fill(sd_polyline(pts, 1.75), theme.SURFACE)
    img.fill(sd_polyline(pts, 0.8), theme.ACCENT)
    return img


def app_icon_ico(sizes: Sequence[int] = APP_ICON_SIZES) -> bytes:
    return encode_ico([app_icon(s) for s in sizes])


# --------------------------------------------------------------------------- tray badge

EMPTY_OPACITY = 0.28        # the part of the mouse that is not charged


def _tray_mouse(n: int):
    """Top-down mouse filling the badge height: (body SDF, top, bottom). The width is an odd
    number of pixels so the 1 px button split falls exactly on a pixel column."""
    k = n / 16.0
    w = int(round(11 * k))
    if w % 2 == 0:
        w -= 1
    x0 = (n - w) // 2
    x1 = x0 + w
    s = max(1, int(round(k)))
    cx = (x0 + x1) / 2.0
    body = sd_round_rect(x0, 0, x1, n, w / 2.0)
    split = sd_round_rect(cx - s / 2.0, -1, cx + s / 2.0, n * 0.36, 0)
    return sd_subtract(body, split), 0, n


def tray_badge(size: int, level: Optional[int], charging: bool = False, asleep: bool = False,
               light: bool = False) -> Image:
    """
    A mouse seen from above that fills up from the bottom with its charge: the charged
    part solid, the rest faint. White on a dark taskbar, near-black on a light one
    (`light`), red when low and blue while charging. Asleep: the whole mouse grey;
    disconnected: a faint grey mouse. The exact percentage is in the tooltip.
    """
    n = int(size)
    img = Image(n, n)
    pal = theme.TRAY_LIGHT if light else theme.TRAY_DARK
    shape, top, bottom = _tray_mouse(n)
    pct = None if level is None else max(0, min(100, int(level)))

    if pct is not None and not asleep:
        if charging:
            ink = pal["charging"]
        elif pct < theme.LOW_BATTERY_PCT:
            ink = pal["low"]
        else:
            ink = pal["ink"]
        img.fill(shape, ink, opacity=EMPTY_OPACITY)
        cut = bottom - (bottom - top) * pct / 100.0
        if pct > 0:
            img.fill(lambda px, py: max(shape(px, py), cut - py), ink)
    elif asleep:
        img.fill(shape, pal["muted"])
    else:
        img.fill(shape, pal["muted"], opacity=0.45)
    return img


def chip_glyph(size: int, color) -> Image:
    """A memory chip (outlined body, die in the middle, pins on every side): "stored in the
    mouse's onboard memory", shown on the Save to mouse buttons. Small sizes get two pins
    per side instead of three so they stay apart."""
    n = int(size)
    img = Image(n, n)
    stroke = max(1.25, n * 0.085)
    lo, hi = n * 0.22, n * 0.78
    img.fill(sd_inner_stroke(sd_round_rect(lo, lo, hi, hi, n * 0.12), stroke), color)
    img.fill(sd_round_rect(n * 0.40, n * 0.40, n * 0.60, n * 0.60, n * 0.04), color)
    pin_r = max(0.6, n * 0.04)
    for t in ((0.38, 0.62) if n < 22 else (0.36, 0.5, 0.64)):
        p = n * t
        for a, b in (((p, n * 0.06), (p, lo)), ((p, hi), (p, n * 0.94)),
                     ((n * 0.06, p), (lo, p)), ((hi, p), (n * 0.94, p))):
            img.fill(sd_segment(a[0], a[1], b[0], b[1], pin_r), color)
    return img


# --------------------------------------------------------------------------- navigation glyphs
# Line icons for the sidebar and the tray panel: (size px, color) -> Image, like chip_glyph.

def _stroke(n: int) -> float:
    return max(1.0, n * 0.085)


def target_glyph(size: int, color) -> Image:
    """A crosshair: the Performance page (DPI, polling)."""
    n = int(size)
    img = Image(n, n)
    c, w = n / 2.0, _stroke(n)
    img.fill(sd_subtract(sd_circle(c, c, n * 0.34), sd_circle(c, c, n * 0.34 - w)), color)
    img.fill(sd_circle(c, c, max(1.0, n * 0.08)), color)
    r = w / 2.0
    for a, b in (((c, n * 0.04), (c, n * 0.24)), ((c, n * 0.76), (c, n * 0.96)),
                 ((n * 0.04, c), (n * 0.24, c)), ((n * 0.76, c), (n * 0.96, c))):
        img.fill(sd_segment(a[0], a[1], b[0], b[1], r), color)
    return img


def spark_glyph(size: int, color) -> Image:
    """A four-pointed spark with a small one beside it: the Lighting page."""
    n = int(size)
    img = Image(n, n)

    def star(cx: float, cy: float, R: float):
        k = R * 0.26
        pts = [(cx, cy - R), (cx + k, cy - k), (cx + R, cy), (cx + k, cy + k),
               (cx, cy + R), (cx - k, cy + k), (cx - R, cy), (cx - k, cy - k)]

        def f(px: float, py: float) -> float:
            # Signed distance to the polygon (even-odd inside test + edge distance).
            inside = False
            d = 1e9
            for i in range(len(pts)):
                ax, ay = pts[i]
                bx, by = pts[i - 1]
                if (ay > py) != (by > py) and px < (bx - ax) * (py - ay) / (by - ay) + ax:
                    inside = not inside
                ex, ey = bx - ax, by - ay
                t = max(0.0, min(1.0, ((px - ax) * ex + (py - ay) * ey) / (ex * ex + ey * ey)))
                qx, qy = ax + ex * t - px, ay + ey * t - py
                d = min(d, (qx * qx + qy * qy) ** 0.5)
            return -d if inside else d
        return f

    img.fill(star(n * 0.42, n * 0.56, n * 0.38), color)
    img.fill(star(n * 0.80, n * 0.20, n * 0.16), color)
    return img


def battery_glyph(size: int, color) -> Image:
    """A battery lying down, half full: the Battery page."""
    n = int(size)
    img = Image(n, n)
    w = _stroke(n)
    x0, x1, y0, y1 = n * 0.06, n * 0.84, n * 0.28, n * 0.72
    img.fill(sd_inner_stroke(sd_round_rect(x0, y0, x1, y1, n * 0.09), w), color)
    img.fill(sd_round_rect(x1 + n * 0.02, n * 0.42, n * 0.95, n * 0.58, n * 0.03), color)
    g = w + max(1.0, n * 0.06)
    img.fill(sd_round_rect(x0 + g, y0 + g, x0 + (x1 - x0) * 0.55, y1 - g, n * 0.03), color)
    return img


def sliders_glyph(size: int, color) -> Image:
    """Three slider lines with knobs: the Settings page."""
    n = int(size)
    img = Image(n, n)
    w = _stroke(n)
    for y, k in ((0.22, 0.66), (0.5, 0.32), (0.78, 0.56)):
        yy = n * y
        knob = sd_circle(n * k, yy, n * 0.11)
        img.fill(sd_subtract(sd_segment(n * 0.08, yy, n * 0.92, yy, w / 2.0), sd_circle(n * k, yy, n * 0.11 + w)), color)
        img.fill(sd_subtract(knob, sd_circle(n * k, yy, n * 0.11 - w)), color)
    return img


def open_glyph(size: int, color) -> Image:
    """A window with an arrow leaving it: "open the full window"."""
    n = int(size)
    img = Image(n, n)
    w = _stroke(n)
    r = w / 2.0
    frame = sd_inner_stroke(sd_round_rect(n * 0.10, n * 0.18, n * 0.82, n * 0.90, n * 0.10), w)
    img.fill(sd_subtract(frame, sd_round_rect(n * 0.46, 0, n, n * 0.54, 0)), color)
    img.fill(sd_segment(n * 0.44, n * 0.56, n * 0.88, n * 0.12, r), color)
    img.fill(sd_segment(n * 0.58, n * 0.12, n * 0.88, n * 0.12, r), color)
    img.fill(sd_segment(n * 0.88, n * 0.12, n * 0.88, n * 0.42, r), color)
    return img


# --------------------------------------------------------------------------- line icons
# One family for the whole window: drawn on a 24-unit grid with one stroke width and round
# caps, in a single color. Every glyph is (size px, color, t=0.0, dot=None) -> Image:
# `t` (0..1) is the hover animation frame of the glyphs that have one (their `motion`
# attribute: "hold" stays at t=1 while hovered, "loop" plays once and starts over), `dot` a
# small accent-colored dot at the top right (the selected page).

def _sd_polygon(pts: Sequence[Tuple[float, float]]):
    """Signed distance to a closed polygon (even-odd inside test + edge distance)."""
    def f(px: float, py: float) -> float:
        inside = False
        d = 1e9
        for i in range(len(pts)):
            ax, ay = pts[i]
            bx, by = pts[i - 1]
            if (ay > py) != (by > py) and px < (bx - ax) * (py - ay) / (by - ay) + ax:
                inside = not inside
            ex, ey = bx - ax, by - ay
            t = max(0.0, min(1.0, ((px - ax) * ex + (py - ay) * ey) / (ex * ex + ey * ey)))
            qx, qy = ax + ex * t - px, ay + ey * t - py
            d = min(d, (qx * qx + qy * qy) ** 0.5)
        return -d if inside else d
    return f


class _Pen:
    """Draws on a 24-unit grid scaled to the image; strokes are centered on the path."""

    def __init__(self, n: int, color, angle: float = 0.0) -> None:
        self.img = Image(n, n)
        self.k = n / 24.0
        self.r = max(1.25, n * 0.075) / 2.0          # half the stroke width, in px
        self.color = color
        self._rot = None
        if angle:
            c, s, mid = math.cos(-angle), math.sin(-angle), n / 2.0
            self._rot = (c, s, mid)

    def _put(self, sdf, opacity: float = 1.0, color=None) -> None:
        if self._rot is not None:
            c, s, mid = self._rot
            inner = sdf
            sdf = lambda px, py: inner(mid + (px - mid) * c - (py - mid) * s, mid + (px - mid) * s + (py - mid) * c)
        self.img.fill(sdf, color or self.color, opacity=opacity)

    def line(self, *pts: Tuple[float, float], opacity: float = 1.0) -> None:
        k = self.k
        self._put(sd_polyline([(x * k, y * k) for x, y in pts], self.r), opacity)

    def ring(self, cx: float, cy: float, R: float) -> None:
        k, r = self.k, self.r
        cx, cy, R = cx * k, cy * k, R * k
        self._put(lambda px, py: abs(math.hypot(px - cx, py - cy) - R) - r)

    def box(self, x0: float, y0: float, x1: float, y1: float, rr: float) -> None:
        k, r = self.k, self.r
        shape = sd_round_rect(x0 * k, y0 * k, x1 * k, y1 * k, rr * k)
        self._put(lambda px, py: abs(shape(px, py)) - r)

    def arc(self, cx: float, cy: float, R: float, a0: float, a1: float) -> None:
        """Arc from angle a0 to a1 (degrees, a1 > a0, screen coordinates: 90 points down)."""
        k, r = self.k, self.r
        cx, cy, R = cx * k, cy * k, R * k
        a0r, span = math.radians(a0), math.radians(a1 - a0)
        ax, ay = cx + R * math.cos(a0r), cy + R * math.sin(a0r)
        bx, by = cx + R * math.cos(a0r + span), cy + R * math.sin(a0r + span)
        tau = 2 * math.pi

        def f(px: float, py: float) -> float:
            if (math.atan2(py - cy, px - cx) - a0r) % tau <= span:
                return abs(math.hypot(px - cx, py - cy) - R) - r
            return min(math.hypot(px - ax, py - ay), math.hypot(px - bx, py - by)) - r
        self._put(f)

    def solid(self, sdf_units, opacity: float = 1.0, color=None) -> None:
        """Fill a shape given in grid units: a callable (k) -> SDF in px."""
        self._put(sdf_units(self.k), opacity, color)

    def dot(self, color) -> None:
        k = self.k
        self.img.fill(sd_circle(21.0 * k, 3.0 * k, max(2.0, 2.6 * k)), color)


def _pen(size: int, color, angle: float = 0.0) -> _Pen:
    return _Pen(int(size), color, angle)


def _finish(p: _Pen, dot) -> Image:
    if dot is not None:
        p.dot(dot)
    return p.img


def gauge_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A speedometer: the Performance page. Hover: the needle revs up."""
    p = _pen(size, color)
    p.arc(12, 14, 8, 160, 380)
    a = math.radians(-50 + 42 * t)          # up and to the right; hover: towards the right end
    p.line((12, 14), (12 + 5.6 * math.cos(a), 14 + 5.6 * math.sin(a)))
    p.solid(lambda k: sd_circle(12 * k, 14 * k, 1.5 * k))
    return _finish(p, dot)


def bulb_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A light bulb: the Lighting page. Hover: it lights up."""
    p = _pen(size, color)
    if t > 0:
        glass = lambda k: sd_union(sd_circle(12 * k, 10 * k, 5.6 * k),
                                   _sd_polygon([(8.0 * k, 13.5 * k), (16.0 * k, 13.5 * k), (14.5 * k, 16.5 * k),
                                                (9.5 * k, 16.5 * k)]))
        p.solid(glass, opacity=0.45 * t)
        for ang in (215, 270, 325):
            a = math.radians(ang)
            p.line((12 + 7.6 * math.cos(a), 10 + 7.6 * math.sin(a)), (12 + 9.4 * math.cos(a), 10 + 9.4 * math.sin(a)),
                   opacity=t)
    p.arc(12, 10, 5.6, 135, 405)
    p.line((8.04, 13.96), (9.5, 16.5), (14.5, 16.5), (15.96, 13.96))
    p.line((9.5, 19), (14.5, 19))
    p.line((10.8, 21.5), (13.2, 21.5))
    return _finish(p, dot)


def battery_line_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A battery lying down: the Battery page and the battery read-outs. Hover: it fills up."""
    p = _pen(size, color)
    p.box(3, 7.5, 19, 16.5, 2.2)
    p.line((21.6, 10.6), (21.6, 13.4))
    right = 12.0 + 4.0 * t
    p.solid(lambda k: sd_round_rect(6 * k, 10.2 * k, right * k, 13.8 * k, 0.6 * k))
    return _finish(p, dot)


def sliders_line_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """Two slider lines with knobs: the Settings page. Hover: the knobs slide."""
    p = _pen(size, color)
    for y, x_rest, x_hover in ((7.0, 15.0, 8.5), (17.0, 9.0, 15.5)):
        x = x_rest + (x_hover - x_rest) * t
        if x - 2.4 > 4:
            p.line((4, y), (x - 2.4, y))
        if x + 2.4 < 20:
            p.line((x + 2.4, y), (20, y))
        p.ring(x, y, 2.2)
    return _finish(p, dot)


def refresh_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A circular arrow: read the mouse again. Hover: one turn."""
    p = _pen(size, color, angle=2 * math.pi * t)
    p.arc(12, 12, 7.5, 0, 315)
    p.line((19.6, 4.6), (19.6, 9.2), (15.0, 9.2))
    return _finish(p, dot)


def signal_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """Radio waves: the wireless connection."""
    p = _pen(size, color)
    p.arc(12, 18, 10, 225, 315)
    p.arc(12, 18, 5.8, 225, 315)
    p.solid(lambda k: sd_circle(12 * k, 18 * k, 1.6 * k))
    return _finish(p, dot)


def plug_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A plug: the cable connection."""
    p = _pen(size, color)
    p.line((9, 3.5), (9, 8))
    p.line((15, 3.5), (15, 8))
    p.box(6, 8, 18, 14, 3)
    p.line((12, 14), (12, 20.5))
    return _finish(p, dot)


def screen_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A screen with a bar on it: the on-screen DPI."""
    p = _pen(size, color)
    p.box(3, 5, 21, 17, 2)
    p.line((8, 13), (16, 13))
    p.line((9, 20.5), (15, 20.5))
    return _finish(p, dot)


def pulse_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A pulse line: the polling rate."""
    p = _pen(size, color)
    p.line((3, 12), (7, 12), (9, 7), (13, 17), (15, 12), (21, 12))
    return _finish(p, dot)


def bolt_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A lightning bolt: Apply now."""
    p = _pen(size, color)
    p.line((13, 3), (6, 13), (11.2, 13), (10.4, 21), (17.6, 11), (12.2, 11), (13, 3))
    return _finish(p, dot)


def undo_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """An arrow turning back: Reset (put back what the mouse has)."""
    p = _pen(size, color)
    p.line((8.5, 5), (4, 9.5), (8.5, 14))
    p.line((4, 9.5), (14.5, 9.5))
    p.arc(14.5, 14.25, 4.75, 270, 450)
    p.line((14.5, 19), (9, 19))
    return _finish(p, dot)


def check_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A check mark: done (Saved, Applied)."""
    p = _pen(size, color)
    p.line((5, 12.5), (9.8, 17.2), (19, 7.2))
    return _finish(p, dot)


def chip_line_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A memory chip: the mouse's own memory (Save to mouse)."""
    p = _pen(size, color)
    p.box(6.5, 6.5, 17.5, 17.5, 1.8)
    for v in (9.5, 14.5):
        p.line((v, 3), (v, 6.5))
        p.line((v, 17.5), (v, 21))
        p.line((3, v), (6.5, v))
        p.line((17.5, v), (21, v))
    return _finish(p, dot)


def target_line_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """Two rings: a DPI stage, make it the active one."""
    p = _pen(size, color)
    p.ring(12, 12, 7.5)
    p.ring(12, 12, 2.5)
    return _finish(p, dot)


def drop_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A drop: change the color."""
    p = _pen(size, color)
    p.arc(12, 14.2, 6, -12, 192)
    p.line((5.9, 13.0), (12, 3.5), (18.1, 13.0))
    return _finish(p, dot)


def copy_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """Two sheets: copy."""
    p = _pen(size, color)
    p.box(8.5, 8.5, 19.5, 19.5, 2)
    p.line((15.5, 8.5), (15.5, 4.5), (4.5, 4.5), (4.5, 15.5), (8.5, 15.5))
    return _finish(p, dot)


def power_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A power symbol: switch a stage off (or on)."""
    p = _pen(size, color)
    p.line((12, 3.5), (12, 11.5))
    p.arc(12, 13, 7.5, 312, 588)
    return _finish(p, dot)


def lock_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A padlock: built in, nothing to change (an effect's own colors)."""
    p = _pen(size, color)
    p.box(5, 11, 19, 20.5, 2)
    p.arc(12, 8, 4.5, 180, 360)
    p.line((7.5, 8), (7.5, 11))
    p.line((16.5, 8), (16.5, 11))
    p.line((12, 14.5), (12, 16.5))
    return _finish(p, dot)


def edit_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A pencil: change it (a color, a preset's name)."""
    p = _pen(size, color)
    p.line((4.5, 19.5), (5.6, 15.4), (15.6, 5.4), (18.6, 8.4), (8.6, 18.4), (4.5, 19.5))
    p.line((13.4, 7.6), (16.4, 10.6))
    return _finish(p, dot)


def close_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A cross: delete, close."""
    p = _pen(size, color)
    p.line((6.5, 6.5), (17.5, 17.5))
    p.line((17.5, 6.5), (6.5, 17.5))
    return _finish(p, dot)


def plus_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A plus: add (a new preset)."""
    p = _pen(size, color)
    p.line((12, 5), (12, 19))
    p.line((5, 12), (19, 12))
    return _finish(p, dot)


def alert_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """An exclamation mark in a ring: something went wrong."""
    p = _pen(size, color)
    p.ring(12, 12, 8.5)
    p.line((12, 7.5), (12, 12.8))
    p.solid(lambda k: sd_circle(12 * k, 16.3 * k, 1.25 * k))
    return _finish(p, dot)


def info_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """An i in a ring: there is more to read when pointing at it."""
    p = _pen(size, color)
    p.ring(12, 12, 8.5)
    p.line((12, 11), (12, 16.5))
    p.solid(lambda k: sd_circle(12 * k, 7.6 * k, 1.25 * k))
    return _finish(p, dot)


def bell_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A bell: notifications."""
    p = _pen(size, color)
    p.line((12, 3), (12, 4.6))
    p.arc(12, 10.6, 5.6, 180, 360)
    p.line((6.4, 10.6), (6.4, 14.6), (4.6, 17.4), (19.4, 17.4), (17.6, 14.6), (17.6, 10.6))
    p.arc(12, 19.2, 2.2, 0, 180)
    return _finish(p, dot)


def funnel_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A funnel: a filter (the double-click filter)."""
    p = _pen(size, color)
    p.line((4, 5), (20, 5), (14, 12.5), (14, 19), (10, 20.8), (10, 12.5), (4, 5))
    return _finish(p, dot)


def page_glyph(size: int, color, t: float = 0.0, dot=None) -> Image:
    """A page with lines of text and a folded corner: a log file."""
    p = _pen(size, color)
    p.line((14, 3), (6, 3), (6, 21), (18.5, 21), (18.5, 7.5), (14, 3))
    p.line((14, 3), (14, 7.5), (18.5, 7.5))
    p.line((9, 12), (15.5, 12))
    p.line((9, 16), (15.5, 16))
    return _finish(p, dot)


for _g in (gauge_glyph, bulb_glyph, battery_line_glyph, sliders_line_glyph):
    _g.motion = "hold"          # type: ignore[attr-defined]
refresh_glyph.motion = "loop"   # type: ignore[attr-defined]

NAV_GLYPHS = (gauge_glyph, bulb_glyph, battery_line_glyph, sliders_line_glyph)

# The status line's icons (window footer, tray panel), by kind of message
STATUS_GLYPHS = {"ok": check_glyph, "error": alert_glyph, "warn": alert_glyph, "busy": refresh_glyph}


def stage_dot(size: int, color, ring=None) -> Image:
    """Round LED-color swatch used next to DPI stages in the tray menu."""
    n = int(size)
    img = Image(n, n)
    d = n * 0.62
    c = n / 2.0
    if ring is not None:
        img.fill(sd_circle(c, c, d / 2.0 + 1.0), ring)
    img.fill(sd_circle(c, c, d / 2.0), color)
    return img
