"""
Tiny dependency-free anti-aliased rasterizer + PNG / ICO encoders (pure Python stdlib).

Shapes are described as signed distance functions (SDF, in pixels: negative inside),
so every edge gets ~1 px of analytic anti-aliasing at any size. Used for the app icon,
the tray battery badge and the rounded shapes of the settings window.
"""

from __future__ import annotations

import base64
import math
import struct
import zlib
from typing import Callable, List, Optional, Sequence, Tuple

RGB = Tuple[int, int, int]
Color = Tuple[int, ...]  # (r, g, b) or (r, g, b, a), 0-255
Sdf = Callable[[float, float], float]


# --------------------------------------------------------------------------- colors

def hex_to_rgb(value: str) -> RGB:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def rgb_to_hex(rgb: Sequence[int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*(max(0, min(255, int(round(c)))) for c in rgb[:3]))


def as_rgb(color) -> RGB:
    return hex_to_rgb(color) if isinstance(color, str) else tuple(color[:3])  # type: ignore[return-value]


def mix(c1, c2, t: float) -> RGB:
    a, b = as_rgb(c1), as_rgb(c2)
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))  # type: ignore[return-value]


def _clamp01(v: float) -> float:
    return 0.0 if v <= 0.0 else (1.0 if v >= 1.0 else v)


def coverage(d: float) -> float:
    """Pixel coverage for a signed distance measured at the pixel center."""
    return 0.0 if d >= 0.5 else (1.0 if d <= -0.5 else 0.5 - d)


# --------------------------------------------------------------------------- SDF primitives

def sd_round_rect(x0: float, y0: float, x1: float, y1: float, r: float) -> Sdf:
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    hw, hh = (x1 - x0) / 2.0, (y1 - y0) / 2.0
    r = max(0.0, min(r, hw, hh))
    bx, by = hw - r, hh - r
    sqrt = math.sqrt

    def f(px: float, py: float) -> float:
        qx = abs(px - cx) - bx
        qy = abs(py - cy) - by
        if qx > 0.0 and qy > 0.0:
            return sqrt(qx * qx + qy * qy) - r
        return (qx if qx > qy else qy) - r

    return f


def sd_circle(cx: float, cy: float, r: float) -> Sdf:
    hyp = math.hypot
    return lambda px, py: hyp(px - cx, py - cy) - r


def sd_segment(ax: float, ay: float, bx: float, by: float, r: float) -> Sdf:
    """Capsule (line segment with round caps) of half-thickness r."""
    dx, dy = bx - ax, by - ay
    ll = dx * dx + dy * dy
    hyp = math.hypot

    def f(px: float, py: float) -> float:
        if ll == 0.0:
            return hyp(px - ax, py - ay) - r
        t = ((px - ax) * dx + (py - ay) * dy) / ll
        t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
        return hyp(px - ax - dx * t, py - ay - dy * t) - r

    return f


def sd_polyline(points: Sequence[Tuple[float, float]], r: float) -> Sdf:
    segs = [sd_segment(*points[i], *points[i + 1], r) for i in range(len(points) - 1)]
    return sd_union(*segs) if len(segs) > 1 else segs[0]


def sd_union(*fs: Sdf) -> Sdf:
    if len(fs) == 1:
        return fs[0]

    def f(px: float, py: float) -> float:
        return min(g(px, py) for g in fs)

    return f


def sd_subtract(a: Sdf, b: Sdf) -> Sdf:
    return lambda px, py: max(a(px, py), -b(px, py))


def sd_inner_stroke(shape: Sdf, width: float) -> Sdf:
    """Band of `width` px running along the inside of the shape boundary."""
    return lambda px, py: max(shape(px, py), -(shape(px, py) + width))


def sd_arc(cx: float, cy: float, radius: float, width: float, start_deg: float, sweep_deg: float) -> Sdf:
    """Round-capped arc. Angles are clockwise from 12 o'clock."""
    half = width / 2.0
    if sweep_deg >= 359.999:
        hyp = math.hypot
        return lambda px, py: abs(hyp(px - cx, py - cy) - radius) - half
    start = math.radians(start_deg) % math.tau
    sweep = math.radians(max(0.0, sweep_deg))
    a0, a1 = start, start + sweep
    c0 = (cx + radius * math.sin(a0), cy - radius * math.cos(a0))
    c1 = (cx + radius * math.sin(a1), cy - radius * math.cos(a1))
    hyp, atan2, tau = math.hypot, math.atan2, math.tau

    def f(px: float, py: float) -> float:
        dx, dy = px - cx, py - cy
        ang = (atan2(dx, -dy) - start) % tau
        if ang <= sweep:
            return abs(hyp(dx, dy) - radius) - half
        return min(hyp(px - c0[0], py - c0[1]), hyp(px - c1[0], py - c1[1])) - half

    return f


# --------------------------------------------------------------------------- image

class Image:
    """RGBA image stored as premultiplied floats (0..1), one list per channel."""

    def __init__(self, width: int, height: int, background: Optional[Color] = None) -> None:
        self.w, self.h = int(width), int(height)
        n = self.w * self.h
        if background is None:
            self.r = [0.0] * n
            self.g = [0.0] * n
            self.b = [0.0] * n
            self.a = [0.0] * n
        else:
            r, g, b = as_rgb(background)
            a = (background[3] / 255.0) if (not isinstance(background, str) and len(background) > 3) else 1.0
            self.r = [r / 255.0 * a] * n
            self.g = [g / 255.0 * a] * n
            self.b = [b / 255.0 * a] * n
            self.a = [a] * n

    def fill(self, sdf: Sdf, color, bbox: Optional[Tuple[float, float, float, float]] = None,
             opacity: float = 1.0) -> None:
        """Composite `color` (source-over) wherever the SDF is inside, anti-aliased."""
        r, g, b = as_rgb(color)
        alpha = opacity * ((color[3] / 255.0) if (not isinstance(color, str) and len(color) > 3) else 1.0)
        cr, cg, cb = r / 255.0, g / 255.0, b / 255.0
        if bbox is None:
            x0, y0, x1, y1 = 0, 0, self.w, self.h
        else:
            x0 = max(0, int(math.floor(bbox[0] - 1)))
            y0 = max(0, int(math.floor(bbox[1] - 1)))
            x1 = min(self.w, int(math.ceil(bbox[2] + 1)))
            y1 = min(self.h, int(math.ceil(bbox[3] + 1)))
        R, G, B, A, W = self.r, self.g, self.b, self.a, self.w
        for y in range(y0, y1):
            py = y + 0.5
            base = y * W
            for x in range(x0, x1):
                d = sdf(x + 0.5, py)
                if d >= 0.5:
                    continue
                s = alpha if d <= -0.5 else alpha * (0.5 - d)
                i = base + x
                inv = 1.0 - s
                R[i] = cr * s + R[i] * inv
                G[i] = cg * s + G[i] * inv
                B[i] = cb * s + B[i] * inv
                A[i] = s + A[i] * inv

    # ---- exports -----------------------------------------------------------------

    def _straight(self, i: int) -> Tuple[int, int, int, int]:
        a = self.a[i]
        if a <= 0.0:
            return 0, 0, 0, 0
        return (
            int(round(_clamp01(self.r[i] / a) * 255)),
            int(round(_clamp01(self.g[i] / a) * 255)),
            int(round(_clamp01(self.b[i] / a) * 255)),
            int(round(_clamp01(a) * 255)),
        )

    def rgba_bytes(self) -> bytes:
        out = bytearray(self.w * self.h * 4)
        for i in range(self.w * self.h):
            out[i * 4:i * 4 + 4] = bytes(self._straight(i))
        return bytes(out)

    def bgra_bytes(self, premultiplied: bool = False, bottom_up: bool = False) -> bytes:
        """Pixel data for Win32 DIBs: icons use straight alpha, menu bitmaps premultiplied."""
        w, h = self.w, self.h
        out = bytearray(w * h * 4)
        rows = range(h - 1, -1, -1) if bottom_up else range(h)
        o = 0
        for y in rows:
            for x in range(w):
                i = y * w + x
                if premultiplied:
                    a = _clamp01(self.a[i])
                    out[o:o + 4] = bytes((
                        int(round(_clamp01(self.b[i]) * 255)),
                        int(round(_clamp01(self.g[i]) * 255)),
                        int(round(_clamp01(self.r[i]) * 255)),
                        int(round(a * 255)),
                    ))
                else:
                    r, g, b, a8 = self._straight(i)
                    out[o:o + 4] = bytes((b, g, r, a8))
                o += 4
        return bytes(out)

    def png(self) -> bytes:
        return encode_png(self.w, self.h, self.rgba_bytes(), 4)

    def png_base64(self) -> str:
        return base64.b64encode(self.png()).decode("ascii")


# --------------------------------------------------------------------------- fast rounded rect

def rounded_rect_pixels(width: int, height: int, radius: float, fill, background=None,
                        border=None, border_width: float = 0.0) -> Tuple[bytes, int]:
    """
    Fast rounded rectangle (optionally with an inner border).

    Only the four corner squares are evaluated per pixel; straight rows are copied,
    so even window-sized cards render in a few milliseconds.
    Returns (pixel bytes, channels): RGB when `background` is given, otherwise RGBA.
    """
    w, h = int(width), int(height)
    radius = max(0.0, min(float(radius), w / 2.0, h / 2.0))
    sdf = sd_round_rect(0.0, 0.0, float(w), float(h), radius)
    fr, fg, fb = as_rgb(fill)
    br, bgc, bb = as_rgb(border) if border is not None else (fr, fg, fb)
    bw = float(border_width) if border is not None else 0.0
    opaque = background is not None
    if opaque:
        kr, kg, kb = as_rgb(background)
    channels = 3 if opaque else 4

    cache = {}

    def px(xc: float, yc: float) -> bytes:
        d = sdf(xc, yc)
        co = coverage(d)
        ci = coverage(d + bw) if bw > 0 else co
        key = (round(co, 4), round(ci, 4))
        hit = cache.get(key)
        if hit is not None:
            return hit
        # premultiplied: border over transparent, then fill over that
        pr = br * co * (1 - ci) + fr * ci
        pg = bgc * co * (1 - ci) + fg * ci
        pb = bb * co * (1 - ci) + fb * ci
        pa = co * (1 - ci) + ci
        if opaque:
            val = bytes((
                int(round(pr + kr * (1 - pa))),
                int(round(pg + kg * (1 - pa))),
                int(round(pb + kb * (1 - pa))),
            ))
        elif pa <= 0:
            val = b"\x00\x00\x00\x00"
        else:
            val = bytes((int(round(pr / pa)), int(round(pg / pa)), int(round(pb / pa)), int(round(pa * 255))))
        cache[key] = val
        return val

    edge = int(math.ceil(max(radius, bw))) + 1
    edge = min(edge, (w + 1) // 2)
    rows: List[bytes] = [b""] * h
    half_rows = (h + 1) // 2
    straight_row: Optional[bytes] = None
    for y in range(half_rows):
        yc = y + 0.5
        is_straight = y >= edge
        if is_straight and straight_row is not None:
            rows[y] = straight_row
            continue
        left = b"".join(px(x + 0.5, yc) for x in range(edge))
        mid_px = px(w / 2.0, yc)
        mid_count = w - 2 * edge
        right = b"".join(px(x + 0.5, yc) for x in range(w - edge, w))
        row = left + mid_px * max(0, mid_count) + right if mid_count >= 0 else \
            b"".join(px(x + 0.5, yc) for x in range(w))
        rows[y] = row
        if is_straight:
            straight_row = row
    for y in range(half_rows, h):
        rows[y] = rows[h - 1 - y]
    return b"".join(rows), channels


def ring_gauge_pixels(size: int, radius: float, width: float, fraction: float, color, track,
                      background) -> bytes:
    """
    Opaque RGB circular gauge: full `track` ring plus a round-capped `color` arc that starts
    at 12 o'clock and sweeps clockwise by `fraction`. Only the ring band is evaluated.
    """
    n = int(size)
    c = n / 2.0
    kr, kg, kb = as_rgb(background)
    tr, tg, tb = as_rgb(track)
    ar, ag, ab = as_rgb(color)
    half = width / 2.0
    frac = max(0.0, min(1.0, fraction))
    arc = sd_arc(c, c, radius, width, 0.0, frac * 360.0) if frac > 0 else None
    bg_px = bytes((kr, kg, kb))
    outer = radius + half + 1.0
    inner = max(0.0, radius - half - 1.0)
    rows = []
    hyp = math.hypot
    for y in range(n):
        py = y + 0.5
        dy = py - c
        if abs(dy) > outer:
            rows.append(bg_px * n)
            continue
        row = bytearray(bg_px * n)
        xo = math.sqrt(max(0.0, outer * outer - dy * dy))
        spans = [(c - xo, c + xo)]
        if abs(dy) < inner:
            xi = math.sqrt(inner * inner - dy * dy)
            spans = [(c - xo, c - xi), (c + xi, c + xo)]
        for s0, s1 in spans:
            for x in range(max(0, int(s0) - 1), min(n, int(math.ceil(s1)) + 1)):
                px_ = x + 0.5
                ct = coverage(abs(hyp(px_ - c, dy) - radius) - half)
                ca = coverage(arc(px_, py)) if arc is not None else 0.0
                if ct <= 0.0 and ca <= 0.0:
                    continue
                r = kr + (tr - kr) * ct
                g = kg + (tg - kg) * ct
                b = kb + (tb - kb) * ct
                r += (ar - r) * ca
                g += (ag - g) * ca
                b += (ab - b) * ca
                row[x * 3:x * 3 + 3] = bytes((int(round(r)), int(round(g)), int(round(b))))
        rows.append(bytes(row))
    return b"".join(rows)


# --------------------------------------------------------------------------- encoders

def encode_png(width: int, height: int, raw: bytes, channels: int) -> bytes:
    """Encode raw 8-bit RGB (3) or RGBA (4) pixel rows as PNG."""
    stride = width * channels
    filtered = bytearray()
    for y in range(height):
        filtered.append(0)
        filtered += raw[y * stride:(y + 1) * stride]

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    color_type = 6 if channels == 4 else 2
    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(filtered), 6))
        + chunk(b"IEND", b"")
    )


def png_base64(width: int, height: int, raw: bytes, channels: int) -> str:
    return base64.b64encode(encode_png(width, height, raw, channels)).decode("ascii")


def encode_ico(images: Sequence[Image]) -> bytes:
    """
    Multi-size .ico: 32-bit BMP entries (+ AND mask) for sizes below 256,
    PNG-compressed entry for 256 px, as Windows itself does.
    """
    entries = []
    for img in images:
        n = img.w
        if n >= 256:
            data = img.png()
        else:
            header = struct.pack("<IiiHHIIiiII", 40, n, n * 2, 1, 32, 0, 0, 0, 0, 0, 0)
            xor = img.bgra_bytes(premultiplied=False, bottom_up=True)
            mask_stride = ((n + 31) // 32) * 4
            mask = bytearray(mask_stride * n)
            for row in range(n):
                y = n - 1 - row  # bottom-up
                for x in range(n):
                    if img.a[y * n + x] <= 0.0:
                        mask[row * mask_stride + x // 8] |= 0x80 >> (x % 8)
            data = header + xor + bytes(mask)
        entries.append((n, data))

    out = bytearray(struct.pack("<HHH", 0, 1, len(entries)))
    offset = 6 + 16 * len(entries)
    for n, data in entries:
        dim = 0 if n >= 256 else n
        out += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    for _, data in entries:
        out += data
    return bytes(out)
