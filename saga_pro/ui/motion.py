"""
Motion helpers for the Tk widgets: easing curves, a time-based tween on a frame clock shared by
every animation (60 fps, with Windows' fine timer only while something moves) and one shared slow
clock for the looping touches (the active LED breathing, the battery arrow).

Rules every animation here follows:
- it is short and starts from a user action or a new reading, never on its own;
- it jumps straight to its end when Windows has animations turned off (Settings > Accessibility >
  Visual effects), when the widget is not on screen, or while tests run with motion off;
- the looping clock runs only while the window is shown, so the app costs nothing in the tray.
"""

from __future__ import annotations

import math
import sys
import time
import tkinter as tk
from typing import Callable, List, Optional

FRAME_MS = 16                       # ~60 fps for tweens
AMBIENT_MS = 80                     # ~12 fps for the looping touches


# --------------------------------------------------------------------------- easing

def ease_out_cubic(t: float) -> float:
    return 1.0 - (1.0 - t) ** 3


def ease_in_out_sine(t: float) -> float:
    return 0.5 - 0.5 * math.cos(math.pi * t)


def ease_out_back(t: float, overshoot: float = 1.4) -> float:
    """Goes a little past the end and settles back (a small spring)."""
    t -= 1.0
    return 1.0 + (overshoot + 1.0) * t * t * t + overshoot * t * t


def spring(t: float) -> float:
    """Softer overshoot, for things that slide sideways (segmented selection)."""
    return ease_out_back(t, 1.1)


# --------------------------------------------------------------------------- system setting

_enabled: Optional[bool] = None


def animations_enabled() -> bool:
    """False when Windows' "Animation effects" is off: then every tween jumps to its end."""
    global _enabled
    if _enabled is None:
        _enabled = True
        if sys.platform == "win32":
            try:
                import ctypes

                value = ctypes.c_int(1)
                # SPI_GETCLIENTAREAANIMATION: the "Animation effects" switch
                if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(value), 0):
                    _enabled = bool(value.value)
            except Exception:   # noqa: BLE001 - any failure: keep animations on
                pass
    return _enabled


def set_animations(enabled: Optional[bool]) -> None:
    """Force animations on or off (tests); None reads the Windows setting again."""
    global _enabled
    _enabled = enabled


def _on_screen(widget: tk.Misc) -> bool:
    try:
        return bool(widget.winfo_viewable())
    except tk.TclError:
        return False


# --------------------------------------------------------------------------- frame clock

def _fine_timer(on: bool) -> None:
    """Windows wakes a waiting program every 15.6 ms by default, so a 16 ms frame often comes
    after 31 ms: motion stutters. Ask for a 1 ms timer while something moves, and give it
    back as soon as nothing does (it costs a little power)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        winmm = ctypes.windll.winmm
        (winmm.timeBeginPeriod if on else winmm.timeEndPeriod)(1)
    except (AttributeError, OSError):
        pass


class _FrameClock:
    """One frame timer per Tk root, shared by every tween running in it: they all step in the
    same frame (one redraw for all), and the fine timer is on only while a tween runs.

    Frames are spaced by FRAME_MS on the real clock. Tk's own timer is not used for that: on
    Windows its clock drifts from the real one and corrects itself in 15 ms jumps, so a frame
    asked for in 16 ms came after 6 to 33 ms. Instead the clock checks the real time every
    millisecond while something moves (a few hundred cheap wake-ups for a 0.4 s roll)."""

    _clocks: "dict[str, _FrameClock]" = {}

    def __init__(self, root: tk.Misc) -> None:
        self.root = root
        self.tweens: List["Tween"] = []
        self._job: Optional[str] = None
        self._next = 0.0
        self._fine = False
        self._ticking = False

    @classmethod
    def of(cls, widget: tk.Misc) -> "_FrameClock":
        root = widget._root()
        key = str(root.tk.interpaddr())
        clock = cls._clocks.get(key)
        if clock is None or clock.root is not root:
            if clock is not None:
                clock._idle()                    # its window was closed while it ran
            clock = cls._clocks[key] = cls(root)
        return clock

    def add(self, tween: "Tween") -> None:
        self.tweens.append(tween)
        if self._job is None and not self._ticking:     # in a tick, the tick schedules the next
            if not self._fine:
                self._fine = True
                _fine_timer(True)
            self._next = time.monotonic()
            self._schedule()

    def remove(self, tween: "Tween") -> None:
        if tween in self.tweens:
            self.tweens.remove(tween)
        if not self.tweens and self._job is not None:
            try:
                self.root.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
            self._idle()

    def _idle(self) -> None:
        if self._fine:
            self._fine = False
            _fine_timer(False)

    def _schedule(self) -> None:
        now = time.monotonic()
        self._next += FRAME_MS / 1000.0
        if self._next < now:                     # a slow frame: start counting again from now
            self._next = now + FRAME_MS / 1000.0
        self._poll()

    def _poll(self) -> None:
        try:
            self._job = self.root.after(1, self._wait)
        except tk.TclError:                      # the window is gone
            self._job = None
            self.tweens = []
            self._idle()

    def _wait(self) -> None:
        self._job = None
        if time.monotonic() >= self._next - 0.0005:
            self._tick()
        else:
            self._poll()

    def _tick(self) -> None:
        self._job = None
        now = time.monotonic()
        self._ticking = True
        try:
            for tween in list(self.tweens):
                tween._frame(now)
        finally:
            self._ticking = False
        if self.tweens:
            self._schedule()
        else:
            self._idle()


# --------------------------------------------------------------------------- tween

class Tween:
    """Calls `step(eased t)` with t going from 0 to 1 in `ms` milliseconds, then `done()`.
    Time based (frames are dropped, never slowed down), counted from its first frame: the
    redraw that often comes with the change that started it (a whole page) does not eat its
    start. `cancel()` stops it where it is; `finish()` jumps to the end."""

    def __init__(self, widget: tk.Misc, ms: float, step: Callable[[float], None],
                 done: Optional[Callable[[], None]] = None,
                 ease: Callable[[float], float] = ease_out_cubic, delay_ms: float = 0) -> None:
        self.widget, self.ms, self.step, self.done, self.ease = widget, max(1.0, ms), step, done, ease
        self._clock: Optional[_FrameClock] = None
        self._over = False                  # ended or cancelled: finish() and cancel() do nothing
        self._t0: Optional[float] = time.monotonic() + delay_ms / 1000.0 if delay_ms > 0 else None
        if not animations_enabled() or not _on_screen(widget):
            self.finish()
            return
        try:
            self._clock = _FrameClock.of(widget)
        except tk.TclError:
            self.finish()
            return
        self._clock.add(self)

    @property
    def running(self) -> bool:
        return self._clock is not None

    def _leave_clock(self) -> None:
        clock, self._clock = self._clock, None
        if clock is not None:
            clock.remove(self)

    def _frame(self, now: float) -> None:
        if self._t0 is None:
            self._t0 = now - FRAME_MS / 1000.0      # the first frame shows one frame's progress
        t = (now - self._t0) * 1000.0 / self.ms
        if t < 0.0:                         # still waiting for its delay
            return
        if t >= 1.0:
            self._leave_clock()
            self._end()
            return
        try:
            self.step(self.ease(t))
        except tk.TclError:                 # the widget went away mid-animation
            self._over = True
            self._leave_clock()

    def _end(self) -> None:
        if self._over:
            return
        self._over = True
        try:
            self.step(1.0)
        except tk.TclError:
            return
        if self.done is not None:
            done, self.done = self.done, None
            done()

    def cancel(self) -> None:
        self._over = True
        self._leave_clock()
        self.done = None

    def finish(self) -> None:
        if self._over:
            return
        self._leave_clock()
        self._end()


def stop(tween: Optional[Tween], finish: bool = True) -> None:
    """End a tween that may be None: jump to its end (default) or leave it where it is."""
    if tween is not None:
        tween.finish() if finish else tween.cancel()


# --------------------------------------------------------------------------- ambient clock

class Ambient:
    """One slow clock (~12 fps) shared by the looping touches. Each listener gets the time in
    seconds and redraws only when its own picture changes. The clock runs only while
    `visible()` is true and someone listens; call `wake()` when the window shows again."""

    def __init__(self, root: tk.Misc, visible: Callable[[], bool]) -> None:
        self.root = root
        self.visible = visible
        self._listeners: List[Callable[[float], None]] = []
        self._job: Optional[str] = None

    @property
    def running(self) -> bool:
        return self._job is not None

    def add(self, fn: Callable[[float], None]) -> None:
        if fn not in self._listeners:
            self._listeners.append(fn)
        self.wake()

    def remove(self, fn: Callable[[float], None]) -> None:
        if fn in self._listeners:
            self._listeners.remove(fn)

    def wake(self) -> None:
        if self._job is None and self._listeners and animations_enabled() and self.visible():
            self._job = self.root.after(AMBIENT_MS, self._tick)

    def sleep(self) -> None:
        if self._job is not None:
            try:
                self.root.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None

    def _tick(self) -> None:
        self._job = None
        if not self._listeners or not self.visible():
            return                      # stays asleep until wake()
        now = time.monotonic()
        for fn in list(self._listeners):
            try:
                fn(now)
            except tk.TclError:          # its widget is gone
                self.remove(fn)
        self._job = self.root.after(AMBIENT_MS, self._tick)


def breathe(now: float, period: float = 2.4, levels: int = 6) -> float:
    """0..1 along a soft in-out loop, quantized to `levels` steps (few distinct images)."""
    t = 0.5 - 0.5 * math.cos(2 * math.pi * ((now % period) / period))
    return round(t * (levels - 1)) / (levels - 1)


def bob(now: float, period: float = 1.8, amplitude: int = 2) -> int:
    """Whole-pixel offset 0..amplitude going down and back up."""
    t = 0.5 - 0.5 * math.cos(2 * math.pi * ((now % period) / period))
    return int(round(t * amplitude))
