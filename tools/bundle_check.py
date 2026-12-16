"""Planner's check, run by the bundled Windows Python (under Wine or on Windows): every import the app needs."""
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "app"))
out = open(os.path.join(here, "bundle_check.txt"), "w", encoding="utf-8")


def p(*a):
    out.write(" ".join(str(x) for x in a) + "\n")
    out.flush()


p("python", sys.version.split()[0], sys.platform, sys.executable)
import numpy as np  # noqa: E402

p("numpy", np.__version__)
import onnxruntime  # noqa: E402

p("onnxruntime", onnxruntime.__version__)
import core  # noqa: E402

proc = core.Processor(os.path.join(here, "app", "sigh.onnx"), rate=48000)
for _ in range(100):
    y = proc.process(np.zeros(480, dtype=np.float32))
p("processor ok, prob", round(float(proc.prob), 4), "block", y.shape)
import tkinter as tk  # noqa: E402
from tkinter import ttk  # noqa: E402

root = tk.Tk()
ttk.Label(root, text="한글 테스트").pack()
root.update()
p("tk", root.tk.call("info", "patchlevel"), "screen", root.winfo_screenwidth())
root.destroy()
import PIL  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

p("pillow", PIL.__version__)
try:
    import sounddevice as sd

    p("sounddevice", sd.__version__, "portaudio", sd.get_portaudio_version()[1], "devices", len(sd.query_devices()))
except Exception as e:  # noqa: BLE001
    p("sounddevice FAILED", type(e).__name__, e)
try:
    import pystray

    p("pystray backend", pystray.Icon.__module__)
except Exception as e:  # noqa: BLE001
    p("pystray FAILED", type(e).__name__, e)
import autostart  # noqa: E402
import config  # noqa: E402

p("config path", config.config_path())
p("autostart command", autostart.build_command())
import winreg  # noqa: E402,F401
import ctypes  # noqa: E402

p("ctypes shell32", bool(ctypes.windll.shell32.ShellExecuteExW))
p("DONE")
