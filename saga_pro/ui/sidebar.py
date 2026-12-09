"""
Sidebar of the settings window: the mouse and its connection, battery and active DPI at a
glance, the pages (Performance, Lighting, Battery, Settings), refresh and the version.
"""

from __future__ import annotations

import tkinter as tk
from typing import Callable, List, Optional, Sequence, Tuple

from . import icons, motion, theme
from .gfx import mix, rgb_to_hex
from ..battery_estimate import Estimate
from ..device.protocol import ChargeStatus
from ..version import __version__
from .widgets import Button, GlyphMotion, StatusChip, Tooltip, Ui, led_image, make_label

PAGES = ("Performance", "Lighting", "Battery", "Settings")
PAGE_INDEX = {name: i for i, name in enumerate(PAGES)}
NAV_H = 36
PAD = 14
TILE_H = 66

# Next to the battery level: going down on battery, up while charging
BATTERY_ARROWS = {ChargeStatus.NOT_CHARGING: "▼", ChargeStatus.CHARGING: "▲"}


def short_connection(label: str) -> str:
    """'Wired USB-C' -> 'USB-C · wired', '2.4 GHz Wireless' -> '2.4 GHz · connected',
    '2.4 GHz Wireless (Asleep)' -> '2.4 GHz · asleep', 'Not Connected' -> 'Not connected'..."""
    if label.startswith("Wired"):
        return label.replace("Wired", "").strip() + " · wired"
    if "Wireless" in label:
        base = label.replace("Wireless", "").replace("(Asleep)", "").strip()
        return f"{base} · {'asleep' if '(Asleep)' in label else 'connected'}"
    return {"Not Connected": "Not connected", "Searching...": "Searching", "Connecting...": "Connecting"}.get(
        label, label)


def connection_glyph(label: str):
    """The connection chip's icon: a plug for the cable, radio waves otherwise."""
    return icons.plug_glyph if label.startswith("Wired") else icons.signal_glyph


def battery_times(charge: ChargeStatus, est: Optional[Estimate]) -> Tuple[str, ...]:
    """Line under the battery level, longest first (the tile shows the first that fits):
    ('~3.5 d left', '~3.5 d'), ('Full in ~25 min', '~25 min'), ('Fully charged', 'Charged')..."""
    if est is None:
        return (charge.label,)
    if est.kind == "full":
        return ("Fully charged", "Charged")
    if est.seconds is None:
        return ("Charging",) if est.kind == "to_full" else ("Estimating", "--")
    t = est.short()
    return (f"Full in {t}", t) if est.kind == "to_full" else (f"{t} left", t)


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
        self._pending = False
        self._hover = False
        self._focus = False
        self._bg = self.create_image(0, 0, anchor="nw")
        self._icon = self.create_image(px(11), self._ch / 2, anchor="w")
        self._text = self.create_text(px(39), self._ch / 2, anchor="w", text=label, font=ui.font("nav"))
        self._motion = GlyphMotion(self, glyph, self._paint_icon)
        for seq in ("<Button-1>", "<KeyPress-space>", "<Return>"):
            self.bind(seq, lambda e: on_select(self.page_index))
        self.bind("<Enter>", lambda e: (self._set(hover=True), self._motion.enter()))
        self.bind("<Leave>", lambda e: (self._set(hover=False), self._motion.leave()))
        self.bind("<Destroy>", lambda e: self._motion.cancel(), add="+")
        self.bind("<FocusIn>", lambda e: self._set(focus=True))
        self.bind("<FocusOut>", lambda e: self._set(focus=False))
        self.tip = Tooltip(self, ui, lambda: f"{label} · Ctrl+{index + 1}")      # the page's shortcut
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

    def set_pending(self, pending: bool) -> None:
        """Changes on this page not applied to the mouse: an amber dot (while another page is open)."""
        if pending != self._pending:
            self._pending = pending
            self._paint_icon()

    @property
    def selected(self) -> bool:
        return self._selected

    @property
    def pending(self) -> bool:
        return self._pending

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
        self._paint_icon()

    def _paint_icon(self) -> None:
        """The page's line icon; the selected page's gets a red dot at its corner, one with
        changes not applied an amber one."""
        color = theme.TEXT if (self._selected or self._hover) else theme.MUTED
        dot = theme.ACCENT if self._selected else (theme.WARNING if self._pending else None)
        self.itemconfigure(self._icon, image=self.ui.glyph(self._glyph, 18, color, self._motion.t, dot))


class MiniTile(tk.Canvas):
    """Battery / DPI read-out at the top of the sidebar: icon and label, the value (with an arrow
    or the stage LED after it) and a line under it. With `on_click`, a click (or Enter) opens
    its page; pointing at it brightens its outline."""

    def __init__(self, parent: tk.Misc, ui: Ui, label: str, width: int, height: int = TILE_H,
                 glyph=None, on_click: Optional[Callable[[], None]] = None) -> None:
        self.ui = ui
        px = ui.px
        w, h = px(width), px(height)
        super().__init__(parent, width=w, height=h, bg=theme.SIDEBAR, highlightthickness=0, bd=0,
                         cursor="hand2" if on_click else "", takefocus=1 if on_click else 0)
        self._tile_w, self._tile_h = w, h
        self._hover = self._focus = False
        self._bg = self.create_image(0, 0, anchor="nw")
        self._paint_bg()
        self._room = w - px(17)                 # for the line under the value: 10 px left, 7 right
        self._glyph = glyph
        self._motion = GlyphMotion(self, glyph, self._paint_icon)
        self._icon = self.create_image(px(9), px(15), anchor="w")
        self._label = self.create_text(px(27) if glyph else px(10), px(15), anchor="w", text=label,
                                       font=ui.font("label"), fill=theme.MUTED)
        self._value = self.create_text(px(10), px(34), anchor="w", text="--", font=ui.font("stat"),
                                       fill=theme.MUTED)
        self._arrow = self.create_text(px(10), px(35), anchor="w", text="", font=ui.font("mono"))
        self._led = self.create_image(px(10), px(35), anchor="center")
        self._sub = self.create_text(px(10), px(53), anchor="w", text="", font=ui.font("label"),
                                     fill=theme.TEXT_2)
        self._led_ref: Optional[tk.PhotoImage] = None
        self._led_color: Optional[str] = None
        self._breath = -1.0
        self._arrow_color: Optional[str] = None
        self._arrow_level = -1.0
        self.bind("<Enter>", lambda e: (self._motion.enter(), self._set_hover(True)))
        self.bind("<Leave>", lambda e: (self._motion.leave(), self._set_hover(False)))
        self.bind("<Destroy>", lambda e: self._motion.cancel(), add="+")
        self.on_click = on_click
        if on_click is not None:
            for seq in ("<Button-1>", "<Return>", "<KeyPress-space>"):
                self.bind(seq, lambda e: on_click())
            self.bind("<FocusIn>", lambda e: self._set_focus(True))
            self.bind("<FocusOut>", lambda e: self._set_focus(False))
        self._paint_icon()

    def _set_hover(self, hover: bool) -> None:
        if self.on_click is not None and hover != self._hover:
            self._hover = hover
            self._paint_bg()

    def _set_focus(self, focus: bool) -> None:
        if focus != self._focus:
            self._focus = focus
            self._paint_bg()

    def _paint_bg(self) -> None:
        px = self.ui.px
        border = theme.FOCUS if self._focus else (theme.BORDER_STRONG if self._hover else theme.BORDER)
        fill = theme.SURFACE_HOVER if self._hover else theme.SURFACE
        self.itemconfigure(self._bg, image=self.ui.rrect(self._tile_w, self._tile_h, px(6), fill, theme.SIDEBAR, border,
                                                         max(1, px(1))))

    def _paint_icon(self) -> None:
        if self._glyph is not None:
            self.itemconfigure(self._icon, image=self.ui.glyph(self._glyph, 14, theme.MUTED, self._motion.t))

    def set(self, value: str, color: str = theme.TEXT, led: Optional[str] = None, arrow: str = "",
            sub: Sequence[str] = ()) -> None:
        """`sub`: the line under the value, longest first; the first that fits is shown."""
        px = self.ui.px
        self.itemconfigure(self._value, text=value, fill=color)
        box = self.bbox(self._value)
        right = box[2] if box else px(40)
        self.coords(self._arrow, right + px(5), px(35))
        self.itemconfigure(self._arrow, text=arrow, fill=color)
        self._arrow_color, self._arrow_level = (color if arrow else None), -1.0
        self.coords(self._led, right + px(10), px(35))
        self.itemconfigure(self._sub, text=self._fit(sub))
        self._led_color = led
        self._breath = -1.0
        self._paint_led(1.0)

    def _paint_led(self, level: float) -> None:
        if self._led_color:
            if level != self._breath:
                self._breath = level
                self._led_ref = led_image(self.ui, 14, 6, self._led_color, glow=0.35 + 0.65 * level)
                self.itemconfigure(self._led, image=self._led_ref)
        else:
            self._led_ref = None
            self.itemconfigure(self._led, image="")

    def tick(self, now: float) -> None:
        """Ambient clock (window shown): the stage LED and the battery arrow breathe. The arrow
        fades in and out instead of moving: at the clock's ~12 fps a moving arrow jerks."""
        if self._led_color:
            self._paint_led(motion.breathe(now))
        if self._arrow_color:
            level = motion.breathe(now, period=2.0)
            if level != self._arrow_level:
                self._arrow_level = level
                self.itemconfigure(self._arrow, fill=rgb_to_hex(mix(theme.SURFACE, self._arrow_color,
                                                                    0.35 + 0.65 * level)))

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
        make_label(names, ui, "Pulsefire", "label", theme.MUTED, theme.SIDEBAR).pack(anchor="w")
        make_label(names, ui, "Saga Pro", "title", theme.TEXT, theme.SIDEBAR).pack(anchor="w")
        self.conn_chip = StatusChip(box, ui, "Connecting", theme.MUTED, bg=theme.SIDEBAR, glyph=icons.signal_glyph)
        self.conn_chip.pack(anchor="w", pady=(px(10), 0))

        # Battery and DPI at a glance
        tiles = tk.Frame(box, bg=theme.SIDEBAR)
        tiles.pack(fill="x", pady=(px(12), 0))
        tw = (inner - 6) // 2
        # (a click opens the Battery page, or Performance for the DPI)
        self.batt_tile = MiniTile(tiles, ui, "Battery", tw, glyph=icons.battery_line_glyph,
                                  on_click=lambda: on_page(PAGE_INDEX["Battery"]))
        self.batt_tile.pack(side="left")
        self.dpi_tile = MiniTile(tiles, ui, "DPI", inner - 6 - tw, glyph=icons.target_line_glyph,
                                 on_click=lambda: on_page(PAGE_INDEX["Performance"]))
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
        self.refresh_btn = Button(foot, ui, "Refresh", on_refresh, variant="chip", width=86, height=30,
                                  radius=6, bg=theme.SIDEBAR, icon=icons.refresh_glyph, icon_size=15, icon_gap=6)
        self.refresh_btn.pack(side="left")
        Tooltip(self.refresh_btn, ui, lambda: "Read the mouse again")
        make_label(foot, ui, f"v{__version__}", "label", theme.MUTED, theme.SIDEBAR).pack(side="right")

    def set_page(self, page: int) -> None:
        for item in self.items:
            item.set_selected(item.page_index == page)

    def set_pending(self, page: int, pending: bool) -> None:
        for item in self.items:
            if item.page_index == page:
                item.set_pending(pending)

    def set_connection(self, label: str, dot: str) -> None:
        self.conn_chip.set(short_connection(label), dot, connection_glyph(label))

    def tick(self, now: float) -> None:
        """Ambient clock: see MiniTile.tick."""
        self.batt_tile.tick(now)
        self.dpi_tile.tick(now)

    def set_battery(self, text: str, color: str, arrow: str = "", times: Sequence[str] = ()) -> None:
        self.batt_tile.set(text, color, arrow=arrow, sub=times)

    def set_dpi(self, text: str, led: Optional[str], stage: Sequence[str] = ()) -> None:
        """`stage`: the line under the value, longest first ("Stage 2 of 5", "Stage 2")."""
        self.dpi_tile.set(text, theme.TEXT if led else theme.MUTED, led,
                          sub=(stage,) if isinstance(stage, str) else tuple(stage))
