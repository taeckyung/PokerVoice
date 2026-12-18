"""Audio engine: mic -> Processor -> cable output (and optionally a monitor output).

No tkinter / pystray here. The UI thread reads snapshot(); the audio callbacks only touch plain
attributes and deques (no locks, no logging), so the UI can never stall the audio path.
"""
from __future__ import annotations

import math
import os
import threading
import time
from collections import deque

import numpy as np

from core import Processor
from i18n import tr
from presets import PRESETS, gate_kwargs

RATE = 48000
BLOCK = RATE // 100  # 10 ms
QUEUE_CAP = 3  # blocks allowed to pile up between mic and an output (separate device clocks)
MAX_EVENTS = 50
BLOCK_S = BLOCK / RATE
AUTO_MIC_EXCLUDE = "CABLE"  # an automatically chosen microphone never has this in its name


def render_error(key, fmt):
    """User-facing text for an error key. `kind` and `hint` are i18n keys resolved in the active language."""
    fmt = dict(fmt)
    if "kind" in fmt:
        fmt["kind"] = tr("kind." + fmt["kind"])
    if "hint" in fmt:
        fmt["hint"] = tr(fmt["hint"]) if fmt["hint"] else ""
    return tr(key, **fmt)


class DeviceError(Exception):
    """A user-facing device problem. The text is rendered when read, so it follows the active language."""

    def __init__(self, key, **fmt):
        super().__init__(key)
        self.key, self.fmt = key, fmt

    def __str__(self):
        return render_error(self.key, self.fmt)


def is_windows():
    return os.name == "nt"


def _candidates(sd, want_input):
    """Yield (index, device dict) of usable devices: WASAPI only when that host API exists."""
    key = "max_input_channels" if want_input else "max_output_channels"
    apis = sd.query_hostapis()
    wasapi = [i for i, h in enumerate(apis) if "WASAPI" in h["name"]]
    for i, d in enumerate(sd.query_devices()):
        if d[key] < 1 or (wasapi and d["hostapi"] not in wasapi):
            continue
        yield i, d, apis[d["hostapi"]]


def find_device(sd, name, want_input):
    """Index of the device whose name matches `name` (exact first, then substring); None = default device."""
    kind = "input" if want_input else "output"
    default_key = "default_input_device" if want_input else "default_output_device"
    if name is None:
        for i, d, api in _candidates(sd, want_input):
            if i == api[default_key]:
                if not (want_input and AUTO_MIC_EXCLUDE in d["name"]):
                    return i
                # Installing VB-Cable can make Windows default to "CABLE Output": never use it as the automatic mic.
                for j, d2, _api2 in _candidates(sd, True):
                    if AUTO_MIC_EXCLUDE not in d2["name"]:
                        return j
                raise DeviceError("error.default_is_cable", kind=kind)
        raise DeviceError("error.default_not_found", kind=kind)
    low, partial = name.lower(), None
    for i, d, _api in _candidates(sd, want_input):
        dn = d["name"].lower()
        if dn == low:
            return i
        if low in dn and partial is None:
            partial = i
    if partial is None:
        raise DeviceError("error.device_not_found", kind=kind, name=name, hint="hint.cable" if "cable" in low else "")
    return partial


def list_devices(sd, want_input):
    """Unique device names for the UI dropdowns."""
    seen = []
    for _i, d, _api in _candidates(sd, want_input):
        if d["name"] not in seen:
            seen.append(d["name"])
    return seen


class Engine:
    def __init__(self, model_path, config, sd=None):
        self.model_path = model_path
        self.config = config
        self._sd = sd
        self.monitor = False
        self.bypass = False
        self._error = None  # (key, fmt) rendered on read, or (None, text)
        self._lock = threading.RLock()  # start/stop only; never taken in callbacks
        self._running = False
        self._proc = None
        self._streams = []
        self._latency_ms = 0.0
        self._play_stream = None
        self._playing = False
        self._test_state = "idle"
        self._rec_raw = self._rec_out = self._rec_flags = None
        self._rec_blocks = self._rec_pos = 0
        self._init_stats()

    # ---- helpers -------------------------------------------------------------------------

    @property
    def error(self):
        """Current error text in the active language, or None."""
        err = self._error
        if err is None:
            return None
        key, fmt = err
        return fmt if key is None else render_error(key, fmt)

    @error.setter
    def error(self, value):
        self._error = None if value is None else (None, str(value))

    def _get_sd(self):
        if self._sd is None:
            try:
                import sounddevice
            except Exception as e:  # ImportError, or OSError when PortAudio is missing
                raise DeviceError("error.sd_import", e=str(e)) from e
            self._sd = sounddevice
        return self._sd

    def _stream_kw(self, sd):
        extra = sd.WasapiSettings(auto_convert=True) if is_windows() else None
        return dict(samplerate=RATE, blocksize=BLOCK, channels=1, dtype="float32", latency="low", extra_settings=extra)

    def _init_stats(self):
        """Counters live as long as the Engine object: restarting streams must not reset them."""
        self._blocks = 0
        self._was_muted = False
        self._mute_start = 0
        self._mute_start_epoch = 0.0
        self._muted_blocks = 0
        self._mutes = 0
        self._events = deque(maxlen=MAX_EVENTS)
        self._events_copy = []
        self._level_db = -120.0
        self._drops_cable = self._drops_mon = 0
        self._under_cable = self._under_mon = 0
        self._cable_q = deque()
        self._mon_q = None

    def _close_open_mute(self):
        """A mute still open when the streams stop is recorded as an event ending now."""
        if self._was_muted:
            self._events.append((self._mute_start_epoch, (self._blocks - self._mute_start) * BLOCK_S))
            self._was_muted = False

    def _copy_events(self):
        # The audio callback may append while we copy; deque iteration then raises RuntimeError.
        for _ in range(5):
            try:
                self._events_copy = list(self._events)
                break
            except RuntimeError:
                continue
        return self._events_copy

    def list_input_devices(self):
        return list_devices(self._get_sd(), True)

    def list_output_devices(self):
        return list_devices(self._get_sd(), False)

    # ---- lifecycle -----------------------------------------------------------------------

    @property
    def running(self):
        return self._running

    def start(self):
        with self._lock:
            if self._running:
                return
            self.error = None
            try:
                sd = self._get_sd()
                dev_in = find_device(sd, self.config.input_device, True)
                dev_out = find_device(sd, self.config.output_device, False)
                dev_mon = find_device(sd, self.config.monitor_device, False) if self.monitor else None
                self._close_open_mute()
                self._cable_q = deque()
                self._mon_q = None
                self._proc = Processor(self.model_path, rate=RATE, **gate_kwargs(self.config.preset))
                self._proc.bypass = self.bypass
                if self.monitor:
                    self._mon_q = deque()
                kw = self._stream_kw(sd)
                s_in = sd.InputStream(device=dev_in, callback=self._on_in, **kw)
                self._streams = [s_in]
                s_out = sd.OutputStream(device=dev_out, callback=self._make_out_cb(self._cable_q, "cable"), **kw)
                self._streams.append(s_out)
                s_mon = None
                if self.monitor:
                    s_mon = sd.OutputStream(device=dev_mon, callback=self._make_out_cb(self._mon_q, "mon"), **kw)
                    self._streams.append(s_mon)
                self._latency_ms = (float(s_in.latency) + float(s_out.latency)) * 1000.0
                s_out.start()
                if s_mon is not None:
                    s_mon.start()
                s_in.start()  # last: output queues exist before the first block arrives
                self._running = True
            except DeviceError as e:
                self._fail(e.key, **e.fmt)
            except Exception as e:
                self._fail("error.start_failed", e=str(e))

    def _close_streams(self):
        streams, self._streams = self._streams, []
        for s in streams:
            try:
                s.stop()
            except Exception:
                pass
            try:
                s.close()
            except Exception:
                pass

    def _fail(self, key, **fmt):
        self._running = False
        self._close_streams()
        self._mon_q = None
        self._error = (key, fmt)

    def stop(self):
        with self._lock:
            self._running = False
            self._close_streams()
            self._close_open_mute()
            self._mon_q = None
            self.error = None
        self.stop_playback()

    def restart(self):
        self.stop()
        self.start()

    # ---- controls ------------------------------------------------------------------------

    def set_bypass(self, on):
        self.bypass = bool(on)
        if self._proc is not None:
            self._proc.bypass = self.bypass

    def set_monitor(self, on):
        on = bool(on)
        if on == self.monitor:
            return
        self.monitor = on
        if self._running:
            self.restart()

    def set_preset(self, preset_id):
        if preset_id not in PRESETS:
            raise ValueError(f"unknown preset {preset_id!r}")
        self.config.preset = preset_id
        if self._proc is not None:
            g = self._proc.gate
            for k, v in gate_kwargs(preset_id).items():
                setattr(g, k, v)

    # ---- audio callbacks -----------------------------------------------------------------

    def _on_in(self, indata, frames, t, status):
        proc = self._proc
        if proc is None:
            return
        x = indata[:, 0].copy()
        out = proc.process(x)
        muted = proc.gate.muted and not proc.bypass
        n = self._blocks
        self._level_db = 20.0 * math.log10(max(float(np.sqrt(np.mean(x * x))), 1e-6))
        if muted:
            self._muted_blocks += 1
            if not self._was_muted:
                self._mutes += 1
                self._mute_start = n
                self._mute_start_epoch = time.time()
        elif self._was_muted:
            self._events.append((self._mute_start_epoch, (n - self._mute_start) * BLOCK_S))
        self._was_muted = muted
        self._blocks = n + 1

        if self._test_state == "recording":
            i = self._rec_pos
            if i < self._rec_blocks:
                s = i * BLOCK
                self._rec_raw[s : s + len(x)] = x
                self._rec_out[s : s + len(x)] = out
                self._rec_flags[i] = muted
                self._rec_pos = i + 1
                if self._rec_pos >= self._rec_blocks:
                    self._test_state = "ready"

        q = self._cable_q
        q.append(out)
        while len(q) > QUEUE_CAP:
            try:
                q.popleft()
            except IndexError:
                break
            self._drops_cable += 1
        mq = self._mon_q
        if mq is not None:
            mq.append(out)
            while len(mq) > QUEUE_CAP:
                try:
                    mq.popleft()
                except IndexError:
                    break
                self._drops_mon += 1

    def _make_out_cb(self, q, which):
        def on_out(outdata, frames, t, status):
            try:
                outdata[:, 0] = q.popleft()
            except IndexError:
                outdata.fill(0)
                if which == "cable":
                    self._under_cable += 1
                else:
                    self._under_mon += 1

        return on_out

    # ---- stats ---------------------------------------------------------------------------

    def snapshot(self):
        proc = self._proc
        muted = bool(proc.gate.muted and not proc.bypass) if proc is not None else False
        return {
            "running": self._running,
            "error": self.error,
            "prob": proc.prob if proc is not None else 0.0,
            "muted": muted,
            "bypass": self.bypass,
            "level_db": self._level_db,
            "mutes": self._mutes,
            "muted_seconds": self._muted_blocks * BLOCK_S,
            "drops": self._drops_cable + self._drops_mon,
            "underruns": self._under_cable + self._under_mon,
            "latency_ms": self._latency_ms,
            "events": list(self._copy_events()),
            "monitor": self.monitor,
            "playing": self._playing,
        }

    # ---- self-test recorder --------------------------------------------------------------

    def start_test(self, seconds=10):
        """Capture the next `seconds` of raw input and filtered output. False when the engine is not running."""
        if not self._running:
            return False
        self.stop_playback()
        blocks = max(1, int(round(seconds * 100)))
        self._rec_blocks, self._rec_pos = blocks, 0
        self._rec_raw = np.zeros(blocks * BLOCK, dtype=np.float32)
        self._rec_out = np.zeros(blocks * BLOCK, dtype=np.float32)
        self._rec_flags = np.zeros(blocks, dtype=bool)
        self._test_state = "recording"  # last: the callback starts writing only now
        return True

    def test_state(self):
        if self._test_state == "idle":
            return "idle", 0.0
        return self._test_state, min(1.0, self._rec_pos / max(1, self._rec_blocks))

    def test_result(self):
        """(raw, filtered, rate, mute_spans) once ready, else None. Spans are (start_s, end_s) of gate-muted blocks."""
        if self._test_state != "ready":
            return None
        spans, start = [], None
        for i, m in enumerate(self._rec_flags):
            if m and start is None:
                start = i
            elif not m and start is not None:
                spans.append((start * BLOCK_S, i * BLOCK_S))
                start = None
        if start is not None:
            spans.append((start * BLOCK_S, len(self._rec_flags) * BLOCK_S))
        return self._rec_raw, self._rec_out, RATE, spans

    def play_test(self, which):
        """Play the recorded test on the monitor device. Returns None on success, else a message in the active language."""
        if which not in ("raw", "filtered"):
            raise ValueError("which must be 'raw' or 'filtered'")
        if self._test_state != "ready":
            return tr("msg.record_first")
        self.stop_playback()
        arr = self._rec_raw if which == "raw" else self._rec_out
        try:
            sd = self._get_sd()
            dev = find_device(sd, self.config.monitor_device, False)
            pos = [0]
            stop_exc = sd.CallbackStop

            def on_play(outdata, frames, t, status):
                chunk = arr[pos[0] : pos[0] + frames]
                outdata.fill(0)
                outdata[: len(chunk), 0] = chunk
                pos[0] += frames
                if len(chunk) < frames:
                    raise stop_exc()

            def on_finished():
                self._playing = False

            kw = self._stream_kw(sd)
            self._playing = True
            stream = sd.OutputStream(device=dev, callback=on_play, finished_callback=on_finished, **kw)
            self._play_stream = stream
            stream.start()
        except DeviceError as e:
            self._playing = False
            return str(e)
        except Exception as e:
            self._playing = False
            return tr("error.play_failed", e=str(e))
        return None

    def stop_playback(self):
        s, self._play_stream = self._play_stream, None
        self._playing = False
        if s is None:
            return
        try:
            s.stop()
        except Exception:
            pass
        try:
            s.close()
        except Exception:
            pass
