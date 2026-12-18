"""Pure formatting helpers: engine snapshot values -> display strings. No tkinter import."""
from __future__ import annotations

import time

from i18n import tr
from presets import PRESETS

DB_FLOOR = -60.0

STATE_COLORS = {"pass": "#34c77b", "muted": "#f0524f", "off": "#6b7280", "bypass": "#6b7280", "error": "#6b7280"}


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
    return tr("state." + key)


def error_text(snap):
    """Full engine error message (shown in a small label under the header), or '' when there is none."""
    return snap.get("error") or ""


def state_color(key):
    return STATE_COLORS[key]


def power_button_text(snap):
    return tr("power.off") if snap.get("running") else tr("power.on")


def level_fraction(db, floor=DB_FLOOR):
    """Map dBFS to 0..1 for a level bar (floor dB -> 0, 0 dB -> 1)."""
    return min(1.0, max(0.0, (db - floor) / -floor))


def format_level(db):
    return tr("level.silent") if db <= -100 else f"{db:.0f} dB"


def format_prob(p):
    return f"{p:.2f}"


def threshold_fraction(preset_id):
    return PRESETS[preset_id]["on_th"]


def format_seconds(s):
    if s < 60:
        return tr("fmt.seconds", s=s)
    m, sec = divmod(int(round(s)), 60)
    return tr("fmt.min_sec", m=m, s=sec)


def format_latency(ms):
    return "-" if ms <= 0 else f"{ms:.0f} ms"


def format_glitches(drops, underruns):
    return tr("fmt.glitches", total=drops + underruns, drops=drops, underruns=underruns)


def format_event(start_epoch, duration_s):
    return tr("fmt.event", time=time.strftime("%H:%M:%S", time.localtime(start_epoch)), dur=duration_s)


def recent_events(events, n=10):
    """Newest first, formatted."""
    return [format_event(s, d) for s, d in reversed(events[-n:])]


def format_spans(spans):
    if not spans:
        return tr("spans.none")
    return ", ".join(tr("fmt.span", start=s, end=e) for s, e in spans)


def selftest_status_text(state, progress):
    if state == "recording":
        return tr("selftest.recording", pct=int(progress * 100))
    if state == "ready":
        return tr("selftest.ready")
    return tr("selftest.idle")


def preset_labels():
    return [(pid, tr("preset." + pid)) for pid in PRESETS]


def preset_description(preset_id):
    return tr("preset.desc." + preset_id)
