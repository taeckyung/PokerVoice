"""Planner's check: run the real Tk window on a virtual display against the fake audio module.

Usage: DISPLAY=:99 python train/gui_smoke.py <lang>   (en, ko, zh, ja; default en)

Not part of the unit tests (needs DISPLAY). Saves demo/ui_<lang>_status.png, ui_<lang>_check.png and
ui_<lang>_settings.png, switches the language once at runtime, prints the window size per tab, the number of
Tk callback errors and DONE. Note: the host Tk has no Xft, so CJK glyphs do not render in the screenshots
(sizes are still measured).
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
import i18n  # noqa: E402
from engine import Engine  # noqa: E402
from fake_sd import make_fake_sd  # noqa: E402
from gui import MainWindow  # noqa: E402

MAX_W, MAX_H = 480, 640
lang = sys.argv[1] if len(sys.argv) > 1 else "en"
if lang not in i18n.LANGUAGES:
    sys.exit(f"unknown language {lang!r}; choose one of {', '.join(i18n.LANGUAGES)}")
os.environ["POKERVOICE_CONFIG"] = os.path.join(os.environ.get("TMPDIR", "."), "gui_smoke_config.json")
i18n.set_language(lang)
cfg = config_mod.Config(preset="safe", language=lang)
engine = Engine(common.MODEL, cfg, sd=make_fake_sd(waveform=common.load_demo()))
engine.start()
root = tk.Tk()
errors = []
root.report_callback_exception = lambda *a: errors.append(a)
win = MainWindow(root, engine, cfg, lambda: config_mod.save(cfg), root.destroy)
TABS = ("status", "check", "settings")
sizes = {}


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        time.sleep(0.01)


def shot(tab):
    win.notebook.select(TABS.index(tab))
    pump(0.4)
    root.update()
    x, y, w, h = root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h), xdisplay=os.environ["DISPLAY"]).save(
        os.path.join(ROOT, "demo", f"ui_{lang}_{tab}.png"))
    return w, h


def measure(label):
    for i, tab in enumerate(TABS):
        win.notebook.select(i)
        pump(0.2)
        sizes[(label, tab)] = (root.winfo_width(), root.winfo_height())
        print(f"size {label} {tab}: {sizes[(label, tab)][0]} x {sizes[(label, tab)][1]}")


pump(3.0)
win.on_record()  # 10 s self-test while the demo plays (sigh at 4.6 s, groan at 10 s)
pump(4.5)
shot("status")  # score history now holds the first mute
pump(5.5)
print("after record:", engine.test_state(), "| spans:", win._spans)
shot("check")
shot("settings")
measure(lang)

# one language switch at runtime: counters, selected tab and test results must survive
other = "ko" if lang == "en" else "en"
win.notebook.select(1)
pump(0.2)
before = engine.snapshot()["mutes"], win.notebook.index("current"), win._spans
win.lang_var.set(i18n.LANGUAGES[other])
win.on_language_selected()
after = engine.snapshot()["mutes"], win.notebook.index("current"), win._spans
print(f"switch {lang} -> {other}: mutes {before[0]} -> {after[0]}, tab {before[1]} -> {after[1]}, "
      f"spans kept {before[2] == after[2]}, config.language={cfg.language}")
pump(0.5)
measure(other)

worst = max(sizes.values(), key=lambda s: (s[0] > MAX_W or s[1] > MAX_H, s[0] * s[1]))
print("max size", worst, "within limit:", all(w <= MAX_W and h <= MAX_H for w, h in sizes.values()))
print("tk errors:", len(errors))
for e in errors[:3]:
    print("  ", e[0].__name__, e[1])
engine.stop()
win.close()
root.destroy()
print("DONE")
