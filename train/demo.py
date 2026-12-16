"""Build a demo recording from held-out speakers and check the app path (48 kHz, Processor) on it."""
import os
import subprocess
import sys
import time
import wave

import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, os.path.dirname(__file__))
import data  # noqa: E402
from app.core import HOP, SR, Processor  # noqa: E402
from eval import leveled  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
OUT = os.path.join(ROOT, "demo")
os.makedirs(OUT, exist_ok=True)
pools = data.load_pools("test")
rng = np.random.default_rng(7)

order = ["speech", "sigh", "speech", "groan", "speech", "laugh", "speech", "sigh", "speech", "groan", "speech", "cheer", "speech"]
parts, truth, pos = [np.zeros(SR // 2, dtype=np.float32)], [], SR // 2
for cat in order:
    clip = data.to_float(pools[cat][rng.integers(len(pools[cat]))])
    if cat == "speech":
        clip = data.fade(clip[: int(rng.uniform(2.0, 3.5) * SR)].copy())
    seg, act = leveled(clip[: int(3.5 * SR)], -22 if cat == "speech" else -26)
    idx = np.flatnonzero(act)
    truth.append((cat, (pos + idx[0] * HOP) / SR, (pos + (idx[-1] + 1) * HOP) / SR))
    gap = np.zeros(int(rng.uniform(0.3, 0.7) * SR) // HOP * HOP, dtype=np.float32)
    parts += [seg, gap]
    pos += len(seg) + len(gap)
x16 = np.concatenate(parts)
x16 += rng.standard_normal(len(x16)).astype(np.float32) * 10 ** (-65 / 20)
x48 = resample_poly(x16, 3, 1).astype(np.float32)


def write(path, x, rate):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


src, dst = os.path.join(OUT, "demo_before.wav"), os.path.join(OUT, "demo_after.wav")
write(src, x48, 48000)
print("ground truth:")
for cat, s, e in truth:
    print(f"  {cat:6s} {s:6.2f} - {e:6.2f}")
print("app output:")
print(subprocess.run([sys.executable, os.path.join(ROOT, "app", "pokervoice.py"), "--file", src, dst], capture_output=True, text=True).stdout)

# 48 kHz path vs 16 kHz path, and per-block cost
model = os.path.join(ROOT, "app", "sigh.onnx")
p48, p16 = Processor(model, rate=48000), Processor(model, rate=16000)
a, b, cost = [], [], []
for i in range(len(x16) // 160):
    t = time.perf_counter()
    p48.process(x48[i * 480 : (i + 1) * 480])
    cost.append(time.perf_counter() - t)
    p16.process(x16[i * 160 : (i + 1) * 160])
    a.append(p48.prob)
    b.append(p16.prob)
a, b, cost = np.array(a), np.array(b), np.array(cost) * 1e3
print(f"48k vs 16k prob: mean abs diff {np.abs(a - b).mean():.4f}, decisions differ on {((a > 0.7) != (b > 0.7)).mean() * 100:.2f}% of frames")
print(f"per 10 ms block: median {np.median(cost):.3f} ms, p99 {np.percentile(cost, 99):.3f} ms, max {cost.max():.3f} ms")
