"""Shared test setup: import paths and helpers."""
import os
import sys
import wave

import numpy as np

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
APP = os.path.join(ROOT, "app")
MODEL = os.path.join(APP, "sigh.onnx")
DEMO = os.path.join(ROOT, "demo", "demo_before.wav")
for p in (APP, TESTS):
    if p not in sys.path:
        sys.path.insert(0, p)


def use_language(testcase, lang):
    """Select the UI language for one test and restore English afterwards."""
    import i18n

    i18n.set_language(lang)
    testcase.addCleanup(i18n.set_language, "en")


def load_demo():
    """demo_before.wav as float32 mono at 48 kHz.

    The clip is cut from datasets that cannot be redistributed here, so it is not in the repository;
    tests that need it are skipped until train/demo.py has produced it.
    """
    if not os.path.exists(DEMO):
        import unittest

        raise unittest.SkipTest("demo/demo_before.wav missing (make it with train/demo.py)")
    with wave.open(DEMO, "rb") as w:
        assert w.getframerate() == 48000 and w.getsampwidth() == 2
        ch = w.getnchannels()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).reshape(-1, ch).mean(axis=1) / 32768.0
    return x.astype(np.float32)


def sine(seconds=1.0, freq=440.0, amp=0.2, rate=48000):
    t = np.arange(int(seconds * rate)) / rate
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)
