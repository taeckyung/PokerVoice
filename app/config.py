"""User settings stored as JSON."""
from __future__ import annotations

import dataclasses
import json
import os
from dataclasses import dataclass
from typing import Optional

from i18n import DEFAULT_LANGUAGE, LANGUAGES
from presets import DEFAULT_PRESET, PRESETS


@dataclass
class Config:
    input_device: Optional[str] = None
    output_device: str = "CABLE Input"
    monitor_device: Optional[str] = None
    preset: str = DEFAULT_PRESET
    start_minimized: bool = False
    autostart: bool = False
    language: str = DEFAULT_LANGUAGE


def config_path():
    env = os.environ.get("POKERVOICE_CONFIG")
    if env:
        return env
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
        return os.path.join(base, "PokerVoice", "config.json")
    return os.path.join(os.path.expanduser("~"), ".config", "pokervoice", "config.json")


def _valid(name, value):
    if name == "preset":
        return isinstance(value, str) and value in PRESETS
    if name == "language":
        return isinstance(value, str) and value in LANGUAGES
    if name == "output_device":
        return isinstance(value, str) and value != ""
    if name in ("input_device", "monitor_device"):
        return value is None or isinstance(value, str)
    return isinstance(value, bool)


def load(path=None):
    """Read the config. A missing or damaged file gives defaults; bad single values fall back individually."""
    cfg = Config()
    try:
        with open(path or config_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return cfg
    if not isinstance(data, dict):
        return cfg
    for field in dataclasses.fields(Config):
        if field.name in data and _valid(field.name, data[field.name]):
            setattr(cfg, field.name, data[field.name])
    return cfg


def save(cfg, path=None):
    """Write atomically: temp file in the same directory, then os.replace."""
    path = path or config_path()
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dataclasses.asdict(cfg), f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
