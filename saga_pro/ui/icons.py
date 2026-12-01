"""
App icon and tray battery badge ("Crimson Core" design), drawn with gfx.py.

Everything here is platform independent: it returns gfx.Image objects that the
Windows tray code turns into HICONs and the settings window turns into Tk images.
"""

from __future__ import annotations

from typing import Optional, Sequence

from . import theme
from .gfx import (
    Image,
    encode_ico,
    sd_circle,
    sd_inner_stroke,
    sd_round_rect,
    sd_segment,
    sd_subtract,
    sd_union,
)

APP_ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 256)


# --------------------------------------------------------------------------- app icon

def app_icon(size: int) -> Image:
    """Red HyperX tile with a stylized top-down mouse (body outline, button split, wheel)."""
    n = int(size)
    k = n / 64.0
    img = Image(n, n)
    img.fill(sd_round_rect(0, 0, n, n, 14 * k), theme.ACCENT)

    # Everything is snapped to whole pixels: the body width gets the same parity as the
    # split line so the line lands exactly on pixel columns instead of blurring across two.
    small = n <= 20
    stroke = max(1, int(round(4 * k)))
    split = 1 if small else stroke
    body_w = int(round(24 * k)) if not small else int(round(0.36 * n))
    if body_w % 2 != split % 2:
        body_w += 1 if small else -1
    bx0 = (n - body_w) // 2
    bx1 = bx0 + body_w
    by0 = int(round(10 * k))
    by1 = n - by0
    cx = bx0 + body_w / 2.0
    body = sd_round_rect(bx0, by0, bx1, by1, body_w / 2.0)
    split_end = by0 + int(round((by1 - by0) * 0.42))

    if small:
        # Title bar / tray sizes: solid white silhouette with a red button split reads best.
        img.fill(body, "#FFFFFF", bbox=(bx0, by0, bx1, by1))
        img.fill(sd_round_rect(cx - split / 2.0, by0 - 1, cx + split / 2.0, split_end, 0), theme.ACCENT)
        return img

    if n >= 32:
        # Scroll wheel: white pill on the split line, separated from it by a red gap.
        ww = split + 2 * max(1, int(round(k)))
        gap = max(1, int(round(1.5 * k)))
        wy0 = by0 + stroke + gap + max(1, int(round(2.5 * k)))
        wy1 = wy0 + max(3, int(round(8 * k)))
        split_end = max(split_end, wy1 + gap + max(1, int(round(3 * k))))

    img.fill(sd_inner_stroke(body, stroke), "#FFFFFF", bbox=(bx0, by0, bx1, by1))
    img.fill(sd_round_rect(cx - split / 2.0, by0, cx + split / 2.0, split_end, 0), "#FFFFFF")

    if n >= 32:
        img.fill(sd_round_rect(cx - ww / 2.0 - gap, wy0 - gap, cx + ww / 2.0 + gap, wy1 + gap,
                               ww / 2.0 + gap), theme.ACCENT)
        img.fill(sd_round_rect(cx - ww / 2.0, wy0, cx + ww / 2.0, wy1, ww / 2.0), "#FFFFFF")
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


NAV_GLYPHS = (target_glyph, spark_glyph, battery_glyph, sliders_glyph)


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
