"""Planner's check: run the real Tk window on a virtual display against the fake audio module.

Not part of the unit tests (needs DISPLAY). Saves screenshots to demo/.
"""
import os
import sys
import time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "tests"))
import common  # noqa: E402  (adds app/ and tests/ to sys.path)
import tkinter as tk  # noqa: E402

from PIL import ImageGrab  # noqa: E402

import config as config_mod  # noqa: E402
from engine import Engine  # noqa: E402
from fake_sd import make_fake_sd  # noqa: E402
from gui import MainWindow  # noqa: E402

os.environ["POKERVOICE_CONFIG"] = os.path.join(os.environ.get("TMPDIR", "."), "gui_smoke_config.json")
cfg = config_mod.Config()
cfg.preset = sys.argv[1] if len(sys.argv) > 1 else "fast"
sd = make_fake_sd(waveform=common.load_demo())
engine = Engine(common.MODEL, cfg, sd=sd)
engine.start()
root = tk.Tk()
import tkinter.font as tkfont  # noqa: E402

for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):  # host X fonts lack Korean glyphs
    tkfont.nametofont(name).configure(family="NanumGothic", size=9)
errors = []
root.report_callback_exception = lambda *a: errors.append(a)
states = []
win = MainWindow(root, engine, cfg, lambda: config_mod.save(cfg), root.destroy, on_state=lambda k, s: states.append(k))


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        time.sleep(0.01)


def shot(name):
    root.update()
    x, y, w, h = root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h), xdisplay=os.environ["DISPLAY"]).save(os.path.join(ROOT, "demo", name))
    return w, h


pump(3.0)
win.on_record()  # 10 s self-test while the demo plays (sigh at 4.6 s, groan at 10 s)
pump(2.2)
print("size", shot("gui_recording.png"), "state", engine.test_state())
pump(9.0)
print("after record:", engine.test_state(), "| spans:", win.spans_var.get())
print("play raw ->", engine.play_test("raw"))
win.preset_var.set("safe")
win.on_preset()
win.monitor_var.set(True)
win.on_monitor()
pump(1.0)
print("size", shot("gui_after_test.png"))
snap = engine.snapshot()
print({k: snap[k] for k in ("running", "error", "mutes", "muted_seconds", "drops", "underruns", "monitor")})
sizes = {}
for idx, name in enumerate(("gui_tab_status.png", "gui_tab_selftest.png", "gui_tab_settings.png")):
    win.notebook.select(idx)
    pump(0.4)
    sizes[name] = shot(name)
    print("tab", idx, name, "size", sizes[name])
print("window size", (root.winfo_width(), root.winfo_height()), "| max tab height", max(h for _w, h in sizes.values()))
win.notebook.select(0)
print("states seen:", sorted(set(states)), "| ticks:", len(states), "| preset:", cfg.preset, "| tk errors:", len(errors))
for e in errors[:3]:
    print("  ", e[0].__name__, e[1])
win.hide()
pump(0.3)
win.show()
pump(0.3)
win.toggle_power()
pump(0.3)
print("after power off:", engine.snapshot()["running"], win.state_var.get(), win.power_btn.cget("text"))
engine.stop()
win.close()
root.destroy()
