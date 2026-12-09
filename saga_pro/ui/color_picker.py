"""
Dark in-app color picker: a small panel that opens next to the color being edited, with a
shade square (saturation / brightness), a hue bar, the color before and after (a click on the
one before goes back to it), a hex field, recent colors and Done.

Every change is reported at once (`on_change(color, final)`), so the mouse and the preview
follow while dragging. Done, Enter or a click outside keeps the color; Esc puts the original
back. Used for the lighting colors and the DPI stage colors.
"""

from __future__ import annotations

import colorsys
import tkinter as tk
from typing import Callable, List, Optional, Sequence, Tuple

from . import theme
from .gfx import Image, coverage, hex_to_rgb, rgb_to_hex, sd_circle, sd_round_rect, sd_subtract
from ..lighting import QUICK_COLORS
from .widgets import WHITE, Button, Ui, cancel_after, make_label

MAX_RECENT = 8
Box = Tuple[int, int, int, int]          # screen coordinates x0, y0, x1, y1


def normalize_hex(text: str) -> Optional[str]:
    """'#e31837', 'E31837', '#f00' -> '#E31837' / '#FF0000'; None if it is not a color."""
    t = text.strip().lstrip("#")
    if len(t) == 3:
        t = "".join(c * 2 for c in t)
    if len(t) != 6:
        return None
    try:
        int(t, 16)
    except ValueError:
        return None
    return "#" + t.upper()


def add_recent(recents: List[str], color: str) -> None:
    """Put `color` first in the recent colors (in place), without duplicates."""
    color = color.upper()
    while color in recents:
        recents.remove(color)
    recents.insert(0, color)
    del recents[MAX_RECENT:]


# --------------------------------------------------------------------------- images

def _overlay_white(w: int, h: int) -> Tuple[int, int, bytes, int]:
    """White fading out left to right (saturation)."""
    row = b"".join(bytes((255, 255, 255, round(255 * (1 - x / max(1, w - 1))))) for x in range(w))
    return w, h, row * h, 4


def _overlay_black(w: int, h: int) -> Tuple[int, int, bytes, int]:
    """Black fading in top to bottom (brightness)."""
    rows = [bytes((0, 0, 0, round(255 * y / max(1, h - 1)))) * w for y in range(h)]
    return w, h, b"".join(rows), 4


def _corner(k: int, r: float, color: str, corner: int) -> Image:
    """k x k patch of the panel color outside a rounded corner of radius r (0 = top left,
    1 = top right, 2 = bottom left, 3 = bottom right): rounds whatever is under it."""
    img = Image(k, k)
    x0 = 0 if corner in (0, 2) else -2 * k
    y0 = 0 if corner in (0, 1) else -2 * k
    outside = sd_subtract(sd_round_rect(-2 * k, -2 * k, 3 * k, 3 * k, 0), sd_round_rect(x0, y0, x0 + 3 * k, y0 + 3 * k, r))
    img.fill(outside, color)
    return img


def _hue_rgb(hue: float) -> Tuple[int, int, int]:
    r, g, b = colorsys.hsv_to_rgb(hue % 1.0, 1.0, 1.0)
    return int(round(r * 255)), int(round(g * 255)), int(round(b * 255))


def _hue_bar(w: int, h: int) -> Tuple[int, int, int, int]:
    """Rainbow pill (alpha outside the rounded ends)."""
    shape = sd_round_rect(0, 0, w, h, h / 2.0)
    out = bytearray(w * h * 4)
    cols = [_hue_rgb(x / max(1, w - 1)) for x in range(w)]
    for y in range(h):
        for x in range(w):
            a = coverage(shape(x + 0.5, y + 0.5))
            i = (y * w + x) * 4
            out[i:i + 4] = bytes((*cols[x], int(round(a * 255))))
    return w, h, bytes(out), 4


def work_area(x: int, y: int, fallback: Box) -> Box:
    """Usable area (without the taskbar) of the monitor that holds the point (x, y), so the
    panel opens on the screen the window is on, not always on the main one."""
    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        user32 = ctypes.windll.user32
        user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        user32.MonitorFromPoint.restype = wintypes.HANDLE
        user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
        user32.GetMonitorInfoW.restype = wintypes.BOOL
        mon = user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)     # MONITOR_DEFAULTTONEAREST
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        if mon and user32.GetMonitorInfoW(mon, ctypes.byref(info)):
            r = info.rcWork
            return r.left, r.top, r.right, r.bottom
    except (AttributeError, OSError, ValueError):     # not Windows
        pass
    return fallback


# --------------------------------------------------------------------------- the panel

_current: Optional["ColorPopover"] = None


def open_color_popover(master: tk.Misc, ui: Ui, color: str, on_change: Callable[[str, bool], None],
                       anchor: Box, title: str = "LED color", recents: Optional[List[str]] = None,
                       on_close: Optional[Callable[[str, bool], None]] = None) -> "ColorPopover":
    """Open the picker under `anchor` (closing any other one first)."""
    if _current is not None:
        _current.close(keep=True)
    return ColorPopover(master, ui, color, on_change, anchor, title, recents, on_close)


def current_popover() -> Optional["ColorPopover"]:
    return _current


class ColorPopover:
    WIDTH = 232          # 96-DPI px, inside the padding
    SV_H = 140
    HUE_H = 12
    PAD = 14
    PANEL = theme.SURFACE
    SWATCH_W, FIELD_W, ROW_H = 40, 92, 30

    def __init__(self, master: tk.Misc, ui: Ui, color: str, on_change: Callable[[str, bool], None],
                 anchor: Box, title: str = "LED color", recents: Optional[List[str]] = None,
                 on_close: Optional[Callable[[str, bool], None]] = None) -> None:
        global _current
        _current = self
        self.ui = ui
        px = ui.px
        self.original = normalize_hex(color) or "#FF0000"
        self.color = self.original
        self._on_change = on_change
        self._on_close = on_close
        self.recents = recents if recents is not None else []
        self._emit_job: Optional[str] = None
        self._emit_final = False
        self._closed = False
        self._grab_tries = 0
        r, g, b = (v / 255.0 for v in hex_to_rgb(self.color))
        self.h, self.s, self.v = colorsys.rgb_to_hsv(r, g, b)

        self.master_top = master.winfo_toplevel()
        top = self.top = tk.Toplevel(master)
        top.withdraw()
        top.wm_overrideredirect(True)
        top.configure(bg=theme.BORDER_STRONG)
        body = tk.Frame(top, bg=self.PANEL, padx=px(self.PAD), pady=px(self.PAD - 2))
        body.pack(padx=1, pady=1)
        self.w, self.sv_h = px(self.WIDTH), px(self.SV_H)
        # The shade square sits inside its canvas with half a ring of room all around (lined up
        # with the hue bar), so the ring stays whole in the corners
        self.inset = m = px(16) // 2
        self.sq_w = self.w - 2 * m

        hdr = tk.Frame(body, bg=self.PANEL)
        hdr.pack(fill="x", pady=(0, px(8)))
        make_label(hdr, ui, title, "label", theme.MUTED, self.PANEL).pack(side="left")
        make_label(hdr, ui, "Esc to undo", "tiny", theme.MUTED, self.PANEL).pack(side="right")

        # shade square: hue fill + white (saturation) and black (brightness) overlays
        sv = self.sv = tk.Canvas(body, width=self.w, height=self.sv_h + 2 * m, bg=self.PANEL, highlightthickness=0,
                                 bd=0, cursor="crosshair")
        sv.pack()
        w, h = self.sq_w, self.sv_h
        self._sv_fill = sv.create_rectangle(m, m, m + w, m + h, width=0)
        sv.create_image(m, m, anchor="nw", image=ui.pixels(("cp-white", w, h), lambda: _overlay_white(w, h)))
        sv.create_image(m, m, anchor="nw", image=ui.pixels(("cp-black", w, h), lambda: _overlay_black(w, h)))
        rad = px(8)
        k = rad + 1
        for corner, (cx, cy) in enumerate(((m, m), (m + w - k, m), (m, m + h - k), (m + w - k, m + h - k))):
            sv.create_image(cx, cy, anchor="nw", image=ui.gfx_image(
                ("cp-corner", k, rad, self.PANEL, corner), lambda corner=corner: _corner(k, rad, self.PANEL, corner)))
        ring = px(14)
        self._sv_ring = sv.create_image(0, 0, image=self._ring_image(ring))
        for seq in ("<ButtonPress-1>", "<B1-Motion>"):
            sv.bind(seq, self._sv_drag)
        sv.bind("<ButtonRelease-1>", lambda e: self._emit(final=True))

        # hue bar
        bar_h, thumb = px(self.HUE_H), px(16)
        hue = self.hue = tk.Canvas(body, width=self.w, height=thumb, bg=self.PANEL, highlightthickness=0, bd=0,
                                   cursor="hand2")
        hue.pack(pady=(px(12), 0))
        self._thumb_r = thumb / 2.0
        hb_w = self.w - thumb
        hue.create_image(thumb / 2, thumb / 2, anchor="w",
                         image=ui.pixels(("cp-hue", hb_w, bar_h), lambda: _hue_bar(hb_w, bar_h)))
        self._hue_x0, self._hue_w = thumb / 2, hb_w
        self._hue_thumb = hue.create_image(0, thumb / 2, image=self._ring_image(thumb))
        for seq in ("<ButtonPress-1>", "<B1-Motion>"):
            hue.bind(seq, self._hue_drag)
        hue.bind("<ButtonRelease-1>", lambda e: self._emit(final=True))

        # swatch · hex · Done
        row = tk.Frame(body, bg=self.PANEL)
        row.pack(fill="x", pady=(px(12), 0))
        # Before | after: once the color changed, the left half keeps the one before, and a click
        # on it goes back to it
        self.swatch = tk.Canvas(row, width=px(self.SWATCH_W), height=px(self.ROW_H), bg=self.PANEL,
                                highlightthickness=0, bd=0)
        self.swatch.pack(side="left")
        self._swatch_img = self.swatch.create_image(0, 0, anchor="nw")
        self.swatch.bind("<Button-1>", self._on_swatch)
        self.swatch.bind("<Motion>", lambda e: self.swatch.configure(
            cursor="hand2" if self.changed and e.x < px(self.SWATCH_W) / 2 else ""))
        # The hex code in a rounded field like the app's number fields
        fw, fh = px(self.FIELD_W), px(self.ROW_H)
        self.field = tk.Canvas(row, width=fw, height=fh, bg=self.PANEL, highlightthickness=0, bd=0, cursor="xterm")
        self.field.pack(side="left", padx=(px(10), 0))
        self._field_bg = self.field.create_image(0, 0, anchor="nw")
        self.hex_var = tk.StringVar(value=self.color)
        self.entry = tk.Entry(self.field, textvariable=self.hex_var, width=8, font=ui.font("field"), bd=0,
                              relief="flat", bg=theme.FIELD, fg=theme.TEXT, insertbackground=theme.TEXT,
                              selectbackground=theme.ACCENT, selectforeground=WHITE, highlightthickness=0)
        self.field.create_window(px(9), fh // 2, window=self.entry, anchor="w", width=fw - px(16))
        self.field.bind("<Button-1>", lambda e: self.entry.focus_set())
        self._field_focus = False
        self._paint_field()
        self.entry.bind("<KeyRelease>", self._on_typing)
        self.entry.bind("<FocusIn>", lambda e: self._set_field_focus(True), add="+")
        self.entry.bind("<FocusOut>", lambda e: (self._set_field_focus(False), self._commit_entry()))
        self.done_btn = Button(row, ui, "Done", lambda: self.close(keep=True), variant="primary", width=68,
                               height=30, radius=8, bg=self.PANEL)
        self.done_btn.pack(side="right")

        # recent (or suggested) colors
        picks = list(self.recents) or list(QUICK_COLORS)
        rec = tk.Frame(body, bg=self.PANEL)
        rec.pack(fill="x", pady=(px(12), 0))
        make_label(rec, ui, "Recent" if self.recents else "Suggested", "label", theme.MUTED, self.PANEL).pack(
            anchor="w", pady=(0, px(6)))
        d, gap = px(20), px(8)
        self.dots = tk.Canvas(rec, width=self.w, height=d, bg=self.PANEL, highlightthickness=0, bd=0, cursor="hand2")
        self.dots.pack(anchor="w")
        self._dot_imgs = []
        for i, c in enumerate(picks[:MAX_RECENT]):
            img = ui.gfx_image(("cp-dot", d, c), lambda c=c: self._dot(d, c), volatile=True)
            self._dot_imgs.append(img)
            item = self.dots.create_image(i * (d + gap), 0, anchor="nw", image=img)
            self.dots.tag_bind(item, "<Button-1>", lambda e, c=c: self.set_color(c, final=True))

        top.bind("<Escape>", lambda e: self.close(keep=False))
        top.bind("<Return>", lambda e: self.close(keep=True))
        top.bind("<KP_Enter>", lambda e: self.close(keep=True))
        top.bind("<ButtonPress>", self._maybe_outside, add="+")
        top.bind("<Destroy>", lambda e: self._on_destroyed() if e.widget is top else None, add="+")
        # Close with the window it belongs to (moved or hidden). A bind tag of our own, so the
        # window's own bindings stay untouched when it is removed again.
        self._tag = f"ColorPopover{id(self)}"
        self.master_top.bind_class(self._tag, "<Configure>", self._on_master_moved)
        self.master_top.bind_class(self._tag, "<Unmap>", lambda e: self.close(keep=True))
        self.master_top.bindtags((self._tag,) + self.master_top.bindtags())
        self._master_pos = (self.master_top.winfo_rootx(), self.master_top.winfo_rooty())

        self._refresh(move_entry=True)
        self._place(anchor)
        top.deiconify()
        top.lift()
        self._round_corners()
        self._grab()

    # ---- drawing ------------------------------------------------------------------
    def _ring_image(self, d: int) -> tk.PhotoImage:
        def build() -> Image:
            img = Image(d, d)
            c = d / 2.0
            img.fill(sd_subtract(sd_circle(c, c, c - 0.5), sd_circle(c, c, c - 0.5 - max(2.0, d * 0.16))), WHITE)
            img.fill(sd_subtract(sd_circle(c, c, c - 0.5 - max(2.0, d * 0.16)),
                                 sd_circle(c, c, c - 1.5 - max(2.0, d * 0.16))), (0, 0, 0, 110))
            return img
        return self.ui.gfx_image(("cp-ring", d), build)

    @property
    def changed(self) -> bool:
        return self.color.upper() != self.original.upper()

    def _swatch_image(self, w: int, h: int, before: str, after: str, split: bool) -> Image:
        img = Image(w, h)
        r = self.ui.px(8)
        img.fill(sd_round_rect(0.5, 0.5, w - 0.5, h - 0.5, r), theme.BORDER_STRONG)
        inner = sd_round_rect(1.5, 1.5, w - 1.5, h - 1.5, r - 1)
        img.fill(inner, after)
        if split:
            mid = w / 2.0
            img.fill(lambda x, y: max(inner(x, y), x - mid), before)
        return img

    def _on_swatch(self, e: tk.Event) -> None:
        if self.changed and e.x < self.ui.px(self.SWATCH_W) / 2:
            self.set_color(self.original, final=True)          # back to the color before

    def _set_field_focus(self, focus: bool) -> None:
        self._field_focus = focus
        self._paint_field()

    def _paint_field(self) -> None:
        px = self.ui.px
        border = theme.FOCUS if self._field_focus else theme.BORDER_STRONG
        self._field_photo = self.ui.rrect(px(self.FIELD_W), px(self.ROW_H), px(6), theme.FIELD, self.PANEL, border,
                                          max(1, px(1)))
        self.field.itemconfigure(self._field_bg, image=self._field_photo)

    def _dot(self, d: int, color: str) -> Image:
        img = Image(d, d)
        c = d / 2.0
        img.fill(sd_circle(c, c, c - 0.5), theme.BORDER_STRONG)
        img.fill(sd_circle(c, c, c - 1.5), color)
        return img

    def _refresh(self, move_entry: bool) -> None:
        px = self.ui.px
        self.sv.itemconfigure(self._sv_fill, fill=rgb_to_hex(_hue_rgb(self.h)))
        m = self.inset
        self.sv.coords(self._sv_ring, m + self.s * (self.sq_w - 1), m + (1 - self.v) * (self.sv_h - 1))
        self.hue.coords(self._hue_thumb, self._hue_x0 + self.h * self._hue_w, self._thumb_r)
        sw, sh = px(self.SWATCH_W), px(self.ROW_H)
        split = self.changed
        self._swatch_photo = self.ui.gfx_image(
            ("cp-swatch", sw, sh, self.original, self.color, split),
            lambda: self._swatch_image(sw, sh, self.original, self.color, split), volatile=True)
        self.swatch.itemconfigure(self._swatch_img, image=self._swatch_photo)
        if move_entry:
            self.hex_var.set(self.color)

    def _place(self, anchor: Box) -> None:
        top = self.top
        top.update_idletasks()
        w, h = top.winfo_reqwidth(), top.winfo_reqheight()
        left, top_y, right, bottom = work_area(anchor[0], anchor[3], (0, 0, top.winfo_screenwidth(),
                                                                      top.winfo_screenheight()))
        gap = self.ui.px(8)
        x = anchor[0]
        y = anchor[3] + gap
        if y + h > bottom - gap:                   # no room below: open above
            y = max(top_y + gap, anchor[1] - gap - h)
        x = max(left + gap, min(x, right - w - gap))
        top.geometry(f"+{int(x)}+{int(y)}")

    def _round_corners(self) -> None:
        """Windows 11 rounds and outlines the panel itself (no effect on older versions)."""
        try:
            import ctypes
            from ctypes import wintypes
            user32, dwm = ctypes.windll.user32, ctypes.windll.dwmapi
            user32.GetParent.argtypes = [wintypes.HWND]
            user32.GetParent.restype = wintypes.HWND
            hwnd = user32.GetParent(self.top.winfo_id()) or self.top.winfo_id()
            for attr, value in ((33, 3),):            # DWMWA_WINDOW_CORNER_PREFERENCE: round small
                v = wintypes.DWORD(value)
                dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), attr, ctypes.byref(v), ctypes.sizeof(v))
        except Exception:
            pass

    def _grab(self) -> None:
        """A local grab sends every click in the app here, so a click outside can close the panel."""
        if self._closed:
            return
        try:
            self.top.grab_set()
            self.entry.focus_set()
            self.entry.select_range(0, "end")
            self.top.focus_force()
            self.entry.focus_set()
        except tk.TclError:                         # not viewable yet
            self._grab_tries += 1
            if self._grab_tries < 20:
                self.top.after(25, self._grab)

    # ---- color state ----------------------------------------------------------------
    def _from_hsv(self) -> str:
        r, g, b = colorsys.hsv_to_rgb(self.h, self.s, self.v)
        return rgb_to_hex((int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))).upper()

    def set_color(self, color: str, final: bool = False) -> None:
        c = normalize_hex(color)
        if c is None:
            return
        r, g, b = (v / 255.0 for v in hex_to_rgb(c))
        h, s, v = colorsys.rgb_to_hsv(r, g, b)
        if v > 0:
            if s > 0:
                self.h = h                         # greys keep the hue they had
            self.s = s
        self.v = v
        self.color = c
        self._refresh(move_entry=True)
        self._emit(final)

    def _sv_drag(self, e: tk.Event) -> None:
        m = self.inset
        self.s = max(0.0, min(1.0, (e.x - m) / max(1, self.sq_w - 1)))
        self.v = 1.0 - max(0.0, min(1.0, (e.y - m) / max(1, self.sv_h - 1)))
        self.color = self._from_hsv()
        self._refresh(move_entry=True)
        self._emit(final=False)

    def _hue_drag(self, e: tk.Event) -> None:
        self.h = max(0.0, min(0.9999, (e.x - self._hue_x0) / max(1, self._hue_w)))
        self.color = self._from_hsv()
        self._refresh(move_entry=True)
        self._emit(final=False)

    def _on_typing(self, e: tk.Event) -> None:
        if e.keysym in ("Return", "KP_Enter", "Escape"):
            return
        c = normalize_hex(self.hex_var.get())
        if c is not None and len(self.hex_var.get().strip().lstrip("#")) == 6 and c != self.color:
            self._set_from_entry(c, final=False)

    def _commit_entry(self) -> None:
        if self._closed:
            return
        c = normalize_hex(self.hex_var.get())
        if c is None:
            self.hex_var.set(self.color)            # not a color: put the current one back
        elif c != self.color:
            self._set_from_entry(c, final=True)

    def _set_from_entry(self, c: str, final: bool) -> None:
        r, g, b = (v / 255.0 for v in hex_to_rgb(c))
        h, s, v = colorsys.rgb_to_hsv(r, g, b)
        if v > 0 and s > 0:
            self.h = h
        if v > 0:
            self.s = s
        self.v = v
        self.color = c
        self._refresh(move_entry=False)
        self._emit(final)

    def _emit(self, final: bool) -> None:
        """Report the color; drag events are merged so at most one change runs per idle moment."""
        self._emit_final = self._emit_final or final
        if self._emit_job is None and not self._closed:
            self._emit_job = self.top.after_idle(self._flush)

    def _flush(self) -> None:
        self._emit_job = None
        final, self._emit_final = self._emit_final, False
        self._on_change(self.color, final)

    # ---- closing ---------------------------------------------------------------------
    def _maybe_outside(self, e: tk.Event) -> None:
        x0, y0 = self.top.winfo_rootx(), self.top.winfo_rooty()
        x1, y1 = x0 + self.top.winfo_width(), y0 + self.top.winfo_height()
        if not (x0 <= e.x_root < x1 and y0 <= e.y_root < y1):
            self.close(keep=True)

    def _on_master_moved(self, _e: tk.Event) -> None:
        if (self.master_top.winfo_rootx(), self.master_top.winfo_rooty()) != self._master_pos:
            self.close(keep=True)

    def _on_destroyed(self) -> None:
        """Destroyed with its window (app closing): drop pending work, report nothing."""
        global _current
        if self._closed:
            return
        self._closed = True
        if _current is self:
            _current = None
        cancel_after(self.top, self._emit_job)
        self._emit_job = None

    def close(self, keep: bool = True) -> None:
        global _current
        if self._closed:
            return
        if keep:
            self._commit_entry()
        self._closed = True
        if _current is self:
            _current = None
        cancel_after(self.top, self._emit_job)
        self._emit_job = None
        if not keep and self.color != self.original:
            self.color = self.original
            self._on_change(self.original, True)
        elif self._emit_final or self.color != self.original:
            self._on_change(self.color, True)      # last change, as final
        if keep and self.color != self.original:
            add_recent(self.recents, self.color)
        try:
            self.master_top.bindtags(tuple(t for t in self.master_top.bindtags() if t != self._tag))
            for seq in ("<Configure>", "<Unmap>"):
                self.master_top.unbind_class(self._tag, seq)
        except tk.TclError:
            pass
        try:
            self.top.grab_release()
            self.top.destroy()
        except tk.TclError:
            pass
        if self._on_close is not None:
            self._on_close(self.color, keep)
