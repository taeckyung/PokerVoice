"""Streaming front end and gate shared by training, evaluation and the realtime app.

Everything here is numpy only, so the Windows app needs no torch.
One frame = 10 ms (160 samples at 16 kHz). The feature for frame t uses samples up to the
end of block t, so a decision is available for the very block that produced it: no lookahead.
"""
import numpy as np

SR = 16000
HOP = 160
WIN = 400
NFFT = 512
NMEL = 40
STACK = 5  # current frame + 4 previous frames are fed to the model
LOG_EPS = 1e-6
FEAT_SHIFT = 7.0
FEAT_SCALE = 3.0
SILENCE_FEAT = (np.log(LOG_EPS) + FEAT_SHIFT) / FEAT_SCALE


def mel_filterbank(sr=SR, nfft=NFFT, nmel=NMEL, fmin=60.0, fmax=7600.0):
    def hz2mel(f):
        return 2595.0 * np.log10(1.0 + f / 700.0)

    def mel2hz(m):
        return 700.0 * (10.0 ** (m / 2595.0) - 1.0)

    pts = mel2hz(np.linspace(hz2mel(fmin), hz2mel(fmax), nmel + 2))
    freqs = np.linspace(0, sr / 2, nfft // 2 + 1)
    fb = np.zeros((nfft // 2 + 1, nmel), dtype=np.float32)
    for m in range(nmel):
        lo, ce, hi = pts[m], pts[m + 1], pts[m + 2]
        up = (freqs - lo) / (ce - lo)
        down = (hi - freqs) / (hi - ce)
        fb[:, m] = np.maximum(0.0, np.minimum(up, down))
    return fb


MEL = mel_filterbank()
WINDOW = np.hanning(WIN + 1)[:-1].astype(np.float32)


class StreamingFeatures:
    """Feed 160-sample float32 blocks in [-1, 1]; get the stacked feature vector for that block."""

    def __init__(self):
        self.buf = np.zeros(WIN, dtype=np.float32)
        self.stack = np.full((STACK, NMEL), SILENCE_FEAT, dtype=np.float32)

    def push(self, block):
        self.buf[:-HOP] = self.buf[HOP:]
        self.buf[-HOP:] = block
        spec = np.fft.rfft(self.buf * WINDOW, NFFT)
        power = (spec.real**2 + spec.imag**2).astype(np.float32)
        feat = (np.log(power @ MEL + LOG_EPS) + FEAT_SHIFT) / FEAT_SCALE
        self.stack[:-1] = self.stack[1:]
        self.stack[-1] = feat
        return self.stack.reshape(-1)


class Gate:
    """Turns per-frame suppress probabilities into a mute decision with hysteresis.

    on_frames  : consecutive frames above on_th needed before muting
    off_frames : consecutive frames below off_th needed before unmuting
    """

    def __init__(self, on_th=0.6, off_th=0.3, on_frames=3, off_frames=8):
        self.on_th, self.off_th = on_th, off_th
        self.on_frames, self.off_frames = on_frames, off_frames
        self.muted = False
        self.count = 0

    def update(self, p):
        if not self.muted:
            self.count = self.count + 1 if p > self.on_th else 0
            if self.count >= self.on_frames:
                self.muted, self.count = True, 0
        else:
            self.count = self.count + 1 if p < self.off_th else 0
            if self.count >= self.off_frames:
                self.muted, self.count = False, 0
        return self.muted


def gate_sequence(probs, **kw):
    g = Gate(**kw)
    return np.array([g.update(p) for p in probs], dtype=bool)


class Decimator:
    """Streaming low-pass + keep every k-th sample (48 kHz -> 16 kHz for the detector only)."""

    def __init__(self, factor, taps=63, cutoff_hz=7000.0):
        self.factor = factor
        n = np.arange(taps) - (taps - 1) / 2
        fc = cutoff_hz / (SR * factor)
        h = 2 * fc * np.sinc(2 * fc * n) * np.hamming(taps)
        self.h = (h / h.sum()).astype(np.float32)
        self.state = np.zeros(taps - 1, dtype=np.float32)

    def push(self, block):
        x = np.concatenate([self.state, block])
        self.state = x[-len(self.state) :]
        return np.convolve(x, self.h, mode="valid")[:: self.factor]


class Processor:
    """Audio in, same audio out, with sighs and groans faded to silence. No lookahead.

    Feed mono float32 blocks of exactly 10 ms (rate // 100 samples).
    """

    def __init__(self, model_path, rate=48000, hidden=96, **gate):
        import onnxruntime as ort

        if rate % SR:
            raise ValueError("rate must be a multiple of 16000")
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        self.sess = ort.InferenceSession(model_path, so, providers=["CPUExecutionProvider"])
        self.block = rate // 100
        self.decim = Decimator(rate // SR) if rate != SR else None
        self.feats = StreamingFeatures()
        self.h = np.zeros((1, 1, hidden), dtype=np.float32)
        self.gate = Gate(**gate)
        self.gain = 1.0
        self.prob = 0.0
        self.bypass = False

    def process(self, block):
        x16 = self.decim.push(block) if self.decim else block
        feat = self.feats.push(x16)
        p, self.h = self.sess.run(None, {"feat": feat.reshape(1, 1, -1), "h_in": self.h})
        self.prob = float(p.reshape(-1)[0])
        muted = self.gate.update(self.prob) and not self.bypass
        target = 0.0 if muted else 1.0
        if target == self.gain:
            return block * self.gain
        ramp = np.linspace(self.gain, target, self.block, endpoint=False, dtype=np.float32)
        self.gain = target
        return block * ramp
