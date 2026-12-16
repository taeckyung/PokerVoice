"""On-the-fly training mixtures: speech, sighs, groans, laughter and cheers placed on a timeline."""
import glob
import os
import pickle
import sys

import numpy as np
from scipy.signal import fftconvolve

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.core import HOP, SR  # noqa: E402

D = os.path.join(os.path.dirname(__file__), "..", "data")
SUPPRESS = ("sigh", "groan")
CATS = ("speech", "sigh", "groan", "laugh", "cheer")
PROBS = (0.46, 0.22, 0.14, 0.13, 0.05)


def block_db(x):
    n = len(x) // HOP
    rms = np.sqrt((x[: n * HOP].reshape(n, HOP) ** 2).mean(axis=1) + 1e-12)
    return 20 * np.log10(rms)


def _runs(mask):
    edges = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(np.int8), [0]])))
    return edges[0::2], edges[1::2]


def activity(x, min_run=5, max_gap=15):
    """Per-10ms-block bool mask of where the sound actually is. x is float in [-1, 1]."""
    db = block_db(x)
    if len(db) == 0:
        return np.zeros(0, dtype=bool)
    floor, peak = np.percentile(db, 10), np.percentile(db, 98)
    if peak - floor < 10:
        floor = peak - 40  # no visible noise floor in the clip (e.g. tightly cut)
    act = db > max(floor + 8, peak - 30, -70)
    s, e = _runs(~act)
    for a, b in zip(s, e):
        if a > 0 and b < len(act) and b - a <= max_gap:
            act[a:b] = True
    s, e = _runs(act)
    for a, b in zip(s, e):
        if b - a < min_run:
            act[a:b] = False
    return act


def to_float(a):
    return a.astype(np.float32) / 32768.0


def trim_event(x, pad=5):
    """Cut an event clip down to its active span (plus pad blocks). Returns None if unusable."""
    act = activity(x)
    idx = np.flatnonzero(act)
    if len(idx) < 10:
        return None
    a, b = max(0, idx[0] - pad), min(len(act), idx[-1] + 1 + pad)
    return x[a * HOP : b * HOP]


def kspon(breath):
    """KsponSpeech train utterances as lazy views into the flat files (see prep_kspon_train.py).

    breath=False: transcripts without a breath tag, used as ordinary speech.
    breath=True : the rest, left for the teacher to label.
    """
    out = []
    for f in sorted(glob.glob(os.path.join(D, "ksponspeech_*_idx.npy"))):
        mm = np.memmap(f.replace("_idx.npy", ".i16"), dtype="<i2", mode="r")
        out += [mm[s : s + n] for s, n, b in np.load(f) if bool(b) == breath]
    return out


def load_pools(split, with_kspon=False):
    with open(os.path.join(D, f"cache_{split}.pkl"), "rb") as f:
        raw = pickle.load(f)
    pools = {}
    for cat, clips in raw.items():
        if cat == "speech":
            pools[cat] = clips
            continue
        kept = []
        for c in clips:
            t = trim_event(to_float(c))
            if t is not None:
                kept.append((np.clip(t, -1, 1) * 32767).astype(np.int16))
        pools[cat] = kept
    with open(os.path.join(D, "cache_noise.pkl"), "rb") as f:
        pools["noise"] = pickle.load(f)[split]
    if with_kspon and split == "train":
        pools["kspon"] = kspon(False)
    return pools


def speed(x, factor):
    n = int(len(x) / factor)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


def fade(x, n=80):
    n = min(n, len(x) // 2)
    if n > 0:
        ramp = np.linspace(0, 1, n, dtype=np.float32)
        x[:n] *= ramp
        x[-n:] *= ramp[::-1]
    return x


def sample_segment(rng, pools, cat):
    src = pools["kspon"] if cat == "speech" and "kspon" in pools and rng.random() < 0.6 else pools[cat]
    clip = to_float(src[rng.integers(len(src))])
    if cat == "speech":
        n = int(rng.uniform(0.4, 3.0) * SR)
        start = 0 if rng.random() < 0.4 or len(clip) <= n else rng.integers(0, len(clip) - n)
        seg = fade(clip[start : start + n].copy())
    else:
        seg = clip[: int(3.5 * SR)].copy()
        if cat in ("groan", "cheer") or rng.random() < 0.3:
            seg = speed(seg, rng.uniform(0.88, 1.14))
        seg = fade(seg)
    act = activity(seg)
    seg = seg[: len(act) * HOP]
    if act.any():
        level = np.sqrt((seg.reshape(-1, HOP)[act] ** 2).mean())
        seg *= 10 ** (rng.uniform(-40, -14) / 20) / max(level, 1e-6)
    return seg, act


def noise(rng, n):
    white = rng.standard_normal(n).astype(np.float32)
    if rng.random() < 0.5:  # tilt toward low frequencies, closer to room/fan noise
        white = np.cumsum(white) * 0.02
        white -= np.convolve(white, np.ones(400, dtype=np.float32) / 400, mode="same")
    white /= np.sqrt((white**2).mean()) + 1e-9
    return white * 10 ** (rng.uniform(-80, -48) / 20)


def tile(x, n, rng):
    if len(x) < n:
        x = np.tile(x, n // len(x) + 1)
    start = rng.integers(0, len(x) - n + 1)
    return x[start : start + n]


def far_field(x, rng):
    """Crude room: exponentially decaying noise as the impulse response. Dulls and smears a voice."""
    rt60 = rng.uniform(0.2, 0.7)
    t = np.arange(int(0.4 * SR)) / SR
    ir = rng.standard_normal(len(t)).astype(np.float32) * np.exp(-6.9 * t / rt60).astype(np.float32)
    ir[0] += rng.uniform(0.0, 3.0)
    return fftconvolve(x, ir, mode="full")[: len(x)].astype(np.float32)


def set_level(x, db):
    return x * (10 ** (db / 20) / (np.sqrt((x**2).mean()) + 1e-9))


def background(rng, pools, n, p_babble=0.55, p_noise=0.5):
    """PC-bang style bed under the user's own voice: other people talking nearby, plus noise clips."""
    bg = np.zeros(n, dtype=np.float32)
    if rng.random() < p_babble:
        for _ in range(rng.integers(1, 4)):
            cat = "laugh" if rng.random() < 0.1 else "speech"
            v = tile(to_float(pools[cat][rng.integers(len(pools[cat]))]), n, rng)
            bg += set_level(far_field(v, rng), rng.uniform(-62, -45))
    if rng.random() < p_noise:
        v = tile(to_float(pools["noise"][rng.integers(len(pools["noise"]))]), n, rng)
        bg += set_level(v, rng.uniform(-65, -42))
    return bg


def load_unlabeled(split="train", with_kspon=False, labels_file=None):
    """Clips of real spontaneous speech with the teacher's per-frame probabilities."""
    with open(os.path.join(D, f"cache_unl_{split}.pkl"), "rb") as f:
        clips = pickle.load(f)
    with open(os.path.join(D, labels_file or f"cache_unl_{split}_labels.pkl"), "rb") as f:
        labels = pickle.load(f)
    pairs = [(c, p) for src in clips for c, p in zip(clips[src], labels[src])]
    if with_kspon:
        with open(os.path.join(D, "kspon_breath_labels.pkl"), "rb") as f:
            pairs += list(zip(kspon(True), pickle.load(f)))
    return pairs


def make_unlabeled_example(rng, pairs, pools, dur=6.0):
    """Same outputs as make_example, but the target is the teacher's opinion where it is confident."""
    n = int(dur * SR)
    t = n // HOP
    x = np.zeros(n, dtype=np.float32)
    y = np.zeros(t, dtype=np.float32)
    w = np.full(t, 0.2, dtype=np.float32)
    pos = int(rng.uniform(0, 0.5) * SR) // HOP * HOP
    while pos < n - HOP * 50:
        clip, prob = pairs[rng.integers(len(pairs))]
        seg = to_float(clip)
        act = activity(seg)
        seg, prob = seg[: len(act) * HOP].copy(), prob[: len(act)].astype(np.float32)
        if act.any():
            level = np.sqrt((seg.reshape(-1, HOP)[act] ** 2).mean())
            seg *= 10 ** (rng.uniform(-40, -14) / 20) / max(level, 1e-6)
        m = min(len(seg), n - pos) // HOP * HOP
        f0, k = pos // HOP, m // HOP
        x[pos : pos + m] += fade(seg[:m])
        sure = (prob[:k] < 0.1) | (prob[:k] > 0.9)
        y[f0 : f0 + k] = np.round(prob[:k])
        w[f0 : f0 + k] = np.where(act[:k], sure.astype(np.float32), 0.2 * sure)
        pos += m + int(rng.uniform(0.1, 1.0) * SR) // HOP * HOP
    if rng.random() < 0.9:
        x += noise(rng, n)
    x += background(rng, pools, n)
    return np.clip(x, -1, 1), y, w, np.full(t, -1, dtype=np.int64)


def make_example(rng, pools, dur=6.0):
    """Returns waveform, suppress label per block, loss weight per block, category id per block."""
    n = int(dur * SR)
    t = n // HOP
    x = np.zeros(n, dtype=np.float32)
    y = np.zeros(t, dtype=np.float32)
    w = np.full(t, 0.2, dtype=np.float32)
    kind = np.full(t, -1, dtype=np.int64)
    pos = int(rng.uniform(0, 0.5) * SR) // HOP * HOP
    while pos < n - HOP * 10:
        cat = CATS[rng.choice(len(CATS), p=PROBS)]
        seg, act = sample_segment(rng, pools, cat)
        m = min(len(seg), n - pos) // HOP * HOP
        x[pos : pos + m] += seg[:m]
        f0, fa = pos // HOP, act[: m // HOP]
        if cat in SUPPRESS:
            y[f0 : f0 + len(fa)][fa] = 1.0
        w[f0 : f0 + len(fa)][fa] = 1.0
        kind[f0 : f0 + len(fa)][fa] = CATS.index(cat)
        gap = rng.uniform(0.0, 0.08) if rng.random() < 0.3 else rng.uniform(0.1, 1.2)
        pos += m + int(gap * SR) // HOP * HOP
    if rng.random() < 0.9:
        x += noise(rng, n)
    x += background(rng, pools, n)
    return np.clip(x, -1, 1), y, w, kind
