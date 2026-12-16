"""Gate sweep toward the conservative end: how much detection is given up for fewer false mutes.

Synthetic detection uses the probabilities saved by eval.py --out; spontaneous-speech false mutes
are recomputed here once per condition and reused for every gate.
"""
import os
import pickle
import sys
from multiprocessing import Pool

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import data  # noqa: E402
import eval as ev  # noqa: E402
from app import core  # noqa: E402

NAME = sys.argv[1] if len(sys.argv) > 1 else "sigh_v2_long"
MODEL = os.path.join(ev.APP, f"{NAME}.onnx")
GATES = [(0.7, 3), (0.9, 5), (0.9, 10), (0.95, 5), (0.95, 10), (0.95, 15), (0.98, 10), (0.98, 15), (0.98, 20), (0.99, 20)]

pools = data.load_pools("test")
syn = {}
for bg in (False, True):
    seqs = ev.build(pools, bg=bg)
    probs = np.load(os.path.join(data.D, f"eval_{NAME}{'bg' if bg else ''}_probs.npy"), allow_pickle=True)
    assert len(probs) == len(seqs) and all(len(p) == len(s["x"]) // 160 for p, s in zip(probs, seqs))
    syn[bg] = (seqs, probs)

with open(os.path.join(data.D, "cache_unl_test.pkl"), "rb") as f:
    clips = pickle.load(f)
unl = {}
for bg in (False, True):
    rng, rng_bg = np.random.default_rng(5), np.random.default_rng(6)
    for src in ("ami", "yodas", "kspon"):  # same order as eval_unl.py so the random draws match
        xs, acts = [], []
        for c in clips[src]:
            x, act = ev.leveled(data.to_float(c), rng.uniform(-30, -16))
            x = np.concatenate([np.zeros(4000, dtype=np.float32), x])
            xs.append(np.clip(x + data.background(rng_bg, pools, len(x), 1.0, 1.0), -1, 1) if bg else x)
            acts.append(np.concatenate([np.zeros(25, dtype=bool), act]))
        with Pool(8, initializer=ev._init, initargs=(MODEL,)) as pool:
            unl[(src, bg)] = (pool.map(ev.stream_probs, xs, chunksize=8), acts)


def false_mutes(key, **gate):
    probs, acts = unl[key]
    muted = active = events = frames = 0
    for p, act in zip(probs, acts):
        m = core.gate_sequence(p, **gate)
        muted += (m & act).sum()
        active += act.sum()
        events += (np.diff(np.concatenate([[0], m.astype(np.int8)])) == 1).sum()
        frames += len(m)
    return events / (frames / 6000), muted / active * 100


print("gate | sigh % / ms | groan % / ms | laugh % cheer % | bg: sigh % / ms | groan % / ms | false mutes per min: kspon, kspon+bg, ami, ami+bg, yodas, yodas+bg | speech frames muted %: kspon, ami, yodas")
for th, n in GATES:
    g = dict(on_th=th, off_th=0.3, on_frames=n, off_frames=8)
    a, b = ev.summarize(*syn[False], **g), ev.summarize(*syn[True], **g)
    fm = {k: false_mutes(k, **g) for k in unl}
    print(
        f"{th}x{n} | {a['sigh']['muted_at_all'] * 100:.1f} / {a['sigh']['delay_ms_median']:.0f} | {a['groan']['muted_at_all'] * 100:.1f} / {a['groan']['delay_ms_median']:.0f}"
        f" | {a['laugh']['muted_at_all'] * 100:.1f} {a['cheer']['muted_at_all'] * 100:.1f}"
        f" | {b['sigh']['muted_at_all'] * 100:.1f} / {b['sigh']['delay_ms_median']:.0f} | {b['groan']['muted_at_all'] * 100:.1f} / {b['groan']['delay_ms_median']:.0f}"
        f" | {fm[('kspon', False)][0]:.2f}, {fm[('kspon', True)][0]:.2f}, {fm[('ami', False)][0]:.2f}, {fm[('ami', True)][0]:.2f}"
        f", {fm[('yodas', False)][0]:.2f}, {fm[('yodas', True)][0]:.2f}"
        f" | {fm[('kspon', False)][1]:.2f}, {fm[('ami', False)][1]:.2f}, {fm[('yodas', False)][1]:.2f}",
        flush=True,
    )
