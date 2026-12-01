"""Per-OS locations for app data (models) and the wallpaper library."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP = "WallUp"


def data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    d = base / APP
    d.mkdir(parents=True, exist_ok=True)
    return d


def models_dir() -> Path:
    d = data_dir() / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d


def default_library() -> Path:
    # WALLUP_LIBRARY overrides the location (used by tests).
    return Path(os.environ.get("WALLUP_LIBRARY") or Path.home() / "Pictures" / APP)
