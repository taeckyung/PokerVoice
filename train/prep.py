"""Decode all source datasets to 16 kHz mono int16 and cache them per split/category.

Categories
  sigh   : breathy sighs               (VocalSound sigh, Deeply sighing)   -> suppress
  groan  : voiced frustration sounds   (VIVAE anger/pain, Deeply moaning)  -> suppress
  laugh  : laughter                    (VocalSound laughter)               -> pass
  cheer  : achievement shouts          (VIVAE achievement)                 -> pass
  speech : Korean read speech          (Zeroth-Korean)                     -> pass
Splits are speaker-disjoint.
"""
import glob
import hashlib
import io
import os
import pickle
import zipfile

import numpy as np
import pyarrow.parquet as pq
import soundfile as sf
from scipy.signal import resample_poly

SR = 16000
D = os.path.join(os.path.dirname(__file__), "..", "data")


def to16k(x, sr):
    if x.ndim > 1:
        x = x.mean(axis=1)
    if sr != SR:
        g = np.gcd(SR, sr)
        x = resample_poly(x, SR // g, sr // g)
    x = np.clip(x, -1, 1)
    return (x * 32767).astype(np.int16)


def is_test(key, pct=15):
    return int(hashlib.md5(key.encode()).hexdigest(), 16) % 100 < pct


out = {s: {c: [] for c in ("sigh", "groan", "laugh", "cheer", "speech")} for s in ("train", "test")}

# VocalSound: {f|m}{id}_{n}_{class}.wav
z = zipfile.ZipFile(os.path.join(D, "vs44k.zip"))
names = [n for n in z.namelist() if n.startswith("data_44k/") and n.endswith(".wav")]
for i, n in enumerate(sorted(names)):
    base = os.path.basename(n)[:-4]
    spk, _, cls = base.split("_")
    cat = {"sigh": "sigh", "laughter": "laugh"}.get(cls)
    if cat is None:
        continue
    try:
        x, sr = sf.read(io.BytesIO(z.read(n)), dtype="float32")
    except Exception as e:  # a few crowdsourced files are broken
        print("skip", n, e)
        continue
    if len(x) < sr * 0.2:
        continue
    out["test" if is_test("vs" + spk) else "train"][cat].append(to16k(x, sr))
print("vocalsound", {s: {c: len(v) for c, v in d.items()} for s, d in out.items()}, flush=True)

# Deeply: {spk}_{...}.wav under class folders. CC BY-NC-ND, so it is kept out of training
# (released weights must not depend on it) and used for evaluation only.
for cls, cat in (("sighing", "sigh"), ("moaning", "groan")):
    for p in sorted(glob.glob(os.path.join(D, "deeply", "NonverbalVocalization", cls, "*.wav"))):
        spk = os.path.basename(p).split("_")[0]
        if not is_test("dp" + spk, 30):
            continue
        x, sr = sf.read(p, dtype="float32")
        out["test"][cat].append(to16k(x, sr))

# VIVAE: S{spk}_{emotion}_{intensity}_{n}.wav ; hold out 3 of the speakers
for p in sorted(glob.glob(os.path.join(D, "vivae", "VIVAE", "**", "*.wav"), recursive=True)):
    spk, emo, inten, _ = os.path.basename(p)[:-4].split("_")
    if emo in ("anger", "pain") and inten != "peak":
        cat = "groan"
    elif emo == "achievement":
        cat = "cheer"
    else:
        continue
    x, sr = sf.read(p, dtype="float32")
    out["test" if spk in ("S09", "S10", "S11") else "train"][cat].append(to16k(x, sr))
print("after vivae/deeply", {s: {c: len(v) for c, v in d.items()} for s, d in out.items()}, flush=True)

# Zeroth-Korean: cap utterances per speaker so the train set covers every speaker
for split, pattern, cap in (("train", "zeroth_train?.parquet", 30), ("test", "zeroth_test.parquet", 1000)):
    per_spk = {}
    for fn in sorted(glob.glob(os.path.join(D, pattern))):
        pf = pq.ParquetFile(fn)
        for rg in range(pf.num_row_groups):
            ids = pf.read_row_group(rg, columns=["speaker_id"]).column("speaker_id").to_pylist()
            keep = []
            for i, s in enumerate(ids):
                if per_spk.get(s, 0) < cap:
                    per_spk[s] = per_spk.get(s, 0) + 1
                    keep.append(i)
            if not keep:
                continue
            for r in pf.read_row_group(rg, columns=["audio"]).take(keep).to_pylist():
                x, sr = sf.read(io.BytesIO(r["audio"]["bytes"]), dtype="float32")
                out[split]["speech"].append(to16k(x, sr))
    print(split, "zeroth", sum(per_spk.values()), "utts", len(per_spk), "speakers", flush=True)

# LibriSpeech dev-clean (English) for extra speaker variety in training
import tarfile

per_spk = {}
with tarfile.open(os.path.join(D, "libri_dev_clean.tar.gz")) as tf:
    for m in tf:
        if not m.name.endswith(".flac"):
            continue
        s = os.path.basename(m.name).split("-")[0]
        if per_spk.get(s, 0) >= 25:
            continue
        per_spk[s] = per_spk.get(s, 0) + 1
        x, sr = sf.read(io.BytesIO(tf.extractfile(m).read()), dtype="float32")
        out["train"]["speech"].append(to16k(x, sr))
print("libri", sum(per_spk.values()), "utts", len(per_spk), "speakers", flush=True)

for s, d in out.items():
    for c, v in d.items():
        print(s, c, len(v), "clips", round(sum(len(a) for a in v) / SR / 60, 1), "min")
    with open(os.path.join(D, f"cache_{s}.pkl"), "wb") as f:
        pickle.dump(d, f, protocol=4)
