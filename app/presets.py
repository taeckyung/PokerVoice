"""Sensitivity presets. This is the only file that holds gate numbers for the app. Labels live in i18n (preset.<id>)."""

PRESETS = {
    "safe": {"on_th": 0.95, "off_th": 0.3, "on_frames": 10, "off_frames": 8},
    "balanced": {"on_th": 0.9, "off_th": 0.3, "on_frames": 5, "off_frames": 8},
    "fast": {"on_th": 0.7, "off_th": 0.3, "on_frames": 3, "off_frames": 8},
}
DEFAULT_PRESET = "safe"


def gate_kwargs(preset_id):
    """Keyword arguments for Processor / Gate from a preset id."""
    p = PRESETS[preset_id]
    return {k: p[k] for k in ("on_th", "off_th", "on_frames", "off_frames")}
