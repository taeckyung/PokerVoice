"""Main window (tkinter + ttk, dark theme). Must be created on the main thread; no Tk objects exist at import time."""
from __future__ import annotations

import base64
import io
import os
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from collections import deque
from tkinter import ttk

import autostart
import i18n
import viewmodel as vm
from i18n import tr
from presets import PRESETS

REFRESH_MS = 50
DEVICE_ATTR = {"input": "input_device", "output": "output_device", "monitor": "monitor_device"}

# ---- design tokens -------------------------------------------------------------------------
BG = "#14161a"
CARD = "#1e2128"
CARD2 = "#2a2e37"  # fields, buttons
CARD2_HOVER = "#343945"
BORDER = "#2c303a"
TEXT = "#e8eaed"
TEXT2 = "#9aa0a6"
DISABLED = "#5b616e"
PASS = "#34c77b"
MUTED = "#f0524f"
AMBER = "#f5a623"
OFF = "#6b7280"
ON_ACCENT = "#0b1a10"  # text on a green fill
MUTED_DIM = "#4a2a30"  # muted colour blended into the dark plot background

FONT = "Segoe UI"  # Tk substitutes another family when it is missing
F_TITLE = (FONT, 16, "bold")
F_BIG = (FONT, 14, "bold")
F_BIG_SMALL = (FONT, 11, "bold")
F_BODY = (FONT, 9)
F_SECTION = (FONT, 9)

BAR_WIDTH = 400
WINDOW_WIDTH = 452  # fixed in every language; longer labels wrap or are clipped inside it
BORDER_STRONG = "#5a6070"  # outline of unchecked boxes and of the neutral power pill
CARD_PAD_X = 12
CARD_WIDTH = BAR_WIDTH + 2 * CARD_PAD_X + 2
TILE_GAP = 8
TILE_WIDTH = (CARD_WIDTH - 3 * TILE_GAP) // 4
TILE_HEIGHT = 62
DEVICE_LABEL_WIDTH = 170
HISTORY_SECONDS = 10.0
HISTORY_HEIGHT = 70


class OnceReporter:
    """Forwards an exception to `sink(exc_type, exc, tb)` only the first time a distinct message is seen."""

    def __init__(self, sink):
        self.sink = sink
        self.seen = set()

    def report(self, exc):
        key = (type(exc).__name__, str(exc))
        if key in self.seen:
            return False
        self.seen.add(key)
        self.sink(type(exc), exc, exc.__traceback__)
        return True


class Bar:
    """Rounded horizontal meter on a Canvas with an optional threshold marker."""

    def __init__(self, parent, width=BAR_WIDTH, height=10, color=PASS, bg=CARD):
        self.w, self.h, self.pad = width, height, 3
        self.r = height / 2
        self.canvas = tk.Canvas(parent, width=width, height=height + 2 * self.pad, bg=bg, highlightthickness=0)
        y = self.pad + self.r
        self._y = y
        self.canvas.create_line(self.r, y, width - self.r, y, width=height, capstyle="round", fill=CARD2)
        self.fill = self.canvas.create_line(self.r, y, self.r, y, width=height, capstyle="round", fill=color, state="hidden")
        self.tick = self.canvas.create_line(0, 0, 0, 0, fill=TEXT, width=2, state="hidden")
        self._fraction = None
        self._color = color

    def set(self, fraction):
        fraction = min(1.0, max(0.0, fraction))
        if fraction == self._fraction:
            return
        self._fraction = fraction
        if fraction <= 0.0:
            self.canvas.itemconfigure(self.fill, state="hidden")
            return
        x = self.r + (self.w - 2 * self.r) * fraction
        self.canvas.coords(self.fill, self.r, self._y, x, self._y)
        self.canvas.itemconfigure(self.fill, state="normal")

    def set_color(self, color):
        if color != self._color:
            self._color = color
            self.canvas.itemconfigure(self.fill, fill=color)

    def set_tick(self, fraction):
        x = self.r + (self.w - 2 * self.r) * fraction
        self.canvas.coords(self.tick, x, 0, x, self.h + 2 * self.pad)
        self.canvas.itemconfigure(self.tick, state="normal")


class PillButton(tk.Canvas):
    """Filled pill with a centred label. Exposes configure(text=..., fill=...) and cget("text")."""

    def __init__(self, parent, text, command, width=104, height=32, fill=OFF, fg=TEXT, bg=BG, outline=None):
        super().__init__(parent, width=width, height=height, bg=bg, highlightthickness=0, cursor="hand2")
        self._pw, self._ph = width, height
        self._text, self._fill, self._fg, self._outline = text, fill, fg, outline
        self.bind("<Button-1>", lambda _e: command())
        self._draw()

    def _draw(self):
        self.delete("all")
        r = self._ph / 2
        y = self._ph / 2
        if self._outline:
            self.create_line(r, y, self._pw - r, y, width=self._ph - 1, capstyle="round", fill=self._outline)
            self.create_line(r, y, self._pw - r, y, width=self._ph - 4, capstyle="round", fill=self._fill)
        else:
            self.create_line(r, y, self._pw - r, y, width=self._ph - 1, capstyle="round", fill=self._fill)
        self.create_text(self._pw / 2, y, text=self._text, fill=self._fg, font=(FONT, 9, "bold"))

    def configure(self, cnf=None, **kw):
        if cnf is None and set(kw) <= {"text", "fill", "fg", "outline"}:
            before = (self._text, self._fill, self._fg, self._outline)
            self._text = kw.get("text", self._text)
            self._fill = kw.get("fill", self._fill)
            self._fg = kw.get("fg", self._fg)
            self._outline = kw.get("outline", self._outline)
            if before != (self._text, self._fill, self._fg, self._outline):
                self._draw()
            return None
        return super().configure(cnf, **kw)

    config = configure

    def cget(self, key):
        if key == "text":
            return self._text
        return super().cget(key)


class HistoryStrip:
    """Last HISTORY_SECONDS of the sigh score as a line, the threshold as a dashed line, muted time shaded."""

    def __init__(self, parent, width=BAR_WIDTH, height=HISTORY_HEIGHT):
        self.w, self.h = width, height
        self.canvas = tk.Canvas(parent, width=width, height=height, bg=BG, highlightthickness=1,
                                highlightbackground=BORDER, highlightcolor=BORDER)
        self.samples = deque()  # (monotonic time, prob, muted)
        self.threshold = 0.9

    def add(self, now, prob, muted):
        self.samples.append((now, prob, muted))
        while self.samples and now - self.samples[0][0] > HISTORY_SECONDS + 0.5:
            self.samples.popleft()

    def _y(self, value):
        inner = self.h - 10
        return 5 + inner * (1.0 - min(1.0, max(0.0, value)))

    def draw(self, now):
        c = self.canvas
        c.delete("dyn")
        width = self.w
        pts = [(width * (1.0 - (now - t) / HISTORY_SECONDS), p, m) for t, p, m in self.samples]
        run_start = None
        for x, _p, m in pts:
            if m and run_start is None:
                run_start = x
            elif not m and run_start is not None:
                c.create_rectangle(max(0, run_start), 1, x, self.h, fill=MUTED_DIM, width=0, tags="dyn")
                run_start = None
        if run_start is not None:
            c.create_rectangle(max(0, run_start), 1, width, self.h, fill=MUTED_DIM, width=0, tags="dyn")
        ty = self._y(self.threshold)
        c.create_line(0, ty, width, ty, fill=TEXT2, dash=(4, 3), tags="dyn")
        flat = []
        for x, p, _m in pts:
            if x >= 0:
                flat += [x, self._y(p)]
        if len(flat) >= 4:
            c.create_line(*flat, fill=AMBER, width=2, tags="dyn", joinstyle="round")


def _make_icon_png():
    """Small generated window icon (PNG bytes). Needs pillow."""
    from PIL import Image, ImageDraw

    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((2, 2, size - 3, size - 3), radius=14, fill=CARD)
    for i, h in enumerate((14, 30, 22, 38, 18)):  # a small sound-wave motif
        x = 10 + i * 10
        d.rounded_rectangle((x, 32 - h // 2, x + 5, 32 + h // 2), radius=2, fill=PASS if i != 3 else MUTED)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class MainWindow:
    def __init__(self, root, engine, config, save_config, on_quit, on_state=None, on_language=None):
        self.root, self.engine, self.config = root, engine, config
        self.save_config, self.on_quit, self.on_state, self.on_language = save_config, on_quit, on_state, on_language
        self._shown_events = None
        self._last_test_state = "idle"
        self._spans = None  # mute spans of the last recording, re-rendered on a language change
        self._test_msg = None  # (key, fmt) or (None, text): transient message shown in the test status line
        self._texts = []  # (widget, option, key): every static text, reapplied on a language change
        self._reporter = OnceReporter(self._sink)
        root.title("PokerVoice")
        root.geometry("+80+60")
        root.resizable(False, False)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.hide)
        self._set_icon()
        self._setup_style()
        outer = tk.Frame(root, bg=BG, padx=10, pady=10)
        outer.pack(fill="both", expand=True)
        self._build_header(outer)
        self.notebook = ttk.Notebook(outer, width=CARD_WIDTH + 2)  # pane width is fixed, not the widest tab
        self.notebook.pack(fill="x", pady=(10, 0))
        self.tab_status = ttk.Frame(self.notebook, padding=(0, 10, 0, 0))
        self.tab_selftest = ttk.Frame(self.notebook, padding=(0, 10, 0, 0))
        self.tab_settings = ttk.Frame(self.notebook, padding=(0, 10, 0, 0))
        self.notebook.add(self.tab_status, text=tr("tab.status"))
        self.notebook.add(self.tab_selftest, text=tr("tab.selftest"))
        self.notebook.add(self.tab_settings, text=tr("tab.settings"))
        self._build_meters(self.tab_status)
        self._build_counters(self.tab_status)
        self._build_events(self.tab_status)
        self._build_preset(self.tab_status)
        self._build_selftest(self.tab_selftest)
        self._build_devices(self.tab_settings)
        self._build_general(self.tab_settings)
        self.refresh_devices()
        self.notebook.bind("<<NotebookTabChanged>>", lambda _e: self._fit_tab())
        self._fit_tab()
        self._tick()

    # ---- window ----------------------------------------------------------------------------

    def show(self):
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except tk.TclError:
            pass

    def hide(self):
        self.root.withdraw()

    def _fit_tab(self):
        """Size the notebook to the selected tab so a short tab does not leave empty space below it.

        The window width is fixed; only the height follows the content.
        """
        try:
            self.root.update_idletasks()
            page = self.root.nametowidget(self.notebook.select())
            self.notebook.configure(height=page.winfo_reqheight())
            self.root.update_idletasks()
            self.root.geometry(f"{WINDOW_WIDTH}x{self.root.winfo_reqheight()}")
            self._fit_key = self._current_fit_key()
        except tk.TclError:
            pass

    def _current_fit_key(self):
        page = self.root.nametowidget(self.notebook.select())
        return (str(page), page.winfo_reqheight(), bool(self._shown_error))

    def _refit_if_needed(self):
        """Content height can change after a tab was fitted (error label, wrapped result text)."""
        if self._current_fit_key() != getattr(self, "_fit_key", None):
            self._fit_tab()

    def _set_icon(self):
        try:
            data = _make_icon_png()
            self._icon = tk.PhotoImage(master=self.root, data=base64.b64encode(data).decode("ascii"))
            self.root.iconphoto(True, self._icon)
        except Exception:
            pass  # the icon is cosmetic

    # ---- theme -----------------------------------------------------------------------------

    def _setup_style(self):
        root = self.root
        root.option_add("*TCombobox*Listbox.background", CARD2)
        root.option_add("*TCombobox*Listbox.foreground", TEXT)
        root.option_add("*TCombobox*Listbox.selectBackground", PASS)
        root.option_add("*TCombobox*Listbox.selectForeground", ON_ACCENT)
        root.option_add("*TCombobox*Listbox.font", (FONT, 9))
        root.option_add("*TCombobox*Listbox.relief", "flat")
        for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont"):
            try:
                tkfont.nametofont(name, root=root).configure(family=FONT, size=9)
            except tk.TclError:
                pass
        st = ttk.Style(root)
        st.theme_use("clam")
        st.configure(".", background=BG, foreground=TEXT, fieldbackground=CARD2, bordercolor=BORDER,
                     lightcolor=BORDER, darkcolor=BORDER, troughcolor=CARD2, focuscolor=BG, font=F_BODY)
        st.configure("TFrame", background=BG)
        st.configure("TLabel", background=BG, foreground=TEXT)

        st.configure("TNotebook", background=BG, borderwidth=0, lightcolor=BG, darkcolor=BG, bordercolor=BG,
                     tabmargins=(0, 0, 0, 0))
        st.configure("TNotebook.Tab", background=CARD, foreground=TEXT2, padding=(16, 7), borderwidth=0,
                     lightcolor=CARD, darkcolor=CARD, bordercolor=BORDER, font=F_BODY)
        st.map("TNotebook.Tab", background=[("selected", BG), ("active", CARD2)], foreground=[("selected", TEXT), ("active", TEXT)],
               lightcolor=[("selected", BG)], darkcolor=[("selected", BG)], bordercolor=[("selected", BORDER)],
               expand=[("selected", (0, 0, 0, 0))], padding=[("selected", (16, 7))])

        st.configure("TButton", background=CARD2, foreground=TEXT, bordercolor=BORDER, lightcolor=CARD2, darkcolor=CARD2,
                     focuscolor=CARD2, padding=(12, 5), relief="flat", borderwidth=1)
        st.map("TButton", background=[("disabled", CARD), ("active", CARD2_HOVER)], foreground=[("disabled", DISABLED)],
               bordercolor=[("disabled", BORDER)], lightcolor=[("active", CARD2_HOVER)], darkcolor=[("active", CARD2_HOVER)])

        st.configure("TCombobox", fieldbackground=CARD2, background=CARD2, foreground=TEXT, arrowcolor=TEXT2,
                     bordercolor=BORDER, lightcolor=CARD2, darkcolor=CARD2, selectbackground=CARD2, selectforeground=TEXT,
                     padding=4, arrowsize=14)
        st.map("TCombobox", fieldbackground=[("readonly", CARD2)], selectbackground=[("readonly", CARD2)],
               selectforeground=[("readonly", TEXT)], foreground=[("readonly", TEXT)], background=[("active", CARD2_HOVER)],
               arrowcolor=[("active", TEXT)], bordercolor=[("focus", TEXT2)])

        for kind in ("TCheckbutton", "TRadiobutton"):
            st.configure("Card." + kind, background=CARD, foreground=TEXT, indicatorbackground=CARD2, indicatorforeground=ON_ACCENT,
                         upperbordercolor=BORDER_STRONG, lowerbordercolor=BORDER_STRONG, bordercolor=BORDER_STRONG, focuscolor=CARD,
                         indicatormargin=(0, 0, 6, 0), padding=(0, 2))
            st.map("Card." + kind, background=[("active", CARD)], foreground=[("disabled", DISABLED)],
                   indicatorbackground=[("disabled", CARD), ("selected", PASS)], upperbordercolor=[("selected", PASS)],
                   lowerbordercolor=[("selected", PASS)], indicatorforeground=[("selected", ON_ACCENT)])

        st.configure("Seg.Toolbutton", background=CARD2, foreground=TEXT2, bordercolor=BORDER, lightcolor=CARD2,
                     darkcolor=CARD2, focuscolor=CARD2, padding=(8, 6), anchor="center", relief="flat", borderwidth=1)
        st.map("Seg.Toolbutton", background=[("selected", PASS), ("active", CARD2_HOVER)],
               foreground=[("selected", ON_ACCENT), ("active", TEXT)],
               lightcolor=[("selected", PASS)], darkcolor=[("selected", PASS)], bordercolor=[("selected", PASS)])

        st.configure("Horizontal.TProgressbar", troughcolor=CARD2, background=TEXT2, bordercolor=CARD2, lightcolor=TEXT2,
                     darkcolor=TEXT2, thickness=8)
        st.configure("Vertical.TScrollbar", background=CARD2, troughcolor=CARD, bordercolor=CARD, arrowcolor=TEXT2,
                     lightcolor=CARD2, darkcolor=CARD2, arrowsize=12, relief="flat")
        st.map("Vertical.TScrollbar", background=[("active", CARD2_HOVER)], arrowcolor=[("active", TEXT)])

    # ---- building blocks -------------------------------------------------------------------

    def _text(self, widget, option, key):
        """Register a static text so that a language change can re-apply it."""
        widget.configure(**{option: tr(key)})
        self._texts.append((widget, option, key))

    def _label(self, parent, key=None, fg=TEXT, font=F_BODY, bg=CARD, **kw):
        kw.setdefault("anchor", "w")
        lab = tk.Label(parent, bg=bg, fg=fg, font=font, **kw)
        if key:
            self._text(lab, "text", key)
        return lab

    def _card(self, parent, title_key=None, pady=(0, 8)):
        box = tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightcolor=BORDER, highlightthickness=1)
        box.pack(fill="x", pady=pady)
        inner = tk.Frame(box, bg=CARD)
        inner.pack(fill="x", padx=CARD_PAD_X, pady=(8, 10))
        if title_key:
            self._label(inner, title_key, fg=TEXT2, font=F_SECTION).pack(fill="x", pady=(0, 6))
        return inner

    # ---- sections --------------------------------------------------------------------------

    def _build_header(self, parent):
        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x")
        left = tk.Frame(row, bg=BG)
        left.pack(side="left")
        tk.Label(left, text="PokerVoice", bg=BG, fg=TEXT2, font=F_SECTION, anchor="w").pack(fill="x")
        state_row = tk.Frame(left, bg=BG)
        state_row.pack(fill="x")
        self.lamp = tk.Canvas(state_row, width=16, height=16, bg=BG, highlightthickness=0)
        self.lamp_item = self.lamp.create_oval(2, 2, 14, 14, fill=vm.state_color("off"), outline="")
        self.lamp.pack(side="left", pady=(4, 0))
        self.state_var = tk.StringVar(value=tr("state.off"))
        tk.Label(state_row, textvariable=self.state_var, bg=BG, fg=TEXT, font=F_TITLE).pack(side="left", padx=(6, 0))
        self.power_btn = PillButton(row, tr("power.on"), self.toggle_power, fill=PASS, fg=ON_ACCENT)
        self.power_btn.pack(side="right")
        # Engine error text: normal size, at most 2 lines, packed only while there is an error.
        self._header_row = row
        self._shown_error = ""
        self.error_label = tk.Label(parent, text="", height=2, wraplength=CARD_WIDTH - 8, justify="left", anchor="nw",
                                    bg=BG, fg=MUTED, font=F_BODY)

    def _build_meters(self, parent):
        f = self._card(parent, "section.live")
        r1 = tk.Frame(f, bg=CARD)
        r1.pack(fill="x")
        self._label(r1, "meter.level", fg=TEXT2).pack(side="left")
        self.level_var = tk.StringVar()
        tk.Label(r1, textvariable=self.level_var, bg=CARD, fg=TEXT, font=F_BODY).pack(side="right")
        self.level_bar = Bar(f, color=TEXT2)  # neutral: green stays reserved for the lamp and the selected segment
        self.level_bar.canvas.pack(anchor="w", pady=(0, 2))
        r2 = tk.Frame(f, bg=CARD)
        r2.pack(fill="x")
        self._label(r2, "meter.score", fg=TEXT2).pack(side="left")
        self.prob_var = tk.StringVar()
        tk.Label(r2, textvariable=self.prob_var, bg=CARD, fg=TEXT, font=F_BODY).pack(side="right")
        self.prob_bar = Bar(f, color=AMBER)
        self.prob_bar.canvas.pack(anchor="w", pady=(0, 6))
        self.prob_bar.set_tick(vm.threshold_fraction(self.config.preset))
        self.history = HistoryStrip(f)
        self.history.threshold = vm.threshold_fraction(self.config.preset)
        self.history.canvas.pack(anchor="w")

    def _build_counters(self, parent):
        row = tk.Frame(parent, bg=BG, width=CARD_WIDTH, height=TILE_HEIGHT)
        row.pack(fill="x", pady=(0, 8))
        row.pack_propagate(False)
        self.counter_vars = {}
        self._tile_labels = {}
        for i, key in enumerate(("mutes", "muted_time", "latency", "glitches")):
            tile = tk.Frame(row, bg=CARD, width=TILE_WIDTH, height=TILE_HEIGHT, highlightbackground=BORDER,
                            highlightcolor=BORDER, highlightthickness=1)
            tile.pack_propagate(False)
            tile.place(x=i * (TILE_WIDTH + TILE_GAP), y=0)
            v = tk.StringVar(value="-")
            num = tk.Label(tile, textvariable=v, bg=CARD, fg=TEXT, font=F_BIG)
            num.pack(pady=(8, 0))
            self._label(tile, "stat." + key, fg=TEXT2, font=F_SECTION, anchor="center").pack()
            self.counter_vars[key] = v
            self._tile_labels[key] = num

    def _build_events(self, parent):
        f = self._card(parent, "section.recent")
        wrap = tk.Frame(f, bg=CARD)
        wrap.pack(fill="x")
        self.events_box = tk.Listbox(wrap, height=3, activestyle="none", exportselection=False, bg=BG, fg=TEXT,
                                     selectbackground=CARD2, selectforeground=TEXT, highlightthickness=1,
                                     highlightbackground=BORDER, highlightcolor=BORDER, relief="flat", borderwidth=0,
                                     font=F_BODY)
        # No scrollbar: the newest entry is on top and the mouse wheel scrolls the older ones (at most 10 lines).
        self.events_box.pack(fill="x", expand=True)

    def _build_preset(self, parent):
        f = self._card(parent, "section.sensitivity", pady=(0, 0))
        self.preset_var = tk.StringVar(value=self.config.preset)
        seg = tk.Frame(f, bg=CARD)
        seg.pack(fill="x")
        self._preset_buttons = {}
        for i, pid in enumerate(PRESETS):
            seg.columnconfigure(i, weight=1, uniform="seg")
            b = ttk.Radiobutton(seg, text=tr("preset." + pid), value=pid, variable=self.preset_var, command=self.on_preset,
                                style="Seg.Toolbutton")
            b.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 2, 0 if i == len(PRESETS) - 1 else 2))
            self._preset_buttons[pid] = b
        self.preset_desc = tk.Label(f, bg=CARD, fg=TEXT2, font=F_BODY, anchor="w")
        self.preset_desc.pack(fill="x", pady=(6, 0))
        self._update_preset_text()

    def _update_preset_text(self):
        for pid, b in self._preset_buttons.items():
            b.configure(text=tr("preset." + pid))
        pid = self.preset_var.get()
        self.preset_desc.configure(text=vm.preset_description(pid) if pid in PRESETS else "")

    def _build_devices(self, parent):
        card = self._card(parent, "section.devices")
        f = tk.Frame(card, bg=CARD)
        f.pack(fill="x")
        f.columnconfigure(1, weight=1)
        self.dev_vars = {}
        self.dev_boxes = {}
        for i, key in enumerate(("input", "output", "monitor")):
            self._label(f, "settings." + key, wraplength=DEVICE_LABEL_WIDTH, justify="left").grid(row=i, column=0, sticky="w", pady=3)
            v = tk.StringVar()
            box = ttk.Combobox(f, textvariable=v, state="readonly", width=1)  # width comes from the grid, not the text
            box.grid(row=i, column=1, sticky="ew", padx=(10, 0))
            box.bind("<<ComboboxSelected>>", lambda _e, k=key: self.on_device(k))
            self.dev_vars[key], self.dev_boxes[key] = v, box
        f.columnconfigure(0, minsize=DEVICE_LABEL_WIDTH)
        btn = ttk.Button(f, command=self.refresh_devices)
        self._text(btn, "text", "settings.refresh")
        btn.grid(row=3, column=1, sticky="e", pady=(6, 0))

    def _build_general(self, parent):
        f = self._card(parent, "section.general", pady=(0, 0))
        self.autostart_var = tk.BooleanVar(value=autostart.is_autostart())
        cb = ttk.Checkbutton(f, variable=self.autostart_var, command=self.on_autostart, style="Card.TCheckbutton")
        self._text(cb, "text", "settings.autostart")
        cb.pack(anchor="w")
        if os.name != "nt":
            cb.state(["disabled"])
        self.minimized_var = tk.BooleanVar(value=self.config.start_minimized)
        cb = ttk.Checkbutton(f, variable=self.minimized_var, command=self.on_minimized, style="Card.TCheckbutton")
        self._text(cb, "text", "settings.minimized")
        cb.pack(anchor="w")
        self.bypass_var = tk.BooleanVar(value=self.engine.bypass)
        cb = ttk.Checkbutton(f, variable=self.bypass_var, command=self.on_bypass, style="Card.TCheckbutton")
        self._text(cb, "text", "settings.bypass")
        cb.pack(anchor="w")
        row = tk.Frame(f, bg=CARD)
        row.pack(fill="x", pady=(8, 0))
        self._label(row, "settings.language").pack(side="left")
        self.lang_var = tk.StringVar(value=i18n.LANGUAGES[i18n.get_language()])
        self.lang_box = ttk.Combobox(row, textvariable=self.lang_var, state="readonly", width=16,
                                     values=list(i18n.LANGUAGES.values()))
        self.lang_box.pack(side="right")
        self.lang_box.bind("<<ComboboxSelected>>", lambda _e: self.on_language_selected())
        quit_btn = ttk.Button(parent, command=self.on_quit)
        self._text(quit_btn, "text", "settings.quit")
        quit_btn.pack(anchor="e", pady=(8, 0), padx=(0, CARD_PAD_X + 1))  # same right edge as the Refresh button and the comboboxes

    def _build_selftest(self, parent):
        f = self._card(parent, "section.monitor")
        self.monitor_var = tk.BooleanVar(value=self.engine.monitor)
        cb = ttk.Checkbutton(f, variable=self.monitor_var, command=self.on_monitor, style="Card.TCheckbutton")
        self._text(cb, "text", "selftest.monitor")
        cb.pack(anchor="w")
        self._label(f, "selftest.headphones", fg=TEXT2).pack(anchor="w", pady=(2, 0))

        f = self._card(parent, "section.record", pady=(0, 0))
        row = tk.Frame(f, bg=CARD)
        row.pack(fill="x")
        self.rec_btn = ttk.Button(row, command=self.on_record)
        self._text(self.rec_btn, "text", "selftest.record")
        self.rec_btn.pack(side="left")
        self.test_var = tk.StringVar(value=vm.selftest_status_text("idle", 0))
        tk.Label(row, textvariable=self.test_var, bg=CARD, fg=TEXT2, font=F_BODY, wraplength=170, justify="left",
                 anchor="w").pack(side="left", padx=10)
        self.test_bar = ttk.Progressbar(f, maximum=1.0, length=BAR_WIDTH)
        self.test_bar.pack(anchor="w", pady=10)
        row2 = tk.Frame(f, bg=CARD)
        row2.pack(fill="x")
        self.raw_btn = ttk.Button(row2, command=lambda: self.on_play("raw"), state="disabled")
        self._text(self.raw_btn, "text", "selftest.play_raw")
        self.raw_btn.pack(side="left")
        self.filt_btn = ttk.Button(row2, command=lambda: self.on_play("filtered"), state="disabled")
        self._text(self.filt_btn, "text", "selftest.play_filtered")
        self.filt_btn.pack(side="left", padx=8)
        self.spans_var = tk.StringVar()
        tk.Label(f, textvariable=self.spans_var, bg=CARD, fg=TEXT, font=F_BODY, wraplength=BAR_WIDTH, justify="left",
                 anchor="w").pack(anchor="w", pady=(10, 0))

    # ---- language --------------------------------------------------------------------------

    def on_language_selected(self):
        names = {name: code for code, name in i18n.LANGUAGES.items()}
        code = names.get(self.lang_var.get())
        if code is None or code == i18n.get_language():
            return
        self.config.language = code
        i18n.set_language(code)
        self.save_config()
        self.apply_language()
        if self.on_language is not None:
            self.on_language()

    def apply_language(self):
        """Re-render every text in the current language. Engine state, counters, tab and test results are untouched."""
        for widget, option, key in self._texts:
            widget.configure(**{option: tr(key)})
        for i, key in enumerate(("tab.status", "tab.selftest", "tab.settings")):
            self.notebook.tab(i, text=tr(key))
        self.lang_var.set(i18n.LANGUAGES[i18n.get_language()])
        self._update_preset_text()
        self.refresh_devices()
        self._shown_events = None  # event lines contain a unit
        self._shown_error = None  # force the error text to be re-rendered
        self._render_test_status()
        self._render_spans()
        self._fit_tab()

    # ---- actions ---------------------------------------------------------------------------

    def toggle_power(self):
        if self.engine.running:
            self.engine.stop()
        else:
            self.engine.start()

    def on_preset(self):
        pid = self.preset_var.get()
        if pid not in PRESETS:
            return
        self.engine.set_preset(pid)
        self.config.preset = pid
        self.save_config()
        self.prob_bar.set_tick(vm.threshold_fraction(pid))
        self.history.threshold = vm.threshold_fraction(pid)
        self._update_preset_text()

    def _device_value(self, key):
        text = self.dev_vars[key].get()
        defaults = {s for table in i18n.STRINGS.values() for s in (table["device.default_input"], table["device.default_monitor"])}
        return None if text in defaults or text == "" else text

    def on_device(self, key):
        value = self._device_value(key)
        if key == "output" and value is None:
            return
        setattr(self.config, DEVICE_ATTR[key], value)
        self.save_config()
        if self.engine.running or self.engine.error:
            self.engine.restart()

    @staticmethod
    def _safe_names(fn):
        try:
            return fn()
        except Exception:
            return []

    def refresh_devices(self):
        default_in, default_mon = tr("device.default_input"), tr("device.default_monitor")
        ins = [default_in] + self._safe_names(self.engine.list_input_devices)
        outs = self._safe_names(self.engine.list_output_devices)
        mons = [default_mon] + outs
        self.dev_boxes["input"]["values"] = ins
        self.dev_boxes["output"]["values"] = outs
        self.dev_boxes["monitor"]["values"] = mons
        self._select(self.dev_vars["input"], ins, self.config.input_device, default_in)
        self._select(self.dev_vars["output"], outs, self.config.output_device, "")
        self._select(self.dev_vars["monitor"], mons, self.config.monitor_device, default_mon)

    @staticmethod
    def _select(var, names, stored, default_label):
        """Show the dropdown entry that contains the stored (possibly partial) name."""
        if stored is None:
            var.set(default_label)
            return
        low = stored.lower()
        exact = [n for n in names if n.lower() == low]
        part = [n for n in names if low in n.lower()]
        var.set((exact or part or [stored])[0])

    def on_monitor(self):
        self.engine.set_monitor(self.monitor_var.get())

    def on_bypass(self):
        self.engine.set_bypass(self.bypass_var.get())

    def on_minimized(self):
        self.config.start_minimized = bool(self.minimized_var.get())
        self.save_config()

    def on_autostart(self):
        want = bool(self.autostart_var.get())
        try:
            autostart.set_autostart(want)
        except Exception as e:
            self.autostart_var.set(not want)
            self._set_test_msg("msg.autostart_failed", e=str(e))
            return
        self.config.autostart = want
        self.save_config()

    def on_record(self):
        if not self.engine.start_test(10):
            self._set_test_msg("msg.filter_first")
            return
        self._test_msg = None
        self._spans = None
        self.spans_var.set("")
        self.raw_btn.state(["disabled"])
        self.filt_btn.state(["disabled"])

    def on_play(self, which):
        msg = self.engine.play_test(which)
        if msg:
            self._test_msg = (None, msg)
            self.test_var.set(msg)

    def _set_test_msg(self, key, **fmt):
        self._test_msg = (key, fmt)
        self._render_test_status()

    def _render_test_status(self):
        if self._test_msg is not None:
            key, fmt = self._test_msg
            self.test_var.set(fmt if key is None else tr(key, **fmt))
        else:
            state, progress = self.engine.test_state()
            self.test_var.set(vm.selftest_status_text(state, progress))

    def _render_spans(self):
        if self._spans is None:
            return
        self.spans_var.set(tr("spans.label", spans=vm.format_spans(self._spans)))

    # ---- periodic refresh ------------------------------------------------------------------

    def _sink(self, exc_type, exc, tb):
        handler = getattr(self.root, "report_callback_exception", None)
        if handler is not None:
            handler(exc_type, exc, tb)
        else:
            print("MainWindow._tick:", exc_type.__name__, exc, file=sys.stderr)

    def _tick(self):
        """One refresh. An error in the body is reported once per distinct message; the loop always continues."""
        try:
            self._update()
        except Exception as e:
            try:
                self._reporter.report(e)
            except Exception:
                pass
        finally:
            try:
                self._after_id = self.root.after(REFRESH_MS, self._tick)
            except tk.TclError:
                pass  # root already destroyed

    def close(self):
        """Cancel the refresh loop (call before destroying the root)."""
        after_id = getattr(self, "_after_id", None)
        self._after_id = None
        if after_id is not None:
            try:
                self.root.after_cancel(after_id)
            except tk.TclError:
                pass

    def _show_error(self, text):
        if text == self._shown_error:
            return
        self._shown_error = text
        if text:
            self.error_label.configure(text=text)
            self.error_label.pack(fill="x", pady=(4, 0), after=self._header_row)
        else:
            self.error_label.pack_forget()

    def _set_tile(self, key, text):
        self.counter_vars[key].set(text)
        self._tile_labels[key].configure(font=F_BIG_SMALL if len(text) > 7 else F_BIG)

    def _update(self):
        snap = self.engine.snapshot()
        key = vm.state_key(snap)
        color = vm.state_color(key)
        self.lamp.itemconfigure(self.lamp_item, fill=color)
        self.state_var.set(vm.state_text(snap))
        self._show_error(vm.error_text(snap))
        running = bool(snap.get("running"))
        # Green only for the "Start" action; while running the pill is neutral so the lamp stays the one green signal.
        if running:
            self.power_btn.configure(text=vm.power_button_text(snap), fill=CARD2, fg=TEXT, outline=BORDER_STRONG)
        else:
            self.power_btn.configure(text=vm.power_button_text(snap), fill=PASS, fg=ON_ACCENT, outline=None)
        self.level_bar.set(vm.level_fraction(snap["level_db"]))
        self.level_var.set(vm.format_level(snap["level_db"]))
        self.prob_bar.set(snap["prob"])
        self.prob_var.set(vm.format_prob(snap["prob"]))
        now = time.monotonic()
        self.history.add(now, snap["prob"], bool(snap["muted"]))
        self.history.draw(now)
        self._set_tile("mutes", str(snap["mutes"]))
        self._set_tile("muted_time", vm.format_seconds(snap["muted_seconds"]))
        self._set_tile("latency", vm.format_latency(snap["latency_ms"]))
        self._set_tile("glitches", str(snap["drops"] + snap["underruns"]))
        if snap["events"] != self._shown_events:
            self._shown_events = snap["events"]
            self.events_box.delete(0, "end")
            for line in vm.recent_events(snap["events"], 10):
                self.events_box.insert("end", line)
        self._tick_selftest()
        self._refit_if_needed()
        if self.on_state is not None:
            self.on_state(key, snap)

    def _tick_selftest(self):
        state, progress = self.engine.test_state()
        if state == "recording" or state != self._last_test_state:
            self._test_msg = None
            self.test_var.set(vm.selftest_status_text(state, progress))
        self.test_bar.configure(value=progress if state != "idle" else 0.0)
        if state == "ready" and self._last_test_state != "ready":
            self.raw_btn.state(["!disabled"])
            self.filt_btn.state(["!disabled"])
            result = self.engine.test_result()
            if result:
                self._spans = result[3]
                self._render_spans()
        self._last_test_state = state
