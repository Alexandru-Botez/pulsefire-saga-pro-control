"""
Sidebar of the settings window: the mouse and its connection, battery and active DPI at a
glance, the pages (Performance, Lighting, Battery, Settings), refresh and the version.
"""

from __future__ import annotations

import tkinter as tk
from typing import Callable, List, Optional, Sequence, Tuple

from . import icons, theme
from ..battery_estimate import Estimate
from ..device.protocol import ChargeStatus
from ..version import __version__
from .widgets import Button, StatusChip, Tooltip, Ui, led_image, make_label

PAGES = ("PERFORMANCE", "LIGHTING", "BATTERY", "SETTINGS")
NAV_H = 36
PAD = 14
TILE_H = 66

# Next to the battery level: going down on battery, up while charging
BATTERY_ARROWS = {ChargeStatus.NOT_CHARGING: "▼", ChargeStatus.CHARGING: "▲"}


def short_connection(label: str) -> str:
    """'Wired USB-C' -> 'WIRED USB-C', '2.4 GHz Wireless (Asleep)' -> '2.4 GHZ · ASLEEP'..."""
    text = label.replace("Wireless", "").replace("(Asleep)", "· Asleep").replace("Not Connected", "Offline")
    text = text.replace("Searching...", "Searching").replace("Connecting...", "Connecting")
    return " ".join(text.split()).upper()


def battery_times(charge: ChargeStatus, est: Optional[Estimate]) -> Tuple[str, ...]:
    """Line under the battery level, longest first (the tile shows the first that fits):
    ('~3.5 D LEFT', '~3.5 D'), ('FULL IN ~25 MIN', '~25 MIN'), ('FULLY CHARGED', 'CHARGED')..."""
    if est is None:
        return (charge.label.upper(),)
    if est.kind == "full":
        return ("FULLY CHARGED", "CHARGED")
    if est.seconds is None:
        return ("CHARGING",) if est.kind == "to_full" else ("ESTIMATING", "--")
    t = est.short().upper()
    return (f"FULL IN {t}", t) if est.kind == "to_full" else (f"{t} LEFT", t)


class NavItem(tk.Canvas):
    def __init__(self, parent: tk.Misc, ui: Ui, index: int, label: str, glyph, width: int,
                 on_select: Callable[[int], None]) -> None:
        self.ui = ui
        px = ui.px
        self._cw, self._ch = px(width), px(NAV_H)
        super().__init__(parent, width=self._cw, height=self._ch, bg=theme.SIDEBAR, highlightthickness=0, bd=0,
                         cursor="hand2", takefocus=1)
        self.page_index = index
        self._glyph = glyph
        self._selected = False
        self._hover = False
        self._focus = False
        self._bg = self.create_image(0, 0, anchor="nw")
        self._icon = self.create_image(px(12), self._ch / 2, anchor="w")
        self._text = self.create_text(px(38), self._ch / 2, anchor="w", text=label, font=ui.font("nav"))
        self._led = self.create_image(self._cw - px(14), self._ch / 2, anchor="center")
        self._led_ref: Optional[tk.PhotoImage] = None
        for seq in ("<Button-1>", "<KeyPress-space>", "<Return>"):
            self.bind(seq, lambda e: on_select(self.page_index))
        self.bind("<Enter>", lambda e: self._set(hover=True))
        self.bind("<Leave>", lambda e: self._set(hover=False))
        self.bind("<FocusIn>", lambda e: self._set(focus=True))
        self.bind("<FocusOut>", lambda e: self._set(focus=False))
        self._paint()

    def _set(self, hover: Optional[bool] = None, focus: Optional[bool] = None) -> None:
        if hover is not None:
            self._hover = hover
        if focus is not None:
            self._focus = focus
        self._paint()

    def set_selected(self, selected: bool) -> None:
        if selected != self._selected:
            self._selected = selected
            self._paint()

    @property
    def selected(self) -> bool:
        return self._selected

    def _paint(self) -> None:
        ui, px = self.ui, self.ui.px
        if self._selected:
            fill = theme.SURFACE_2
        elif self._hover:
            fill = theme.SURFACE_HOVER
        else:
            fill = theme.SIDEBAR
        border = theme.TEXT_2 if self._focus else None
        img = ui.rrect(self._cw, self._ch, px(6), fill, theme.SIDEBAR, border, max(1, px(1)) if border else 0)
        self.itemconfigure(self._bg, image=img)
        fg = "#FFFFFF" if self._selected else (theme.TEXT if self._hover else theme.MUTED)
        self.itemconfigure(self._text, fill=fg)
        s = px(16)
        color = theme.TEXT if self._selected else theme.MUTED
        glyph = self._glyph
        self.itemconfigure(self._icon, image=ui.gfx_image(("nav", glyph.__name__, s, color), lambda: glyph(s, color)))
        if self._selected:
            self._led_ref = led_image(ui, 14, 6, theme.ACCENT, glow=0.8)
            self.itemconfigure(self._led, image=self._led_ref)
        else:
            self.itemconfigure(self._led, image="")


class MiniTile(tk.Canvas):
    """BATT / DPI read-out at the top of the sidebar: label, value (with an arrow) and a line under it."""

    def __init__(self, parent: tk.Misc, ui: Ui, label: str, width: int, height: int = TILE_H) -> None:
        self.ui = ui
        px = ui.px
        w, h = px(width), px(height)
        super().__init__(parent, width=w, height=h, bg=theme.SIDEBAR, highlightthickness=0, bd=0)
        self.create_image(0, 0, anchor="nw", image=ui.rrect(w, h, px(6), theme.SURFACE, theme.SIDEBAR,
                                                            theme.BORDER, max(1, px(1))))
        self._room = w - px(17)                 # for the line under the value: 10 px left, 7 right
        self._led = self.create_image(px(14), px(15), anchor="center")
        self._label = self.create_text(px(10), px(15), anchor="w", text=label, font=ui.font("label"),
                                       fill=theme.MUTED)
        self._value = self.create_text(px(10), px(34), anchor="w", text="--", font=ui.font("stat"),
                                       fill=theme.MUTED)
        self._arrow = self.create_text(px(10), px(35), anchor="w", text="", font=ui.font("mono"))
        self._sub = self.create_text(px(10), px(53), anchor="w", text="", font=ui.font("label"),
                                     fill=theme.TEXT_2)
        self._led_ref: Optional[tk.PhotoImage] = None

    def set(self, value: str, color: str = theme.TEXT, led: Optional[str] = None, arrow: str = "",
            sub: Sequence[str] = ()) -> None:
        """`sub`: the line under the value, longest first; the first that fits is shown."""
        px = self.ui.px
        self.itemconfigure(self._value, text=value, fill=color)
        box = self.bbox(self._value)
        self.coords(self._arrow, (box[2] if box else px(40)) + px(5), px(35))
        self.itemconfigure(self._arrow, text=arrow, fill=color)
        self.itemconfigure(self._sub, text=self._fit(sub))
        if led:
            self._led_ref = led_image(self.ui, 12, 6, led, glow=0.8)
            self.itemconfigure(self._led, image=self._led_ref)
            self.coords(self._label, px(22), px(15))
        else:
            self._led_ref = None
            self.itemconfigure(self._led, image="")
            self.coords(self._label, px(10), px(15))

    def _fit(self, options: Sequence[str]) -> str:
        measure = self.ui.measure
        for text in options:
            if measure(text, "label") <= self._room:
                return text
        text = options[-1] if options else ""
        while text and measure(text, "label") > self._room:
            text = text[:-1]
        return text

    @property
    def value(self) -> str:
        return self.itemcget(self._value, "text")

    @property
    def arrow(self) -> str:
        return self.itemcget(self._arrow, "text")

    @property
    def sub(self) -> str:
        return self.itemcget(self._sub, "text")


class Sidebar:
    def __init__(self, parent: tk.Widget, ui: Ui, width: int, height: int, mouse_photo: Optional[tk.PhotoImage],
                 on_page: Callable[[int], None], on_refresh: Callable[[], None]) -> None:
        self.ui = ui
        px = ui.px
        self.frame = tk.Frame(parent, bg=theme.SIDEBAR, width=px(width), height=px(height))
        self.frame.pack_propagate(False)
        inner = width - 2 * PAD
        box = tk.Frame(self.frame, bg=theme.SIDEBAR)
        box.pack(fill="both", expand=True, padx=px(PAD), pady=(px(16), px(14)))

        # The mouse
        head = tk.Frame(box, bg=theme.SIDEBAR)
        head.pack(fill="x")
        if mouse_photo is not None:
            self._photo = mouse_photo
            tk.Label(head, image=mouse_photo, bg=theme.SIDEBAR, bd=0).pack(side="left")
        names = tk.Frame(head, bg=theme.SIDEBAR)
        names.pack(side="left", padx=(px(10), 0))
        make_label(names, ui, "PULSEFIRE", "label", theme.MUTED, theme.SIDEBAR).pack(anchor="w")
        make_label(names, ui, "Saga Pro", "title", theme.TEXT, theme.SIDEBAR).pack(anchor="w")
        self.conn_chip = StatusChip(box, ui, "CONNECTING", theme.MUTED, bg=theme.SIDEBAR)
        self.conn_chip.pack(anchor="w", pady=(px(10), 0))

        # Battery and DPI at a glance
        tiles = tk.Frame(box, bg=theme.SIDEBAR)
        tiles.pack(fill="x", pady=(px(12), 0))
        tw = (inner - 6) // 2
        self.batt_tile = MiniTile(tiles, ui, "BATT", tw)
        self.batt_tile.pack(side="left")
        self.dpi_tile = MiniTile(tiles, ui, "DPI", inner - 6 - tw)
        self.dpi_tile.pack(side="right")

        # Pages
        nav = tk.Frame(box, bg=theme.SIDEBAR)
        nav.pack(fill="x", pady=(px(16), 0))
        self.items: List[NavItem] = []
        for i, (label, glyph) in enumerate(zip(PAGES, icons.NAV_GLYPHS)):
            item = NavItem(nav, ui, i, label, glyph, inner, on_page)
            item.pack(pady=(0, px(2)))
            self.items.append(item)

        # Refresh and version at the bottom
        foot = tk.Frame(box, bg=theme.SIDEBAR)
        foot.pack(side="bottom", fill="x")
        self.refresh_btn = Button(foot, ui, ui.icon("refresh"), on_refresh, variant="icon", width=30, height=30,
                                  radius=6, bg=theme.SIDEBAR)
        self.refresh_btn.pack(side="left")
        Tooltip(self.refresh_btn, ui, lambda: "Read the mouse again")
        make_label(foot, ui, f"v{__version__}", "label", theme.MUTED, theme.SIDEBAR).pack(side="right")

    def set_page(self, page: int) -> None:
        for item in self.items:
            item.set_selected(item.page_index == page)

    def set_connection(self, label: str, dot: str) -> None:
        self.conn_chip.set(short_connection(label), dot)

    def set_battery(self, text: str, color: str, arrow: str = "", times: Sequence[str] = ()) -> None:
        self.batt_tile.set(text, color, arrow=arrow, sub=times)

    def set_dpi(self, text: str, led: Optional[str], stage: str = "") -> None:
        self.dpi_tile.set(text, theme.TEXT if led else theme.MUTED, led, sub=(stage,))
