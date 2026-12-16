"""How often does the realtime model mute held-out spontaneous speech (AMI headset, YODAS Korean)?

These clips are transcribed speech segments, so nearly every mute is a false one. A few real sighs
inside them are counted as errors too, which makes the numbers slightly pessimistic.
"""
import argparse
import os
import pickle
import sys
from multiprocessing import Pool

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import data  # noqa: E402
import eval as ev  # noqa: E402
from app import core  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--model", default=os.path.join(ev.APP, "sigh.onnx"))
ap.add_argument("--bg", action="store_true", help="add background voices and noise")
a = ap.parse_args()
with open(os.path.join(data.D, "cache_unl_test.pkl"), "rb") as f:
    clips = pickle.load(f)
rng = np.random.default_rng(5)
rng_bg = np.random.default_rng(6)
pools = data.load_pools("test") if a.bg else None
for src, items in clips.items():
    xs, acts = [], []
    for c in items:
        x, act = ev.leveled(data.to_float(c), rng.uniform(-30, -16))
        x = np.concatenate([np.zeros(4000, dtype=np.float32), x])
        xs.append(np.clip(x + data.background(rng_bg, pools, len(x), 1.0, 1.0), -1, 1) if a.bg else x)
        acts.append(np.concatenate([np.zeros(25, dtype=bool), act]))
    with Pool(8, initializer=ev._init, initargs=(a.model,)) as pool:
        probs = pool.map(ev.stream_probs, xs, chunksize=8)
    for on_th, on_frames in ((0.5, 2), (0.7, 3), (0.9, 5)):
        muted = active = events = frames = 0
        for p, act in zip(probs, acts):
            m = core.gate_sequence(p, on_th=on_th, off_th=0.3, on_frames=on_frames, off_frames=8)
            muted += (m & act).sum()
            active += act.sum()
            events += (np.diff(np.concatenate([[0], m.astype(np.int8)])) == 1).sum()
            frames += len(m)
        print(f"{src:6s} on>{on_th}x{on_frames}: speech frames muted {muted / active * 100:.2f}%, mutes per min {events / (frames / 6000):.2f}", flush=True)
