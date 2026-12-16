"""Unlabeled spontaneous speech for pseudo-labeling: AMI headset mics and YODAS Korean (both CC BY 4.0).

Usage: prep_unl.py train|test
"""
import glob
import io
import os
import pickle
import sys
import tarfile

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
    return (np.clip(x, -1, 1) * 32767).astype(np.int16)


MAX_LEN = 10 * SR
MIN_LEN = int(1.5 * SR)


def ami(files, hours):
    out, total, budget = [], 0, hours * 3600 * SR
    per_file = budget / max(len(files), 1)
    for fn in files:
        got = 0
        pf = pq.ParquetFile(fn)
        for rg in range(pf.num_row_groups):
            for r in pf.read_row_group(rg, columns=["audio"]).to_pylist():
                x, sr = sf.read(io.BytesIO(r["audio"]["bytes"]), dtype="float32")
                x = to16k(x, sr)[:MAX_LEN]
                if len(x) < MIN_LEN:
                    continue
                out.append(x)
                got += len(x)
                if got >= per_file:
                    break
            if got >= per_file:
                break
        total += got
        print(os.path.basename(fn), round(got / SR / 3600, 2), "h", flush=True)
    return out


def yodas(files, hours):
    out, budget = [], hours * 3600 * SR
    per_file = budget / max(len(files), 1)
    for fn in files:
        got, i = 0, 0
        with tarfile.open(fn) as tf:
            for m in tf:
                if not m.name.endswith(".wav"):
                    continue
                i += 1
                if i % 3:  # spread over more videos
                    continue
                x, sr = sf.read(io.BytesIO(tf.extractfile(m).read()), dtype="float32")
                x = to16k(x, sr)[:MAX_LEN]
                if len(x) < MIN_LEN:
                    continue
                out.append(x)
                got += len(x)
                if got >= per_file:
                    break
        print(os.path.basename(fn), round(got / SR / 3600, 2), "h", flush=True)
    return out


if __name__ == "__main__":
    split = sys.argv[1]
    U = os.path.join(D, "unl")
    if split == "train":
        d = {
            "ami": ami(sorted(glob.glob(os.path.join(U, "ami_ihm_*.parquet"))), 6),
            "yodas": yodas(sorted(glob.glob(os.path.join(U, "yodas_ko_*.tar.gz"))), 6),
        }
    else:
        d = {
            "ami": ami(sorted(glob.glob(os.path.join(U, "test_ami_ihm_*.parquet"))), 1),
            "yodas": yodas(sorted(glob.glob(os.path.join(U, "test_yodas_ko_*.tar.gz"))), 1),
        }
    for k, v in d.items():
        print(split, k, len(v), "clips", round(sum(len(a) for a in v) / SR / 3600, 2), "h")
    with open(os.path.join(D, f"cache_unl_{split}.pkl"), "wb") as f:
        pickle.dump(d, f, protocol=4)
