"""
App icon and tray battery badge ("Crimson Core" design), drawn with gfx.py.

Everything here is platform independent: it returns gfx.Image objects that the
Windows tray code turns into HICONs and the settings window turns into Tk images.
"""

from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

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


# --------------------------------------------------------------------------- pixel-snapped digit font

def _glyph(ch: str, x: float, y: float, w: float, h: float, s: float) -> List[List[Tuple[float, float]]]:
    """Centerline polylines of a geometric 'digital' glyph inside the box (x, y, w, h)."""
    a = s / 2.0
    L, R = x + a, x + w - a
    T, B = y + a, y + h - a
    M = y + h / 2.0
    if ch == "0":
        return [[(L, T), (R, T), (R, B), (L, B), (L, T)]]
    if ch == "1":
        return [[(R, T), (R, B)], [(x + a, T + a), (R, T + a)]]
    if ch == "2":
        return [[(L, T), (R, T), (R, M), (L, M), (L, B), (R, B)]]
    if ch == "3":
        return [[(L, T), (R, T), (R, B), (L, B)], [(L + a, M), (R, M)]]
    if ch == "4":
        return [[(L, T), (L, M), (R, M)], [(R, T), (R, B)]]
    if ch == "5":
        return [[(R, T), (L, T), (L, M), (R, M), (R, B), (L, B)]]
    if ch == "6":
        return [[(R, T), (L, T), (L, B), (R, B), (R, M), (L, M)]]
    if ch == "7":
        return [[(L, T), (R, T), (R, B)]]
    if ch == "8":
        return [[(L, T), (R, T), (R, B), (L, B), (L, T)], [(L, M), (R, M)]]
    if ch == "9":
        return [[(R, M), (L, M), (L, T), (R, T), (R, B), (L, B)]]
    if ch in ("z", "Z"):
        return [[(L, T), (R, T), (L, B), (R, B)]]
    if ch == "-":
        return [[(L, M), (R, M)]]
    return []


def _draw_text(img: Image, text: str, x: float, y: float, h: int, w: int, w1: int, s: int, gap: int,
               color) -> None:
    for ch in text:
        gw = w1 if ch == "1" else w
        lines = _glyph(ch, x, y, gw, h, s)
        if lines:
            sdf = sd_polyline(lines[0], s / 2.0) if len(lines) == 1 else _union_lines(lines, s / 2.0)
            img.fill(sdf, color, bbox=(x, y, x + gw, y + h))
        x += gw + gap


def _union_lines(lines, r):
    fs = [sd_polyline(pts, r) for pts in lines]
    return lambda px, py: min(f(px, py) for f in fs)


# --------------------------------------------------------------------------- tray badge

def _tray_digit_metrics(n: int, text: str) -> Tuple[int, int, int, int, int, int]:
    """
    (glyph height, digit width, '1' width, stroke, gap, top) for the tray badge.

    The digits use the full icon height minus a pixel or two (14 px at 16 px) and the
    full width, and stay on whole pixels so they render crisp at every display scale.
    """
    s = max(2, int(round(n / 8.0)))
    h = n - 2 * max(1, int(round(n / 16.0)))
    if (h - s) % 2:          # the middle bar must land on whole pixels
        h -= 1
    w = int(round(h * 0.52))
    gap = max(1, int(round(s * 0.75)))
    w1 = s + max(1, int(round(s * 0.5)))   # '1' = stem + small flag

    def total() -> int:
        return sum(w1 if c == "1" else w for c in text) + gap * (len(text) - 1)

    while total() > n:
        if w - 2 * s > 2:
            w -= 1                # narrower digits first, keeping 2 px+ counters
        elif gap > 1:
            gap -= 1
        elif w1 > s:
            w1 = s                # '1' becomes a plain stem ("100")
        elif w - 2 * s > 1:
            w -= 1                # last resort: 1 px counters
        else:
            break
    return h, w, w1, s, gap, (n - h) // 2


def tray_badge(size: int, level: Optional[int], charging: bool = False, asleep: bool = False,
               light: bool = False) -> Image:
    """
    Battery percentage drawn as large glyphs on a transparent background, like the
    Windows system tray icons: white on a dark taskbar, near-black on a light one
    (`light`), red when low and blue while charging. Asleep shows a grey "zZ",
    disconnected a grey dash.
    """
    n = int(size)
    img = Image(n, n)
    pal = theme.TRAY_LIGHT if light else theme.TRAY_DARK
    pct = None if level is None else max(0, min(100, int(level)))

    if pct is not None:
        if charging:
            ink = pal["charging"]
        elif pct < theme.LOW_BATTERY_PCT:
            ink = pal["low"]
        else:
            ink = pal["ink"]
        text = str(pct)
        h, w, w1, s, gap, top = _tray_digit_metrics(n, text)
        total = sum(w1 if c == "1" else w for c in text) + gap * (len(text) - 1)
        _draw_text(img, text, (n - total) // 2, top, h, w, w1, s, gap, ink)
    elif asleep:
        h, w, w1, s, gap, top = _tray_digit_metrics(n, "zz")
        small_h = int(round(h * 0.66))
        small_h -= (small_h - s) % 2
        small_w = max(2 * s + 1, int(round(w * 0.8)))
        tx = (n - (small_w + gap + w)) // 2
        _draw_text(img, "z", tx, top + h - small_h, small_h, small_w, small_w, s, gap, pal["muted"])
        _draw_text(img, "Z", tx + small_w + gap, top, h, w, w, s, gap, pal["muted"])
    else:
        s = max(2, int(round(n / 8.0)))
        dash_w = n // 2
        x0 = (n - dash_w) // 2
        y0 = n // 2 - s // 2
        img.fill(sd_round_rect(x0, y0, x0 + dash_w, y0 + s, s / 2.0), pal["muted"])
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


def _bell(n: float):
    return sd_union(
        sd_round_rect(n * 0.27, n * 0.16, n * 0.73, n * 0.74, n * 0.23),     # dome
        sd_round_rect(n * 0.14, n * 0.60, n * 0.86, n * 0.74, n * 0.07),     # flared rim
        sd_circle(n * 0.5, n * 0.83, n * 0.09),                              # clapper
        sd_circle(n * 0.5, n * 0.14, n * 0.06),                              # knob
    )


def bell_glyph(size: int, color) -> Image:
    """A bell: battery notifications are on."""
    n = int(size)
    img = Image(n, n)
    img.fill(_bell(n), color)
    return img


def bell_off_glyph(size: int, color) -> Image:
    """The bell crossed out, with a gap around the slash: battery notifications are off."""
    n = int(size)
    img = Image(n, n)
    w = max(1.0, n * 0.065)
    slash = (n * 0.12, n * 0.10, n * 0.88, n * 0.90)
    img.fill(sd_subtract(_bell(n), sd_segment(*slash, w * 2.4)), color)
    img.fill(sd_segment(*slash, w), color)
    return img


GLYPHS = {"chip": chip_glyph, "bell": bell_glyph, "bell_off": bell_off_glyph}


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
