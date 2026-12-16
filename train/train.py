"""Train the frame-level suppress classifier and export a single-step streaming ONNX model."""
import argparse
import os
import sys
import time

import numpy as np
import torch
import torch.nn.functional as F

sys.path.insert(0, os.path.dirname(__file__))
import data  # noqa: E402
from model import Net, Teacher, stack_frames, torch_features  # noqa: E402

OUT = os.path.join(os.path.dirname(__file__), "..", "app")


class Stream(torch.utils.data.IterableDataset):
    def __init__(self, pools, batch, unlabeled=None):
        self.pools, self.batch, self.unlabeled = pools, batch, unlabeled

    def __iter__(self):
        info = torch.utils.data.get_worker_info()
        rng = np.random.default_rng([info.id if info else 0, int(time.time())])
        while True:
            n_unl = self.batch // 3 if self.unlabeled else 0
            ex = [data.make_example(rng, self.pools) for _ in range(self.batch - n_unl)]
            ex += [data.make_unlabeled_example(rng, self.unlabeled, self.pools) for _ in range(n_unl)]
            yield tuple(torch.from_numpy(np.stack(a)) for a in zip(*ex))


def fixed_set(pools, n, seed):
    rng = np.random.default_rng(seed)
    ex = [data.make_example(rng, pools) for _ in range(n)]
    return tuple(torch.from_numpy(np.stack(a)) for a in zip(*ex))


def pick_device():
    """A GPU only if one is completely idle (shared server); otherwise CPU."""
    import subprocess

    if not torch.cuda.is_available():
        return torch.device("cpu")
    try:
        q = subprocess.run(
            ["nvidia-smi", "--query-gpu=index,memory.used,utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=20,
        ).stdout
        for line in q.strip().splitlines():
            i, mem, util = (int(v) for v in line.split(","))
            if mem < 500 and util < 5:
                return torch.device(f"cuda:{i}")
    except Exception as e:
        print("gpu query failed:", e)
    return torch.device("cpu")


@torch.no_grad()
def validate(net, val):
    x, y, w, kind = val
    dev = next(net.parameters()).device
    p = torch.sigmoid(net(stack_frames(torch_features(x)).to(dev))[0]).cpu()
    out = {}
    for i, c in enumerate(data.CATS):
        m = kind == i
        out[c] = (p[m] > 0.5).float().mean().item()  # share of active frames flagged
    return out


def export(net, path):
    class Step(torch.nn.Module):
        def __init__(self, net):
            super().__init__()
            self.net = net

        def forward(self, feat, h):
            logit, h = self.net(feat, h)
            return torch.sigmoid(logit), h

    torch.onnx.export(
        Step(net).eval(),
        (torch.zeros(1, 1, 200), torch.zeros(1, 1, net.hidden)),
        path,
        input_names=["feat", "h_in"],
        output_names=["prob", "h_out"],
        opset_version=17,
        dynamo=False,
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=6000)
    ap.add_argument("--batch", type=int, default=48)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--name", default="sigh")
    ap.add_argument("--distill", action="store_true", help="add teacher-labeled spontaneous speech to every batch")
    ap.add_argument("--kspon", action="store_true", help="use KsponSpeech train data (personal-use model only)")
    ap.add_argument("--teacher", action="store_true", help="train the offline bidirectional labeler")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--unl-labels", default=None, help="teacher label file for the AMI/YODAS clips (in data/)")
    a = ap.parse_args()

    torch.manual_seed(0)
    torch.set_num_threads(a.threads)
    train_pools, test_pools = data.load_pools("train", a.kspon), data.load_pools("test")
    print({c: len(v) for c, v in train_pools.items()}, {c: len(v) for c, v in test_pools.items()}, flush=True)
    val = fixed_set(test_pools, 96, seed=1)
    loader = torch.utils.data.DataLoader(
        Stream(train_pools, a.batch, data.load_unlabeled("train", a.kspon, a.unl_labels) if a.distill else None), batch_size=None, num_workers=a.workers, prefetch_factor=4
    )
    dev = pick_device()
    print("device", dev, flush=True)
    net = (Teacher() if a.teacher else Net()).to(dev)
    opt = torch.optim.AdamW(net.parameters(), lr=a.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, a.lr, total_steps=a.steps, pct_start=0.05)
    t0, run = time.time(), 0.0
    for step, (x, y, w, _) in enumerate(loader, 1):
        y, w = y.to(dev), w.to(dev)
        logit, _ = net(stack_frames(torch_features(x)).to(dev))
        loss = (F.binary_cross_entropy_with_logits(logit, y, reduction="none") * w).sum() / w.sum()
        opt.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 5.0)
        opt.step()
        sched.step()
        run = loss.item() if step == 1 else 0.98 * run + 0.02 * loss.item()
        if step % 500 == 0 or step == a.steps:
            net.eval()
            v = validate(net, val)
            net.train()
            print(step, f"loss {run:.4f}", {k: round(x, 3) for k, x in v.items()}, f"{time.time() - t0:.0f}s", flush=True)
        if step >= a.steps:
            break
    net.eval().cpu()
    if a.teacher:
        torch.save(net.state_dict(), os.path.join(data.D, f"{a.name}.pt"))
    else:
        torch.save(net.state_dict(), os.path.join(OUT, f"{a.name}.pt"))
        export(net, os.path.join(OUT, f"{a.name}.onnx"))
    print("saved", flush=True)


if __name__ == "__main__":
    main()
