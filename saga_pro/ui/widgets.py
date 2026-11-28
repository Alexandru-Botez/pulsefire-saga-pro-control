"""
Custom-drawn Tk widgets for the "Crimson Core" design.

Tk canvases don't anti-alias shapes on Windows, so every rounded shape is rendered
by gfx.py into a PNG and shown as a Tk PhotoImage. Text stays native Tk text.
All sizes are given in 96-DPI pixels and scaled with Ui.px().
"""

from __future__ import annotations

import math
import time
import tkinter as tk
import tkinter.font as tkfont
from collections import OrderedDict
from typing import Callable, Dict, Hashable, List, Optional, Sequence, Tuple

from . import theme
from .gfx import (
    Image,
    mix,
    png_base64,
    rgb_to_hex,
    ring_gauge_pixels,
    rounded_rect_pixels,
    sd_circle,
    sd_round_rect,
    sd_subtract,
)

WHITE = "#FFFFFF"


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
        families = set(tkfont.families(root))

        def pick(*names: str) -> Optional[str]:
            return next((n for n in names if n in families), None)

        self.family = pick("Segoe UI Variable Text", "Segoe UI", "Inter", "DejaVu Sans") or "TkDefaultFont"
        self.family_display = pick("Segoe UI Variable Display", "Segoe UI", "Inter Display", "Inter") or self.family
        self.icon_family = pick("Segoe Fluent Icons", "Segoe MDL2 Assets")
        f, d = self.family, self.family_display
        self.fonts = {
            "title": (f, 11, "bold"),
            "label": (f, 8, "bold"),
            "body": (f, 10),
            "body_bold": (f, 10, "bold"),
            "small": (f, 9),
            "tiny": (f, 8),
            "button": (f, 10, "bold"),
            "chip": (f, 8, "bold"),
            "seg": (f, 10, "bold"),
            "field": (f, 10, "bold"),
            "stat": (d, 12, "bold"),
            "state": (d, 12, "bold"),
            "ring": (d, 16, "bold"),
            "ring_label": (f, 7, "bold"),
            "icon": (self.icon_family or f, 11 if self.icon_family else 12),
            "icon_small": (self.icon_family or f, 8 if self.icon_family else 9),
        }
        self._images: Dict[Hashable, tk.PhotoImage] = {}
        # Images of arbitrary colors (picked by the user) are kept in a small LRU instead:
        # caching every shade a color-picker drag passes through would grow without end.
        # Whoever shows such an image keeps its own reference, so eviction never blanks it.
        self._volatile: "OrderedDict[Hashable, tk.PhotoImage]" = OrderedDict()
        self._font_objs: Dict[tuple, tkfont.Font] = {}

    # Glyphs from Segoe Fluent Icons / MDL2 Assets, with plain-text fallbacks.
    ICONS = {
        "refresh": ("", "↻"),
        "check": ("", "✓"),
        "error": ("", "!"),
        "sync": ("", "…"),
        "add": ("", "+"),
        "edit": ("", "✎"),
        "delete": ("", "×"),
    }

    def icon(self, name: str) -> str:
        glyph, fallback = self.ICONS[name]
        return glyph if self.icon_family else fallback

    def px(self, value: float) -> int:
        return int(round(value * self.scale))

    def font(self, key: str) -> tuple:
        return self.fonts[key]

    def measure(self, text: str, key: str) -> int:
        spec = self.fonts[key]
        fo = self._font_objs.get(spec)
        if fo is None:
            fo = tkfont.Font(root=self.root, font=spec)
            self._font_objs[spec] = fo
        return fo.measure(text)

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

    def ring(self, size: int, radius: float, width: float, frac: float, color, track, bg) -> tk.PhotoImage:
        key = ("ring", size, radius, width, round(frac, 3), _hex(color), _hex(track), _hex(bg))
        return self._photo(key, lambda: (size, size, ring_gauge_pixels(size, radius, width, frac, color, track, bg), 3))


def make_label(parent: tk.Misc, ui: Ui, text: str, font: str, fg: str, bg: str, **kw) -> tk.Label:
    return tk.Label(parent, text=text, font=ui.font(font), fg=fg, bg=bg, bd=0, padx=0, pady=0, **kw)


def cancel_after(widget: tk.Misc, job: Optional[str]) -> None:
    """Cancel a pending after/after_idle job, if any (safe while the widget is being destroyed)."""
    if job:
        try:
            widget.after_cancel(job)
        except tk.TclError:
            pass


# --------------------------------------------------------------------------- containers

class Card(tk.Canvas):
    """Rounded card with a 1 px border; put children inside `.body`."""

    def __init__(self, parent: tk.Misc, ui: Ui, width: int, padx: int = 20, pady: int = 16,
                 radius: int = 12, fill: str = theme.SURFACE, border: str = theme.BORDER,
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


# --------------------------------------------------------------------------- buttons

class Button(tk.Canvas):
    VARIANTS = {
        "primary": dict(fill=theme.ACCENT, hover=theme.ACCENT_HOVER, pressed=theme.ACCENT_PRESSED,
                        border=None, fg=WHITE, font="button"),
        "secondary": dict(fill=theme.SURFACE_2, hover=theme.SURFACE_HOVER, pressed="#1A1B22",
                          border="#2E2F3A", fg=theme.TEXT, font="button"),
        "chip": dict(fill=theme.SURFACE_2, hover=theme.SURFACE_HOVER, pressed=theme.BORDER,
                     border=None, fg=theme.TEXT_2, font="chip"),
        "icon": dict(fill=theme.SURFACE_2, hover=theme.SURFACE_HOVER, pressed="#1A1B22",
                     border="#2E2F3A", fg="#D6D7DE", font="icon"),
    }

    DISABLED_FILL = "#191A20"
    DISABLED_FG = "#5C5E6B"
    ICON_SIZE = 16          # 96-DPI px
    ICON_GAP = 8

    def __init__(self, parent: tk.Misc, ui: Ui, text: str, command: Callable[[], None],
                 variant: str = "secondary", width: int = 120, height: int = 40, radius: int = 10,
                 bg: str = theme.BG, font: Optional[str] = None,
                 icon: Optional[Callable[[int, str], Image]] = None) -> None:
        self.ui = ui
        self.v = dict(self.VARIANTS[variant])
        self._cw, self._ch, self._r = ui.px(width), ui.px(height), ui.px(radius)
        super().__init__(parent, width=self._cw, height=self._ch, bg=bg, highlightthickness=0, bd=0,
                         cursor="hand2", takefocus=1)
        self._command = command
        self._state = "normal"
        self._enabled = True
        self._focus = False
        self._font_key = font or self.v["font"]
        self._icon = icon                      # draws the glyph: (size px, color) -> Image
        self._img = self.create_image(0, 0, anchor="nw")
        self._icon_item = self.create_image(0, self._ch / 2, anchor="w") if icon else None
        self._txt = self.create_text(self._cw / 2, self._ch / 2, text=text, fill=self.v["fg"],
                                     font=ui.font(self._font_key))
        self._layout(text)
        for seq, fn in (("<Enter>", self._on_enter), ("<Leave>", self._on_leave),
                        ("<ButtonPress-1>", self._on_press), ("<ButtonRelease-1>", self._on_release),
                        ("<KeyPress-space>", self._on_key), ("<Return>", self._on_key),
                        ("<FocusIn>", lambda e: self._set_focus(True)),
                        ("<FocusOut>", lambda e: self._set_focus(False))):
            self.bind(seq, fn)
        self._redraw()

    def _layout(self, text: str) -> None:
        """Center the text, or the icon + text group when there is an icon."""
        if self._icon_item is None:
            self.coords(self._txt, self._cw / 2, self._ch / 2)
            self.itemconfigure(self._txt, anchor="center")
            return
        s, gap = self.ui.px(self.ICON_SIZE), self.ui.px(self.ICON_GAP)
        x0 = (self._cw - (s + gap + self.ui.measure(text, self._font_key))) / 2
        self.coords(self._icon_item, round(x0), self._ch / 2)
        self.coords(self._txt, x0 + s + gap, self._ch / 2)
        self.itemconfigure(self._txt, anchor="w")

    def _redraw(self) -> None:
        v = self.v
        if not self._enabled:
            # Flat and dim, no border: reads as "nothing to do here" next to an enabled button.
            fill, fg, border = self.DISABLED_FILL, self.DISABLED_FG, None
        else:
            fill = {"hover": v["hover"], "pressed": v["pressed"]}.get(self._state, v["fill"])
            fg, border = v["fg"], v["border"]
        bw = max(1, self.ui.px(1)) if (border or self._focus) else 0
        if self._focus:
            border = theme.TEXT_2
        img = self.ui.rrect(self._cw, self._ch, self._r, fill, None, border, bw)
        self.itemconfigure(self._img, image=img)
        self.itemconfigure(self._txt, fill=fg)
        if self._icon_item is not None:
            s = self.ui.px(self.ICON_SIZE)
            glyph = self.ui.gfx_image(("btn-icon", self._icon, s, fg), lambda: self._icon(s, fg))
            self.itemconfigure(self._icon_item, image=glyph)

    def _on_enter(self, _e=None) -> None:
        if self._enabled:
            self._state = "hover"
            self._redraw()

    def _on_leave(self, _e=None) -> None:
        self._state = "normal"
        self._redraw()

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

    def set_text(self, text: str, icon: Optional[Callable[[int, str], Image]] = None) -> None:
        """New label; `icon` swaps the glyph of a button made with one."""
        self.itemconfigure(self._txt, text=text)
        self._layout(text)
        if icon is not None and self._icon_item is not None and icon is not self._icon:
            self._icon = icon
            self._redraw()

    @property
    def text(self) -> str:
        return self.itemcget(self._txt, "text")


class Tooltip:
    """Small dark hint shown under a widget after the pointer rests on it.
    `text` is called each time, so it can explain the widget's current state."""

    DELAY_MS = 450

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
        tk.Label(tip, text=text, font=ui.font("small"), fg=theme.TEXT, bg=theme.SURFACE_2, justify="left",
                 wraplength=px(self.width), padx=px(10), pady=px(7)).pack(padx=1, pady=1)
        tip.update_idletasks()
        w, h = tip.winfo_reqwidth(), tip.winfo_reqheight()
        x = self.widget.winfo_rootx() + (self.widget.winfo_width() - w) // 2
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + px(6)
        sw, sh = self.widget.winfo_screenwidth(), self.widget.winfo_screenheight()
        if y + h > sh:                                   # no room below: show it above
            y = self.widget.winfo_rooty() - h - px(6)
        tip.geometry(f"+{max(0, min(x, sw - w))}+{max(0, y)}")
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


class PopupMenu:
    """Small dark menu under a widget, in the app's own look (tk.Menu is always light on
    Windows). `items` are (label, checked, command) tuples, or None for a separator.
    It closes on a choice, Escape, or a click anywhere else."""

    def __init__(self, anchor: tk.Misc, ui: Ui, items: Sequence[Optional[Tuple[str, bool, Callable[[], None]]]],
                 width: int = 190) -> None:
        self.ui = ui
        self.closed_at: Optional[float] = None
        px = ui.px
        top = self.top = tk.Toplevel(anchor)
        top.wm_overrideredirect(True)
        top.attributes("-topmost", True)
        top.configure(bg=theme.BORDER_STRONG)
        body = tk.Frame(top, bg=theme.SURFACE_2, padx=px(4), pady=px(4))
        body.pack(padx=1, pady=1)
        self.rows: List[Tuple[str, bool, Callable[[], None]]] = []
        for item in items:
            if item is None:
                tk.Frame(body, bg=theme.BORDER, height=max(1, px(1)), width=px(width)).pack(fill="x", pady=px(4))
                continue
            label, checked, command = item
            self.rows.append(item)
            row = tk.Frame(body, bg=theme.SURFACE_2, cursor="hand2", width=px(width), height=px(28))
            row.pack_propagate(False)
            row.pack(fill="x")
            mark = tk.Label(row, text=ui.icon("check") if checked else "", font=ui.font("icon_small"),
                            fg=theme.ACCENT, bg=theme.SURFACE_2, width=2, cursor="hand2")
            mark.pack(side="left", padx=(px(4), px(4)))
            text = tk.Label(row, text=label, font=ui.font("small"), fg=theme.TEXT if checked else theme.TEXT_2,
                            bg=theme.SURFACE_2, anchor="w", cursor="hand2")
            text.pack(side="left", fill="x", expand=True)
            parts = (row, mark, text)
            for w in parts:
                w.bind("<Enter>", lambda e, ps=parts: [p.configure(bg=theme.SURFACE_HOVER) for p in ps])
                w.bind("<Leave>", lambda e, ps=parts: [p.configure(bg=theme.SURFACE_2) for p in ps])
                w.bind("<ButtonRelease-1>", lambda e, c=command: self.choose(c))
        top.update_idletasks()
        w, h = top.winfo_reqwidth(), top.winfo_reqheight()
        x = anchor.winfo_rootx()
        y = anchor.winfo_rooty() + anchor.winfo_height() + px(4)
        sw, sh = anchor.winfo_screenwidth(), anchor.winfo_screenheight()
        if y + h > sh:
            y = anchor.winfo_rooty() - h - px(4)
        top.geometry(f"+{max(0, min(x, sw - w))}+{max(0, y)}")
        top.bind("<Escape>", lambda e: self.close())
        top.bind("<FocusOut>", lambda e: self.close() if e.widget is top else None)
        top.focus_force()

    @property
    def alive(self) -> bool:
        return self.closed_at is None

    def choose(self, command: Callable[[], None]) -> None:
        self.close()
        command()

    def close(self) -> None:
        if self.closed_at is not None:
            return
        self.closed_at = time.monotonic()
        try:
            self.top.destroy()
        except tk.TclError:
            pass


# --------------------------------------------------------------------------- segmented control

class Segmented(tk.Canvas):
    """Pill-style single choice control with a sliding red selection."""

    def __init__(self, parent: tk.Misc, ui: Ui, options: Sequence[Tuple[int, str]], variable: tk.IntVar,
                 on_change: Callable[[int], None], width: int, height: int = 38,
                 bg: str = theme.SURFACE) -> None:
        self.ui = ui
        self._opts = list(options)
        self._var = variable
        self._on_change = on_change
        self._cw, self._ch = ui.px(width), ui.px(height)
        super().__init__(parent, width=self._cw, height=self._ch, bg=bg, highlightthickness=0, bd=0,
                         cursor="hand2", takefocus=1)
        self._pad = ui.px(3)
        self._gap = ui.px(2)
        n = len(self._opts)
        self._seg_w = (self._cw - 2 * self._pad - (n - 1) * self._gap) / n
        pill_w = int(round(self._seg_w))
        pill_h = self._ch - 2 * self._pad
        self._track_imgs = {
            False: ui.rrect(self._cw, self._ch, ui.px(10), theme.BG, None, "#23242D", max(1, ui.px(1))),
            True: ui.rrect(self._cw, self._ch, ui.px(10), theme.BG, None, theme.BORDER_STRONG, max(1, ui.px(1))),
        }
        self._track = self.create_image(0, 0, anchor="nw", image=self._track_imgs[False])
        hover_img = ui.rrect(pill_w, pill_h, ui.px(8), "#1B1C23")
        self._hover = self.create_image(-1000, self._pad, anchor="nw", image=hover_img)
        self._pill = self.create_image(self._x(0), self._pad, anchor="nw",
                                       image=ui.rrect(pill_w, pill_h, ui.px(8), theme.ACCENT))
        self._texts = []
        for i, (_, label) in enumerate(self._opts):
            self._texts.append(self.create_text(self._x(i) + self._seg_w / 2, self._ch / 2, text=label,
                                                font=ui.font("seg"), fill=theme.TEXT_3))
        self._hover_idx: Optional[int] = None
        self._anim: Optional[str] = None
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self.bind("<Left>", lambda e: self._step(-1))
        self.bind("<Right>", lambda e: self._step(1))
        self.bind("<FocusIn>", lambda e: self.itemconfigure(self._track, image=self._track_imgs[True]))
        self.bind("<FocusOut>", lambda e: self.itemconfigure(self._track, image=self._track_imgs[False]))
        self.bind("<Destroy>", lambda e: cancel_after(self, self._anim), add="+")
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

    def _on_motion(self, e: tk.Event) -> None:
        idx = self._index_at(e.x)
        if idx != self._hover_idx:
            self._hover_idx = idx
            self._paint_texts()

    def _on_leave(self, _e=None) -> None:
        self._hover_idx = None
        self._paint_texts()

    def _on_click(self, e: tk.Event) -> None:
        self.focus_set()
        idx = self._index_at(e.x)
        if idx is not None:
            self._select(idx)

    def _step(self, delta: int) -> str:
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
            color = WHITE if i == sel else (theme.TEXT if i == self._hover_idx else theme.TEXT_3)
            self.itemconfigure(t, fill=color)
        if self._hover_idx is not None and self._hover_idx != sel:
            self.coords(self._hover, self._x(self._hover_idx), self._pad)
        else:
            self.coords(self._hover, -1000, self._pad)

    def refresh(self, animate: bool = True) -> None:
        """Move the selection to the variable's current value."""
        target = self._x(self._selected_index())
        self._paint_texts()
        if self._anim:
            self.after_cancel(self._anim)
            self._anim = None
        start = self.coords(self._pill)[0]
        if not animate or abs(start - target) < 1:
            self.coords(self._pill, target, self._pad)
            return
        steps = 7

        def tick(i: int = 1) -> None:
            t = i / steps
            ease = 1 - (1 - t) ** 3
            self.coords(self._pill, start + (target - start) * ease, self._pad)
            if i < steps:
                self._anim = self.after(14, tick, i + 1)
            else:
                self._anim = None

        tick()


# --------------------------------------------------------------------------- toggle

class Toggle(tk.Canvas):
    """Switch bound to a BooleanVar (redraws itself when the variable changes)."""

    def __init__(self, parent: tk.Misc, ui: Ui, variable: tk.BooleanVar, command: Optional[Callable[[], None]],
                 width: int = 36, height: int = 20, bg: str = theme.SURFACE) -> None:
        self.ui = ui
        self._var = variable
        self._command = command
        self._cw, self._ch = ui.px(width), ui.px(height)
        super().__init__(parent, width=self._cw, height=self._ch, bg=bg, highlightthickness=0, bd=0,
                         cursor="hand2", takefocus=1)
        self._img = self.create_image(0, 0, anchor="nw")
        self._pos = 1.0 if variable.get() else 0.0
        self._focus = False
        self._anim: Optional[str] = None
        self._idle: Optional[str] = None
        self.bind("<Button-1>", self._on_click)
        self.bind("<KeyPress-space>", self._on_click)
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
        cancel_after(self, self._anim)
        self._idle = self._anim = None

    def _set_focus(self, focus: bool) -> None:
        self._focus = focus
        self._paint()

    def _frame(self, t: float) -> Image:
        w, h = self._cw, self._ch
        img = Image(w, h)
        r = h / 2.0
        if self._focus:
            img.fill(sd_round_rect(0, 0, w, h, r), theme.TEXT_2)
            img.fill(sd_round_rect(1, 1, w - 1, h - 1, r - 1), mix(theme.TRACK, theme.ACCENT, t))
        else:
            img.fill(sd_round_rect(0, 0, w, h, r), mix(theme.TRACK, theme.ACCENT, t))
        pad = max(2.0, h * 0.15)
        d = h - 2 * pad
        x = pad + (w - 2 * pad - d) * t
        img.fill(sd_circle(x + d / 2, h / 2.0, d / 2.0), mix(theme.MUTED, WHITE, t))
        return img

    def _paint(self) -> None:
        t = round(self._pos, 2)
        key = ("toggle", self._cw, self._ch, t, self._focus)
        self.itemconfigure(self._img, image=self.ui.gfx_image(key, lambda: self._frame(t)))

    def _on_click(self, _e=None) -> str:
        self.focus_set()
        self._var.set(not self._var.get())
        if self._command:
            self._command()
        return "break"

    def _animate_to_var(self) -> None:
        self._idle = None
        target = 1.0 if self._var.get() else 0.0
        if self._anim:
            self.after_cancel(self._anim)
            self._anim = None
        start = self._pos
        if abs(target - start) < 0.01:
            return
        steps = 5

        def tick(i: int = 1) -> None:
            self._pos = start + (target - start) * (i / steps)
            self._paint()
            if i < steps:
                self._anim = self.after(16, tick, i + 1)
            else:
                self._anim = None

        tick()

    def set_bg(self, bg: str) -> None:
        self.configure(bg=bg)


# --------------------------------------------------------------------------- small round controls

class ColorDot(tk.Canvas):
    """LED color swatch: color disc, transparent gap, thin outer ring."""

    def __init__(self, parent: tk.Misc, ui: Ui, color: str, command: Callable[[], None],
                 size: int = 18, bg: str = theme.SURFACE) -> None:
        self.ui = ui
        self._n = ui.px(size)
        super().__init__(parent, width=self._n, height=self._n, bg=bg, highlightthickness=0, bd=0,
                         cursor="hand2", takefocus=1)
        self._color = color
        self._hover = False
        self._focus = False
        self._dim = False
        self._command = command
        self._photo_ref: Optional[tk.PhotoImage] = None     # shown image (volatile cache entry)
        self._img = self.create_image(0, 0, anchor="nw")
        self.bind("<Button-1>", lambda e: command())
        self.bind("<KeyPress-space>", lambda e: command())
        self.bind("<Return>", lambda e: command())
        self.bind("<Enter>", lambda e: self._set(hover=True))
        self.bind("<Leave>", lambda e: self._set(hover=False))
        self.bind("<FocusIn>", lambda e: self._set(focus=True))
        self.bind("<FocusOut>", lambda e: self._set(focus=False))
        self._paint()

    def _set(self, **kw) -> None:
        for k, v in kw.items():
            setattr(self, "_" + k, v)
        self._paint()

    def _paint(self) -> None:
        n = self._n
        ring = theme.TEXT_2 if (self._hover or self._focus) else theme.BORDER_STRONG
        color = self._color if not self._dim else rgb_to_hex(mix(self._color, theme.SURFACE, 0.6))
        rw = max(1.0, self.ui.scale)
        gap = max(2.0, 2 * self.ui.scale)

        def build() -> Image:
            img = Image(n, n)
            c = n / 2.0
            img.fill(sd_subtract(sd_circle(c, c, c), sd_circle(c, c, c - rw)), ring)
            img.fill(sd_circle(c, c, c - rw - gap), color)
            return img

        self._photo_ref = self.ui.gfx_image(("dot", n, color, ring), build, volatile=True)
        self.itemconfigure(self._img, image=self._photo_ref)

    def set_color(self, color: str, dim: bool = False) -> None:
        self._color = color
        self._dim = dim
        self._paint()

    def set_bg(self, bg: str) -> None:
        self.configure(bg=bg)


class RadioDot(tk.Canvas):
    def __init__(self, parent: tk.Misc, ui: Ui, command: Callable[[], None], size: int = 16,
                 bg: str = theme.SURFACE) -> None:
        self.ui = ui
        self._n = ui.px(size)
        super().__init__(parent, width=self._n, height=self._n, bg=bg, highlightthickness=0, bd=0,
                         cursor="hand2", takefocus=1)
        self._selected = False
        self._focus = False
        self._img = self.create_image(0, 0, anchor="nw")
        self.bind("<Button-1>", lambda e: command())
        self.bind("<KeyPress-space>", lambda e: command())
        self.bind("<FocusIn>", lambda e: self._set_focus(True))
        self.bind("<FocusOut>", lambda e: self._set_focus(False))
        self._paint()

    def _set_focus(self, focus: bool) -> None:
        self._focus = focus
        self._paint()

    def _paint(self) -> None:
        n, sel = self._n, self._selected
        ring = theme.ACCENT if sel else (theme.TEXT_2 if self._focus else theme.BORDER_STRONG)
        rw = max(1.5, 2 * self.ui.scale)

        def build() -> Image:
            img = Image(n, n)
            c = n / 2.0
            img.fill(sd_subtract(sd_circle(c, c, c), sd_circle(c, c, c - rw)), ring)
            if sel:
                img.fill(sd_circle(c, c, n * 0.19), theme.ACCENT)
            return img

        self.itemconfigure(self._img, image=self.ui.gfx_image(("radio", n, sel, ring), build))

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self._paint()

    def set_bg(self, bg: str) -> None:
        self.configure(bg=bg)


# --------------------------------------------------------------------------- DPI slider

class LogSlider(tk.Canvas):
    """Horizontal slider on a logarithmic scale (fine control at low DPI, full range to the max)."""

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
        self._knob_d = ui.px(20)
        self._x0 = self._knob_d / 2.0
        self._x1 = self._cw - self._knob_d / 2.0
        th = max(2, ui.px(4))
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
        ring = theme.ACCENT if self._focus else theme.BG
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
    """Rounded inset entry for whole numbers (wheel / arrow keys step it)."""

    def __init__(self, parent: tk.Misc, ui: Ui, variable: tk.StringVar, on_commit: Callable[[], None],
                 on_step: Callable[[int], None], width: int = 64, height: int = 28,
                 bg: str = theme.SURFACE, max_chars: int = 5) -> None:
        self.ui = ui
        self._cw, self._ch = ui.px(width), ui.px(height)
        super().__init__(parent, width=self._cw, height=self._ch, bg=bg, highlightthickness=0, bd=0)
        self._border = theme.BORDER
        self._focus = False
        self._fg = theme.TEXT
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

    def _paint(self) -> None:
        border = theme.ACCENT if self._focus else self._border
        img = self.ui.rrect(self._cw, self._ch, self.ui.px(6), theme.FIELD, None, border, max(1, self.ui.px(1)))
        self.itemconfigure(self._img, image=img)
        self.entry.configure(fg=self._fg)

    def set_style(self, bg: str, border: str, fg: str) -> None:
        self.configure(bg=bg)
        self._border = border
        self._fg = fg
        self._paint()


# --------------------------------------------------------------------------- read-outs

class BatteryRing(tk.Canvas):
    def __init__(self, parent: tk.Misc, ui: Ui, size: int = 96, bg: str = theme.SURFACE) -> None:
        self.ui = ui
        self._n = ui.px(size)
        self._bgc = bg
        super().__init__(parent, width=self._n, height=self._n, bg=bg, highlightthickness=0, bd=0)
        self._img = self.create_image(0, 0, anchor="nw")
        c = self._n / 2.0
        self._pct = self.create_text(c, c - ui.px(4), text="--%", fill=theme.MUTED, font=ui.font("ring"))
        self._lbl = self.create_text(c, c + ui.px(16), text="BATTERY", fill=theme.MUTED,
                                     font=ui.font("ring_label"))
        self.set_state(None, theme.MUTED, "--%", "BATTERY", theme.MUTED)

    def set_state(self, level: Optional[int], color: str, text: str, label: str, text_color: str) -> None:
        n = self._n
        stroke = self.ui.px(8)
        radius = n / 2.0 - stroke / 2.0 - self.ui.px(1)
        frac = 0.0 if level is None else max(0, min(100, level)) / 100.0
        img = self.ui.ring(n, radius, stroke, frac, color, "#262731", self._bgc)
        self.itemconfigure(self._img, image=img)
        self.itemconfigure(self._pct, text=text, fill=text_color)
        self.itemconfigure(self._lbl, text=label)


class StatTile(tk.Canvas):
    def __init__(self, parent: tk.Misc, ui: Ui, value: str, caption: str, width: int = 104,
                 height: int = 48, bg: str = theme.SURFACE) -> None:
        self.ui = ui
        w, h = ui.px(width), ui.px(height)
        super().__init__(parent, width=w, height=h, bg=bg, highlightthickness=0, bd=0)
        self.create_image(0, 0, anchor="nw", image=ui.rrect(w, h, ui.px(8), theme.SURFACE_2))
        x = ui.px(12)
        self._value = self.create_text(x, ui.px(17), text=value, anchor="w", fill=theme.TEXT, font=ui.font("stat"))
        self._caption = self.create_text(x, ui.px(35), text=caption, anchor="w", fill=theme.MUTED,
                                         font=ui.font("tiny"))

    def set(self, value: str, caption: str, color: str = theme.TEXT) -> None:
        self.itemconfigure(self._value, text=value, fill=color)
        self.itemconfigure(self._caption, text=caption)


class StatusChip(tk.Canvas):
    """Pill with a colored status dot (connection badge)."""

    def __init__(self, parent: tk.Misc, ui: Ui, text: str, dot: str, bg: str = theme.BG) -> None:
        self.ui = ui
        self._ch = ui.px(28)
        super().__init__(parent, width=ui.px(120), height=self._ch, bg=bg, highlightthickness=0, bd=0)
        self._img = self.create_image(0, 0, anchor="nw")
        self._dot = self.create_image(ui.px(12), self._ch / 2, anchor="w")
        self._txt = self.create_text(ui.px(28), self._ch / 2, anchor="w", text=text, fill="#D6D7DE",
                                     font=ui.font("chip"))
        self.set(text, dot)

    def set(self, text: str, dot: str) -> None:
        ui = self.ui
        w = ui.px(28) + ui.measure(text, "chip") + ui.px(12)
        self.configure(width=w)
        self.itemconfigure(self._img, image=ui.rrect(w, self._ch, self._ch / 2, theme.SURFACE, None, theme.BORDER,
                                                     max(1, ui.px(1))))
        d = ui.px(8)

        def build() -> Image:
            img = Image(d, d)
            img.fill(sd_circle(d / 2, d / 2, d / 2), dot)
            return img

        self.itemconfigure(self._dot, image=ui.gfx_image(("chipdot", d, dot), build))
        self.itemconfigure(self._txt, text=text)
