"""Pure formatting helpers: engine snapshot values -> display strings. No tkinter import."""
from __future__ import annotations

import time

from presets import PRESETS

DB_FLOOR = -60.0

STATE_COLORS = {"pass": "#2e9e4f", "muted": "#d83a3a", "off": "#8a8a8a", "bypass": "#8a8a8a", "error": "#8a8a8a"}


def state_key(snap):
    if snap.get("error"):
        return "error"
    if not snap.get("running"):
        return "off"
    if snap.get("bypass"):
        return "bypass"
    if snap.get("muted"):
        return "muted"
    return "pass"


def state_text(snap):
    key = state_key(snap)
    return {"error": "오류", "off": "꺼짐", "bypass": "바이패스", "muted": "차단 중", "pass": "통과 중"}[key]


def error_text(snap):
    """Full engine error message (shown in a small label under the header), or '' when there is none."""
    return snap.get("error") or ""


def state_color(key):
    return STATE_COLORS[key]


def power_button_text(snap):
    return "끄기" if snap.get("running") else "켜기"


def level_fraction(db, floor=DB_FLOOR):
    """Map dBFS to 0..1 for a level bar (floor dB -> 0, 0 dB -> 1)."""
    return min(1.0, max(0.0, (db - floor) / -floor))


def format_level(db):
    return "무음" if db <= -100 else f"{db:.0f} dB"


def format_prob(p):
    return f"{p:.2f}"


def threshold_fraction(preset_id):
    return PRESETS[preset_id]["on_th"]


def format_seconds(s):
    if s < 60:
        return f"{s:.1f}초"
    m, sec = divmod(int(round(s)), 60)
    return f"{m}분 {sec}초"


def format_latency(ms):
    return "-" if ms <= 0 else f"{ms:.0f} ms"


def format_glitches(drops, underruns):
    return f"{drops + underruns} (드롭 {drops} / 언더런 {underruns})"


def format_event(start_epoch, duration_s):
    return f"{time.strftime('%H:%M:%S', time.localtime(start_epoch))}  {duration_s:.2f}초"


def recent_events(events, n=10):
    """Newest first, formatted."""
    return [format_event(s, d) for s, d in reversed(events[-n:])]


def format_spans(spans):
    if not spans:
        return "차단된 구간 없음"
    return ", ".join(f"{s:.2f}–{e:.2f}초" for s, e in spans)


def selftest_status_text(state, progress):
    if state == "recording":
        return f"녹음 중… {int(progress * 100)}%"
    if state == "ready":
        return "녹음 완료"
    return "대기 중"


def preset_labels():
    return [(pid, p["label"]) for pid, p in PRESETS.items()]
