"""
Lighting effects for the Saga Pro's single RGB zone (the scroll wheel) and the user's presets.

An effect is a function of the loop position t (0..1) that returns one color. The same
function drives the in-app preview, the live color streamed while editing, and the loop
of frames uploaded to the mouse, so all three show the same thing.
"""

from __future__ import annotations

import colorsys
import json
import math
import os
import random
import uuid
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .ui.gfx import hex_to_rgb, rgb_to_hex
from .device.protocol import MAX_FRAMES

RGB = Tuple[int, int, int]
Stop = Tuple[float, str]          # (position 0..1, "#RRGGBB")

MIN_STOPS, MAX_STOPS = 2, 6
SPEED_MIN, SPEED_MAX, SPEED_DEFAULT = 1, 100, 50
CONFETTI_COLORS = 8


@dataclass(frozen=True)
class EffectSpec:
    key: str
    name: str
    colors: str        # "one", "two", "gradient" or "fixed" (built-in colors)
    animated: bool = True


EFFECTS: Tuple[EffectSpec, ...] = (
    EffectSpec("solid", "Solid", "one", animated=False),
    EffectSpec("breathing", "Breathing", "one"),
    EffectSpec("alternating", "Alternating", "two"),
    EffectSpec("wave", "Wave", "gradient"),
    EffectSpec("spectrum", "Spectrum", "fixed"),
    EffectSpec("confetti", "Confetti", "fixed"),
    EffectSpec("sunrise", "Sunrise", "fixed"),
)
EFFECTS_BY_KEY: Dict[str, EffectSpec] = {e.key: e for e in EFFECTS}

SUNRISE_STOPS: Tuple[Stop, ...] = ((0.0, "#FFB200"), (0.25, "#FF6100"), (0.5, "#FF1400"), (0.75, "#FFB700"))
QUICK_COLORS = ("#E31837", "#FF6A00", "#FFD400", "#2ED47A", "#00D1C1", "#3BB8FF", "#7B4DFF", "#FFFFFF")


# --------------------------------------------------------------------------- presets

@dataclass
class Preset:
    name: str
    effect: str = "solid"
    stops: List[Stop] = field(default_factory=lambda: [(0.0, "#E31837"), (1.0, "#3BB8FF")])
    speed: int = SPEED_DEFAULT
    smooth: bool = True                 # alternating: blend instead of switching
    seed: int = 0                       # confetti: which random colors
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    @property
    def spec(self) -> EffectSpec:
        return EFFECTS_BY_KEY.get(self.effect, EFFECTS[0])

    @property
    def colors(self) -> List[str]:
        return [c for _, c in sorted(self.stops)]

    def copy(self, **changes) -> "Preset":
        data = asdict(self)
        data["stops"] = [tuple(s) for s in self.stops]
        data.update(changes)
        return Preset(**data)

    def signature(self) -> tuple:
        """What the mouse plays (name excluded): equal signatures need no new upload."""
        return (self.effect, tuple(sorted(self.stops)), self.speed, self.smooth, self.seed)

    def normalized(self) -> "Preset":
        stops = [(max(0.0, min(1.0, float(p))), rgb_to_hex(hex_to_rgb(c))) for p, c in self.stops]
        stops = sorted(stops)[:MAX_STOPS]
        while len(stops) < MIN_STOPS:
            stops.append((1.0, QUICK_COLORS[len(stops) % len(QUICK_COLORS)]))
        effect = self.effect if self.effect in EFFECTS_BY_KEY else "solid"
        speed = max(SPEED_MIN, min(SPEED_MAX, int(self.speed)))
        return self.copy(stops=stops, effect=effect, speed=speed, name=(self.name.strip() or "Preset")[:32])


def default_presets() -> List[Preset]:
    return [
        Preset("Rainbow", "spectrum", speed=50),
        Preset("Crimson", "solid", [(0.0, "#E31837"), (1.0, "#FF6A00")]),
        Preset("Ice breathing", "breathing", [(0.0, "#3BB8FF"), (1.0, "#FFFFFF")], speed=40),
        Preset("Sunset wave", "wave", [(0.0, "#FFB224"), (0.45, "#E31837"), (0.8, "#7B2CFF")], speed=45),
        Preset("Confetti", "confetti", speed=60, seed=7),
    ]


# --------------------------------------------------------------------------- color math

def _mix(a: RGB, b: RGB, t: float) -> RGB:
    return (int(a[0] + (b[0] - a[0]) * t), int(a[1] + (b[1] - a[1]) * t), int(a[2] + (b[2] - a[2]) * t))


def _scale(c: RGB, k: float) -> RGB:
    return (int(c[0] * k), int(c[1] * k), int(c[2] * k))


def _ease(t: float) -> float:
    return 0.5 - 0.5 * math.cos(math.pi * t)


def gradient_at(stops: Sequence[Stop], pos: float, wrap: bool = True) -> RGB:
    """Color at `pos` (0..1) of a gradient; with `wrap` the last color blends back into the first."""
    pts = sorted((p, hex_to_rgb(c)) for p, c in stops)
    if len(pts) == 1:
        return pts[0][1]
    pos %= 1.0
    first_p, first_c = pts[0]
    last_p, last_c = pts[-1]
    if pos < first_p or pos > last_p:
        if not wrap:
            return first_c if pos < first_p else last_c
        span = 1.0 - last_p + first_p
        t = ((pos - last_p) % 1.0) / span if span > 1e-6 else 0.0
        return _mix(last_c, first_c, t)
    for (p0, c0), (p1, c1) in zip(pts, pts[1:]):
        if p0 <= pos <= p1:
            return _mix(c0, c1, (pos - p0) / (p1 - p0) if p1 > p0 else 0.0)
    return last_c


def _confetti_palette(seed: int) -> List[RGB]:
    rnd = random.Random(seed * 7919 + 17)
    hues, out = [], []
    while len(out) < CONFETTI_COLORS:
        h = rnd.random()
        if all(min(abs(h - o), 1 - abs(h - o)) > 0.08 for o in hues[-2:]):   # neighbours differ
            hues.append(h)
            r, g, b = colorsys.hsv_to_rgb(h, 1.0, 1.0)
            out.append((int(r * 255), int(g * 255), int(b * 255)))
    return out


def color_at(preset: Preset, t: float) -> RGB:
    """Color of the effect at loop position t (0..1)."""
    t %= 1.0
    cols = [hex_to_rgb(c) for c in preset.colors] or [(255, 0, 0)]
    e = preset.effect
    if e == "solid":
        return cols[0]
    if e == "breathing":
        return _scale(cols[0], math.sin(math.pi * t) ** 2)
    if e == "alternating":
        a, b = cols[0], cols[1] if len(cols) > 1 else (0, 0, 0)
        if not preset.smooth:
            return a if t < 0.5 else b
        return _mix(a, b, _ease(t * 2)) if t < 0.5 else _mix(b, a, _ease(t * 2 - 1))
    if e == "wave":
        return gradient_at(preset.stops, t)
    if e == "spectrum":
        r, g, b = colorsys.hsv_to_rgb(t, 1.0, 1.0)
        return (int(r * 255), int(g * 255), int(b * 255))
    if e == "confetti":
        pal = _confetti_palette(preset.seed)
        x = t * len(pal)
        i = int(x) % len(pal)
        return _mix(pal[i], pal[(i + 1) % len(pal)], _ease(min(1.0, (x - int(x)) * 2.5)))
    if e == "sunrise":
        return gradient_at(SUNRISE_STOPS, t)
    return cols[0]


def frames_for(preset: Preset) -> List[RGB]:
    """One loop for the mouse: a single frame for a static color, MAX_FRAMES otherwise."""
    if not preset.spec.animated:
        return [color_at(preset, 0.0)]
    return [color_at(preset, i / MAX_FRAMES) for i in range(MAX_FRAMES)]


def loop_seconds(speed: int) -> float:
    """Length of one loop at `speed` (1..100), used by the preview and the live stream.
    Mouse playback speed is set by the same value (8 s at 1, ~2.9 s at 50, 1 s at 100)."""
    speed = max(SPEED_MIN, min(SPEED_MAX, int(speed)))
    return 8.0 * 0.5 ** ((speed - 1) / 33.0)


# --------------------------------------------------------------------------- storage

def config_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "PulsefireSagaProControl")


@dataclass
class LightingConfig:
    enabled: bool = True
    brightness: int = 100
    preview_on_mouse: bool = True
    active_id: str = ""
    presets: List[Preset] = field(default_factory=default_presets)
    recent_colors: List[str] = field(default_factory=list)      # color picker, newest first

    def __post_init__(self) -> None:
        if not self.presets:
            self.presets = default_presets()
        if not any(p.id == self.active_id for p in self.presets):
            self.active_id = self.presets[0].id

    @property
    def active(self) -> Preset:
        return next(p for p in self.presets if p.id == self.active_id)

    def index_of(self, preset_id: str) -> int:
        return next((i for i, p in enumerate(self.presets) if p.id == preset_id), -1)

    def replace(self, preset: Preset) -> None:
        i = self.index_of(preset.id)
        if i >= 0:
            self.presets[i] = preset


def _path() -> str:
    return os.path.join(config_dir(), "lighting.json")


def load_config() -> LightingConfig:
    try:
        with open(_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        presets = []
        for raw in data.get("presets", []):
            try:
                raw = dict(raw)
                raw["stops"] = [(float(p), str(c)) for p, c in raw.get("stops", [])]
                known = {k: raw[k] for k in Preset.__dataclass_fields__ if k in raw}
                presets.append(Preset(**known).normalized())
            except (TypeError, ValueError):
                continue
        return LightingConfig(
            enabled=bool(data.get("enabled", True)),
            brightness=max(0, min(100, int(data.get("brightness", 100)))),
            preview_on_mouse=bool(data.get("preview_on_mouse", True)),
            active_id=str(data.get("active_id", "")),
            presets=presets,
            recent_colors=_recent_colors(data.get("recent_colors", [])),
        )
    except (OSError, ValueError, TypeError, AttributeError):
        return LightingConfig()


def _recent_colors(raw) -> List[str]:
    out: List[str] = []
    for c in raw if isinstance(raw, list) else []:
        try:
            c = rgb_to_hex(hex_to_rgb(str(c))).upper()
        except ValueError:
            continue
        if c not in out:
            out.append(c)
    return out[:8]


def save_config(cfg: LightingConfig) -> Optional[str]:
    """Write the config atomically; returns an error message or None."""
    data = {
        "version": 1,
        "enabled": cfg.enabled,
        "brightness": cfg.brightness,
        "preview_on_mouse": cfg.preview_on_mouse,
        "active_id": cfg.active_id,
        "presets": [dict(asdict(p), stops=[[p_, c] for p_, c in p.stops]) for p in cfg.presets],
        "recent_colors": list(cfg.recent_colors),
    }
    try:
        os.makedirs(config_dir(), exist_ok=True)
        tmp = _path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, _path())
        return None
    except OSError as exc:
        return str(exc)
