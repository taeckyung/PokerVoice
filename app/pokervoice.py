"""PokerVoice: mic -> (mute sighs and groans) -> virtual cable -> Discord.

  python pokervoice.py --list                      show audio devices
  python pokervoice.py                             default mic -> "CABLE Input"
  python pokervoice.py --input "Yeti"              pick the mic by part of its name
  python pokervoice.py --file in.wav out.wav       process a recording instead (16 or 48 kHz PCM16)

While running on Windows: press b to toggle bypass, q to quit.
"""
import argparse
import os
import queue
import sys
import time
import wave

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core import Processor  # noqa: E402
from engine import DeviceError, find_device  # noqa: E402
from presets import PRESETS  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
RATE = 48000


def make_processor(a, rate):
    return Processor(
        a.model, rate=rate, on_th=a.threshold, off_th=a.release_threshold, on_frames=a.on_frames, off_frames=a.off_frames
    )


def run_file(a):
    src, dst = a.file
    with wave.open(src, "rb") as w:
        rate, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        if width != 2 or rate not in (16000, 48000):
            sys.exit("need 16-bit PCM wav at 16000 or 48000 Hz")
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).reshape(-1, ch).mean(axis=1) / 32768.0
    proc, x = make_processor(a, rate), x.astype(np.float32)
    out, spans, start = np.zeros_like(x), [], None
    for i in range(len(x) // proc.block):
        sl = slice(i * proc.block, (i + 1) * proc.block)
        out[sl] = proc.process(x[sl])
        if proc.gate.muted and start is None:
            start = i
        elif not proc.gate.muted and start is not None:
            spans.append((start / 100, i / 100))
            start = None
    if start is not None:
        spans.append((start / 100, len(x) / rate))
    with wave.open(dst, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(out, -1, 1) * 32767).astype(np.int16).tobytes())
    for s, e in spans:
        print(f"muted {s:7.2f}s - {e:7.2f}s  ({e - s:.2f}s)")
    print(f"{len(spans)} mutes, {sum(e - s for s, e in spans):.2f}s of {len(x) / rate:.2f}s muted -> {dst}")


def pick_device(sd, name, want_input):
    try:
        return find_device(sd, name, want_input)
    except DeviceError as e:
        sys.exit(f"{e}  (run with --list to see the devices)")


def run_live(a):
    import sounddevice as sd

    if a.list:
        print(sd.query_devices())
        return
    dev_in = pick_device(sd, a.input, True)
    dev_out = pick_device(sd, a.output, False)
    proc = make_processor(a, RATE)
    q = queue.Queue()
    stat = {"drop": 0, "under": 0, "mutes": 0, "muted_since": None}

    def on_in(indata, frames, t, status):
        was = proc.gate.muted
        q.put_nowait(proc.process(indata[:, 0].copy()))
        if proc.gate.muted and not was:
            stat["mutes"] += 1
            stat["muted_since"] = time.time()
        elif was and not proc.gate.muted:
            stat["muted_since"] = None
        while q.qsize() > a.max_queue:  # the two devices run on separate clocks
            q.get_nowait()
            stat["drop"] += 1

    def on_out(outdata, frames, t, status):
        try:
            outdata[:, 0] = q.get_nowait()
        except queue.Empty:
            outdata.fill(0)
            stat["under"] += 1

    extra = sd.WasapiSettings(auto_convert=True) if os.name == "nt" else None
    kw = dict(samplerate=RATE, blocksize=RATE // 100, channels=1, dtype="float32", latency="low", extra_settings=extra)
    names = sd.query_devices()
    print(f"in : {names[dev_in]['name']}\nout: {names[dev_out]['name']}")
    with sd.InputStream(device=dev_in, callback=on_in, **kw) as si, sd.OutputStream(device=dev_out, callback=on_out, **kw) as so:
        print(f"reported latency: in {si.latency * 1000:.0f} ms + out {so.latency * 1000:.0f} ms (plus the cable's own buffer)")
        print("running. b = bypass on/off, q = quit" if os.name == "nt" else "running. Ctrl+C to quit")
        try:
            while True:
                time.sleep(0.1)
                if os.name == "nt":
                    import msvcrt

                    while msvcrt.kbhit():
                        k = msvcrt.getwch().lower()
                        if k == "q":
                            return
                        if k == "b":
                            proc.bypass = not proc.bypass
                bar = "#" * int(proc.prob * 20)
                state = "BYPASS" if proc.bypass else ("MUTED " if proc.gate.muted else "open  ")
                print(
                    f"\r{state} p={proc.prob:4.2f} [{bar:<20}] mutes={stat['mutes']} drop={stat['drop']} underrun={stat['under']} ",
                    end="",
                    flush=True,
                )
        except KeyboardInterrupt:
            pass
        finally:
            print()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--input", default=None, help="part of the mic name (default: system default mic)")
    ap.add_argument("--output", default="CABLE Input", help="part of the output device name")
    ap.add_argument("--file", nargs=2, metavar=("IN", "OUT"))
    ap.add_argument("--model", default=os.path.join(HERE, "sigh.onnx"))
    ap.add_argument("--preset", choices=list(PRESETS), default=None, help="sensitivity preset (explicit flags below override it)")
    ap.add_argument("--threshold", type=float, default=None, help="higher = fewer false mutes, slower reaction (default 0.7)")
    ap.add_argument("--release-threshold", type=float, default=None, help="default 0.3")
    ap.add_argument("--on-frames", type=int, default=None, help="10 ms frames above threshold before muting (default 3)")
    ap.add_argument("--off-frames", type=int, default=None, help="10 ms frames below release threshold before unmuting (default 8)")
    ap.add_argument("--max-queue", type=int, default=3, help="blocks allowed to pile up between mic and output")
    a = ap.parse_args()
    # Without --preset the old CLI defaults stay in force; with it, the preset supplies every value not given explicitly.
    base = {"threshold": 0.7, "release_threshold": 0.3, "on_frames": 3, "off_frames": 8}
    if a.preset:
        p = PRESETS[a.preset]
        base = {"threshold": p["on_th"], "release_threshold": p["off_th"], "on_frames": p["on_frames"], "off_frames": p["off_frames"]}
    for k, v in base.items():
        if getattr(a, k) is None:
            setattr(a, k, v)
    run_file(a) if a.file else run_live(a)


if __name__ == "__main__":
    main()
