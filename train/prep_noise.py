"""MUSAN noise (CC BY 4.0 collection) -> 16 kHz int16 clips, split train/test by file."""
import glob
import hashlib
import os
import pickle

import numpy as np
import soundfile as sf
from huggingface_hub import snapshot_download
from scipy.signal import resample_poly

SR = 16000
D = os.path.join(os.path.dirname(__file__), "..", "data")
root = snapshot_download("bilguun/musan-noise", repo_type="dataset", local_dir=os.path.join(D, "musan_noise"), allow_patterns=["noise/**"])
out = {"train": [], "test": []}
for p in sorted(glob.glob(os.path.join(root, "noise", "**", "*.wav"), recursive=True)):
    x, sr = sf.read(p, dtype="float32")
    if x.ndim > 1:
        x = x.mean(axis=1)
    if sr != SR:
        g = np.gcd(SR, sr)
        x = resample_poly(x, SR // g, sr // g)
    x = x[: 30 * SR]
    if len(x) < SR or np.abs(x).max() < 1e-4:
        continue
    split = "test" if int(hashlib.md5(os.path.basename(p).encode()).hexdigest(), 16) % 100 < 15 else "train"
    out[split].append((np.clip(x, -1, 1) * 32767).astype(np.int16))
for s, v in out.items():
    print(s, len(v), "clips", round(sum(len(a) for a in v) / SR / 60, 1), "min")
with open(os.path.join(D, "cache_noise.pkl"), "wb") as f:
    pickle.dump(out, f, protocol=4)
