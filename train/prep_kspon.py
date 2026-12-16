"""Add the KsponSpeech evaluation set (Korean spontaneous dialogue, released by its authors on
Hugging Face under CC BY-NC-ND 4.0) to the held-out spontaneous-speech cache. Evaluation only.
"""
import io
import os
import pickle

import numpy as np
import pyarrow.parquet as pq
import soundfile as sf

SR = 16000
D = os.path.join(os.path.dirname(__file__), "..", "data")
clips, raws = [], []
for name in ("eval_clean", "eval_other"):
    pf = pq.ParquetFile(os.path.join(D, "unl", f"kspon_{name}.parquet"))
    i = 0
    for rg in range(pf.num_row_groups):
        for r in pf.read_row_group(rg, columns=["audio", "raw_transcription"]).to_pylist():
            i += 1
            if i % 3:  # every third utterance, about 2 hours in total
                continue
            x, sr = sf.read(io.BytesIO(r["audio"]["bytes"]), dtype="float32")
            assert sr == SR
            if len(x) < SR:
                continue
            clips.append((np.clip(x[: 10 * SR], -1, 1) * 32767).astype(np.int16))
            raws.append(r["raw_transcription"])
print(len(clips), "clips", round(sum(len(c) for c in clips) / SR / 3600, 2), "h")
print("with breath tag b/:", sum("b/" in t for t in raws), "| laugh l/:", sum("l/" in t for t in raws), "| noise n/:", sum("n/" in t for t in raws))
print(raws[:5])
path = os.path.join(D, "cache_unl_test.pkl")
with open(path, "rb") as f:
    d = pickle.load(f)
d["kspon"] = clips
with open(path, "wb") as f:
    pickle.dump(d, f, protocol=4)
with open(os.path.join(D, "kspon_raw_transcripts.pkl"), "wb") as f:
    pickle.dump(raws, f)
