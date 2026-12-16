"""Evaluate the exported ONNX model through the same streaming path the realtime app uses.

Scenarios (held-out speakers only)
  context : speech, gap, EVENT, gap, speech   for every test sigh / groan / laugh / cheer clip
  speech  : every Zeroth-Korean test utterance on its own
"""
import argparse
import json
import os
import sys
from multiprocessing import Pool

import numpy as np
import onnxruntime as ort

sys.path.insert(0, os.path.dirname(__file__))
import data  # noqa: E402
from app import core  # noqa: E402
from app.core import HOP, SR  # noqa: E402

APP = os.path.join(os.path.dirname(__file__), "..", "app")
_sess = None
_model = None


def stream_probs(x):
    """Per-block suppress probability, computed block by block exactly like the app."""
    global _sess
    if _sess is None:
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        _sess = ort.InferenceSession(_model, so, providers=["CPUExecutionProvider"])
    feats, h = core.StreamingFeatures(), np.zeros((1, 1, 96), dtype=np.float32)
    out = np.zeros(len(x) // HOP, dtype=np.float32)
    for i in range(len(out)):
        f = feats.push(x[i * HOP : (i + 1) * HOP])
        p, h = _sess.run(None, {"feat": f.reshape(1, 1, -1), "h_in": h})
        out[i] = p.reshape(-1)[0]
    return out


def _init(model):
    global _model
    _model = model


def leveled(x, db):
    act = data.activity(x)
    x = x[: len(act) * HOP].copy()
    if act.any():
        x *= 10 ** (db / 20) / max(np.sqrt((x.reshape(-1, HOP)[act] ** 2).mean()), 1e-6)
    return x, act


def build(pools, seed=123, bg=False):
    """bg=True lays other people's voices and noise clips under everything (PC-bang condition)."""
    rng = np.random.default_rng(seed)
    rng_bg = np.random.default_rng(seed + 1)
    seqs = []

    def bed(x):
        return x + data.background(rng_bg, pools, len(x), 1.0, 1.0) if bg else x

    def speech_crop():
        u = data.to_float(pools["speech"][rng.integers(len(pools["speech"]))])
        return leveled(data.fade(u[: int(rng.uniform(1.5, 3.0) * SR)].copy()), rng.uniform(-30, -16))

    for cat in ("sigh", "groan", "laugh", "cheer"):
        for clip in pools[cat]:
            parts = [speech_crop(), leveled(data.to_float(clip)[: int(3.5 * SR)], rng.uniform(-36, -18)), speech_crop()]
            gaps = [int(rng.uniform(0.15, 0.8) * SR) // HOP * HOP for _ in range(2)]
            n = sum(len(p[0]) for p in parts) + sum(gaps) + SR // 2
            x = rng.standard_normal(n).astype(np.float32) * 10 ** (-65 / 20)
            masks, pos = [], SR // 4 // HOP * HOP
            for i, (seg, act) in enumerate(parts):
                x[pos : pos + len(seg)] += seg
                m = np.zeros(n // HOP, dtype=bool)
                m[pos // HOP : pos // HOP + len(act)] = act
                masks.append(m)
                pos += len(seg) + (gaps[i] if i < 2 else 0)
            seqs.append({"kind": cat, "x": np.clip(bed(x), -1, 1), "pre": masks[0], "event": masks[1], "post": masks[2]})
    for u in pools["speech"]:
        seg, act = leveled(data.to_float(u), rng.uniform(-30, -16))
        x = np.concatenate([np.zeros(SR // 4, dtype=np.float32), seg])
        x += rng.standard_normal(len(x)).astype(np.float32) * 10 ** (-65 / 20)
        m = np.zeros(len(x) // HOP, dtype=bool)
        m[SR // 4 // HOP : SR // 4 // HOP + len(act)] = act
        seqs.append({"kind": "speech", "x": np.clip(bed(x), -1, 1), "speech": m})
    return seqs


def summarize(seqs, probs, **gate):
    r = {}
    ev = {c: {"n": 0, "hit": 0, "delay": [], "leak_t": [], "leak_e": []} for c in ("sigh", "groan", "laugh", "cheer")}
    ctx_speech = [0, 0]  # muted, total active speech frames around events
    post_head = [0, 0]  # first 300 ms of the speech that follows an event
    solo = [0, 0, 0, 0.0]  # muted frames, speech frames, false mute events, minutes
    for s, p in zip(seqs, probs):
        mute = core.gate_sequence(p, **gate)
        if s["kind"] == "speech":
            solo[0] += (mute & s["speech"]).sum()
            solo[1] += s["speech"].sum()
            solo[2] += (np.diff(np.concatenate([[0], mute.astype(np.int8)])) == 1).sum()
            solo[3] += len(mute) / 6000
            continue
        e, idx = ev[s["kind"]], np.flatnonzero(s["event"])
        energy = (s["x"][: len(mute) * HOP].reshape(-1, HOP) ** 2).sum(axis=1)
        e["n"] += 1
        hit = np.flatnonzero(mute & s["event"])
        e["leak_t"].append(1 - len(hit) / len(idx))
        e["leak_e"].append(1 - energy[hit].sum() / energy[idx].sum())
        if len(hit):
            e["hit"] += 1
            e["delay"].append((hit[0] - idx[0]) * 10)
        sp = s["pre"] | s["post"]
        ctx_speech[0] += (mute & sp).sum()
        ctx_speech[1] += sp.sum()
        head = np.flatnonzero(s["post"])[:30]
        post_head[0] += mute[head].sum()
        post_head[1] += len(head)
    for c, e in ev.items():
        d = np.array(e["delay"]) if e["delay"] else np.array([np.nan])
        r[c] = {
            "n": e["n"],
            "muted_at_all": round(e["hit"] / e["n"], 3),
            "delay_ms_median": float(np.median(d)),
            "delay_ms_p90": float(np.percentile(d, 90)),
            "time_passed": round(float(np.mean(e["leak_t"])), 3),
            "energy_passed": round(float(np.mean(e["leak_e"])), 3),
        }
    r["speech_near_events_muted"] = round(ctx_speech[0] / ctx_speech[1], 4)
    r["speech_first_300ms_after_event_muted"] = round(post_head[0] / post_head[1], 4)
    r["speech_alone_muted"] = round(solo[0] / solo[1], 4)
    r["speech_alone_false_mutes_per_min"] = round(solo[2] / solo[3], 3)
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=os.path.join(APP, "sigh.onnx"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--bg", action="store_true", help="add background voices and noise")
    a = ap.parse_args()
    seqs = build(data.load_pools("test"), bg=a.bg)
    with Pool(8, initializer=_init, initargs=(a.model,)) as pool:
        probs = pool.map(stream_probs, [s["x"] for s in seqs], chunksize=8)
    results = {}
    for on_th, on_frames in ((0.5, 2), (0.6, 3), (0.7, 3), (0.8, 4), (0.9, 5)):
        key = f"on>{on_th}x{on_frames}"
        results[key] = summarize(seqs, probs, on_th=on_th, off_th=0.3, on_frames=on_frames, off_frames=8)
        print(key, json.dumps(results[key], ensure_ascii=False), flush=True)
    if a.out:
        with open(a.out, "w") as f:
            json.dump(results, f, indent=1)
        np.save(a.out.replace(".json", "_probs.npy"), np.array(probs, dtype=object), allow_pickle=True)


if __name__ == "__main__":
    main()
