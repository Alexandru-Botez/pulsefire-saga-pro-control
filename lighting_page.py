"""
"Lighting" page of the settings window: on/off, brightness and presets on the left; the effect
editor and an animated preview of the mouse's scroll-wheel LED on the right.

The page edits the LightingConfig in place and reports every change to its controller
(the app), which saves the config and talks to the mouse.
"""

from __future__ import annotations

import time
import tkinter as tk
import uuid
from tkinter import messagebox
from typing import Callable, List, Optional, Sequence, Tuple

import theme
from gfx import Image, hex_to_rgb, rgb_to_hex, sd_circle, sd_subtract
from lighting import (
    EFFECTS,
    MAX_STOPS,
    MIN_STOPS,
    QUICK_COLORS,
    SPEED_MAX,
    SPEED_MIN,
    LightingConfig,
    Preset,
    color_at,
    gradient_at,
    loop_seconds,
)
import icons
from color_picker import open_color_popover, rainbow_plus
from widgets import Button, Card, Slider, Toggle, Tooltip, Ui, WHITE, make_label

RGB = Tuple[int, int, int]

# Scroll-wheel LED area in assets/header_mouse_<h>.png, as fractions of the picture
WHEEL_BOX = (0.16, 0.39, 0.36, 0.66)
PREVIEW_IMAGE_HEIGHT = 91
FRAME_MS = 40


def _hexc(c: RGB) -> str:
    return "#%02x%02x%02x" % (max(0, min(255, c[0])), max(0, min(255, c[1])), max(0, min(255, c[2])))


def strip_photo(master: tk.Misc, colors: Sequence[RGB], w: int, h: int) -> tk.PhotoImage:
    """w x h image whose columns sample `colors` left to right."""
    img = tk.PhotoImage(master=master, width=max(1, w), height=max(1, h))
    n = len(colors)
    row = "{" + " ".join(_hexc(colors[min(n - 1, x * n // max(1, w))]) for x in range(w)) + "}"
    img.put(" ".join([row] * h))
    return img


def swatch_image(ui: Ui, d: int, color: str, ring: Optional[str], bg_ring_gap: bool = True) -> tk.PhotoImage:
    """Color disc with an optional outer ring (transparent gap between them). Any color can come
    in here, so it is cached as volatile: the caller keeps the image while it shows it."""
    rw = max(1.5, 2 * ui.scale)
    gap = max(2.0, 2 * ui.scale) if ring else 0.0

    def build() -> Image:
        img = Image(d, d)
        c = d / 2.0
        if ring:
            img.fill(sd_subtract(sd_circle(c, c, c), sd_circle(c, c, c - rw)), ring)
        img.fill(sd_circle(c, c, c - (rw + gap if ring else 0.5)), color)
        return img

    return ui.gfx_image(("swatch", d, color, ring), build, volatile=True)


# --------------------------------------------------------------------------- effect tiles

class EffectTiles(tk.Canvas):
    COLS, TILE_H, GAP = 4, 38, 6

    def __init__(self, parent: tk.Misc, ui: Ui, width: int, on_select: Callable[[str], None]) -> None:
        self.ui = ui
        px = ui.px
        rows = (len(EFFECTS) + self.COLS - 1) // self.COLS
        self._tw = (width - (self.COLS - 1) * self.GAP) / self.COLS
        self._th = self.TILE_H
        super().__init__(parent, width=px(width), height=px(rows * self._th + (rows - 1) * self.GAP),
                         bg=theme.SURFACE, highlightthickness=0, bd=0, cursor="hand2")
        self._on_select = on_select
        self._selected = EFFECTS[0].key
        self._hover: Optional[str] = None
        self._tiles = {}
        self._strips: dict = {}
        for i, eff in enumerate(EFFECTS):
            r, c = divmod(i, self.COLS)
            x, y = px(c * (self._tw + self.GAP)), px(r * (self._th + self.GAP))
            bg = self.create_image(x, y, anchor="nw")
            txt = self.create_text(x + px(self._tw) / 2, y + px(15), text=eff.name, font=ui.font("small"),
                                   fill=theme.TEXT_3)
            strip = self.create_image(x + px(12), y + px(self._th - 10), anchor="nw")
            self._tiles[eff.key] = (bg, txt, strip, x, y)
            for item in (bg, txt, strip):
                self.tag_bind(item, "<Button-1>", lambda e, k=eff.key: self._on_select(k))
                self.tag_bind(item, "<Enter>", lambda e, k=eff.key: self._set_hover(k))
                self.tag_bind(item, "<Leave>", lambda e: self._set_hover(None))
        self._paint()

    def _set_hover(self, key: Optional[str]) -> None:
        self._hover = key
        self._paint()

    def set_selected(self, key: str) -> None:
        self._selected = key
        self._paint()

    def set_preview(self, preset: Preset) -> None:
        """Small strip under each name: one loop of that effect with the preset's colors."""
        ui = self.ui
        w, h = ui.px(self._tw - 24), max(2, ui.px(3))
        for eff in EFFECTS:
            p = preset.copy(effect=eff.key)
            cols = [color_at(p, i / 48) for i in range(48)] if eff.animated else [color_at(p, 0)]
            self._strips[eff.key] = strip_photo(self, cols, w, h)
            self.itemconfigure(self._tiles[eff.key][2], image=self._strips[eff.key])

    def _paint(self) -> None:
        ui = self.ui
        w, h = ui.px(self._tw), ui.px(self._th)
        for key, (bg, txt, _strip, _x, _y) in self._tiles.items():
            sel, hov = key == self._selected, key == self._hover
            fill = theme.SURFACE_HOVER if (hov and not sel) else theme.SURFACE_2
            border = theme.ACCENT if sel else (theme.BORDER_STRONG if hov else None)
            bw = max(1, ui.px(1.5 if sel else 1)) if border else 0
            self.itemconfigure(bg, image=ui.rrect(w, h, ui.px(8), fill, theme.SURFACE, border, bw))
            self.itemconfigure(txt, fill=theme.TEXT if sel else (theme.TEXT_2 if hov else theme.TEXT_3))


# --------------------------------------------------------------------------- color editor

class ColorEditor(tk.Canvas):
    """Colors of the effect: one or two color wells plus quick colors and an "any color" button,
    a gradient with draggable stops, or a note for effects with built-in colors. The wells, the
    rainbow button and a click on a gradient stop open the color picker panel."""

    HEIGHT = 52
    ROW_Y = 17           # center of the swatch row
    WELL_H = 30

    def __init__(self, parent: tk.Misc, ui: Ui, width: int, on_change: Callable[[], None],
                 recents: Optional[List[str]] = None, on_recents: Optional[Callable[[], None]] = None) -> None:
        self.ui = ui
        self._width = ui.px(width)
        self._height = ui.px(self.HEIGHT)
        super().__init__(parent, width=self._width, height=self._height, bg=theme.SURFACE, highlightthickness=0, bd=0)
        self._on_change = on_change
        self._recents = recents if recents is not None else []
        self._on_recents = on_recents
        self.preset: Optional[Preset] = None
        self._sel = 0             # selected swatch / stop
        self._drag: Optional[dict] = None
        self._hover: Optional[str] = None
        self._picking: Optional[str] = None      # hit tag of what the open picker edits
        self._imgs: List[tk.PhotoImage] = []
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Button-3>", self._right_click)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda e: self._set_hover(None))

    # ---- geometry ---------------------------------------------------------------
    def _bar(self) -> Tuple[int, int, int, int]:
        px = self.ui.px
        return px(10), px(8), self._width - px(10), px(26)

    def _stop_x(self, pos: float) -> float:
        x0, _, x1, _ = self._bar()
        return x0 + (x1 - x0) * pos

    def _swatch_layout(self) -> List[Tuple[str, int, int, int]]:
        """(kind, index, x, width) for the swatch modes: 'well' (color well, opens the picker),
        'quick' (quick color) and 'custom' (rainbow "+", opens the picker)."""
        px = self.ui.px
        out, x = [], 0
        two = self.preset is not None and self.preset.spec.colors == "two"
        for i in range(2 if two else 1):
            w = px(60 if two else 118)
            out.append(("well", i, x, w))
            x += w + px(6)
        x += px(8)
        gap = px(6 if two else 7)      # two wider wells: the quick colors sit a little closer
        for i in range(len(QUICK_COLORS)):
            out.append(("quick", i, x, px(20)))
            x += px(20) + gap
        out.append(("custom", 0, x, px(22)))
        return out

    # ---- drawing ----------------------------------------------------------------
    def set_preset(self, preset: Preset) -> None:
        if self.preset is None or preset.id != self.preset.id or preset.spec.colors != self.preset.spec.colors:
            self._sel = 0
        self.preset = preset
        self._sel = min(self._sel, len(preset.stops) - 1)
        self.redraw()

    def _target_index(self) -> int:
        """Which color the quick colors and the picker change in the swatch modes."""
        return self._sel if self.preset is not None and self.preset.spec.colors == "two" else 0

    def redraw(self) -> None:
        self.delete("all")
        self._imgs.clear()
        p = self.preset
        if p is None:
            return
        mode = p.spec.colors
        ui, px = self.ui, self.ui.px
        if mode in ("one", "two"):
            cy = px(self.ROW_Y)
            colors = p.colors
            target = colors[self._target_index()]
            for kind, i, x, w in self._swatch_layout():
                tag = f"{kind}:{i}"
                if kind == "well":
                    self._draw_well(x, cy, w, colors[i], selected=(mode == "two" and i == self._sel),
                                    hover=self._hover == tag or self._picking == tag, show_hex=(mode == "one"),
                                    tag=tag, number=(i + 1) if mode == "two" else None)
                elif kind == "quick":
                    color = QUICK_COLORS[i]
                    ring = theme.TEXT_2 if color.upper() == target.upper() else None
                    img = swatch_image(ui, w, color, ring)
                    self._imgs.append(img)
                    self.create_image(x, cy, image=img, anchor="w", tags=(tag, "hit"))
                else:
                    d = w + (px(2) if self._hover == tag else 0)
                    img = ui.gfx_image(("rainbow-plus", d), lambda d=d: rainbow_plus(d, theme.SURFACE_2))
                    self._imgs.append(img)
                    self.create_image(x + w / 2, cy, image=img, tags=(tag, "hit"))
            hint = ("Pick a quick color, or open the picker for any shade" if mode == "one"
                    else "Select 1 or 2, then pick a color")
            self.create_text(0, self._height - px(4), text=hint, anchor="sw", font=ui.font("tiny"), fill=theme.MUTED)
        elif mode == "gradient":
            x0, y0, x1, y1 = self._bar()
            n = max(1, x1 - x0)
            cols = [gradient_at(p.stops, i / n, wrap=False) for i in range(n)]
            strip = strip_photo(self, cols, n, y1 - y0)
            self._imgs.append(strip)
            self.create_image(x0, y0, image=strip, anchor="nw", tags=("bar",))
            self.create_rectangle(x0, y0, x1 - 1, y1 - 1, outline=theme.BORDER_STRONG, width=1, tags=("bar",))
            d = px(18)
            for i, (pos, color) in enumerate(p.stops):
                ring = theme.ACCENT if i == self._sel else WHITE
                img = swatch_image(ui, d + (px(2) if self._hover == f"stop:{i}" else 0), color, ring)
                self._imgs.append(img)
                self.create_image(self._stop_x(pos), (y0 + y1) / 2, image=img, tags=(f"stop:{i}", "hit"))
            self.create_text(0, self._height - px(2), anchor="sw", font=ui.font("tiny"), fill=theme.MUTED,
                             text="Click the bar to add · click a color to edit · drag to move · right-click to remove")
        else:
            n = self._width
            cols = [color_at(p, i / n) for i in range(0, n, 2)]
            strip = strip_photo(self, cols, n, px(14))
            self._imgs.append(strip)
            self.create_image(0, px(8), image=strip, anchor="nw")
            self.create_text(0, self._height - px(4), anchor="sw", font=ui.font("tiny"), fill=theme.MUTED,
                             text="This effect uses its own colors.")

    def _draw_well(self, x: int, cy: int, w: int, color: str, selected: bool, hover: bool, show_hex: bool,
                   tag: str, number: Optional[int]) -> None:
        """Color well: a button-like box with the color, its hex code and a pencil."""
        ui, px = self.ui, self.ui.px
        h = px(self.WELL_H)
        fill = theme.SURFACE_HOVER if hover else theme.SURFACE_2
        border = theme.ACCENT if selected else (theme.TEXT_3 if hover else theme.BORDER_STRONG)
        img = ui.rrect(w, h, px(8), fill, theme.SURFACE, border, max(1, px(1.5 if selected else 1)))
        self._imgs.append(img)
        tags = (tag, "hit")
        self.create_image(x, cy, image=img, anchor="w", tags=tags)
        chip = px(18 if number is None else 16)
        chip_img = ui.rrect(chip, chip, px(5), color, fill, theme.BORDER_STRONG, max(1, px(1)), volatile=True)
        self._imgs.append(chip_img)
        self.create_image(x + px(6), cy, image=chip_img, anchor="w", tags=tags)
        if show_hex:
            self.create_text(x + px(6) + chip + px(8), cy, text=color.upper(), anchor="w", font=ui.font("small"),
                             fill=theme.TEXT_2, tags=tags)
        elif number is not None:
            self.create_text(x + px(6) + chip + px(6), cy, text=str(number), anchor="w", font=ui.font("small"),
                             fill=theme.TEXT_3, tags=tags)
        self.create_text(x + w - px(12), cy, text=ui.icon("edit"), font=ui.font("icon_small"),
                         fill=theme.TEXT if hover else theme.TEXT_3, tags=tags)

    # ---- interaction ------------------------------------------------------------
    def _hit(self, e: tk.Event) -> Optional[Tuple[str, int]]:
        for item in reversed(self.find_overlapping(e.x - 1, e.y - 1, e.x + 1, e.y + 1)):
            for tag in self.gettags(item):
                if ":" in tag:
                    kind, idx = tag.split(":")
                    return kind, int(idx)
        return None

    def _set_hover(self, tag: Optional[str]) -> None:
        if tag != self._hover:
            self._hover = tag
            self.configure(cursor="hand2" if tag else "")
            self.redraw()

    def _on_motion(self, e: tk.Event) -> None:
        if self._drag is None:
            hit = self._hit(e)
            self._set_hover(f"{hit[0]}:{hit[1]}" if hit else None)

    def _set_color(self, index: int, color: str) -> None:
        p = self.preset
        stops = list(p.stops)
        stops_sorted = sorted(range(len(stops)), key=lambda i: stops[i][0])
        real = stops_sorted[index] if p.spec.colors in ("one", "two") else index
        stops[real] = (stops[real][0], color)
        self._commit(p.copy(stops=stops))

    def _commit(self, preset: Preset) -> None:
        self.preset = preset
        self.redraw()
        self._on_change()

    def _item_box(self, tag: str) -> Tuple[int, int, int, int]:
        """Screen box of a well / swatch / stop: the picker opens below it."""
        box = self.bbox(tag) or (0, 0, self._width, self._height)
        rx, ry = self.winfo_rootx(), self.winfo_rooty()
        return rx + box[0], ry + box[1], rx + box[2], ry + box[3]

    def _pick(self, index: int, tag: str) -> None:
        """Open the color picker for color `index` (swatch modes) or stop `index` (gradient)."""
        p = self.preset
        current = p.colors[index] if p.spec.colors in ("one", "two") else p.stops[index][1]
        preset_id = p.id

        def on_change(color: str, _final: bool) -> None:
            if self.preset is not None and self.preset.id == preset_id:
                self._set_color(index, color)

        def on_close(_color: str, _keep: bool) -> None:
            self._picking = None
            try:
                self.redraw()
            except tk.TclError:
                return                      # closed together with the window
            if self._on_recents is not None:
                self._on_recents()

        self._picking = tag
        self.redraw()
        mode = p.spec.colors
        title = "GRADIENT COLOR" if mode == "gradient" else (f"COLOR {index + 1}" if mode == "two" else "LED COLOR")
        open_color_popover(self, self.ui, current, on_change, self._item_box(tag), title=title,
                           recents=self._recents, on_close=on_close)

    def _press(self, e: tk.Event) -> None:
        p = self.preset
        if p is None:
            return
        hit = self._hit(e)
        mode = p.spec.colors
        if mode in ("one", "two"):
            if not hit:
                return
            kind, i = hit
            if kind == "well":
                if mode == "two" and i != self._sel:
                    self._sel = i
                    self.redraw()
                else:
                    self._pick(i, f"well:{i}")
            elif kind == "quick":
                self._set_color(self._target_index(), QUICK_COLORS[i])
            elif kind == "custom":
                t = self._target_index()
                self._pick(t, f"well:{t}")
        elif mode == "gradient":
            if hit and hit[0] == "stop":
                self._sel = hit[1]
                self._drag = {"index": hit[1], "x": e.x, "moved": False}
                self.redraw()
            else:
                x0, y0, x1, y1 = self._bar()
                if x0 <= e.x <= x1 and y0 - 6 <= e.y <= y1 + 6 and len(p.stops) < MAX_STOPS:
                    pos = (e.x - x0) / max(1, x1 - x0)
                    color = rgb_to_hex(gradient_at(p.stops, pos, wrap=False))
                    stops = list(p.stops) + [(round(pos, 3), color)]
                    self._sel = len(stops) - 1
                    self._commit(p.copy(stops=stops))

    def _motion(self, e: tk.Event) -> None:
        d = self._drag
        if not d or self.preset is None:
            return
        if abs(e.x - d["x"]) > 2:
            d["moved"] = True
        if d["moved"]:
            x0, _, x1, _ = self._bar()
            pos = round(max(0.0, min(1.0, (e.x - x0) / max(1, x1 - x0))), 3)
            stops = list(self.preset.stops)
            stops[d["index"]] = (pos, stops[d["index"]][1])
            self.preset = self.preset.copy(stops=stops)
            self.redraw()
            self._on_change()

    def _release(self, _e: tk.Event) -> None:
        d, self._drag = self._drag, None
        if d and not d["moved"]:
            self._pick(d["index"], f"stop:{d['index']}")

    def _right_click(self, e: tk.Event) -> None:
        p = self.preset
        hit = self._hit(e)
        if p and p.spec.colors == "gradient" and hit and hit[0] == "stop" and len(p.stops) > MIN_STOPS:
            stops = [s for i, s in enumerate(p.stops) if i != hit[1]]
            self._sel = 0
            self._commit(p.copy(stops=stops))


# --------------------------------------------------------------------------- preset list

class PresetList(tk.Canvas):
    ROW_H = 30

    def __init__(self, parent: tk.Misc, ui: Ui, width: int, page: "LightingPage") -> None:
        self.ui = ui
        self._width = ui.px(width)
        super().__init__(parent, width=self._width, height=ui.px(self.ROW_H * 5), bg=theme.SURFACE,
                         highlightthickness=0, bd=0)
        self.page = page
        self._hover: Optional[int] = None
        self._imgs: List[tk.PhotoImage] = []
        self._entry: Optional[tk.Entry] = None
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda e: self._set_hover(None))
        self.bind("<Button-1>", self._on_click)
        self.bind("<Double-Button-1>", self._on_double)
        self.bind("<MouseWheel>", self._on_wheel)
        self.bind("<Configure>", lambda e: self.redraw())

    def _row_at(self, y: float) -> Optional[int]:
        i = int(self.canvasy(y) // self.ui.px(self.ROW_H))
        return i if 0 <= i < len(self.page.cfg.presets) else None

    def _set_hover(self, i: Optional[int]) -> None:
        if i != self._hover:
            self._hover = i
            self.redraw()

    def _on_motion(self, e: tk.Event) -> None:
        self._set_hover(self._row_at(e.y))

    def _icon_hit(self, e: tk.Event) -> Optional[str]:
        for item in self.find_overlapping(e.x - 2, self.canvasy(e.y) - 2, e.x + 2, self.canvasy(e.y) + 2):
            for tag in self.gettags(item):
                if tag in ("rename", "delete"):
                    return tag
        return None

    def _on_click(self, e: tk.Event) -> None:
        i = self._row_at(e.y)
        if i is None:
            return
        icon = self._icon_hit(e)
        preset = self.page.cfg.presets[i]
        if icon == "rename":
            self.start_rename(i)
        elif icon == "delete":
            self.page.delete_preset(preset.id)
        else:
            self.page.select_preset(preset.id)

    def _on_double(self, e: tk.Event) -> None:
        i = self._row_at(e.y)
        if i is not None and not self._icon_hit(e):
            self.start_rename(i)

    def _on_wheel(self, e: tk.Event) -> str:
        if self.ui.px(self.ROW_H) * len(self.page.cfg.presets) > self.winfo_height():
            self.yview_scroll(-1 if e.delta > 0 else 1, "units")
        return "break"

    def ensure_visible(self, i: int) -> None:
        rh = self.ui.px(self.ROW_H)
        total = rh * len(self.page.cfg.presets)
        h = max(1, self.winfo_height())
        if total <= h:
            self.yview_moveto(0)
            return
        top = self.canvasy(0)
        if i * rh < top:
            self.yview_moveto(i * rh / total)
        elif (i + 1) * rh > top + h:
            self.yview_moveto(((i + 1) * rh - h) / total)

    def redraw(self) -> None:
        if self._entry is not None:
            return
        ui, px = self.ui, self.ui.px
        self.delete("all")
        self._imgs.clear()
        rh = px(self.ROW_H)
        presets = self.page.cfg.presets
        self.configure(scrollregion=(0, 0, self._width, max(rh * len(presets), 1)), yscrollincrement=rh)
        active = self.page.cfg.active_id
        for i, p in enumerate(presets):
            y = i * rh
            is_active, hov = p.id == active, i == self._hover
            if is_active or hov:
                img = ui.rrect(self._width, rh - px(2), px(8), theme.SURFACE_2 if is_active else theme.SURFACE_HOVER,
                               theme.SURFACE, theme.ACCENT if is_active else None,
                               max(1, px(1)) if is_active else 0)
                self._imgs.append(img)
                self.create_image(0, y + px(1), image=img, anchor="nw")
            cols = [color_at(p, k / 24) for k in range(24)] if p.spec.animated else [color_at(p, 0)]
            sw = strip_photo(self, cols, px(22), px(12))
            self._imgs.append(sw)
            self.create_image(px(10), y + rh / 2, image=sw, anchor="w")
            self.create_rectangle(px(10), y + rh / 2 - px(6), px(10) + px(22) - 1, y + rh / 2 + px(6) - 1,
                                  outline=theme.BORDER_STRONG)
            self.create_text(px(42), y + rh / 2, text=p.name, anchor="w", font=ui.font("body"),
                             fill=theme.TEXT if is_active else theme.TEXT_2)
            if is_active or hov:
                for tag, icon, dx in (("delete", "delete", 14), ("rename", "edit", 38)):
                    self.create_text(self._width - px(dx), y + rh / 2, text=ui.icon(icon), font=ui.font("icon_small"),
                                     fill=theme.TEXT_3, tags=(tag,), activefill=WHITE)

    def start_rename(self, i: int) -> None:
        if self._entry is not None:
            return
        ui, px = self.ui, self.ui.px
        preset = self.page.cfg.presets[i]
        self.ensure_visible(i)
        var = tk.StringVar(value=preset.name)
        entry = tk.Entry(self, textvariable=var, font=ui.font("body"), bd=0, relief="flat",
                         bg=theme.FIELD, fg=theme.TEXT, insertbackground=theme.TEXT,
                         selectbackground=theme.ACCENT, selectforeground=WHITE,
                         highlightthickness=max(1, px(1)), highlightcolor=theme.ACCENT,
                         highlightbackground=theme.BORDER_STRONG)
        rh = px(self.ROW_H)
        win = self.create_window(px(38), i * rh + rh / 2, window=entry, anchor="w",
                                 width=self._width - px(46), height=rh - px(6))
        self._entry = entry
        done = {"v": False}

        def finish(save: bool) -> None:
            if done["v"]:
                return
            done["v"] = True
            name = var.get().strip()
            self._entry = None
            self.delete(win)
            entry.destroy()
            if save and name:
                self.page.rename_preset(preset.id, name)
            else:
                self.redraw()

        entry.bind("<Return>", lambda e: finish(True))
        entry.bind("<KP_Enter>", lambda e: finish(True))
        entry.bind("<Escape>", lambda e: finish(False))
        entry.bind("<FocusOut>", lambda e: finish(True))
        entry.focus_set()
        entry.select_range(0, "end")


# --------------------------------------------------------------------------- LED preview

class LedPreview(tk.Canvas):
    """Mouse picture whose scroll wheel glows in the current color, plus a loop timeline."""

    def __init__(self, parent: tk.Misc, ui: Ui, width: int, height: int, mouse_photo: Optional[tk.PhotoImage]) -> None:
        self.ui = ui
        px = ui.px
        self._width, self._height = px(width), px(height)
        super().__init__(parent, width=self._width, height=self._height, bg=theme.SURFACE, highlightthickness=0, bd=0)
        self._panel = self.create_image(0, 0, anchor="nw")
        self.set_height(self._height)
        self._photo = mouse_photo
        self._wheel = None
        self._last: Optional[RGB] = None
        cx = self._width / 2
        img_top = px(18)
        if mouse_photo is not None:
            iw, ih = mouse_photo.width(), mouse_photo.height()
            ix = int(cx - iw / 2)
            self.create_image(ix, img_top, image=mouse_photo, anchor="nw")
            self._prepare_wheel(mouse_photo, ix, img_top)
            below = img_top + ih + px(16)
        else:
            self._orb = self.create_oval(cx - px(22), px(30), cx + px(22), px(74), fill="#000000",
                                         outline=theme.BORDER_STRONG)
            below = px(96)
        self._strip_w = self._width - px(36)
        self._strip_x = px(18)
        self._strip_y = below
        self._strip_item = self.create_image(self._strip_x, self._strip_y, anchor="nw")
        self.create_rectangle(self._strip_x, self._strip_y, self._strip_x + self._strip_w - 1,
                              self._strip_y + px(8) - 1, outline=theme.BORDER_STRONG)
        self._head = self.create_line(self._strip_x, self._strip_y - px(3), self._strip_x, self._strip_y + px(11),
                                      fill=WHITE, width=max(1, px(2)))
        self._strip_img: Optional[tk.PhotoImage] = None
        self._caption = self.create_text(cx, self._strip_y + px(20), text="Live preview", font=ui.font("small"),
                                         fill=theme.TEXT_2, anchor="n")
        self._sub = self.create_text(cx, self._strip_y + px(40), text="", font=ui.font("tiny"), fill=theme.MUTED,
                                     width=self._width - px(20), justify="center", anchor="n")

    def _prepare_wheel(self, photo: tk.PhotoImage, ox: int, oy: int) -> None:
        """Split the wheel area into an unlit base color and an LED weight per pixel."""
        iw, ih = photo.width(), photo.height()
        x0, y0 = int(WHEEL_BOX[0] * iw), int(WHEEL_BOX[1] * ih)
        x1, y1 = int(WHEEL_BOX[2] * iw) + 1, int(WHEEL_BOX[3] * ih) + 1
        bg = hex_to_rgb(theme.BG)
        base, weight, peak = [], [], 1
        try:
            for y in range(y0, y1):
                for x in range(x0, x1):
                    if photo.transparency_get(x, y):
                        base.append(bg)
                        weight.append(0)
                        continue
                    r, g, b = photo.get(x, y)
                    excess = max(0, r - max(g, b) - 12)
                    base.append((r - excess, g, b))
                    weight.append(excess)
                    peak = max(peak, excess)
        except tk.TclError:
            return
        w, h = x1 - x0, y1 - y0
        img = tk.PhotoImage(master=self, width=w, height=h)
        item = self.create_image(ox + x0, oy + y0, image=img, anchor="nw")
        self._wheel = (img, item, w, h, base, [min(1.0, v / peak * 1.15) for v in weight])

    def set_height(self, h: int) -> None:
        self._height = h
        self.configure(height=h)
        px = self.ui.px
        self.itemconfigure(self._panel, image=self.ui.rrect(self._width, h, px(10), theme.BG, theme.SURFACE,
                                                            theme.BORDER, max(1, px(1))))

    def set_caption(self, text: str, sub: str) -> None:
        self.itemconfigure(self._caption, text=text)
        self.itemconfigure(self._sub, text=sub)

    def set_loop(self, colors: Sequence[RGB]) -> None:
        self._strip_img = strip_photo(self, colors, self._strip_w, self.ui.px(8))
        self.itemconfigure(self._strip_item, image=self._strip_img)

    def show(self, color: RGB, phase: Optional[float]) -> None:
        if phase is None:
            self.coords(self._head, -10, 0, -10, 0)
        else:
            x = self._strip_x + phase * (self._strip_w - 1)
            self.coords(self._head, x, self._strip_y - self.ui.px(3), x, self._strip_y + self.ui.px(11))
        if color == self._last:
            return
        self._last = color
        if self._wheel is None:
            if hasattr(self, "_orb"):
                self.itemconfigure(self._orb, fill=_hexc(color))
            return
        img, _item, w, h, base, weight = self._wheel
        cr, cg, cb = color
        rows = []
        k = 0
        for _y in range(h):
            row = []
            for _x in range(w):
                br, bg_, bb = base[k]
                wt = weight[k]
                row.append(_hexc((int(br + cr * wt), int(bg_ + cg * wt), int(bb + cb * wt))))
                k += 1
            rows.append("{" + " ".join(row) + "}")
        img.put(" ".join(rows))


# --------------------------------------------------------------------------- the page

class LightingPage:
    def __init__(self, parent: tk.Misc, ui: Ui, controller, cfg: LightingConfig, mouse_photo: Optional[tk.PhotoImage],
                 left_width: int, right_width: int, column_gap: int, card_pad_x: int, actions_live_width: int,
                 section_gap: int) -> None:
        self.ui = ui
        self.ctl = controller
        self.cfg = cfg
        px = ui.px
        self._left_w, self._right_w = left_width, right_width
        self._pad_x = card_pad_x
        self.frame = tk.Frame(parent, bg=theme.BG)
        self.frame.grid_rowconfigure(0, weight=1)
        # Stop the animation with the window, or its next frame would run on destroyed widgets.
        self.frame.bind("<Destroy>", lambda e: self.hide() if e.widget is self.frame else None, add="+")
        self.enabled_var = tk.BooleanVar(value=cfg.enabled)
        self.preview_var = tk.BooleanVar(value=cfg.preview_on_mouse)
        self._t0 = time.monotonic()
        self._anim: Optional[str] = None
        self._visible = False
        self._brightness_dragging = False
        self._smooth_toggle: Optional[Toggle] = None

        # ---- left card: lights, brightness, presets
        self.left_card = Card(self.frame, ui, left_width, padx=card_pad_x, pady=16)
        self.left_card.grid(row=0, column=0, sticky="n")
        inner_l = left_width - 2 * card_pad_x
        self.left_box = tk.Frame(self.left_card.body, bg=theme.SURFACE, width=px(inner_l), height=px(270))
        self.left_box.pack_propagate(False)
        self.left_box.pack()
        hdr = tk.Frame(self.left_box, bg=theme.SURFACE)
        hdr.pack(fill="x")
        make_label(hdr, ui, "LIGHTS", "label", theme.MUTED, theme.SURFACE).pack(side="left")
        Toggle(hdr, ui, self.enabled_var, self._on_enabled, bg=theme.SURFACE).pack(side="right")
        row = tk.Frame(self.left_box, bg=theme.SURFACE)
        row.pack(fill="x", pady=(px(14), 0))
        make_label(row, ui, "Brightness", "small", theme.TEXT_2, theme.SURFACE).pack(side="left")
        self.bri_label = make_label(row, ui, f"{cfg.brightness}%", "small", theme.TEXT, theme.SURFACE)
        self.bri_label.pack(side="right")
        self.bri_slider = Slider(self.left_box, ui, 0, 100, 5, cfg.brightness, self._on_brightness, width=inner_l)
        self.bri_slider.pack(anchor="w", pady=(px(4), 0))
        phdr = tk.Frame(self.left_box, bg=theme.SURFACE)
        phdr.pack(fill="x", pady=(px(16), px(6)))
        make_label(phdr, ui, "PRESETS", "label", theme.MUTED, theme.SURFACE).pack(side="left")
        Button(phdr, ui, f"{ui.icon('add')}  New", self.new_preset, variant="chip", width=64, height=24, radius=6,
               bg=theme.SURFACE).pack(side="right")
        self.preset_list = PresetList(self.left_box, ui, inner_l, self)
        self.preset_list.pack(fill="both", expand=True)

        # ---- right card: effect editor + preview
        self.right_card = Card(self.frame, ui, right_width, padx=card_pad_x, pady=16)
        self.right_card.grid(row=0, column=1, sticky="n", padx=(px(column_gap), 0))
        inner_r = right_width - 2 * card_pad_x
        preview_w, gap = 150, 16
        editor_w = inner_r - preview_w - gap
        self.right_box = tk.Frame(self.right_card.body, bg=theme.SURFACE, width=px(inner_r), height=px(270))
        self.right_box.pack_propagate(False)
        self.right_box.pack()
        editor = tk.Frame(self.right_box, bg=theme.SURFACE, width=px(editor_w))
        editor.pack(side="left", fill="y")
        make_label(editor, ui, "EFFECT", "label", theme.MUTED, theme.SURFACE).pack(anchor="w")
        self.tiles = EffectTiles(editor, ui, editor_w, self._on_effect)
        self.tiles.pack(anchor="w", pady=(px(8), 0))
        chdr = tk.Frame(editor, bg=theme.SURFACE, height=px(20), width=px(editor_w))
        chdr.pack(fill="x", pady=(px(14), px(6)))
        chdr.pack_propagate(False)
        make_label(chdr, ui, "COLORS", "label", theme.MUTED, theme.SURFACE).pack(side="left")
        self.smooth_var = tk.BooleanVar(value=True)
        self.smooth_box = tk.Frame(chdr, bg=theme.SURFACE)
        self._smooth_toggle = Toggle(self.smooth_box, ui, self.smooth_var, self._on_smooth, width=30, height=16,
                                     bg=theme.SURFACE)
        self._smooth_toggle.pack(side="right")
        make_label(self.smooth_box, ui, "Smooth blend", "tiny", theme.TEXT_3, theme.SURFACE).pack(
            side="right", padx=(0, px(8)))
        self.colors = ColorEditor(editor, ui, editor_w, self._on_colors, recents=cfg.recent_colors,
                                  on_recents=lambda: self.ctl.lighting_changed("recents"))
        self.colors.pack(anchor="w")
        shdr = tk.Frame(editor, bg=theme.SURFACE)
        shdr.pack(fill="x", pady=(px(12), 0))
        self.speed_title = make_label(shdr, ui, "SPEED", "label", theme.MUTED, theme.SURFACE)
        self.speed_title.pack(side="left")
        self.speed_label = make_label(shdr, ui, "", "small", theme.TEXT, theme.SURFACE)
        self.speed_label.pack(side="right")
        self.speed_slider = Slider(editor, ui, SPEED_MIN, SPEED_MAX, 1, 50, self._on_speed, width=editor_w)
        self.speed_slider.pack(anchor="w", pady=(px(4), 0))
        self.preview = LedPreview(self.right_box, ui, preview_w, 270, mouse_photo)
        self.preview.pack(side="right", fill="y")
        self._preview_w = preview_w
        self._mouse_photo = mouse_photo

        # ---- bottom bars
        bar = Card(self.frame, ui, left_width, padx=16, pady=11, radius=10)
        bar.grid(row=1, column=0, sticky="s", pady=(px(section_gap), 0))
        Toggle(bar.body, ui, self.preview_var, self._on_preview_toggle, width=30, height=16,
               bg=theme.SURFACE).pack(side="left")
        lbl = make_label(bar.body, ui, "Preview on the mouse while editing", "small", theme.TEXT_2, theme.SURFACE,
                         cursor="hand2")
        lbl.pack(side="left", padx=(px(10), 0))
        lbl.bind("<Button-1>", lambda e: (self.preview_var.set(not self.preview_var.get()), self._on_preview_toggle()))
        actions = tk.Frame(self.frame, bg=theme.BG)
        actions.grid(row=1, column=1, sticky="s", padx=(px(column_gap), 0), pady=(px(section_gap), 0))
        gap_b = 10
        self.apply_btn = Button(actions, ui, "Apply live", lambda: self.ctl.lighting_apply(save=False),
                                variant="secondary", width=actions_live_width, height=40)
        self.apply_btn.pack(side="left")
        self.save_btn = Button(actions, ui, "Save to mouse", lambda: self.ctl.lighting_apply(save=True),
                               variant="primary", width=right_width - actions_live_width - gap_b, height=40,
                               icon=icons.chip_glyph)
        self.save_btn.pack(side="left", padx=(px(gap_b), 0))
        # Why a button is (not) available; the controller keeps these current (set_actions).
        self._tips = {"apply": "", "save": ""}
        Tooltip(self.apply_btn, ui, lambda: self._tips["apply"])
        Tooltip(self.save_btn, ui, lambda: self._tips["save"])
        self.frame.grid_rowconfigure(1, weight=0)
        self.load_active()

    # ---- layout --------------------------------------------------------------------
    def fit_height(self, card_height_px: int) -> None:
        """Make both cards exactly `card_height_px` tall (the dashboard's card row)."""
        body_h = max(self.ui.px(200), card_height_px - 2 * self.ui.px(16))
        self.left_box.configure(height=body_h)
        self.right_box.configure(height=body_h)
        self.preview.set_height(body_h)

    # ---- state -----------------------------------------------------------------------
    @property
    def preset(self) -> Preset:
        return self.cfg.active

    @property
    def clock_origin(self) -> float:
        """time.monotonic() at loop position 0 (shared by the preview and the live stream)."""
        return self._t0

    def phase(self, now: Optional[float] = None) -> float:
        now = time.monotonic() if now is None else now
        return ((now - self._t0) / loop_seconds(self.preset.speed)) % 1.0

    def current_color(self, now: Optional[float] = None) -> RGB:
        p = self.preset
        return color_at(p, self.phase(now) if p.spec.animated else 0.0)

    def load_active(self) -> None:
        """Show the active preset in the editor."""
        p = self.preset
        self.tiles.set_selected(p.effect)
        self.tiles.set_preview(p)
        self.colors.set_preset(p)
        self.speed_slider.set_value(p.speed)
        self.smooth_var.set(p.smooth)
        self._sync_controls()
        self.preset_list.redraw()
        self._refresh_preview_loop()

    def _sync_controls(self) -> None:
        p = self.preset
        animated = p.spec.animated
        self.speed_slider.set_enabled(animated)
        self.speed_label.configure(text=f"{p.speed}%" if animated else "—")
        self.speed_title.configure(fg=theme.MUTED if animated else theme.DISABLED)
        if p.spec.colors == "two":
            self.smooth_box.pack(side="right")
        else:
            self.smooth_box.pack_forget()

    def _refresh_preview_loop(self) -> None:
        p = self.preset
        loop = [color_at(p, i / 120) for i in range(120)] if p.spec.animated else [color_at(p, 0)]
        self.preview.set_loop(loop)
        self._update_caption()

    def _update_caption(self) -> None:
        if not self.enabled_var.get():
            self.preview.set_caption("Lights off", "Switch Lights on to edit the effect.")
        elif self.preview_var.get():
            self.preview.set_caption("Live preview", "Shown on the mouse too while this page is open.")
        else:
            self.preview.set_caption("Preview", "Apply live or Save to mouse to see it on the mouse.")

    def _changed(self, preset: Preset, restart_clock: bool = False) -> None:
        self.cfg.replace(preset)
        if restart_clock:
            self._t0 = time.monotonic()
        self.tiles.set_selected(preset.effect)
        self.tiles.set_preview(preset)
        self._sync_controls()
        self.preset_list.redraw()
        self._refresh_preview_loop()
        self.ctl.lighting_changed("preset")

    def set_device_state(self, enabled: Optional[bool], brightness: Optional[int]) -> None:
        """Values read back from the mouse (refresh)."""
        if enabled is not None and enabled != self.enabled_var.get():
            self.enabled_var.set(enabled)
            self.cfg.enabled = enabled
            self._update_caption()
        if brightness is not None and not self._brightness_dragging:
            self.cfg.brightness = brightness
            self.bri_slider.set_value(brightness)
            self.bri_label.configure(text=f"{brightness}%")

    def set_actions(self, apply_enabled: bool, save_enabled: bool, apply_tip: str = "", save_tip: str = "") -> None:
        """Enable Apply live / Save to mouse only when they would change something."""
        self.apply_btn.set_enabled(apply_enabled)
        self.save_btn.set_enabled(save_enabled)
        self._tips["apply"], self._tips["save"] = apply_tip, save_tip

    # ---- events ----------------------------------------------------------------------
    def _on_enabled(self) -> None:
        self.cfg.enabled = bool(self.enabled_var.get())
        self._update_caption()
        self.ctl.lighting_changed("enabled")

    def _on_brightness(self, value: int, final: bool) -> None:
        self._brightness_dragging = not final
        self.cfg.brightness = value
        self.bri_label.configure(text=f"{value}%")
        self.ctl.lighting_changed("brightness_final" if final else "brightness")

    def _on_preview_toggle(self) -> None:
        self.cfg.preview_on_mouse = bool(self.preview_var.get())
        self._update_caption()
        self.ctl.lighting_changed("preview")

    def _on_effect(self, key: str) -> None:
        if key != self.preset.effect:
            p = self.preset.copy(effect=key)
            self.colors.set_preset(p)
            self._changed(p, restart_clock=True)

    def _on_colors(self) -> None:
        p = self.colors.preset
        if p is not None:
            self._changed(p)

    def _on_speed(self, value: int, _final: bool) -> None:
        if value != self.preset.speed:
            old_phase = self.phase()
            p = self.preset.copy(speed=value)
            self.cfg.replace(p)
            # keep the animation where it is instead of jumping
            self._t0 = time.monotonic() - old_phase * loop_seconds(value)
            self.speed_label.configure(text=f"{value}%")
            self.ctl.lighting_changed("preset")

    def _on_smooth(self) -> None:
        self._changed(self.preset.copy(smooth=bool(self.smooth_var.get())))

    # ---- presets -----------------------------------------------------------------------
    def select_preset(self, preset_id: str) -> None:
        if preset_id == self.cfg.active_id:
            return
        self.cfg.active_id = preset_id
        self._t0 = time.monotonic()
        self.load_active()
        self.ctl.lighting_changed("select")

    def new_preset(self) -> None:
        base = self.preset
        names = {p.name for p in self.cfg.presets}
        n = 1
        while f"Preset {n}" in names:
            n += 1
        new = base.copy(name=f"Preset {n}", id=uuid.uuid4().hex[:8])
        self.cfg.presets.insert(self.cfg.index_of(base.id) + 1, new)
        self.cfg.active_id = new.id
        self.load_active()
        self.ctl.lighting_changed("list")
        idx = self.cfg.index_of(new.id)
        self.frame.after_idle(lambda: self.preset_list.start_rename(idx))

    def rename_preset(self, preset_id: str, name: str) -> None:
        i = self.cfg.index_of(preset_id)
        if i >= 0:
            self.cfg.presets[i] = self.cfg.presets[i].copy(name=name[:32])
            self.preset_list.redraw()
            self.ctl.lighting_changed("list")

    def delete_preset(self, preset_id: str) -> None:
        i = self.cfg.index_of(preset_id)
        if i < 0:
            return
        if len(self.cfg.presets) <= 1:
            self.ctl.set_status("Keep at least one preset.", kind="error")
            return
        name = self.cfg.presets[i].name
        if not messagebox.askyesno("Delete preset", f"Delete the preset “{name}”?",
                                   parent=self.frame.winfo_toplevel()):
            return
        del self.cfg.presets[i]
        if self.cfg.active_id == preset_id:
            self.cfg.active_id = self.cfg.presets[min(i, len(self.cfg.presets) - 1)].id
            self._t0 = time.monotonic()
        self.load_active()
        self.ctl.lighting_changed("list")

    # ---- animation -----------------------------------------------------------------------
    def show(self) -> None:
        self._visible = True
        self.frame.tkraise()
        if self._anim is None:
            self._tick()

    def hide(self) -> None:
        self._visible = False
        if self._anim is not None:
            self.frame.after_cancel(self._anim)
            self._anim = None

    def _tick(self) -> None:
        self._anim = None
        if not self._visible:
            return
        if not self.frame.winfo_viewable():
            return      # window minimized or hidden: pause; show() resumes it (the app calls it on <Map>)
        p = self.preset
        if self.enabled_var.get():
            bri = self.cfg.brightness / 100.0
            c = self.current_color()
            color = (int(c[0] * bri), int(c[1] * bri), int(c[2] * bri))
            self.preview.show(color, self.phase() if p.spec.animated else None)
        else:
            self.preview.show((0, 0, 0), None)
        self._anim = self.frame.after(FRAME_MS, self._tick)
