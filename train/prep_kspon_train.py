"""KsponSpeech train zips (AI-Hub, personal-use model only) -> one flat int16 file per zip.

Takes every STEP-th utterance so all recording sessions are covered. The index stores, per
utterance: start sample, length, and whether the transcript carries a breath tag (b/).
Utterances without it are used as plain "let through" speech; the rest go to the teacher.

Usage: prep_kspon_train.py <zip> [<zip> ...]
"""
import os
import sys
import zipfile

import numpy as np

SR = 16000
STEP = 20
D = os.path.join(os.path.dirname(__file__), "..", "data")

for path in sys.argv[1:]:
    name = os.path.basename(path).replace(".zip", "").lower()  # ksponspeech_01
    z = zipfile.ZipFile(path)
    pcm = sorted(i.filename for i in z.infolist() if i.filename.endswith(".pcm"))[::STEP]
    idx, pos = [], 0
    with open(os.path.join(D, f"{name}.i16"), "wb") as out:
        for fn in pcm:
            x = np.frombuffer(z.read(fn), dtype="<i2")[: 10 * SR]
            if len(x) < SR:
                continue
            text = z.read(fn[:-4] + ".txt").decode("cp949", "replace")
            out.write(x.tobytes())
            idx.append((pos, len(x), int("b/" in text)))
            pos += len(x)
    idx = np.array(idx, dtype=np.int64)
    np.save(os.path.join(D, f"{name}_idx.npy"), idx)
    print(name, len(idx), "utts", round(pos / SR / 3600, 1), "h;", int(idx[:, 2].sum()), "with breath tag", flush=True)
