"""Run the offline teacher over the unlabeled clips and store per-frame suppress probabilities.

Usage: label_unl.py train|test [teacher_name]
"""
import os
import pickle
import sys

import numpy as np
import torch

sys.path.insert(0, os.path.dirname(__file__))
import data  # noqa: E402
from model import Teacher, stack_frames, torch_features  # noqa: E402

split = sys.argv[1]  # train | test | kspon (breath-tagged KsponSpeech train utterances)
name = sys.argv[2] if len(sys.argv) > 2 else "teacher_v1"
torch.set_num_threads(6)
net = Teacher()
net.load_state_dict(torch.load(os.path.join(data.D, f"{name}.pt")))
net.eval()
if split == "kspon":
    clips = {"kspon": data.kspon(True)}
else:
    with open(os.path.join(data.D, f"cache_unl_{split}.pkl"), "rb") as f:
        clips = pickle.load(f)
labels = {}
with torch.no_grad():
    for src, items in clips.items():
        out, flagged, active = [], 0, 0
        for c in items:
            x = torch.from_numpy(data.to_float(c))[None]
            p = torch.sigmoid(net(stack_frames(torch_features(x)))[0])[0].numpy()
            act = data.activity(data.to_float(c))
            flagged += (p[: len(act)][act] > 0.9).sum()
            active += act.sum()
            out.append(p.astype(np.float16))
        labels[src] = out
        print(split, src, len(out), "clips; active frames the teacher is sure are sigh/groan:", round(flagged / max(active, 1) * 100, 2), "%", flush=True)
if split == "kspon":
    with open(os.path.join(data.D, "kspon_breath_labels.pkl"), "wb") as f:
        pickle.dump(labels["kspon"], f, protocol=4)
else:
    with open(os.path.join(data.D, f"cache_unl_{split}_labels.pkl"), "wb") as f:
        pickle.dump(labels, f, protocol=4)
