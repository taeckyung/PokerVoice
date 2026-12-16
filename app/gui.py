"""Main window (tkinter + ttk). Must be created on the main thread; no Tk objects exist at import time."""
from __future__ import annotations

import os
import sys
import tkinter as tk
from tkinter import ttk

import autostart
import viewmodel as vm
from presets import PRESETS

REFRESH_MS = 50
DEFAULT_IN = "(기본 마이크)"
DEFAULT_MON = "(기본 출력 장치)"
DEVICE_ATTR = {"input": "input_device", "output": "output_device", "monitor": "monitor_device"}
BAR_WIDTH = 360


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
    """Horizontal meter on a Canvas with an optional tick mark."""

    def __init__(self, parent, width=BAR_WIDTH, height=14, color="#3b82f6"):
        self.w, self.h = width, height
        self.canvas = tk.Canvas(parent, width=width, height=height, bg="#e6e6e6", highlightthickness=0)
        self.fill = self.canvas.create_rectangle(0, 0, 0, height, fill=color, width=0)
        self.tick = self.canvas.create_line(0, 0, 0, 0, fill="#222222", width=2, state="hidden")

    def set(self, fraction):
        self.canvas.coords(self.fill, 0, 0, int(self.w * min(1.0, max(0.0, fraction))), self.h)

    def set_tick(self, fraction):
        x = int(self.w * fraction)
        self.canvas.coords(self.tick, x, 0, x, self.h)
        self.canvas.itemconfigure(self.tick, state="normal")


class MainWindow:
    def __init__(self, root, engine, config, save_config, on_quit, on_state=None):
        self.root, self.engine, self.config = root, engine, config
        self.save_config, self.on_quit, self.on_state = save_config, on_quit, on_state
        self._shown_events = None
        self._last_test_state = "idle"
        self._reporter = OnceReporter(self._sink)
        root.title("PokerVoice")
        root.geometry("+80+60")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.hide)
        outer = ttk.Frame(root, padding=8)
        outer.pack(fill="both", expand=True)
        self._build_header(outer)
        self.notebook = ttk.Notebook(outer)
        self.notebook.pack(fill="x", pady=(8, 0))
        self.tab_status = ttk.Frame(self.notebook, padding=6)
        self.tab_selftest = ttk.Frame(self.notebook, padding=6)
        self.tab_settings = ttk.Frame(self.notebook, padding=6)
        self.notebook.add(self.tab_status, text="상태")
        self.notebook.add(self.tab_selftest, text="내 목소리로 확인")
        self.notebook.add(self.tab_settings, text="설정")
        self._build_meters(self.tab_status)
        self._build_counters(self.tab_status)
        self._build_events(self.tab_status)
        self._build_preset(self.tab_status)
        self._build_selftest(self.tab_selftest)
        self._build_devices(self.tab_settings)
        self._build_bottom(self.tab_settings)
        self.refresh_devices()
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

    # ---- sections --------------------------------------------------------------------------

    @staticmethod
    def _section(parent, title):
        f = ttk.LabelFrame(parent, text=title, padding=5)
        f.pack(fill="x", pady=(0, 6))
        return f

    def _build_header(self, parent):
        row = ttk.Frame(parent)
        row.pack(fill="x")
        self.lamp = tk.Canvas(row, width=34, height=34, highlightthickness=0)
        self.lamp_item = self.lamp.create_oval(3, 3, 31, 31, fill=vm.state_color("off"), outline="")
        self.lamp.pack(side="left")
        self.state_var = tk.StringVar(value="꺼짐")
        ttk.Label(row, textvariable=self.state_var, font=("", 14, "bold")).pack(side="left", padx=8)
        self.power_btn = ttk.Button(row, text="켜기", width=7, command=self.toggle_power)
        self.power_btn.pack(side="right")
        # Engine error text: normal size, at most 2 lines, packed only while there is an error.
        self._header_row = row
        self._shown_error = ""
        self.error_label = tk.Label(parent, text="", height=2, wraplength=BAR_WIDTH, justify="left", anchor="nw",
                                    foreground="#b02a2a")

    def _build_meters(self, parent):
        f = self._section(parent, "실시간")
        r1 = ttk.Frame(f)
        r1.pack(fill="x")
        ttk.Label(r1, text="입력 레벨").pack(side="left")
        self.level_var = tk.StringVar()
        ttk.Label(r1, textvariable=self.level_var).pack(side="right")
        self.level_bar = Bar(f)
        self.level_bar.canvas.pack(anchor="w", pady=(0, 4))
        r2 = ttk.Frame(f)
        r2.pack(fill="x")
        ttk.Label(r2, text="한숨 확률 (검은 선 = 차단 기준)").pack(side="left")
        self.prob_var = tk.StringVar()
        ttk.Label(r2, textvariable=self.prob_var).pack(side="right")
        self.prob_bar = Bar(f, color="#e0912f")
        self.prob_bar.canvas.pack(anchor="w")
        self.prob_bar.set_tick(vm.threshold_fraction(self.config.preset))

    def _build_counters(self, parent):
        f = self._section(parent, "통계")
        self.counter_vars = {}
        names = ("차단 횟수", "차단된 시간", "지연", "끊김")
        for i, name in enumerate(names):
            r, c = divmod(i, 2)
            ttk.Label(f, text=name).grid(row=r, column=c * 2, sticky="w")
            v = tk.StringVar(value="-")
            ttk.Label(f, textvariable=v).grid(row=r, column=c * 2 + 1, sticky="w", padx=(6, 14))
            self.counter_vars[name] = v

    def _build_events(self, parent):
        f = self._section(parent, "최근 차단 (최대 10개)")
        self.events_box = tk.Listbox(f, height=3, activestyle="none", exportselection=False)
        sb = ttk.Scrollbar(f, orient="vertical", command=self.events_box.yview)
        self.events_box.configure(yscrollcommand=sb.set)
        self.events_box.pack(side="left", fill="x", expand=True)
        sb.pack(side="right", fill="y")

    def _build_preset(self, parent):
        f = self._section(parent, "민감도")
        self.preset_var = tk.StringVar(value=self.config.preset)
        for pid, label in vm.preset_labels():
            ttk.Radiobutton(f, text=label, value=pid, variable=self.preset_var, command=self.on_preset).pack(anchor="w")

    def _build_devices(self, parent):
        f = self._section(parent, "장치")
        f.columnconfigure(1, weight=1)
        self.dev_vars = {}
        self.dev_boxes = {}
        rows = (("input", "마이크"), ("output", "출력(가상 케이블)"), ("monitor", "모니터(내 귀로 듣기)"))
        for i, (key, label) in enumerate(rows):
            ttk.Label(f, text=label).grid(row=i, column=0, sticky="w", pady=2)
            v = tk.StringVar()
            box = ttk.Combobox(f, textvariable=v, state="readonly", width=30)
            box.grid(row=i, column=1, sticky="ew", padx=(8, 0))
            box.bind("<<ComboboxSelected>>", lambda _e, k=key: self.on_device(k))
            self.dev_vars[key], self.dev_boxes[key] = v, box
        ttk.Button(f, text="새로고침", command=self.refresh_devices).grid(row=3, column=1, sticky="e", pady=(4, 0))

    def _build_selftest(self, parent):
        self.monitor_var = tk.BooleanVar(value=self.engine.monitor)
        ttk.Checkbutton(parent, text="실시간으로 듣기", variable=self.monitor_var, command=self.on_monitor).pack(anchor="w")
        ttk.Label(parent, text="헤드폰을 써야 합니다.", foreground="#666666").pack(anchor="w")
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=(8, 0))
        self.rec_btn = ttk.Button(row, text="10초 녹음 테스트", command=self.on_record)
        self.rec_btn.pack(side="left")
        self.test_var = tk.StringVar(value=vm.selftest_status_text("idle", 0))
        ttk.Label(row, textvariable=self.test_var, wraplength=200).pack(side="left", padx=8)
        self.test_bar = ttk.Progressbar(parent, maximum=1.0, length=BAR_WIDTH)
        self.test_bar.pack(anchor="w", pady=6)
        row2 = ttk.Frame(parent)
        row2.pack(fill="x")
        self.raw_btn = ttk.Button(row2, text="원본 듣기", command=lambda: self.on_play("raw"), state="disabled")
        self.raw_btn.pack(side="left")
        self.filt_btn = ttk.Button(row2, text="필터 후 듣기", command=lambda: self.on_play("filtered"), state="disabled")
        self.filt_btn.pack(side="left", padx=6)
        self.spans_var = tk.StringVar()
        ttk.Label(parent, textvariable=self.spans_var, wraplength=BAR_WIDTH).pack(anchor="w", pady=(8, 0))

    def _build_bottom(self, parent):
        f = ttk.Frame(parent)
        f.pack(fill="x", pady=(6, 0))
        self.autostart_var = tk.BooleanVar(value=autostart.is_autostart())
        cb = ttk.Checkbutton(f, text="Windows 시작 시 실행", variable=self.autostart_var, command=self.on_autostart)
        cb.pack(anchor="w")
        if os.name != "nt":
            cb.state(["disabled"])
        self.minimized_var = tk.BooleanVar(value=self.config.start_minimized)
        ttk.Checkbutton(f, text="시작할 때 창 숨기기", variable=self.minimized_var, command=self.on_minimized).pack(anchor="w")
        self.bypass_var = tk.BooleanVar(value=self.engine.bypass)
        ttk.Checkbutton(f, text="바이패스 (필터 없이 그대로 통과)", variable=self.bypass_var, command=self.on_bypass).pack(anchor="w")
        ttk.Button(f, text="종료", command=self.on_quit).pack(anchor="e")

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

    def _device_value(self, key):
        text = self.dev_vars[key].get()
        return None if text in (DEFAULT_IN, DEFAULT_MON, "") else text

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
        ins = [DEFAULT_IN] + self._safe_names(self.engine.list_input_devices)
        outs = self._safe_names(self.engine.list_output_devices)
        mons = [DEFAULT_MON] + outs
        self.dev_boxes["input"]["values"] = ins
        self.dev_boxes["output"]["values"] = outs
        self.dev_boxes["monitor"]["values"] = mons
        self._select(self.dev_vars["input"], ins, self.config.input_device, DEFAULT_IN)
        self._select(self.dev_vars["output"], outs, self.config.output_device, "")
        self._select(self.dev_vars["monitor"], mons, self.config.monitor_device, DEFAULT_MON)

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
            self.test_var.set(f"자동 실행 설정 실패: {e}")
            return
        self.config.autostart = want
        self.save_config()

    def on_record(self):
        if not self.engine.start_test(10):
            self.test_var.set("먼저 필터를 켜세요.")
            return
        self.spans_var.set("")
        self.raw_btn.state(["disabled"])
        self.filt_btn.state(["disabled"])

    def on_play(self, which):
        msg = self.engine.play_test(which)
        if msg:
            self.test_var.set(msg)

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

    def _update(self):
        snap = self.engine.snapshot()
        key = vm.state_key(snap)
        self.lamp.itemconfigure(self.lamp_item, fill=vm.state_color(key))
        self.state_var.set(vm.state_text(snap))
        self._show_error(vm.error_text(snap))
        self.power_btn.configure(text=vm.power_button_text(snap))
        self.level_bar.set(vm.level_fraction(snap["level_db"]))
        self.level_var.set(vm.format_level(snap["level_db"]))
        self.prob_bar.set(snap["prob"])
        self.prob_var.set(vm.format_prob(snap["prob"]))
        cv = self.counter_vars
        cv["차단 횟수"].set(f"{snap['mutes']}회")
        cv["차단된 시간"].set(vm.format_seconds(snap["muted_seconds"]))
        cv["지연"].set(vm.format_latency(snap["latency_ms"]))
        cv["끊김"].set(vm.format_glitches(snap["drops"], snap["underruns"]))
        if snap["events"] != self._shown_events:
            self._shown_events = snap["events"]
            self.events_box.delete(0, "end")
            for line in vm.recent_events(snap["events"], 10):
                self.events_box.insert("end", line)
        self._tick_selftest()
        if self.on_state is not None:
            self.on_state(key, snap)

    def _tick_selftest(self):
        state, progress = self.engine.test_state()
        if state == "recording" or state != self._last_test_state:
            self.test_var.set(vm.selftest_status_text(state, progress))
        self.test_bar.configure(value=progress if state != "idle" else 0.0)
        if state == "ready" and self._last_test_state != "ready":
            self.raw_btn.state(["!disabled"])
            self.filt_btn.state(["!disabled"])
            result = self.engine.test_result()
            if result:
                self.spans_var.set("차단된 구간: " + vm.format_spans(result[3]))
        self._last_test_state = state
