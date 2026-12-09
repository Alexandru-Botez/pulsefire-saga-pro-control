"""
Custom-drawn Tk widgets for the "Telemetry" design.

Tk canvases don't anti-alias shapes on Windows, so every rounded shape is rendered
by gfx.py into a PNG and shown as a Tk PhotoImage. Text stays native Tk text.
All sizes are given in 96-DPI pixels and scaled with Ui.px().
"""

from __future__ import annotations

import math
import tkinter as tk
import tkinter.font as tkfont
from collections import OrderedDict
from typing import Callable, Dict, Hashable, List, Optional, Sequence, Tuple

from . import fonts, motion, theme
from .screens import fit, screen_box, work_area
from .gfx import (
    Image,
    mix,
    png_base64,
    rgb_to_hex,
    rounded_rect_pixels,
    sd_circle,
    sd_round_rect,
    sd_subtract,
)

WHITE = "#FFFFFF"
SEG_SELECTED = "#1F1F23"     # selected segment
SEG_HOVER = "#141416"


def _hex(color) -> str:
    return color if isinstance(color, str) else rgb_to_hex(color)


# --------------------------------------------------------------------------- shared helpers

class Ui:
    """Per-window helpers: DPI scale, font choices and a PhotoImage cache."""

    def __init__(self, root: tk.Misc) -> None:
        self.root = root
        try:
            self.scale = max(1.0, float(root.winfo_fpixels("1i")) / 96.0)
        except tk.TclError:
            self.scale = 1.0
        fonts.load()                       # Inter and JetBrains Mono, for this process only
        families = set(tkfont.families(root))

        def pick(*names: str) -> Optional[str]:
            return next((n for n in names if n in families), None)

        self.family = pick("Inter", "Segoe UI Variable Text", "Segoe UI", "DejaVu Sans") or "TkDefaultFont"
        self.family_display = pick("Inter", "Segoe UI Variable Display", "Segoe UI") or self.family
        self.icon_family = pick("Segoe Fluent Icons", "Segoe MDL2 Assets")
        self.mono = pick("JetBrains Mono", "Consolas", "Cascadia Mono", "DejaVu Sans Mono", "Courier New") or "TkFixedFont"
        inter = self.family == "Inter"     # the weights go with the family: no Inter text with Segoe titles
        light = pick("Inter Display Light") if inter else pick(
            "Segoe UI Variable Display Light", "Segoe UI Light", "Segoe UI Semilight")
        semibold = pick("Inter Display SemiBold") if inter else pick("Segoe UI Variable Display Semib",
                                                                     "Segoe UI Semibold")
        text_semibold = pick("Inter SemiBold") if inter else pick(
            "Segoe UI Variable Text Semibold", "Segoe UI Variable Text Semibol", "Segoe UI Semibold")
        f, d, m = self.family, self.family_display, self.mono

        def lighter(size: int) -> tuple:
            return (light, size) if light else (d, size)

        def heavier(size: int) -> tuple:
            return (semibold, size) if semibold else (d, size, "bold")

        # Words are in Inter and in sentence case (Inter Display for the big numbers and titles);
        # JetBrains Mono is kept for numbers that line up (DPI fields, read-outs) and for
        # keyboard shortcuts. Segoe UI and Consolas if the app's fonts cannot be loaded.
        self.fonts = {
            "title": heavier(10),          # device name
            "label": (f, 9),               # section labels, small read-out lines
            "mono": (m, 9),
            "mono_bold": (m, 9, "bold"),
            "body": (f, 10),
            "body_bold": (f, 10, "bold"),
            "small": (f, 9),
            "tiny": (f, 8),
            "button": (text_semibold, 9) if text_semibold else (f, 9, "bold"),
            "chip": (f, 9),
            "seg": (f, 9),
            "nav": (f, 10),
            "kbd": (m, 8),                 # keyboard shortcuts (context menus)
            "field": (m, 10),
            "stat": lighter(14),           # sidebar read-outs
            "big": lighter(19),            # tiles
            "panel_big": lighter(30),      # tray panel battery
            "hero": heavier(38),           # active DPI on the Performance page
            "page_title": heavier(14),
            "ring": (d, 16, "bold"),       # on-screen DPI
            "icon": (self.icon_family or f, 11 if self.icon_family else 12),
            "icon_small": (self.icon_family or f, 8 if self.icon_family else 9),
        }
        self._images: Dict[Hashable, tk.PhotoImage] = {}
        # Images of arbitrary colors (picked by the user) are kept in a small LRU instead:
        # caching every shade a color-picker drag passes through would grow without end.
        # Whoever shows such an image keeps its own reference, so eviction never blanks it.
        self._volatile: "OrderedDict[Hashable, tk.PhotoImage]" = OrderedDict()
        self._font_objs: Dict[tuple, tkfont.Font] = {}

    def px(self, value: float) -> int:
        return int(round(value * self.scale))

    def font(self, key: str) -> tuple:
        return self.fonts[key]

    def _font_obj(self, key: str) -> tkfont.Font:
        spec = self.fonts[key]
        fo = self._font_objs.get(spec)
        if fo is None:
            fo = tkfont.Font(root=self.root, font=spec)
            self._font_objs[spec] = fo
        return fo

    def measure(self, text: str, key: str) -> int:
        return self._font_obj(key).measure(text)

    def linespace(self, key: str) -> int:
        return int(self._font_obj(key).metrics("linespace"))

    def glyph(self, glyph: Callable[..., Image], size: float, color, t: float = 0.0, dot=None) -> tk.PhotoImage:
        """A line icon from icons.py at `size` 96-DPI px (cached per frame and color)."""
        s = self.px(size)
        color = _hex(color)
        return self.gfx_image(("glyph", glyph, s, color, t, dot), lambda: glyph(s, color, t, dot))

    # ---- images ----------------------------------------------------------------

    VOLATILE_MAX = 96

    def _photo(self, key: Hashable, make: Callable[[], Tuple[int, int, bytes, int]],
               volatile: bool = False) -> tk.PhotoImage:
        img = self._images.get(key)
        if img is not None:
            return img
        if volatile:
            img = self._volatile.get(key)
            if img is not None:
                self._volatile.move_to_end(key)
                return img
        w, h, raw, ch = make()
        img = tk.PhotoImage(master=self.root, data=png_base64(w, h, raw, ch), format="png")
        if volatile:
            self._volatile[key] = img
            while len(self._volatile) > self.VOLATILE_MAX:
                self._volatile.popitem(last=False)
        else:
            self._images[key] = img
        return img

    def rrect(self, w: int, h: int, r: float, fill, bg=None, border=None, bw: float = 0.0,
              volatile: bool = False) -> tk.PhotoImage:
        """Rounded rectangle; opaque when `bg` is given, alpha otherwise. `volatile` for any color
        the user picks (see _volatile): the caller then keeps a reference while it shows it."""
        w, h = max(1, int(w)), max(1, int(h))
        key = ("rr", w, h, round(r, 2), _hex(fill), bg and _hex(bg), border and _hex(border), bw)
        return self._photo(key, lambda: (w, h) + rounded_rect_pixels(w, h, r, fill, bg, border, bw), volatile)

    def pixels(self, key: Hashable, make: Callable[[], Tuple[int, int, bytes, int]]) -> tk.PhotoImage:
        """Cached image from raw pixels: `make` returns (width, height, bytes, channels)."""
        return self._photo(("px",) + tuple(key if isinstance(key, tuple) else (key,)), make)

    def gfx_image(self, key: Hashable, make: Callable[[], Image], volatile: bool = False) -> tk.PhotoImage:
        def build():
            im = make()
            return im.w, im.h, im.rgba_bytes(), 4
        return self._photo(("gfx",) + tuple(key if isinstance(key, tuple) else (key,)), build, volatile)

    @property
    def cached_images(self) -> int:
        return len(self._images) + len(self._volatile)


def make_label(parent: tk.Misc, ui: Ui, text: str, font: str, fg: str, bg: str, **kw) -> tk.Label:
    return tk.Label(parent, text=text, font=ui.font(font), fg=fg, bg=bg, bd=0, padx=0, pady=0, **kw)


def icon_label(parent: tk.Misc, ui: Ui, glyph: Callable[..., Image], text: str, font: str, fg: str, bg: str,
               icon_color: Optional[str] = None, size: int = 14, gap: int = 6, **kw) -> Tuple[tk.Frame, tk.Label]:
    """A line icon from icons.py and a label side by side: (frame, the text label)."""
    box = tk.Frame(parent, bg=bg)
    img = ui.glyph(glyph, size, icon_color or fg)
    icon = tk.Label(box, image=img, bg=bg, bd=0, **({"cursor": kw["cursor"]} if "cursor" in kw else {}))
    icon.image = img            # type: ignore[attr-defined]  # keep a reference
    icon.pack(side="left", padx=(0, ui.px(gap)))
    lbl = make_label(box, ui, text, font, fg, bg, **kw)
    lbl.pack(side="left")
    return box, lbl


def cancel_after(widget: tk.Misc, job: Optional[str]) -> None:
    """Cancel a pending after/after_idle job, if any (safe while the widget is being destroyed)."""
    if job:
        try:
            widget.after_cancel(job)
        except tk.TclError:
            pass


def led_image(ui: Ui, box: float, dot: float, color, glow: float = 0.0, hollow: bool = False,
              ring: Optional[str] = None) -> tk.PhotoImage:
    """A stage LED: a `dot` px disc in its color with a soft glow around it (`glow` 0..1), centered
    in a `box` px square (96-DPI px). `hollow` draws only the outline (stage switched off), `ring`
    a thin outer ring (hover, keyboard focus). Any color can come in, so the image is cached as
    volatile: whoever shows it keeps a reference."""
    n = max(4, ui.px(box))
    r = max(1.5, dot * ui.scale / 2.0)
    color = _hex(color)
    glow = round(max(0.0, min(1.0, glow)), 2)

    def build() -> Image:
        img = Image(n, n)
        c = n / 2.0
        if glow > 0 and not hollow:
            step = max(1.0, (c - r - 0.5) / 4.0)
            for i, alpha in enumerate((0.22, 0.13, 0.07, 0.035), 1):
                img.fill(sd_circle(c, c, r + step * i), color, opacity=alpha * glow)
        if ring:
            rw = max(1.0, ui.scale)
            img.fill(sd_subtract(sd_circle(c, c, c - 0.5), sd_circle(c, c, c - 0.5 - rw)), ring)
        if hollow:
            w = max(1.25, 1.5 * ui.scale)
            img.fill(sd_subtract(sd_circle(c, c, r), sd_circle(c, c, r - w)), color)
        else:
            img.fill(sd_circle(c, c, r), color)
        return img

    return ui.gfx_image(("led", n, round(r, 2), color, glow, hollow, ring), build, volatile=True)


# --------------------------------------------------------------------------- containers

class Card(tk.Canvas):
    """Panel with a 1 px border; put children inside `.body`."""

    def __init__(self, parent: tk.Misc, ui: Ui, width: int, padx: int = 16, pady: int = 14,
                 radius: int = 8, fill: str = theme.SURFACE, border: str = theme.BORDER,
                 bg: str = theme.BG) -> None:
        self.ui = ui
        self._cw = ui.px(width)
        self._padx, self._pady = ui.px(padx), ui.px(pady)
        self._radius = ui.px(radius)
        self._fill, self._border, self._bgc = fill, border, bg
        super().__init__(parent, width=self._cw, height=self._pady * 2, bg=bg, highlightthickness=0, bd=0)
        self._bg_item = self.create_image(0, 0, anchor="nw")
        self.body = tk.Frame(self, bg=fill, bd=0, highlightthickness=0)
        self.inner_width = self._cw - 2 * self._padx
        self.create_window(self._padx, self._pady, window=self.body, anchor="nw", width=self.inner_width)
        self._ch = 0
        self.body.bind("<Configure>", self._on_body, add="+")

    def _on_body(self, event: tk.Event) -> None:
        h = event.height + 2 * self._pady
        if h == self._ch:
            return
        self._ch = h
        self.configure(height=h)
        img = self.ui.rrect(self._cw, h, self._radius, self._fill, self._bgc, self._border, max(1, self.ui.px(1)))
        self.itemconfigure(self._bg_item, image=img)


def panel(parent: tk.Misc, ui: Ui, width: int, height: int, padx: int = 16, pady: int = 14,
          bg: str = theme.BG, fill: str = theme.SURFACE) -> Tuple[Card, tk.Frame]:
    """A Card of a fixed size: (card, box), where `box` is the inner frame to fill."""
    card = Card(parent, ui, width, padx=padx, pady=pady, fill=fill, bg=bg)
    box = tk.Frame(card.body, bg=fill, width=ui.px(width - 2 * padx), height=ui.px(height - 2 * pady))
    box.pack_propagate(False)
    box.pack()
    return card, box


# --------------------------------------------------------------------------- buttons

class GlyphMotion:
    """Hover animation of a line icon from icons.py: `t` goes 0 -> 1 in 400 ms when the pointer
    comes in. "hold" icons (sliders slide, bulb lights, battery fills) go back when it leaves;
    "loop" icons (refresh: one turn) play once and start over."""

    MS = 400
    STEPS = {"hold": 16, "loop": 20}

    def __init__(self, widget: tk.Misc, glyph, repaint: Callable[[], None]) -> None:
        self.widget, self.repaint = widget, repaint
        self.kind = getattr(glyph, "motion", None) if glyph is not None else None
        self.t = 0.0
        self._tween: Optional[motion.Tween] = None

    def _set(self, t: float) -> None:
        steps = self.STEPS.get(self.kind or "", 10)
        q = round(t * steps) / steps
        if self.kind == "loop" and q >= 1.0:
            q = 0.0
        if q != self.t:
            self.t = q
            self.repaint()

    def enter(self) -> None:
        if self.kind is None or (self.kind == "loop" and self._tween is not None and self._tween.running):
            return
        motion.stop(self._tween, finish=False)
        start = self.t if self.kind == "hold" else 0.0
        self._tween = motion.Tween(self.widget, self.MS * (1.0 - start), lambda e: self._set(start + (1.0 - start) * e),
                                   ease=motion.ease_in_out_sine if self.kind == "loop" else motion.ease_out_cubic)

    def leave(self) -> None:
        if self.kind != "hold":
            return
        motion.stop(self._tween, finish=False)
        start = self.t
        if start > 0:
            self._tween = motion.Tween(self.widget, 220 * start, lambda e: self._set(start * (1.0 - e)))

    def cancel(self) -> None:
        motion.stop(self._tween, finish=False)


class Button(tk.Canvas):
    # fill None: the background the button sits on (outlined buttons)
    VARIANTS = {
        "primary": dict(fill=theme.ACCENT, hover=theme.ACCENT_HOVER, pressed=theme.ACCENT_PRESSED,
                        border=None, fg=WHITE, font="button"),
        "secondary": dict(fill=None, hover=theme.SURFACE_HOVER, pressed=theme.SURFACE_2,
                          border=theme.BORDER_STRONG, fg=theme.TEXT, font="button"),
        "chip": dict(fill=None, hover=theme.SURFACE_HOVER, pressed=theme.SURFACE_2,
                     border=theme.BORDER_STRONG, fg=theme.TEXT_2, font="chip"),
        "icon": dict(fill=None, hover=theme.SURFACE_HOVER, pressed=theme.SURFACE_2,
                     border=theme.BORDER_STRONG, fg=theme.TEXT_2, font="icon"),
    }

    DISABLED_FILL = "#121214"
    DISABLED_FG = "#55555D"
    ICON_SIZE = 16          # 96-DPI px
    ICON_GAP = 8
    FLASH_MS = 300          # one morph of flash()

    def __init__(self, parent: tk.Misc, ui: Ui, text: str, command: Callable[[], None],
                 variant: str = "secondary", width: int = 120, height: int = 40, radius: int = 6,
                 bg: str = theme.BG, font: Optional[str] = None,
                 icon: Optional[Callable[..., Image]] = None, icon_size: Optional[int] = None,
                 icon_gap: Optional[int] = None) -> None:
        self.ui = ui
        self.v = dict(self.VARIANTS[variant])
        self._cw, self._ch, self._r = ui.px(width), ui.px(height), ui.px(radius)
        super().__init__(parent, width=self._cw, height=self._ch, bg=bg, highlightthickness=0, bd=0,
                         cursor="hand2", takefocus=1)
        self._bgc = bg
        self._command = command
        self._state = "normal"
        self._enabled = True
        self._focus = False
        self._font_key = font or self.v["font"]
        self._icon = icon                      # draws the glyph: (size px, color[, t, dot]) -> Image
        self._icon_size = icon_size or self.ICON_SIZE
        self._icon_gap = self.ICON_GAP if icon_gap is None else icon_gap
        self._fg = self.v["fg"]
        self._motion = GlyphMotion(self, icon, self._paint_icons)
        self._img = self.create_image(0, 0, anchor="nw")
        self._icon_item = self.create_image(0, self._ch / 2, anchor="w") if icon else None
        self._txt = self.create_text(0, self._ch / 2, text=text, fill=self.v["fg"], anchor="w",
                                     font=ui.font(self._font_key))
        # flash(): a second label that morphs in over the first one
        self._flash: Optional[dict] = None
        self._alt_txt = self._alt_icon = None
        self._alt_glyph = None
        self._alt_pos: Tuple[Optional[float], float] = (None, 0.0)
        self._dy: Tuple[float, Optional[float]] = (0.0, None)
        self._layout(text)
        for seq, fn in (("<Enter>", self._on_enter), ("<Leave>", self._on_leave),
                        ("<ButtonPress-1>", self._on_press), ("<ButtonRelease-1>", self._on_release),
                        ("<KeyPress-space>", self._on_key), ("<Return>", self._on_key),
                        ("<FocusIn>", lambda e: self._set_focus(True)),
                        ("<FocusOut>", lambda e: self._set_focus(False))):
            self.bind(seq, fn)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self._redraw()

    # ---- layout -------------------------------------------------------------------

    def _group(self, text: str, icon: bool) -> Tuple[Optional[float], float]:
        """x of the icon and the text, so that the pair is centered."""
        px = self.ui.px
        s, gap = px(self._icon_size), px(self._icon_gap)
        tw = self.ui.measure(text, self._font_key) if text else 0
        total = tw
        if icon:
            total += s + (gap if text else 0)
        x = round((self._cw - total) / 2)
        text_x = x + (s + (gap if text else 0) if icon else 0)
        return (x if icon else None), text_x

    def _layout(self, text: str) -> None:
        self._base_pos = self._group(text, self._icon_item is not None)
        self._place(*self._dy)

    def _place(self, dy: float, alt_dy: Optional[float] = None) -> None:
        """Put the label `dy` px below its resting place (and the flash label `alt_dy`)."""
        self._dy = (dy, alt_dy)
        cy = self._ch / 2
        ix, tx = self._base_pos
        if self._icon_item is not None:
            self.coords(self._icon_item, ix, round(cy + dy))
        self.coords(self._txt, tx, round(cy + dy))
        if self._alt_txt is not None:
            ax, atx = self._alt_pos
            y = -1000 if alt_dy is None else round(cy + alt_dy)
            self.coords(self._alt_txt, atx, y)
            self.coords(self._alt_icon, ax if ax is not None else -1000, y)

    # ---- drawing ------------------------------------------------------------------

    def _redraw(self) -> None:
        v = self.v
        if not (self._enabled or self._flash is not None):
            # Flat and dim, no border: reads as "nothing to do here" next to an enabled button.
            fill, fg, border = self.DISABLED_FILL, self.DISABLED_FG, None
        else:
            fill = {"hover": v["hover"], "pressed": v["pressed"]}.get(self._state, v["fill"]) or self._bgc
            fg, border = v["fg"], v["border"]
        bw = max(1, self.ui.px(1)) if (border or self._focus) else 0
        if self._focus:
            border = theme.FOCUS
        img = self.ui.rrect(self._cw, self._ch, self._r, fill, None, border, bw)
        self.itemconfigure(self._img, image=img)
        self.itemconfigure(self._txt, fill=fg)
        if self._alt_txt is not None:
            self.itemconfigure(self._alt_txt, fill=fg)
        self._fg = fg
        self._paint_icons()

    def _paint_icons(self) -> None:
        if self._icon_item is not None:
            self.itemconfigure(self._icon_item, image=self._glyph_image(self._icon, self._motion.t))
        if self._alt_icon is not None:
            self.itemconfigure(self._alt_icon, image=self._glyph_image(self._alt_glyph, 0.0) if self._alt_glyph else "")

    def _glyph_image(self, glyph, t: float) -> tk.PhotoImage:
        s, fg = self.ui.px(self._icon_size), self._fg
        if t:
            return self.ui.gfx_image(("btn-icon", glyph, s, fg, t), lambda: glyph(s, fg, t))
        return self.ui.gfx_image(("btn-icon", glyph, s, fg), lambda: glyph(s, fg))

    # ---- events -------------------------------------------------------------------

    def _on_enter(self, _e=None) -> None:
        if self._enabled:
            self._state = "hover"
            self._redraw()
            self._motion.enter()

    def _on_leave(self, _e=None) -> None:
        self._state = "normal"
        self._redraw()
        self._motion.leave()

    def _on_press(self, _e=None) -> None:
        if self._enabled:
            self._state = "pressed"
            self._redraw()

    def _on_release(self, e: tk.Event) -> None:
        if not self._enabled:
            return
        inside = 0 <= e.x < self._cw and 0 <= e.y < self._ch
        self._state = "hover" if inside else "normal"
        self._redraw()
        if inside:
            self._command()

    def _on_key(self, _e=None) -> str:
        if self._enabled:
            self._command()
        return "break"

    def _set_focus(self, focus: bool) -> None:
        self._focus = focus
        self._redraw()

    def _on_destroy(self, e: tk.Event) -> None:
        if e.widget is self:
            self._motion.cancel()
            st, self._flash = self._flash, None
            if st:
                motion.stop(st["tween"], finish=False)
                cancel_after(self, st["job"])

    # ---- state --------------------------------------------------------------------

    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if not enabled:
            self._state = "normal"
        self.configure(cursor="hand2" if enabled else "arrow")
        self._redraw()

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_text(self, text: str, icon: Optional[Callable[..., Image]] = None) -> None:
        """New label; `icon` swaps the glyph of a button made with one."""
        self.itemconfigure(self._txt, text=text)
        self._layout(text)
        if icon is not None and self._icon_item is not None and icon is not self._icon:
            self._icon = icon
            self._motion = GlyphMotion(self, icon, self._paint_icons)
            self._redraw()

    @property
    def text(self) -> str:
        """The button's own label (not a flash() message showing over it)."""
        return self.itemcget(self._txt, "text")

    # ---- flash ----------------------------------------------------------------------

    @property
    def flash_text(self) -> Optional[str]:
        """The flash() message while it shows, else None."""
        return self.itemcget(self._alt_txt, "text") if self._flash is not None else None

    def flash(self, text: str, icon: Optional[Callable[..., Image]] = None, hold_ms: int = 1400) -> None:
        """Morph the label into `text` (a check and "Saved"), hold it, then morph back. The label
        slides up and out while the message comes in from below, with a small overshoot. Drawn
        as enabled throughout, even if the button gets disabled meanwhile."""
        self._end_flash(redraw=False)
        if self._alt_txt is None:
            self._alt_txt = self.create_text(-1000, -1000, anchor="w", font=self.ui.font(self._font_key))
            self._alt_icon = self.create_image(-1000, -1000, anchor="w")
        self.itemconfigure(self._alt_txt, text=text)
        self._alt_glyph = icon
        self._alt_pos = self._group(text, icon is not None)
        st = self._flash = {"tween": None, "job": None}
        self._redraw()
        h = self._ch

        def hold() -> None:
            if self._flash is st:
                st["job"] = self.after(hold_ms, back)

        def back() -> None:
            st["job"] = None
            if self._flash is st:
                st["tween"] = motion.Tween(self, self.FLASH_MS, lambda e: self._place(h * (1 - e), -h * e),
                                           done=self._end_flash, ease=motion.ease_out_back)

        self._place(0, h)
        st["tween"] = motion.Tween(self, self.FLASH_MS, lambda e: self._place(-h * e, h * (1 - e)),
                                   done=hold, ease=motion.ease_out_back)

    def _end_flash(self, redraw: bool = True) -> None:
        st, self._flash = self._flash, None
        if st is not None:
            motion.stop(st["tween"], finish=False)
            cancel_after(self, st["job"])
        self._place(0, None)
        if redraw:
            self._redraw()


class Tooltip:
    """Small dark hint shown under a widget after the pointer rests on it.
    `text` is called each time, so it can explain the widget's current state."""

    DELAY_MS = 400

    def __init__(self, widget: tk.Misc, ui: Ui, text: Callable[[], str], width: int = 260) -> None:
        self.widget, self.ui, self.text, self.width = widget, ui, text, width
        self._job: Optional[str] = None
        self._tip: Optional[tk.Toplevel] = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def _schedule(self, _e=None) -> None:
        cancel_after(self.widget, self._job)
        self._job = self.widget.after(self.DELAY_MS, self.show)

    def show(self) -> None:
        self._job = None
        text = self.text()
        if not text or self._tip is not None or not self.widget.winfo_viewable():
            return
        ui, px = self.ui, self.ui.px
        tip = tk.Toplevel(self.widget)
        tip.wm_overrideredirect(True)
        tip.attributes("-topmost", True)
        tip.configure(bg=theme.BORDER_STRONG)
        box = tk.Frame(tip, bg=theme.SURFACE_2)
        box.pack(padx=1, pady=1)
        tk.Label(box, text=text, font=ui.font("small"), fg=theme.TEXT, bg=theme.SURFACE_2, justify="left",
                 wraplength=px(self.width), padx=px(10), pady=px(7)).pack(side="left")
        tip.update_idletasks()
        w, h = tip.winfo_reqwidth(), tip.winfo_reqheight()
        wx, wy = self.widget.winfo_rootx(), self.widget.winfo_rooty()
        x = wx + (self.widget.winfo_width() - w) // 2
        y = wy + self.widget.winfo_height() + px(6)
        area = work_area(wx + self.widget.winfo_width() // 2, wy, screen_box(self.widget))   # its monitor
        if y + h > area[3]:                              # no room below: show it above
            y = wy - h - px(6)
        x, y = fit(x, y, w, h, area)
        tip.geometry(f"+{x}+{y}")
        self._tip = tip

    def hide(self, _e=None) -> None:
        cancel_after(self.widget, self._job)
        self._job = None
        if self._tip is not None:
            try:
                self._tip.destroy()
            except tk.TclError:
                pass
            self._tip = None


# --------------------------------------------------------------------------- context menu

class ContextMenu:
    """Small dark menu: a title, then an icon, a label and a keyboard shortcut per row. It opens
    at the pointer (fading and sliding in over 120 ms); Up/Down/Enter/Escape work, and a click
    outside or leaving the window closes it.
    `items`: (glyph, label, shortcut, command, danger) per row."""

    WIDTH = 224
    ROW_H = 30
    TITLE_H = 26
    PAD = 5
    OPEN_MS = 120
    DANGER = "#FF5A6E"

    def __init__(self, parent: tk.Misc, ui: Ui, title: str,
                 items: Sequence[Tuple[Callable[..., Image], str, str, Callable[[], None], bool]],
                 on_close: Optional[Callable[[], None]] = None) -> None:
        self.parent, self.ui, self.title, self.items, self.on_close = parent, ui, title, list(items), on_close
        self.top: Optional[tk.Toplevel] = None
        self.index = 0
        self._tween: Optional[motion.Tween] = None
        self._rows: List[Tuple[int, int, int, int]] = []

    @property
    def is_open(self) -> bool:
        return self.top is not None

    @property
    def labels(self) -> List[str]:
        return [label for _g, label, _k, _c, _d in self.items]

    def open(self, x_root: int, y_root: int) -> None:
        self.close()
        ui, px = self.ui, self.ui.px
        w = px(self.WIDTH)
        h = px(self.PAD * 2 + self.TITLE_H) + len(self.items) * px(self.ROW_H)
        top = self.top = tk.Toplevel(self.parent)
        top.wm_overrideredirect(True)
        top.attributes("-topmost", True)
        top.configure(bg=theme.BG)
        cv = self.canvas = tk.Canvas(top, width=w, height=h, bg=theme.BG, highlightthickness=0, bd=0)
        cv.pack()
        cv.create_image(0, 0, anchor="nw", image=ui.rrect(w, h, px(9), "#141416", theme.BG, "#2E2E33",
                                                          max(1, px(1))))
        x0 = px(self.PAD)
        cv.create_text(x0 + px(10), px(self.PAD) + px(self.TITLE_H) / 2, anchor="w", text=self.title,
                       font=ui.font("tiny"), fill=theme.MUTED)
        self._hl = cv.create_image(x0, 0, anchor="nw", image=ui.rrect(w - 2 * x0, px(self.ROW_H), px(6),
                                                                       theme.SURFACE_HOVER))
        self._rows = []
        y = px(self.PAD + self.TITLE_H)
        for glyph, label, key, _cmd, danger in self.items:
            fg = self.DANGER if danger else theme.TEXT
            cy = y + px(self.ROW_H) / 2
            icon = cv.create_image(x0 + px(10), cy, anchor="w", image=ui.glyph(glyph, 15, fg))
            text = cv.create_text(x0 + px(35), cy, anchor="w", text=label, font=ui.font("body"), fill=fg)
            cv.create_text(w - x0 - px(10), cy, anchor="e", text=key, font=ui.font("kbd"), fill=theme.MUTED)
            self._rows.append((y, icon, text, 0))
            y += px(self.ROW_H)
        self._select(0)
        x, y = fit(x_root, y_root - px(4), w, h, work_area(x_root, y_root, screen_box(top)))   # its monitor
        top.geometry(f"{w}x{h}+{x}+{y}")
        cv.bind("<Motion>", self._on_motion)
        cv.bind("<ButtonRelease-1>", self._on_click)
        top.bind("<ButtonPress>", self._on_press)
        top.bind("<Up>", lambda e: self._select(self.index - 1))
        top.bind("<Down>", lambda e: self._select(self.index + 1))
        top.bind("<Return>", lambda e: self.invoke(self.index))
        top.bind("<space>", lambda e: self.invoke(self.index))
        top.bind("<Escape>", lambda e: self.close())
        top.bind("<FocusOut>", lambda e: self.close() if e.widget is top else None)
        for _g, _l, key, _c, _d in self.items:            # the shortcuts work in the menu too
            seq = {"Enter": None, "Del": "<Delete>", "Ctrl+C": "<Control-c>"}.get(key, f"<KeyPress-{key.lower()}>")
            if seq:
                top.bind(seq, lambda e, i=self.labels.index(_l): self.invoke(i))
        try:
            top.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        top.update_idletasks()
        top.focus_force()
        try:
            top.grab_set()
        except tk.TclError:
            pass

        def step(e: float) -> None:
            if self.top is top:
                try:
                    top.attributes("-alpha", e)
                except tk.TclError:
                    pass
                top.geometry(f"+{x}+{round(y - px(4) * (1 - e))}")

        self._tween = motion.Tween(top, self.OPEN_MS, step)

    def _select(self, idx: int) -> str:
        if self._rows:
            self.index = idx % len(self._rows)
            self.canvas.coords(self._hl, self.ui.px(self.PAD), self._rows[self.index][0])
        return "break"

    def _row_at(self, y: float) -> Optional[int]:
        for i, (top, *_rest) in enumerate(self._rows):
            if top <= y < top + self.ui.px(self.ROW_H):
                return i
        return None

    def _on_motion(self, e: tk.Event) -> None:
        idx = self._row_at(e.y)
        if idx is not None and idx != self.index:
            self._select(idx)

    def _on_click(self, e: tk.Event) -> None:
        idx = self._row_at(e.y)
        if idx is not None:
            self.invoke(idx)

    def _on_press(self, e: tk.Event) -> None:
        top = self.top
        if top is None:
            return
        inside = 0 <= e.x_root - top.winfo_rootx() < top.winfo_width() and \
            0 <= e.y_root - top.winfo_rooty() < top.winfo_height()
        if not inside:
            self.close()

    def invoke(self, idx: int) -> str:
        if 0 <= idx < len(self.items):
            command = self.items[idx][3]
            self.close()
            command()
        return "break"

    def close(self) -> None:
        motion.stop(self._tween, finish=False)
        top, self.top = self.top, None
        if top is not None:
            try:
                top.grab_release()
            except tk.TclError:
                pass
            try:
                top.destroy()
            except tk.TclError:
                pass
            if self.on_close is not None:
                self.on_close()


# --------------------------------------------------------------------------- segmented control

class Segmented(tk.Canvas):
    """Row of flat choices in a thin frame; the selected one is raised, with a red underline."""

    SLIDE_MS = 320

    def __init__(self, parent: tk.Misc, ui: Ui, options: Sequence[Tuple[int, str]], variable: tk.IntVar,
                 on_change: Callable[[int], None], width: int, height: int = 32,
                 bg: str = theme.SURFACE, font: str = "seg") -> None:
        self.ui = ui
        self._opts = list(options)
        self._var = variable
        self._on_change = on_change
        self._cw, self._ch = ui.px(width), ui.px(height)
        super().__init__(parent, width=self._cw, height=self._ch, bg=bg, highlightthickness=0, bd=0,
                         cursor="hand2", takefocus=1)
        self._pad = ui.px(2)
        self._gap = ui.px(2)
        n = len(self._opts)
        self._seg_w = (self._cw - 2 * self._pad - (n - 1) * self._gap) / n
        pill_w = int(round(self._seg_w))
        pill_h = self._ch - 2 * self._pad
        bw = max(1, ui.px(1))
        self._track_imgs = {
            False: ui.rrect(self._cw, self._ch, ui.px(6), bg, None, theme.BORDER_STRONG, bw),
            True: ui.rrect(self._cw, self._ch, ui.px(6), bg, None, theme.FOCUS, bw),     # keyboard focus
        }
        self._track = self.create_image(0, 0, anchor="nw", image=self._track_imgs[False])
        self._hover = self.create_image(-1000, self._pad, anchor="nw",
                                        image=ui.rrect(pill_w, pill_h, ui.px(4), SEG_HOVER))
        self._pill = self.create_image(self._x(0), self._pad, anchor="nw",
                                       image=ui.rrect(pill_w, pill_h, ui.px(4), SEG_SELECTED))
        bar_h = max(2, ui.px(2))
        self._bar_dy = pill_h - bar_h
        self._bar = self.create_image(self._x(0), self._pad + self._bar_dy, anchor="nw",
                                      image=ui.rrect(pill_w, bar_h, 0, theme.ACCENT))
        self._texts = []
        for i, (_, label) in enumerate(self._opts):
            self._texts.append(self.create_text(self._x(i) + self._seg_w / 2, self._ch / 2, text=label,
                                                font=ui.font(font), fill=theme.MUTED))
        self._hover_idx: Optional[int] = None
        self._anim: Optional[motion.Tween] = None
        self._enabled = True
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self.bind("<Left>", lambda e: self._step(-1))
        self.bind("<Right>", lambda e: self._step(1))
        self.bind("<FocusIn>", lambda e: self.itemconfigure(self._track, image=self._track_imgs[True]))
        self.bind("<FocusOut>", lambda e: self.itemconfigure(self._track, image=self._track_imgs[False]))
        self.bind("<Destroy>", lambda e: motion.stop(self._anim, finish=False), add="+")
        self.refresh(animate=False)

    def _x(self, i: int) -> float:
        return self._pad + i * (self._seg_w + self._gap)

    def _index_at(self, x: float) -> Optional[int]:
        for i in range(len(self._opts)):
            if self._x(i) <= x < self._x(i) + self._seg_w + self._gap:
                return i
        return None

    def _selected_index(self) -> int:
        val = self._var.get()
        for i, (v, _) in enumerate(self._opts):
            if v == val:
                return i
        return 0

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        """Disabled: dimmed, the selection without its red line, clicks and keys ignored."""
        if enabled == self._enabled:
            return
        self._enabled = enabled
        self._hover_idx = None
        self.configure(cursor="hand2" if enabled else "arrow", takefocus=1 if enabled else 0)
        self.itemconfigure(self._bar, state="normal" if enabled else "hidden")
        self._paint_texts()

    def _on_motion(self, e: tk.Event) -> None:
        if not self._enabled:
            return
        idx = self._index_at(e.x)
        if idx != self._hover_idx:
            self._hover_idx = idx
            self._paint_texts()

    def _on_leave(self, _e=None) -> None:
        self._hover_idx = None
        self._paint_texts()

    def _on_click(self, e: tk.Event) -> None:
        if not self._enabled:
            return
        self.focus_set()
        idx = self._index_at(e.x)
        if idx is not None:
            self._select(idx)

    def _step(self, delta: int) -> str:
        if not self._enabled:
            return "break"
        idx = max(0, min(len(self._opts) - 1, self._selected_index() + delta))
        self._select(idx)
        return "break"

    def _select(self, idx: int) -> None:
        value = self._opts[idx][0]
        if value != self._var.get():
            self._var.set(value)
            self.refresh()
            self._on_change(value)

    def _paint_texts(self) -> None:
        sel = self._selected_index()
        for i, t in enumerate(self._texts):
            if not self._enabled:
                color = theme.TEXT_OFF if i == sel else theme.DISABLED
            else:
                color = WHITE if i == sel else (theme.TEXT if i == self._hover_idx else theme.MUTED)
            self.itemconfigure(t, fill=color)
        if self._hover_idx is not None and self._hover_idx != sel:
            self.coords(self._hover, self._x(self._hover_idx), self._pad)
        else:
            self.coords(self._hover, -1000, self._pad)

    def _place(self, x: float) -> None:
        # The spring goes a little past the new choice: never past the first or last one, where
        # it would cover the frame (and the focus ring) for a moment
        x = max(self._x(0), min(self._x(len(self._opts) - 1), x))
        self.coords(self._pill, x, self._pad)
        self.coords(self._bar, x, self._pad + self._bar_dy)

    def refresh(self, animate: bool = True) -> None:
        """Move the selection to the variable's current value."""
        target = self._x(self._selected_index())
        self._paint_texts()
        motion.stop(self._anim, finish=False)
        self._anim = None
        start = self.coords(self._pill)[0]
        if not animate or abs(start - target) < 1:
            self._place(target)
            return
        # Slides with a small spring: a little past the new choice, then back onto it.
        self._anim = motion.Tween(self, self.SLIDE_MS, lambda e: self._place(start + (target - start) * e),
                                  ease=motion.spring)


# --------------------------------------------------------------------------- toggle

class Toggle(tk.Canvas):
    """Switch bound to a BooleanVar (redraws itself when the variable changes)."""

    SLIDE_MS = 90

    def __init__(self, parent: tk.Misc, ui: Ui, variable: tk.BooleanVar, command: Optional[Callable[[], None]],
                 width: int = 30, height: int = 16, bg: str = theme.SURFACE) -> None:
        self.ui = ui
        self._var = variable
        self._command = command
        self._cw, self._ch = ui.px(width), ui.px(height)
        super().__init__(parent, width=self._cw, height=self._ch, bg=bg, highlightthickness=0, bd=0,
                         cursor="hand2", takefocus=1)
        self._img = self.create_image(0, 0, anchor="nw")
        self._pos = 1.0 if variable.get() else 0.0
        self._focus = False
        self._enabled = True
        self._anim: Optional[motion.Tween] = None
        self._idle: Optional[str] = None
        self.bind("<Button-1>", self._on_click)
        self.bind("<KeyPress-space>", self._on_click)
        self.bind("<Return>", self._on_click)
        self.bind("<KP_Enter>", self._on_click)
        self.bind("<FocusIn>", lambda e: self._set_focus(True))
        self.bind("<FocusOut>", lambda e: self._set_focus(False))
        self._trace = variable.trace_add("write", lambda *_: self._queue_animation())
        self.bind("<Destroy>", self._on_destroy, add="+")
        self._paint()

    def _queue_animation(self) -> None:
        if self._idle is None:
            self._idle = self.after_idle(self._animate_to_var)

    def _on_destroy(self, _e=None) -> None:
        try:
            self._var.trace_remove("write", self._trace)
        except (tk.TclError, ValueError):
            pass
        # A pending callback would otherwise fire on the destroyed widget.
        cancel_after(self, self._idle)
        motion.stop(self._anim, finish=False)
        self._idle = self._anim = None

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        """Disabled: dimmed, clicks and keys ignored (the variable can still change it)."""
        if enabled != self._enabled:
            self._enabled = enabled
            self.configure(cursor="hand2" if enabled else "arrow", takefocus=1 if enabled else 0)
            self._paint()

    def _set_focus(self, focus: bool) -> None:
        self._focus = focus
        self._paint()

    def _frame(self, t: float) -> Image:
        w, h = self._cw, self._ch
        img = Image(w, h)
        r = h / 2.0
        on = theme.ACCENT if self._enabled else mix(theme.TRACK, theme.ACCENT, 0.35)
        if self._focus:
            img.fill(sd_round_rect(0, 0, w, h, r), theme.FOCUS)
            img.fill(sd_round_rect(1, 1, w - 1, h - 1, r - 1), mix(theme.TRACK, on, t))
        else:
            img.fill(sd_round_rect(0, 0, w, h, r), mix(theme.TRACK, on, t))
        pad = max(2.0, h * 0.17)
        d = h - 2 * pad
        x = pad + (w - 2 * pad - d) * t
        knob = mix(theme.MUTED, WHITE, t) if self._enabled else theme.DISABLED
        img.fill(sd_circle(x + d / 2, h / 2.0, d / 2.0), knob)
        return img

    def _paint(self) -> None:
        t = round(self._pos, 2)
        key = ("toggle", self._cw, self._ch, t, self._focus, self._enabled)
        self.itemconfigure(self._img, image=self.ui.gfx_image(key, lambda: self._frame(t)))

    def _on_click(self, _e=None) -> str:
        if not self._enabled:
            return "break"
        self.focus_set()
        self._var.set(not self._var.get())
        if self._command:
            self._command()
        return "break"

    def _animate_to_var(self) -> None:
        self._idle = None
        target = 1.0 if self._var.get() else 0.0
        motion.stop(self._anim, finish=False)
        self._anim = None
        start = self._pos
        if abs(target - start) < 0.01:
            return

        def step(e: float) -> None:
            self._pos = start + (target - start) * e
            self._paint()

        # (a Tween: on the shared frame clock, and instant when Windows animations are off)
        self._anim = motion.Tween(self, self.SLIDE_MS, step)

    def set_bg(self, bg: str) -> None:
        self.configure(bg=bg)


# --------------------------------------------------------------------------- LEDs

class Led(tk.Canvas):
    """A stage LED (colored dot with a glow). With a `command` it is a button: the stage color."""

    def __init__(self, parent: tk.Misc, ui: Ui, color, command: Optional[Callable[[], None]] = None,
                 box: int = 18, dot: float = 9, glow: float = 0.0, hollow: bool = False,
                 bg: str = theme.SURFACE) -> None:
        self.ui = ui
        self._n = ui.px(box)
        super().__init__(parent, width=self._n, height=self._n, bg=bg, highlightthickness=0, bd=0,
                         cursor="hand2" if command else "", takefocus=1 if command else 0)
        self._box, self._dot = box, dot
        self._color, self._glow, self._hollow = _hex(color), glow, hollow
        self._hover = False
        self._focus = False
        self._photo_ref: Optional[tk.PhotoImage] = None     # shown image (volatile cache entry)
        self._img = self.create_image(self._n / 2, self._n / 2, anchor="center")
        if command is not None:
            for seq in ("<Button-1>", "<KeyPress-space>", "<Return>"):
                self.bind(seq, lambda e: command())
            self.bind("<Enter>", lambda e: self._set_flag(hover=True))
            self.bind("<Leave>", lambda e: self._set_flag(hover=False))
            self.bind("<FocusIn>", lambda e: self._set_flag(focus=True))
            self.bind("<FocusOut>", lambda e: self._set_flag(focus=False))
        self._paint()

    def _set_flag(self, hover: Optional[bool] = None, focus: Optional[bool] = None) -> None:
        if hover is not None:
            self._hover = hover
        if focus is not None:
            self._focus = focus
        self._paint()

    def _paint(self) -> None:
        ring = theme.FOCUS if (self._hover or self._focus) else None
        self._photo_ref = led_image(self.ui, self._box, self._dot, self._color, self._glow, self._hollow, ring)
        self.itemconfigure(self._img, image=self._photo_ref)

    def set(self, color=None, glow: Optional[float] = None, hollow: Optional[bool] = None,
            dot: Optional[float] = None) -> None:
        if color is not None:
            self._color = _hex(color)
        if glow is not None:
            self._glow = glow
        if hollow is not None:
            self._hollow = hollow
        if dot is not None:
            self._dot = dot
        self._paint()

    def set_bg(self, bg: str) -> None:
        self.configure(bg=bg)


class CellBar(tk.Canvas):
    """Battery level as a row of cells, lit up to the level."""

    def __init__(self, parent: tk.Misc, ui: Ui, width: int, height: int = 8, cells: int = 20, gap: int = 3,
                 bg: str = theme.SURFACE) -> None:
        self.ui = ui
        w, h = ui.px(width), ui.px(height)
        super().__init__(parent, width=w, height=h, bg=bg, highlightthickness=0, bd=0)
        g = ui.px(gap)
        cw = (w - (cells - 1) * g) / cells
        self._cells = [self.create_rectangle(round(i * (cw + g)), 0, round(i * (cw + g) + cw), h, width=0,
                                             fill=theme.TRACK) for i in range(cells)]
        self.lit = 0

    def set(self, level: Optional[int], color: str) -> None:
        n = len(self._cells)
        self.lit = 0 if level is None else max(0, min(n, int(round(level * n / 100.0))))
        for i, item in enumerate(self._cells):
            self.itemconfigure(item, fill=color if i < self.lit else theme.TRACK)


class Tile(tk.Canvas):
    """Read-out panel: a small label, a big value and one line under it."""

    def __init__(self, parent: tk.Misc, ui: Ui, label: str, width: int, height: int = 76,
                 bg: str = theme.BG, fill: str = theme.SURFACE, text_height: Optional[int] = None) -> None:
        """`text_height`: lay the label, value and line out as in a tile that tall, at the top
        (the rest of the tile is for something drawn under them)."""
        self.ui = ui
        w, h = ui.px(width), ui.px(height)
        th = ui.px(text_height) if text_height else h
        super().__init__(parent, width=w, height=h, bg=bg, highlightthickness=0, bd=0)
        self.create_image(0, 0, anchor="nw", image=ui.rrect(w, h, ui.px(6), fill, bg, theme.BORDER,
                                                            max(1, ui.px(1))))
        x = ui.px(12)
        self._label = self.create_text(x, ui.px(15), anchor="w", text=label, font=ui.font("label"),
                                       fill=theme.MUTED)
        self._value = self.create_text(x, th / 2 + ui.px(1), anchor="w", text="--", font=ui.font("big"),
                                       fill=theme.MUTED)
        self._sub = self.create_text(x, th - ui.px(14), anchor="w", text="", font=ui.font("label"),
                                     fill=theme.MUTED)

    def set(self, value: str, sub: str = "", color: str = theme.TEXT, label: Optional[str] = None) -> None:
        self.itemconfigure(self._value, text=value, fill=color)
        self.itemconfigure(self._sub, text=sub)
        if label is not None:
            self.itemconfigure(self._label, text=label)

    @property
    def texts(self) -> Tuple[str, str, str]:
        """(label, value, line under it), as shown."""
        return (self.itemcget(self._label, "text"), self.itemcget(self._value, "text"),
                self.itemcget(self._sub, "text"))


# --------------------------------------------------------------------------- sliders

class LogSlider(tk.Canvas):
    """Horizontal slider on a logarithmic scale (fine control at low values, full range to the max)."""

    def __init__(self, parent: tk.Misc, ui: Ui, vmin: int, vmax: int, step: int, value: int,
                 on_change: Callable[[int, bool], None], width: int, height: int = 20,
                 color: str = theme.ACCENT, bg: str = theme.SURFACE) -> None:
        self.ui = ui
        self._min, self._max, self._step = vmin, vmax, step
        self._value = value
        self._on_change = on_change
        self._cw, self._ch = ui.px(width), ui.px(height)
        super().__init__(parent, width=self._cw, height=self._ch, bg=bg, highlightthickness=0, bd=0,
                         cursor="hand2", takefocus=1)
        self._color = color
        self._enabled = True
        self._focus = False
        self._track_color = theme.TRACK
        self._knob_d = ui.px(16)
        self._x0 = self._knob_d / 2.0
        self._x1 = self._cw - self._knob_d / 2.0
        th = max(2, ui.px(3))
        cy = self._ch / 2.0
        self._track = self.create_rectangle(self._x0, cy - th / 2, self._x1, cy + th / 2, width=0,
                                            fill=self._track_color)
        self._fill = self.create_rectangle(self._x0, cy - th / 2, self._x0, cy + th / 2, width=0, fill=color)
        self._knob = self.create_image(self._x0, cy, anchor="center")
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<MouseWheel>", self._on_wheel)
        self.bind("<Button-4>", lambda e: self._nudge(1))
        self.bind("<Button-5>", lambda e: self._nudge(-1))
        for key, d in (("<Left>", -1), ("<Down>", -1), ("<Right>", 1), ("<Up>", 1)):
            self.bind(key, lambda e, d=d: self._nudge(d))
        self.bind("<Prior>", lambda e: self._nudge(10))
        self.bind("<Next>", lambda e: self._nudge(-10))
        self.bind("<FocusIn>", lambda e: self._set_focus(True))
        self.bind("<FocusOut>", lambda e: self._set_focus(False))
        self._paint()

    # value <-> position (log scale)
    def _pos(self, v: float) -> float:
        span = math.log(self._max / self._min)
        t = math.log(max(self._min, min(self._max, v)) / self._min) / span
        return self._x0 + (self._x1 - self._x0) * t

    def _val(self, x: float) -> int:
        t = (max(self._x0, min(self._x1, x)) - self._x0) / max(1.0, self._x1 - self._x0)
        v = self._min * (self._max / self._min) ** t
        return int(max(self._min, min(self._max, round(v / self._step) * self._step)))

    def _knob_image(self) -> tk.PhotoImage:
        d = self._knob_d
        fill = WHITE if self._enabled else theme.MUTED
        ring = theme.FOCUS if self._focus else theme.BG
        ring_w = 3 * self.ui.scale

        def build() -> Image:
            img = Image(d, d)
            c = d / 2.0
            img.fill(sd_circle(c, c, c), ring)
            img.fill(sd_circle(c, c, c - ring_w), fill)
            return img

        return self.ui.gfx_image(("knob", d, fill, ring), build)

    def _paint(self) -> None:
        x = self._pos(self._value)
        cy = self._ch / 2.0
        c = self.coords(self._fill)
        self.coords(self._fill, self._x0, c[1], max(self._x0, x), c[3])
        self.coords(self._knob, x, cy)
        self.itemconfigure(self._fill, fill=self._color if self._enabled else theme.DISABLED)
        self.itemconfigure(self._track, fill=self._track_color)
        self.itemconfigure(self._knob, image=self._knob_image())

    def _set_focus(self, focus: bool) -> None:
        self._focus = focus
        self._paint()

    def _apply(self, v: int, final: bool) -> None:
        changed = v != self._value
        self._value = v
        self._paint()
        if changed or final:
            self._on_change(v, final)

    def _on_press(self, e: tk.Event) -> None:
        self.focus_set()
        self._apply(self._val(e.x), False)

    def _on_drag(self, e: tk.Event) -> None:
        self._apply(self._val(e.x), False)

    def _on_release(self, e: tk.Event) -> None:
        self._apply(self._val(e.x), True)

    def _on_wheel(self, e: tk.Event) -> str:
        self._nudge(1 if e.delta > 0 else -1)
        return "break"

    def _nudge(self, steps: int) -> str:
        v = int(max(self._min, min(self._max, self._value + steps * self._step)))
        self._apply(v, True)
        return "break"

    def set_value(self, v: int) -> None:
        self._value = int(v)
        self._paint()

    def set_color(self, color: str) -> None:
        self._color = color
        self._paint()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self._paint()

    def set_bg(self, bg: str, track: str) -> None:
        self.configure(bg=bg)
        self._track_color = track
        self._paint()


class Slider(LogSlider):
    """Same slider on a linear scale (percent values)."""

    def _pos(self, v: float) -> float:
        t = (max(self._min, min(self._max, v)) - self._min) / max(1e-9, self._max - self._min)
        return self._x0 + (self._x1 - self._x0) * t

    def _val(self, x: float) -> int:
        t = (max(self._x0, min(self._x1, x)) - self._x0) / max(1.0, self._x1 - self._x0)
        v = self._min + t * (self._max - self._min)
        return int(max(self._min, min(self._max, round(v / self._step) * self._step)))


# --------------------------------------------------------------------------- numeric field

class NumberField(tk.Canvas):
    """Inset entry for whole numbers (wheel / arrow keys step it). `flash()` lights its outline
    for a moment, when what was typed had to be changed."""

    FLASH_MS = 900

    def __init__(self, parent: tk.Misc, ui: Ui, variable: tk.StringVar, on_commit: Callable[[], None],
                 on_step: Callable[[int], None], width: int = 64, height: int = 26,
                 bg: str = theme.SURFACE, max_chars: int = 5) -> None:
        self.ui = ui
        self._cw, self._ch = ui.px(width), ui.px(height)
        super().__init__(parent, width=self._cw, height=self._ch, bg=bg, highlightthickness=0, bd=0)
        self._border = theme.BORDER_STRONG
        self._focus = False
        self._fg = theme.TEXT
        self.flashing: Optional[str] = None           # the outline's color while it flashes
        self._flash_job: Optional[str] = None
        self._img = self.create_image(0, 0, anchor="nw")
        vcmd = (self.register(lambda p: p == "" or (p.isdigit() and len(p) <= max_chars)), "%P")
        self.entry = tk.Entry(self, textvariable=variable, font=ui.font("field"), justify="right", bd=0,
                              relief="flat", highlightthickness=0, bg=theme.FIELD, fg=self._fg,
                              insertbackground=theme.TEXT, selectbackground=theme.ACCENT,
                              selectforeground=WHITE, validate="key", validatecommand=vcmd)
        pad = ui.px(8)
        self.create_window(pad, self._ch / 2, window=self.entry, anchor="w", width=self._cw - 2 * pad,
                           height=self._ch - 2 * max(2, ui.px(4)))
        self.entry.bind("<Return>", lambda e: on_commit())
        self.entry.bind("<FocusIn>", lambda e: self._set_focus(True))
        self.entry.bind("<FocusOut>", lambda e: (self._set_focus(False), on_commit()))
        self.entry.bind("<Up>", lambda e: (on_step(1), "break")[1])
        self.entry.bind("<Down>", lambda e: (on_step(-1), "break")[1])
        self.entry.bind("<MouseWheel>", lambda e: (on_step(1 if e.delta > 0 else -1), "break")[1])
        self.entry.bind("<Button-4>", lambda e: on_step(1))
        self.entry.bind("<Button-5>", lambda e: on_step(-1))
        self._paint()

    def _set_focus(self, focus: bool) -> None:
        self._focus = focus
        self._paint()

    def flash(self, color: str = theme.WARNING) -> None:
        cancel_after(self, self._flash_job)
        self.flashing = color
        self._paint()
        self._flash_job = self.after(self.FLASH_MS, self._end_flash)

    def _end_flash(self) -> None:
        self._flash_job = None
        self.flashing = None
        self._paint()

    def _paint(self) -> None:
        border = self.flashing or (theme.FOCUS if self._focus else self._border)
        img = self.ui.rrect(self._cw, self._ch, self.ui.px(4), theme.FIELD, None, border, max(1, self.ui.px(1)))
        self.itemconfigure(self._img, image=img)
        self.entry.configure(fg=self._fg)

    def set_style(self, bg: str, border: str, fg: str) -> None:
        self.configure(bg=bg)
        self._border = border
        self._fg = fg
        self._paint()


# --------------------------------------------------------------------------- read-outs

class RollingNumber(tk.Canvas):
    """A number in a large font whose digits roll like an odometer when it changes: each changed
    digit leaves upwards while the new one comes in from below (the other way round when the
    value goes down), one after the other, with a small overshoot. `text` is the value shown
    once the roll is over.

    Every digit has a cell of the same width (the widest digit), so the digits never shift
    sideways and the spacing is the same whatever the number. A new value while a roll runs
    carries on from where the digits are, without jumping to the end first."""

    ROLL_MS = 420
    STAGGER_MS = 30

    def __init__(self, parent: tk.Misc, ui: Ui, text: str, font: str, fg: str, bg: str) -> None:
        self.ui = ui
        self._font_key, self._fg = font, fg
        self._h = ui.linespace(font)
        self._digit_w = max(ui.measure(d, font) for d in "0123456789")
        super().__init__(parent, width=max(1, self._layout(text)[1]), height=self._h, bg=bg,
                         highlightthickness=0, bd=0)
        self._text = text
        self._items: List[int] = []
        self._leaving: List[int] = []
        self._tween: Optional[motion.Tween] = None
        self._draw_still(text)
        self.bind("<Destroy>", lambda e: motion.stop(self._tween, finish=False), add="+")

    @property
    def text(self) -> str:
        return self._text

    @property
    def rolling(self) -> bool:
        return self._tween is not None and self._tween.running

    def _layout(self, text: str) -> Tuple[List[float], int]:
        """The middle of each character's cell, and the width of them all."""
        centers, x = [], 0
        for ch in text:
            w = self._digit_w if ch.isdigit() else self.ui.measure(ch, self._font_key)
            centers.append(x + w / 2)
            x += w
        return centers, x

    def _char(self, x: float, y: float, ch: str) -> int:
        return self.create_text(x, y, text=ch, anchor="n", fill=self._fg, font=self.ui.font(self._font_key))

    def _draw_still(self, text: str) -> None:
        self.delete("all")
        self._leaving = []
        xs, width = self._layout(text)
        self._items = [self._char(x, 0, ch) for x, ch in zip(xs, text)]
        self.configure(width=max(1, width))

    @staticmethod
    def _value(text: str) -> float:
        digits = "".join(c for c in text if c.isdigit())
        return float(digits) if digits else -1.0

    def set(self, text: str, color: Optional[str] = None) -> None:
        if color is not None and color != self._fg:
            self._fg = color
            for item in self._items:
                self.itemconfigure(item, fill=color)
        if text == self._text:
            return
        motion.stop(self._tween, finish=False)    # a roll still running: carry on from here
        for item in self._leaving:                # (what was leaving is nearly gone: drop it)
            self.delete(item)
        old, self._text = self._text, text
        h = self._h
        sign = -1.0 if self._value(text) >= self._value(old) else 1.0     # where the old digits go
        xs, new_w = self._layout(text)
        if len(old) == len(text):
            changed = {i for i in range(len(text)) if old[i] != text[i]}
            leaving = [self._items[i] for i in sorted(changed)]
        else:
            changed = set(range(len(text)))
            leaving = list(self._items)
        # (item, from y, to y, place in the stagger, easing)
        moves: List[Tuple[int, float, float, int, Callable[[float], float]]] = []
        for k, item in enumerate(leaving):
            moves.append((item, self.coords(item)[1], sign * h, k, motion.ease_out_cubic))
        items, k = [], 0
        for i, ch in enumerate(text):
            if i in changed:
                item = self._char(xs[i], -sign * h, ch)
                moves.append((item, -sign * h, 0.0, k, lambda t: motion.ease_out_back(t, 1.2)))
                k += 1
            else:
                item = self._items[i]
                y = self.coords(item)[1]
                self.coords(item, xs[i], y)
                if y != 0:                        # still coming in from the last roll
                    moves.append((item, y, 0.0, 0, motion.ease_out_cubic))
            items.append(item)
        self._items, self._leaving = items, leaving
        old_w = int(self.cget("width"))
        n = max(k, len(leaving), 1)
        total = self.ROLL_MS + self.STAGGER_MS * (n - 1)
        roll, stagger = self.ROLL_MS / total, self.STAGGER_MS / total
        shown = {"w": old_w}

        def step(t: float) -> None:
            for item, y0, y1, order, ease in moves:
                local = max(0.0, min(1.0, (t - order * stagger) / roll))
                self.coords(item, self.coords(item)[0], round(y0 + (y1 - y0) * ease(local)))
            if new_w != old_w:                    # wider or narrower along with the roll: what
                # sits next to it slides over (a digit coming in is still below the line meanwhile)
                w = round(old_w + (new_w - old_w) * motion.ease_out_cubic(min(1.0, t / roll)))
                if w != shown["w"]:
                    shown["w"] = w
                    self.configure(width=w)

        def done() -> None:
            for item in self._leaving:
                self.delete(item)
            self._leaving = []
            self.configure(width=max(1, self._layout(self._text)[1]))

        self._tween = motion.Tween(self, total, step, done=done, ease=lambda t: t)


class StatusChip(tk.Canvas):
    """Status icon (or LED) and a short label (connection)."""

    def __init__(self, parent: tk.Misc, ui: Ui, text: str, dot: str, bg: str = theme.BG,
                 font: str = "label", fg: str = theme.TEXT_2, glyph: Optional[Callable[..., Image]] = None) -> None:
        self.ui = ui
        self._ch = ui.px(18)
        self._font_key = font
        super().__init__(parent, width=ui.px(120), height=self._ch, bg=bg, highlightthickness=0, bd=0)
        self._dot = self.create_image(ui.px(7), self._ch / 2, anchor="center")
        self._txt = self.create_text(ui.px(19), self._ch / 2, anchor="w", text=text, fill=fg,
                                     font=ui.font(font))
        self._photo_ref: Optional[tk.PhotoImage] = None
        self.set(text, dot, glyph)

    def set(self, text: str, dot: str, glyph: Optional[Callable[..., Image]] = None) -> None:
        ui = self.ui
        self.configure(width=ui.px(21) + ui.measure(text, self._font_key))
        if glyph is not None:
            self._photo_ref = ui.glyph(glyph, 14, dot)
        else:
            self._photo_ref = led_image(ui, 10, 6, dot, glow=0.6 if dot != theme.MUTED else 0.0)
        self.itemconfigure(self._dot, image=self._photo_ref)
        self.itemconfigure(self._txt, text=text)

    @property
    def text(self) -> str:
        return self.itemcget(self._txt, "text")
