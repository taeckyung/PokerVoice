"""Torch twin of app/core.py features plus the model."""
import os
import sys

import torch
import torch.nn as nn
import torch.nn.functional as F

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import core  # noqa: E402

_MEL = torch.from_numpy(core.MEL)
_WINDOW = torch.from_numpy(core.WINDOW)


def torch_features(x):
    """(B, N) float waveform -> (B, N // HOP, NMEL), frame t ends at sample (t + 1) * HOP."""
    x = F.pad(x, (core.WIN - core.HOP, 0))
    frames = x.unfold(1, core.WIN, core.HOP) * _WINDOW
    spec = torch.fft.rfft(frames, core.NFFT)
    power = spec.real**2 + spec.imag**2
    return (torch.log(power @ _MEL + core.LOG_EPS) + core.FEAT_SHIFT) / core.FEAT_SCALE


def stack_frames(feats):
    """(B, T, NMEL) -> (B, T, STACK * NMEL), oldest frame first, like StreamingFeatures."""
    b, t, m = feats.shape
    pad = feats.new_full((b, core.STACK - 1, m), core.SILENCE_FEAT)
    win = torch.cat([pad, feats], dim=1).unfold(1, core.STACK, 1)  # (B, T, M, STACK)
    return win.permute(0, 1, 3, 2).reshape(b, t, core.STACK * m)


class Teacher(nn.Module):
    """Offline labeler: sees the whole recording in both directions, so it has no delay budget."""

    def __init__(self, hidden=128):
        super().__init__()
        self.inp = nn.Sequential(nn.Linear(core.STACK * core.NMEL, hidden), nn.ReLU())
        self.gru = nn.GRU(hidden, hidden, num_layers=2, batch_first=True, bidirectional=True)
        self.out = nn.Sequential(nn.Linear(2 * hidden, 64), nn.ReLU(), nn.Linear(64, 1))

    def forward(self, stacked, h=None):
        y, h = self.gru(self.inp(stacked), h)
        return self.out(y).squeeze(-1), h


class Net(nn.Module):
    def __init__(self, hidden=96):
        super().__init__()
        self.hidden = hidden
        self.inp = nn.Sequential(nn.Linear(core.STACK * core.NMEL, hidden), nn.ReLU())
        self.gru = nn.GRU(hidden, hidden, batch_first=True)
        self.out = nn.Sequential(nn.Linear(hidden, 48), nn.ReLU(), nn.Linear(48, 1))

    def forward(self, stacked, h=None):
        y, h = self.gru(self.inp(stacked), h)
        return self.out(y).squeeze(-1), h
