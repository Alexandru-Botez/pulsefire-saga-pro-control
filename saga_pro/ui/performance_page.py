"""
Performance page: the active DPI in large, one DPI scale for the five stages (drag a marker),
a chip per stage (LED color, DPI, on/off; right-click or the Menu key for more) and the polling
rate. Apply now / Save to mouse sit in the page's title row.

The page only draws; SagaProApp (the controller) owns the logic: set_active_stage,
on_stage_enable_changed, dpi_ui_changed, apply_settings_async...
"""

from __future__ import annotations

import tkinter as tk
from typing import TYPE_CHECKING, List, Tuple

from . import icons, motion, theme
from ..device.protocol import DPI_STEP, MAX_STAGES, SUPPORTED_POLLING_RATES, DpiStage, clamp_dpi
from .color_picker import open_color_popover
from .dpi_scale import DpiScale
from .gfx import hex_to_rgb, readable, rgb_to_hex
from .widgets import (Button, Card, ContextMenu, Led, NumberField, RollingNumber, Segmented, Toggle, Tooltip, Ui,
                      cancel_after, icon_label, make_label)

if TYPE_CHECKING:
    from ..app import SagaProApp

DEFAULT_DPIS = (400, 800, 1600, 3200, 6400)
DEFAULT_COLORS = ((255, 0, 0), (0, 0, 255), (255, 255, 0), (0, 255, 0), (255, 255, 255))
QUICK_SET = (400, 800, 1600, 3200)
MORE_BOX, MORE_RIGHT = 22, 6        # the chip's ⋯ menu button: its size, and room on its right

CHIP_H = 70
CHIP_GAP = 8
TITLE_H = 36


def page_title(parent: tk.Misc, ui: Ui, text: str) -> Tuple[tk.Frame, tk.Frame]:
    """Title row of a page: (row, right), where `right` holds the page's own controls."""
    px = ui.px
    row = tk.Frame(parent, bg=theme.BG, height=px(TITLE_H))
    row.pack(fill="x")
    row.pack_propagate(False)
    make_label(row, ui, text, "page_title", theme.TEXT, theme.BG).pack(side="left")
    right = tk.Frame(row, bg=theme.BG)
    right.pack(side="right")
    return row, right


class StageChip:
    """One DPI stage: LED color (click to change), DPI field and on/off switch. A click on the
    chip makes it the active stage; pointing at it shows a ⋯ button for its menu (the same as a
    right click)."""

    def __init__(self, page: "PerformancePage", parent: tk.Widget, ui: Ui, index: int, width: int) -> None:
        self.page = page
        self.app = page.app
        self.ui = ui
        self.index = index
        self.enabled_var = tk.BooleanVar(value=(index < 4))
        self.dpi = DEFAULT_DPIS[index]
        self.dpi_text = tk.StringVar(value=str(self.dpi))
        self.color: Tuple[int, int, int] = DEFAULT_COLORS[index]
        self.active = False
        self._hover = False
        self._focus = False
        self._bg_ref = None
        self.menu = None

        px = ui.px
        self.w, self.h = px(width), px(CHIP_H)
        cv = self.canvas = tk.Canvas(parent, width=self.w, height=self.h, bg=theme.BG, highlightthickness=0,
                                     bd=0, cursor="hand2", takefocus=1)
        self._bg = cv.create_image(0, 0, anchor="nw")
        self.dot = Led(cv, ui, self.hex_color, self._pick_color, box=20, dot=10, glow=0.5, bg=theme.SURFACE)
        cv.create_window(px(9), px(19), window=self.dot, anchor="w")
        self.label = cv.create_text(px(33), px(19), anchor="w", text=f"Stage {index + 1}",
                                    font=ui.font("label"), fill=theme.MUTED)
        self.tag = cv.create_text(self.w - px(10), px(19), anchor="e", text="", font=ui.font("label"),
                                  fill=theme.TEXT_2)
        # The menu button: only while pointing at the chip (or it has the keyboard), top right
        self._more_hover = False
        self._more_bg = cv.create_image(self.w - px(MORE_RIGHT), px(19), anchor="e", state="hidden")
        self._more = cv.create_image(self.w - px(MORE_RIGHT + (MORE_BOX - 16) / 2), px(19), anchor="e",
                                     state="hidden")
        self.field = NumberField(cv, ui, self.dpi_text, self._on_field_commit, self._on_field_step,
                                 width=74, height=26)
        cv.create_window(px(10), px(49), window=self.field, anchor="w")
        self.switch = Toggle(cv, ui, self.enabled_var, self._on_enable_toggle)
        cv.create_window(self.w - px(10), px(49), window=self.switch, anchor="e")
        Tooltip(self.dot, ui, lambda: f"Stage {self.index + 1} LED color · click to change")
        Tooltip(self.switch, ui, lambda: "Stage on: the DPI button on the mouse goes through it. "
                                         "Off: skipped.")
        cv.bind("<Button-1>", self._on_click)
        cv.bind("<Enter>", lambda e: self._set_hover(True))
        cv.bind("<Leave>", lambda e: self._set_hover(self._pointer_inside()))
        cv.bind("<Motion>", lambda e: self._set_more_hover(self._on_more(e.x, e.y)))
        cv.bind("<FocusIn>", lambda e: self._set_focus(True))
        cv.bind("<FocusOut>", lambda e: self._set_focus(False))
        # The stage's menu and its shortcuts (shown in the menu)
        cv.bind("<Button-3>", lambda e: self.open_menu(e.x_root, e.y_root))
        for seq in ("<Shift-F10>", "<App>"):
            try:
                cv.bind(seq, lambda e: self.open_menu())
            except tk.TclError:             # no Menu key on this platform
                pass
        for seq in ("<Return>", "<KP_Enter>"):
            cv.bind(seq, lambda e: self._pick_active())
        cv.bind("<KeyPress-c>", lambda e: self._pick_color())
        cv.bind("<Control-c>", lambda e: (self.copy_dpi(), "break")[1])
        cv.bind("<Delete>", lambda e: self.toggle_enabled())
        self._refresh_visuals()

    @property
    def hex_color(self) -> str:
        return rgb_to_hex(self.color)

    # ---- interactions -----------------------------------------------------------

    def _pick_active(self) -> None:
        self.app.set_active_stage(self.index)

    def _on_click(self, e: tk.Event) -> None:
        self.canvas.focus_set()
        if self.more_shown and self._on_more(e.x, e.y):
            px = self.ui.px
            cv = self.canvas
            self.open_menu(cv.winfo_rootx() + self.w - px(MORE_RIGHT + MORE_BOX), cv.winfo_rooty() + px(19 + 12))
        else:
            self._pick_active()

    def _pointer_inside(self) -> bool:
        # Leave also comes when the pointer goes onto the field, the switch or the LED in the chip
        cv = self.canvas
        try:
            x, y = cv.winfo_pointerxy()
            return 0 <= x - cv.winfo_rootx() < self.w and 0 <= y - cv.winfo_rooty() < self.h
        except tk.TclError:
            return False

    def _on_more(self, x: int, y: int) -> bool:
        px = self.ui.px
        right = self.w - px(MORE_RIGHT)
        return right - px(MORE_BOX) - px(2) <= x <= right + px(2) and abs(y - px(19)) <= px(MORE_BOX) / 2 + px(2)

    @property
    def more_shown(self) -> bool:
        return self._hover or self._focus

    def _set_hover(self, hover: bool) -> None:
        if hover != self._hover:
            self._hover = hover
            self._more_hover = self._more_hover and hover
            self._paint_bg()
            self._paint_more()

    def _set_more_hover(self, hover: bool) -> None:
        if hover != self._more_hover:
            self._more_hover = hover
            self._paint_more()

    def _set_focus(self, focus: bool) -> None:
        if focus != self._focus:
            self._focus = focus
            self._paint_bg()
            self._paint_more()

    def _paint_more(self) -> None:
        """⋯ while pointing at the chip, in place of "Active" (the colored outline still says it);
        a pill behind it when pointed at."""
        ui, px, cv = self.ui, self.ui.px, self.canvas
        shown = self.more_shown
        bg = theme.SURFACE_2 if self.active else theme.SURFACE
        hot = shown and self._more_hover
        cv.itemconfigure(self._more, state="normal" if shown else "hidden",
                         image=ui.glyph(icons.more_glyph, 16, theme.TEXT if hot else theme.TEXT_2))
        if hot:
            cv.itemconfigure(self._more_bg, state="normal",
                             image=ui.rrect(px(MORE_BOX), px(MORE_BOX), px(5), theme.SURFACE_HOVER, bg))
        else:
            cv.itemconfigure(self._more_bg, state="hidden")
        cv.itemconfigure(self.tag, state="hidden" if shown else "normal")

    def copy_dpi(self) -> None:
        cv = self.canvas
        cv.clipboard_clear()
        cv.clipboard_append(str(self.dpi))
        self.app._set_status(f"Copied {self.dpi} DPI (stage {self.index + 1})", kind="ok")

    def toggle_enabled(self) -> None:
        self.enabled_var.set(not self.enabled_var.get())
        self._on_enable_toggle()

    def menu_items(self):
        """(glyph, label, shortcut, command, danger) for the stage's menu."""
        on = bool(self.enabled_var.get())
        return [(icons.target_line_glyph, "Make active", "Enter", self._pick_active, False),
                (icons.drop_glyph, "Change color…", "C", self._pick_color, False),
                (icons.copy_glyph, "Copy DPI", "Ctrl+C", self.copy_dpi, False),
                (icons.power_glyph, "Turn this stage off" if on else "Turn this stage on", "Del",
                 self.toggle_enabled, on)]

    def open_menu(self, x_root=None, y_root=None) -> str:
        cv = self.canvas
        if x_root is None:
            x_root, y_root = cv.winfo_rootx() + self.ui.px(8), cv.winfo_rooty() + self.h - self.ui.px(6)
        cv.focus_set()
        self.menu = ContextMenu(cv, self.ui, f"Stage {self.index + 1} · {self.dpi:,} DPI", self.menu_items(),
                                on_close=lambda: cv.focus_set() if cv.winfo_exists() else None)
        self.menu.open(x_root, y_root)
        return "break"

    def _pick_color(self) -> None:
        d = self.dot
        rx, ry = d.winfo_rootx(), d.winfo_rooty()

        def on_change(color: str, _final: bool) -> None:
            self.color = hex_to_rgb(color)
            self._refresh_visuals()

        open_color_popover(self.canvas, self.ui, self.hex_color, on_change,
                           (rx, ry, rx + d.winfo_width(), ry + d.winfo_height()),
                           title=f"Stage {self.index + 1} color", recents=self.app.light_cfg.recent_colors,
                           on_close=lambda _c, _keep: self.app.on_recent_colors_changed())

    def _on_field_commit(self) -> None:
        try:
            value = clamp_dpi(int(self.dpi_text.get()))
        except ValueError:
            value = self.dpi
        self.set_dpi(value)

    def _on_field_step(self, steps: int) -> None:
        self._on_field_commit()
        self.set_dpi(clamp_dpi(self.dpi + steps * DPI_STEP))

    def _on_enable_toggle(self) -> None:
        self.app.on_stage_enable_changed(self)

    # ---- state ------------------------------------------------------------------

    def set_dpi(self, value: int) -> None:
        value = clamp_dpi(value)
        changed = value != self.dpi
        self.dpi = value
        if self.dpi_text.get() != str(value):
            self.dpi_text.set(str(value))
        if changed:
            self.page.stage_changed()
        self.app.dpi_ui_changed()

    def set_active(self, active: bool) -> None:
        if active != self.active:
            self.active = active
            self._refresh_visuals()

    def _paint_bg(self) -> None:
        ui = self.ui
        bw = max(1, ui.px(1))
        if self.active and not self._focus:
            # The stage's own color around the active chip, lifted if too dark to see on the card
            # (pure blue); any color can come in, so volatile.
            ring = readable(self.hex_color, theme.SURFACE_2)
            img = ui.rrect(self.w, self.h, ui.px(6), theme.SURFACE_2, theme.BG, ring, bw, volatile=True)
        else:
            border = theme.TEXT_2 if self._focus else (theme.BORDER_STRONG if self._hover else theme.BORDER)
            img = ui.rrect(self.w, self.h, ui.px(6), theme.SURFACE_2 if self.active else theme.SURFACE, theme.BG,
                           border, bw)
        self._bg_ref = img
        self.canvas.itemconfigure(self._bg, image=img)

    def _refresh_visuals(self) -> None:
        enabled = bool(self.enabled_var.get())
        bg = theme.SURFACE_2 if self.active else theme.SURFACE
        self._paint_bg()
        cv = self.canvas
        cv.itemconfigure(self.label, fill=theme.TEXT if self.active else (theme.MUTED if enabled else theme.TEXT_OFF))
        cv.itemconfigure(self.tag, text="Active" if self.active else "")
        self._paint_more()
        self.dot.set_bg(bg)
        self.dot.set(self.hex_color if enabled else theme.DISABLED, glow=(1.0 if self.active else 0.5) if enabled else 0,
                     hollow=not enabled)
        self.field.set_style(bg, theme.BORDER_STRONG, theme.TEXT if enabled else theme.MUTED)
        self.switch.set_bg(bg)
        self.page.stage_changed()
        self.app.dpi_ui_changed()

    def refresh(self) -> None:
        self._refresh_visuals()

    def load_stage(self, stage: DpiStage) -> None:
        self.enabled_var.set(stage.enabled)
        self.color = tuple(stage.color)
        self.set_dpi(stage.dpi)
        self._refresh_visuals()

    def to_stage(self) -> DpiStage:
        self._on_field_commit()
        return DpiStage(dpi=clamp_dpi(self.dpi), color=self.color, enabled=bool(self.enabled_var.get()))


class PerformancePage:
    def set_reset(self, shown: bool) -> None:
        """Show Reset (left of Apply now) while there are changes not applied."""
        if shown and not self.reset_btn.winfo_manager():
            self.reset_btn.pack(side="right", padx=(0, self.ui.px(8)), after=self.apply_btn)
        elif not shown and self.reset_btn.winfo_manager():
            self.reset_btn.pack_forget()

    def __init__(self, parent: tk.Widget, ui: Ui, app: "SagaProApp", width: int, height: int) -> None:
        self.ui = ui
        self.app = app
        self.width = width
        px = ui.px
        self.frame = tk.Frame(parent, bg=theme.BG, width=px(width), height=px(height))
        self.frame.pack_propagate(False)
        self._stage_job = None
        self.chips: List[StageChip] = []
        self._ready = False
        self._breath = -1.0

        # Title row: page name, Apply now / Save to mouse
        _row, right = page_title(self.frame, ui, "Performance")
        self.save_btn = Button(right, ui, "Save to mouse", lambda: app.apply_settings_async(save_onboard=True),
                               variant="primary", width=160, height=32, icon=icons.chip_line_glyph)
        self.save_btn.pack(side="right")
        self.apply_btn = Button(right, ui, "Apply now", lambda: app.apply_settings_async(save_onboard=False),
                                variant="secondary", width=116, height=32, icon=icons.bolt_glyph, icon_size=14,
                                icon_gap=7)
        self.apply_btn.pack(side="right", padx=(0, px(8)))
        Tooltip(self.apply_btn, ui, lambda: app._tips["dpi_apply"])
        Tooltip(self.save_btn, ui, lambda: app._tips["dpi_save"])
        # Reset: only while the page holds changes the mouse does not have (set_reset)
        self.reset_btn = Button(right, ui, "Reset", app.reset_dpi_ui, variant="secondary", width=84, height=32,
                                icon=icons.undo_glyph, icon_size=14, icon_gap=6)
        Tooltip(self.reset_btn, ui, lambda: "Put back the settings the mouse has now.")

        # Hero: the active stage's DPI and quick set (the on-screen DPI is in Settings and the tray)
        hero = tk.Frame(self.frame, bg=theme.BG, height=px(60))
        hero.pack(fill="x", pady=(px(10), 0))
        hero.pack_propagate(False)
        self.hero_dpi = RollingNumber(hero, ui, "--", "hero", theme.TEXT, theme.BG)
        self.hero_dpi.pack(side="left", anchor="s")
        info = tk.Frame(hero, bg=theme.BG)
        info.pack(side="left", anchor="s", padx=(px(14), 0), pady=(0, px(8)))
        line1 = tk.Frame(info, bg=theme.BG)
        line1.pack(anchor="w")
        self.hero_led = Led(line1, ui, theme.MUTED, box=14, dot=8, glow=1.0, bg=theme.BG)
        self.hero_led.pack(side="left")
        self.hero_stage = make_label(line1, ui, "DPI", "body", theme.TEXT_2, theme.BG)
        self.hero_stage.pack(side="left", padx=(px(5), 0))
        make_label(info, ui, "Drag a marker to change its DPI", "label", theme.MUTED, theme.BG).pack(
            anchor="w", pady=(px(3), 0))
        tools = tk.Frame(hero, bg=theme.BG)
        tools.pack(side="right", anchor="s", pady=(0, px(4)))
        quick = tk.Frame(tools, bg=theme.BG)
        quick.pack(anchor="e")
        make_label(quick, ui, "Quick set", "label", theme.MUTED, theme.BG).pack(side="left", padx=(0, px(4)))
        for val in QUICK_SET:
            b = Button(quick, ui, str(val), lambda v=val: app._apply_preset_to_active(v), variant="chip",
                       width=46, height=24, radius=4)
            b.pack(side="left", padx=(px(4), 0))
            Tooltip(b, ui, lambda v=val: f"Set the active stage to {v} DPI")

        # One scale for all stages
        self.scale = DpiScale(self.frame, ui, width, self._on_scale, on_activate=app.set_active_stage)
        self.scale.pack(pady=(px(2), 0))

        # A chip per stage
        chips = tk.Frame(self.frame, bg=theme.BG)
        chips.pack(fill="x", pady=(px(10), 0))
        chip_w = (width - (MAX_STAGES - 1) * CHIP_GAP) // MAX_STAGES
        for i in range(MAX_STAGES):
            w = chip_w if i < MAX_STAGES - 1 else width - (MAX_STAGES - 1) * (chip_w + CHIP_GAP)
            chip = StageChip(self, chips, ui, i, w)
            chip.canvas.pack(side="left", padx=(0 if i == 0 else px(CHIP_GAP), 0))
            self.chips.append(chip)

        # Polling rate
        card = Card(self.frame, ui, width, padx=16, pady=12)
        card.pack(pady=(px(14), 0))
        row = card.body
        left = tk.Frame(row, bg=theme.SURFACE)
        left.pack(side="left", fill="y")
        icon_label(left, ui, icons.pulse_glyph, "Polling rate · Hz", "label", theme.MUTED, theme.SURFACE)[0].pack(
            anchor="w")
        self.interval_label = make_label(left, ui, "", "body", theme.TEXT_2, theme.SURFACE)
        self.interval_label.pack(anchor="w", pady=(px(4), 0))
        seg_w = 430
        self.polling_seg = Segmented(row, ui, [(r, str(r)) for r in SUPPORTED_POLLING_RATES], app.polling_var,
                                     self._on_polling, width=seg_w, height=32)
        self.polling_seg.pack(side="right")
        self._ready = True
        self._show_interval()
        self._update_stage_views()

    # ---- events ---------------------------------------------------------------------

    def _on_scale(self, idx: int, dpi: int, _final: bool) -> None:
        self.chips[idx].set_dpi(dpi)

    def _on_polling(self, _rate: int) -> None:
        self._show_interval()
        self.app.dpi_ui_changed()

    def _show_interval(self) -> None:
        rate = self.app.polling_var.get() or 1000
        self.interval_label.configure(text=f"1 report every {1000 / rate:g} ms")

    def refresh_polling(self) -> None:
        self.polling_seg.refresh()
        self._show_interval()

    def stage_changed(self) -> None:
        """A chip changed: redraw the scale and the large DPI (once per burst of changes)."""
        if self._ready and self._stage_job is None:
            self._stage_job = self.frame.after_idle(self._update_stage_views)

    def _update_stage_views(self) -> None:
        self._stage_job = None
        if not self.chips:
            return
        active = self.app.active_stage_var.get()
        active = active if 0 <= active < len(self.chips) else 0
        self.scale.set_stages([(c.dpi, c.hex_color, bool(c.enabled_var.get())) for c in self.chips], active)
        chip = self.chips[active]
        self.hero_dpi.set(f"{chip.dpi:,}")
        self._breath = -1.0
        self.hero_led.set(chip.hex_color, glow=1.0)
        self.hero_stage.configure(text=f"DPI · Stage {active + 1} of {len(self.chips)}")

    def tick(self, now: float) -> None:
        """Ambient clock (window shown): the active stage's LED breathes while the page is seen."""
        if not self.hero_led.winfo_viewable():
            return
        level = motion.breathe(now)
        if level != self._breath:
            self._breath = level
            self.hero_led.set(glow=0.45 + 0.55 * level)

    def flush(self) -> None:
        """Draw pending changes now (tests, screenshots)."""
        if self._stage_job is not None:
            cancel_after(self.frame, self._stage_job)
            self._update_stage_views()

    def destroy(self) -> None:
        cancel_after(self.frame, self._stage_job)
        self._stage_job = None

