"""Fake `sounddevice` module for tests (no audio hardware needed)."""
import threading
import time
import types

import numpy as np

BLOCK = 480

DEFAULT_DEVICES = [
    {"name": "Speakers (Realtek)", "hostapi": 0, "max_input_channels": 0, "max_output_channels": 2},
    {"name": "Microphone (USB Mic)", "hostapi": 1, "max_input_channels": 1, "max_output_channels": 0},
    {"name": "CABLE Output (VB-Audio Virtual Cable)", "hostapi": 1, "max_input_channels": 2, "max_output_channels": 0},
    {"name": "Speakers (Realtek)", "hostapi": 1, "max_input_channels": 0, "max_output_channels": 2},
    {"name": "CABLE Input (VB-Audio Virtual Cable)", "hostapi": 1, "max_input_channels": 0, "max_output_channels": 2},
]
DEFAULT_HOSTAPIS = [
    {"name": "MME", "default_input_device": -1, "default_output_device": 0},
    {"name": "Windows WASAPI", "default_input_device": 1, "default_output_device": 3},
]


def make_fake_sd(devices=None, hostapis=None, waveform=None, realtime=True, hold=False, fail_open=None, noise=0.01):
    """Build a fake module.

    waveform  : 1-D float32 array fed to the input stream in 480-sample blocks, then the feed stops and
                `input_done` is set. None = endless low-level noise.
    realtime  : sleep 10 ms between input blocks (False = feed as fast as the consumer allows).
    hold      : the input waits for `release.set()` before feeding its first block.
    fail_open : True = every stream constructor raises; a set of device indexes = only those devices.
    Attributes on the returned module: opened (stream list), played (device index -> list of blocks),
    input_done, release.
    """
    sd = types.ModuleType("sounddevice")
    devices = DEFAULT_DEVICES if devices is None else devices
    hostapis = DEFAULT_HOSTAPIS if hostapis is None else hostapis
    sd.query_devices = lambda: devices
    sd.query_hostapis = lambda: hostapis
    sd.WasapiSettings = lambda **kw: kw
    sd.opened, sd.played = [], {}
    sd.input_done, sd.release = threading.Event(), threading.Event()

    class CallbackStop(Exception):
        pass

    sd.CallbackStop = CallbackStop

    class _Stream:
        latency = 0.01

        def __init__(self, device, callback, finished_callback=None, **kw):
            if fail_open is True or (fail_open and device in fail_open):
                raise OSError(f"fake: cannot open device {device}")
            self.device, self.callback, self.finished_callback, self.kw = device, callback, finished_callback, kw
            self.run, self.thread, self.closed = False, None, False
            sd.opened.append(self)

        def start(self):
            self.run = True
            self.thread = threading.Thread(target=self.loop, daemon=True)
            self.thread.start()

        def stop(self):
            self.run = False
            if self.thread is not None and self.thread is not threading.current_thread():
                self.thread.join(timeout=2)

        def close(self):
            self.stop()
            self.closed = True

    class InputStream(_Stream):
        def loop(self):
            if hold:
                while self.run and not sd.release.wait(0.01):
                    pass
            if waveform is None or sd.input_done.is_set():  # a restarted stream does not replay the waveform
                rng = np.random.default_rng(0)
                while self.run:
                    block = rng.standard_normal((BLOCK, 1)).astype(np.float32) * noise
                    self.callback(block if waveform is None else block * 0, BLOCK, None, None)
                    time.sleep(0.01)
                return
            for i in range(len(waveform) // BLOCK):
                if not self.run:
                    return
                self.callback(waveform[i * BLOCK : (i + 1) * BLOCK].reshape(-1, 1).copy(), BLOCK, None, None)
                if realtime:
                    time.sleep(0.01)
            sd.input_done.set()

    class OutputStream(_Stream):
        def loop(self):
            log = sd.played.setdefault(self.device, [])
            while self.run:
                out = np.zeros((BLOCK, 1), dtype=np.float32)
                try:
                    self.callback(out, BLOCK, None, None)
                except CallbackStop:
                    log.append(out.copy())
                    if self.finished_callback:
                        self.finished_callback()
                    return
                log.append(out.copy())
                time.sleep(0.0102)  # slightly slower clock than the input

    sd.InputStream, sd.OutputStream = InputStream, OutputStream
    return sd
