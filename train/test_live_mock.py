"""Exercise pokervoice.run_live with a fake sounddevice (no audio hardware on the build host)."""
import os
import sys
import threading
import time
import types

import numpy as np

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "app"))

fake = types.ModuleType("sounddevice")
DEVICES = [
    {"name": "Speakers (Realtek)", "hostapi": 0, "max_input_channels": 0, "max_output_channels": 2},
    {"name": "Microphone (USB Mic)", "hostapi": 1, "max_input_channels": 1, "max_output_channels": 0},
    {"name": "CABLE Output (VB-Audio Virtual Cable)", "hostapi": 1, "max_input_channels": 2, "max_output_channels": 0},
    {"name": "Speakers (Realtek)", "hostapi": 1, "max_input_channels": 0, "max_output_channels": 2},
    {"name": "CABLE Input (VB-Audio Virtual Cable)", "hostapi": 1, "max_input_channels": 0, "max_output_channels": 2},
]
fake.query_devices = lambda: DEVICES
fake.query_hostapis = lambda: [
    {"name": "MME", "default_input_device": -1, "default_output_device": 0},
    {"name": "Windows WASAPI", "default_input_device": 1, "default_output_device": 3},
]
fake.WasapiSettings = lambda **kw: kw
opened, played = [], []


class _Stream:
    latency = 0.01

    def __init__(self, device, callback, **kw):
        self.device, self.callback, self.kw = device, callback, kw
        opened.append(self)

    def __enter__(self):
        self.run = True
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *a):
        self.run = False
        self.thread.join()


class InputStream(_Stream):
    def loop(self):
        rng = np.random.default_rng(0)
        while self.run:
            self.callback(rng.standard_normal((480, 1)).astype(np.float32) * 0.01, 480, None, None)
            time.sleep(0.01)


class OutputStream(_Stream):
    def loop(self):
        while self.run:
            out = np.zeros((480, 1), dtype=np.float32)
            self.callback(out, 480, None, None)
            played.append(out)
            time.sleep(0.0102)  # slightly slower clock than the input


fake.InputStream, fake.OutputStream = InputStream, OutputStream
sys.modules["sounddevice"] = fake

import pokervoice  # noqa: E402

sys.argv = ["pokervoice.py", "--threshold", "1.1"]  # never mute: this checks plumbing only
threading.Thread(target=lambda: (time.sleep(3), os.kill(os.getpid(), 2)), daemon=True).start()
pokervoice.main()
print("devices picked:", [DEVICES[s.device]["name"] for s in opened])
nonzero = sum(bool(np.any(p)) for p in played)
print(f"output blocks {len(played)}, carrying audio {nonzero}")
assert [s.device for s in opened] == [1, 4] and nonzero > 0.9 * len(played) - 5
print("ok")
