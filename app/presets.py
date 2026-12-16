"""Sensitivity presets. This is the only file that holds gate numbers for the app."""

PRESETS = {
    "safe": {"label": "안전: 말 끊김 최소", "on_th": 0.95, "off_th": 0.3, "on_frames": 10, "off_frames": 8},
    "balanced": {"label": "균형", "on_th": 0.9, "off_th": 0.3, "on_frames": 5, "off_frames": 8},
    "fast": {"label": "빠름: 반응 우선", "on_th": 0.7, "off_th": 0.3, "on_frames": 3, "off_frames": 8},
}
DEFAULT_PRESET = "safe"


def gate_kwargs(preset_id):
    """Keyword arguments for Processor / Gate from a preset id."""
    p = PRESETS[preset_id]
    return {k: p[k] for k in ("on_th", "off_th", "on_frames", "off_frames")}
