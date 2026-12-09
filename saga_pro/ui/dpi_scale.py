"""
One DPI scale for all five stages (Performance page): 200 to 26,000 on a logarithmic ruler,
with a marker per stage in its LED color. Drag a marker to change that stage's DPI; the
keyboard works too (Up/Down picks a marker, Left/Right moves it by 50, Page Up/Down by 500).
"""

from __future__ import annotations

import math
import tkinter as tk
from typing import Callable, List, Optional, Sequence, Tuple

from . import motion, theme
from ..device.protocol import DPI_MAX, DPI_MIN, DPI_STEP
from .gfx import mix, rgb_to_hex
from .widgets import Ui, led_image

AXIS = (200, 400, 800, 1600, 3200, 6400, 12800, 26000)
TICKS = 121                 # one major tick every 10
GRAB_PX = 14                # how close to a marker a press has to be to pick it up
CLICK_SLOP = 4              # moving less than this between press and release is a click, not a drag

# Rows, in 96-DPI px from the top
LABEL_Y = (10, 25)          # DPI over each marker; two rows so close markers stay readable
LED_Y = 44
BASE_Y = 86                 # bottom of the ticks
MAJOR_H, MINOR_H = 22, 14
AXIS_Y = 101
HEIGHT = 112
SIDE = 24                   # room for the first and last axis label
NEAR_H = 18                 # minor ticks right at the active value stand a little taller
NEAR = 0.025                # how close (fraction of the scale) counts as "at the value"
GLOW = 0.12                 # ticks left of the value fade from bright to dim over this span
WAVE_MS = 450               # the lit part runs from the last active value to the new one
WAVE_W = 0.06               # width of the bright band at its head


def fmt(dpi: int) -> str:
    return f"{dpi:,}"


def axis_label(dpi: int) -> str:
    return f"{dpi // 1000}K" if dpi >= 10000 else (f"{dpi / 1000:g}K" if dpi >= 1000 else str(dpi))


class DpiScale(tk.Canvas):
    def __init__(self, parent: tk.Misc, ui: Ui, width: int,
                 on_change: Callable[[int, int, bool], None], bg: str = theme.BG,
                 on_activate: Optional[Callable[[int], None]] = None) -> None:
        self.ui = ui
        px = ui.px
        self._cw, self._ch = px(width), px(HEIGHT)
        super().__init__(parent, width=self._cw, height=self._ch, bg=bg, highlightthickness=0, bd=0,
                         takefocus=1)
        self._bgc = bg
        self._on_change = on_change
        self._on_activate = on_activate     # a click on a marker without dragging it
        self._press_x: Optional[int] = None
        self._moved = False
        self._x0, self._x1 = px(SIDE), self._cw - px(SIDE)
        self._stages: List[Tuple[int, str, bool]] = []
        self._active = 0
        self._focus_idx = 0                 # the marker the keyboard moves
        self._has_focus = False
        self._drag: Optional[int] = None
        self._hover: Optional[int] = None

        base = px(BASE_Y)
        self._ticks = []
        self._tick_x: List[int] = []
        self._tick_style: List[Optional[Tuple[str, int]]] = []     # (color, height) as drawn
        for i in range(TICKS):
            x = round(self._x0 + (self._x1 - self._x0) * i / (TICKS - 1))
            h = px(MAJOR_H if i % 10 == 0 else MINOR_H)
            self._ticks.append(self.create_rectangle(x - 1, base - h, x + 1, base, width=0, fill=theme.TRACK))
            self._tick_x.append(x)
            self._tick_style.append(None)
        self._shown: Optional[Tuple[int, int]] = None      # (active stage, its DPI) last drawn
        self._wave: Optional[motion.Tween] = None
        self._lit: Optional[float] = None                   # during a wave: where the lit part ends, 0..1
        self._glow = 0.0                                    # ...and how bright its head is
        self._axis = []
        for d in AXIS:
            self._axis.append((d, self.create_text(self._x(d), px(AXIS_Y), text=axis_label(d),
                                                   font=ui.font("label"), fill=theme.MUTED)))
        # Per stage: line, LED, label. Created on the first set_stages.
        self._lines: List[int] = []
        self._leds: List[int] = []
        self._labels: List[int] = []
        self._led_refs: List[Optional[tk.PhotoImage]] = []

        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_motion_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Motion>", self._on_hover)
        self.bind("<Leave>", lambda e: self._set_hover(None))
        self.bind("<MouseWheel>", self._on_wheel)
        self.bind("<Left>", lambda e: self._nudge(-1))
        self.bind("<Right>", lambda e: self._nudge(1))
        self.bind("<Prior>", lambda e: self._nudge(10))
        self.bind("<Next>", lambda e: self._nudge(-10))
        self.bind("<Up>", lambda e: self._cycle(1))
        self.bind("<Down>", lambda e: self._cycle(-1))
        for seq in ("<Return>", "<KP_Enter>"):
            self.bind(seq, lambda e: self._activate(self._focus_idx))
        self.bind("<FocusIn>", lambda e: self._set_focus(True))
        self.bind("<FocusOut>", lambda e: self._set_focus(False))
        self.bind("<Destroy>", lambda e: motion.stop(self._wave, finish=False), add="+")

    # ---- geometry ---------------------------------------------------------------------

    def _x(self, dpi: float) -> float:
        t = math.log(max(DPI_MIN, min(DPI_MAX, dpi)) / DPI_MIN) / math.log(DPI_MAX / DPI_MIN)
        return self._x0 + (self._x1 - self._x0) * t

    def _dpi(self, x: float) -> int:
        t = (max(self._x0, min(self._x1, x)) - self._x0) / max(1.0, self._x1 - self._x0)
        v = DPI_MIN * (DPI_MAX / DPI_MIN) ** t
        return int(max(DPI_MIN, min(DPI_MAX, round(v / DPI_STEP) * DPI_STEP)))

    def marker_x(self, idx: int) -> float:
        return self._x(self._stages[idx][0])

    def _nearest(self, x: float, y: float) -> Optional[int]:
        """The marker under the pointer (the active one wins a tie), or None."""
        if not self._stages or y > self.ui.px(BASE_Y + 4):
            return None
        best, best_d = None, float(self.ui.px(GRAB_PX))
        order = [self._active] + [i for i in range(len(self._stages)) if i != self._active]
        for i in order:
            d = abs(self.marker_x(i) - x)
            if d < best_d - 0.5:
                best, best_d = i, d
        return best

    # ---- state --------------------------------------------------------------------------

    def set_stages(self, stages: Sequence[Tuple[int, str, bool]], active: int) -> None:
        """(dpi, color "#RRGGBB", enabled) per stage, and the active stage."""
        was = self._lit if self._lit is not None else (
            self._active_pos() if 0 <= self._active < len(self._stages) else 0.0)
        self._stages = [(int(d), c if isinstance(c, str) else rgb_to_hex(c), bool(e)) for d, c, e in stages]
        self._active = active
        if not (self._has_focus or self._drag is not None) or not 0 <= self._focus_idx < len(self._stages):
            self._focus_idx = active            # the keyboard starts on the active stage
        while len(self._lines) < len(self._stages):
            self._lines.append(self.create_rectangle(0, 0, 0, 0, width=0))
            self._leds.append(self.create_image(0, 0, anchor="center"))
            self._labels.append(self.create_text(0, 0, text="", font=self.ui.font("mono")))
            self._led_refs.append(None)
        self._redraw()
        shown = (active, self._stages[active][0]) if 0 <= active < len(self._stages) else None
        if self._shown is not None and shown != self._shown and self._drag is None:
            self.wave(was)          # another stage, or its DPI set from outside the scale
        self._shown = shown

    @property
    def waving(self) -> bool:
        return self._wave is not None and self._wave.running

    def wave(self, start: float = 0.0) -> None:
        """Move the end of the lit part from `start` (0..1 along the scale: the last active
        value) to the active stage, a bright band at its head that fades as it settles: the
        lit part grows to a higher stage and shrinks back to a lower one."""
        motion.stop(self._wave, finish=False)

        def step(t: float) -> None:
            self._lit = start + (self._active_pos() - start) * t
            self._glow = 1.0 - t
            self._paint_ticks()

        def done() -> None:
            self._lit = None
            self._glow = 0.0
            self._paint_ticks()

        self._wave = motion.Tween(self, WAVE_MS, step, done=done, ease=motion.ease_out_cubic)

    def _label_rows(self) -> List[int]:
        """Row of each label: the upper one unless it would run into the label before it."""
        px = self.ui.px
        gap = px(6)
        order = sorted(range(len(self._stages)), key=lambda i: (self.marker_x(i), i != self._active))
        rows = [0] * len(self._stages)
        right = [-1e9, -1e9]
        for i in order:
            x = self.marker_x(i)
            half = self.ui.measure(fmt(self._stages[i][0]), "mono") / 2
            row = 0 if x - half > right[0] + gap else (1 if x - half > right[1] + gap else
                                                       (0 if right[0] <= right[1] else 1))
            rows[i] = row
            right[row] = x + half
        return rows

    def _redraw(self) -> None:
        ui, px = self.ui, self.ui.px
        rows = self._label_rows()
        base = px(BASE_Y)
        order = [i for i in range(len(self._stages)) if i != self._active] + [self._active]
        for i in order:
            dpi, color, enabled = self._stages[i]
            x = round(self.marker_x(i))
            active = i == self._active
            lit = i in (self._hover, self._drag) or (self._has_focus and i == self._focus_idx)
            if active:
                line_color, w = theme.TEXT, 2
            elif enabled:
                line_color, w = rgb_to_hex(mix(self._bgc, color, 0.6)), 2
            else:
                line_color, w = theme.BORDER_STRONG, 2
            dot = 12 if active else 9
            top = px(LED_Y) + px(dot / 2 + 2)
            self.coords(self._lines[i], x - px(w) // 2, top, x - px(w) // 2 + max(1, px(w)), base)
            self.itemconfigure(self._lines[i], fill=line_color)
            ring = theme.TEXT_2 if (self._has_focus and i == self._focus_idx) else None
            img = led_image(ui, 30, dot, color if enabled else theme.DISABLED,
                            glow=(1.0 if active else 0.5) if enabled else 0.0, hollow=not enabled, ring=ring)
            self._led_refs[i] = img
            self.itemconfigure(self._leds[i], image=img)
            self.coords(self._leds[i], x, px(LED_Y))
            text = theme.TEXT if (active or lit) else (theme.TEXT_2 if enabled else theme.TEXT_OFF)
            self.itemconfigure(self._labels[i], text=fmt(dpi), fill=text)
            self.coords(self._labels[i], x, px(LABEL_Y[rows[i]]))
            for item in (self._lines[i], self._leds[i], self._labels[i]):
                self.tag_raise(item)
        self._paint_ticks()

    def _active_pos(self) -> float:
        return (self.marker_x(self._active) - self._x0) / max(1.0, self._x1 - self._x0)

    def _paint_ticks(self) -> None:
        """Lit up to the active stage, brightest right at it; during a wave, up to where the
        lit part has got to, its head flashing towards white."""
        if not self._stages:
            return
        px = self.ui.px
        act = self._active_pos() if self._lit is None else self._lit
        span = 1.0 / (TICKS - 1)
        base = px(BASE_Y)
        for i, item in enumerate(self._ticks):
            p = i * span
            d = abs(p - act)
            major = i % 10 == 0
            if d < span / 2:
                rgb = theme.TEXT
            elif p < act:
                rgb = mix(theme.DISABLED, theme.TEXT_2, max(0.0, 1.0 - d / GLOW))
            else:
                rgb = mix(theme.TRACK, theme.DISABLED, max(0.0, 1.0 - d / NEAR))
            if self._glow > 0 and p <= act + span / 2:
                glow = max(0.0, 1.0 - (act - p) / WAVE_W)
                if glow > 0:
                    rgb = mix(rgb, "#FFFFFF", 0.9 * glow * self._glow)
            color = rgb if isinstance(rgb, str) else rgb_to_hex(rgb)
            h = px(MAJOR_H if major else (NEAR_H if d < NEAR else MINOR_H))
            if self._tick_style[i] != (color, h):
                if self._tick_style[i] is None or self._tick_style[i][1] != h:
                    x = self._tick_x[i]
                    self.coords(item, x - 1, base - h, x + 1, base)
                self._tick_style[i] = (color, h)
                self.itemconfigure(item, fill=color)
        active_dpi = self._stages[self._active][0]
        for d, item in self._axis:
            self.itemconfigure(item, fill=theme.TEXT if d == active_dpi else theme.MUTED)

    # ---- pointer ------------------------------------------------------------------------

    def _on_press(self, e: tk.Event) -> None:
        self.focus_set()
        idx = self._nearest(e.x, e.y)
        if idx is None:
            return
        self._drag = self._focus_idx = idx
        self._press_x, self._moved = e.x, False
        self.configure(cursor="sb_h_double_arrow")
        self._redraw()

    def _on_motion_drag(self, e: tk.Event) -> None:
        if self._drag is None:
            return
        if not self._moved and abs(e.x - (self._press_x or e.x)) < self.ui.px(CLICK_SLOP):
            return                              # not a drag yet: the hand shakes a little on a click
        self._moved = True
        self._move(self._drag, self._dpi(e.x), False)

    def _on_release(self, e: tk.Event) -> None:
        if self._drag is None:
            return
        idx, self._drag = self._drag, None
        if self._moved:
            self._move(idx, self._dpi(e.x), True)
        else:
            self._activate(idx)                 # a click: that stage becomes the active one
        self._on_hover(e)

    def _activate(self, idx: int) -> str:
        if self._on_activate is not None and 0 <= idx < len(self._stages):
            self._on_activate(idx)
        return "break"

    def _on_hover(self, e: tk.Event) -> None:
        if self._drag is None:
            self._set_hover(self._nearest(e.x, e.y))

    def _set_hover(self, idx: Optional[int]) -> None:
        if idx == self._hover:
            return
        self._hover = idx
        self.configure(cursor="sb_h_double_arrow" if idx is not None or self._drag is not None else "")
        if self._stages:
            self._redraw()

    def _on_wheel(self, e: tk.Event) -> str:
        idx = self._nearest(e.x, e.y)
        if idx is not None:
            self._focus_idx = idx
            self._step(idx, 1 if e.delta > 0 else -1)
        return "break"

    # ---- keyboard -----------------------------------------------------------------------

    def _set_focus(self, focus: bool) -> None:
        self._has_focus = focus
        if focus and self._drag is None:
            self._focus_idx = self._focus_idx if 0 <= self._focus_idx < len(self._stages) else self._active
        if self._stages:
            self._redraw()

    def _cycle(self, delta: int) -> str:
        if self._stages:
            order = sorted(range(len(self._stages)), key=lambda i: (self._stages[i][0], i))
            pos = order.index(self._focus_idx) if self._focus_idx in order else 0
            self._focus_idx = order[(pos + delta) % len(order)]
            self._redraw()
        return "break"

    def _nudge(self, steps: int) -> str:
        if self._stages:
            self._step(self._focus_idx, steps)
        return "break"

    def _step(self, idx: int, steps: int) -> None:
        dpi = max(DPI_MIN, min(DPI_MAX, self._stages[idx][0] + steps * DPI_STEP))
        self._move(idx, dpi, True)

    def _move(self, idx: int, dpi: int, final: bool) -> None:
        old = self._stages[idx]
        if dpi != old[0]:
            self._stages[idx] = (dpi, old[1], old[2])
            if idx == self._active:
                self._shown = (idx, dpi)        # moved on the scale itself: no wave
            self._redraw()
            self._on_change(idx, dpi, final)
        elif final:
            self._on_change(idx, dpi, True)
