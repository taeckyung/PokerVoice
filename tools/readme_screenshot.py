"""Make the README screenshot: the real window fed by a fake microphone playing demo/demo_before.wav.

Run with the bundled Windows Python (Wine or Windows) from the repo root: readme_screenshot.py [tab] [lang]. Writes docs/shot_geometry.txt
(x y w h of the window) once the first sigh is being muted, then keeps the window alive for a few seconds
so an external screen grab can capture it.
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import common  # noqa: E402
import tkinter as tk  # noqa: E402

import config as config_mod  # noqa: E402
import i18n  # noqa: E402
from engine import Engine  # noqa: E402
from fake_sd import make_fake_sd  # noqa: E402
from gui import MainWindow  # noqa: E402

tab = int(sys.argv[1]) if len(sys.argv) > 1 else 0
lang = sys.argv[2] if len(sys.argv) > 2 else "en"  # usage: readme_screenshot.py [tab] [en|ko|zh|ja]
if lang not in i18n.LANGUAGES:
    sys.exit(f"unknown language {lang!r}; choose one of {', '.join(i18n.LANGUAGES)}")
i18n.set_language(lang)
cfg = config_mod.Config(language=lang)
sd = make_fake_sd(waveform=common.load_demo())

# The fake input and output run on two unsynchronised sleep() clocks, which piles up glitch counts on hosts
# with coarse timers (Wine). For the picture, clock the output from the input: one output block per input block.
import threading  # noqa: E402

import numpy as np  # noqa: E402

_ticks = threading.Semaphore(0)
_in_init = sd.InputStream.__init__


def _clocked_in_init(self, device, callback, finished_callback=None, **kw):
    def cb(*args):
        callback(*args)
        _ticks.release()

    _in_init(self, device, cb, finished_callback, **kw)


def _clocked_out_loop(self):
    while self.run:
        if not _ticks.acquire(timeout=0.05):
            continue
        out = np.zeros((480, 1), dtype=np.float32)
        try:
            self.callback(out, 480, None, None)
        except sd.CallbackStop:
            if self.finished_callback:
                self.finished_callback()
            return


sd.InputStream.__init__ = _clocked_in_init
sd.OutputStream.loop = _clocked_out_loop
engine = Engine(common.MODEL, cfg, sd=sd)
engine.start()
root = tk.Tk()
win = MainWindow(root, engine, cfg, lambda: None, root.destroy)
root.geometry("+80+80")
root.update()


def pump(seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        if until and until():
            return True
        time.sleep(0.01)
    return False


if tab == 1:
    pump(3.0)
    win.on_record()
    pump(11.0)
else:
    pump(8.0)  # past the first sigh so the recent-mutes list has an entry
    pump(25.0, until=lambda: engine.snapshot()["muted"])  # stop while the next one is being muted
    pump(0.25)
win.notebook.select(tab)
root.update()
with open(os.path.join(ROOT, "docs", "shot_geometry.txt"), "w") as f:
    f.write(f"{root.winfo_rootx()} {root.winfo_rooty()} {root.winfo_width()} {root.winfo_height()} {engine.snapshot()['muted']}\n")
pump(0.6 if tab == 0 else 4.0)
open(os.path.join(ROOT, "docs", "shot_done.txt"), "w").write("done\n")
pump(6.0)
engine.stop()
root.destroy()
