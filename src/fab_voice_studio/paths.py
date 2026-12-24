"""Where things live. FAB_VOICE_HOME moves all app data, which tests and portable copies rely on."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def install_dir() -> Path:
    """The program's own folder: read-only in a release."""
    return Path(sys.executable).parent if frozen() else Path(__file__).resolve().parents[2]


def assets() -> Path:
    return (Path(getattr(sys, "_MEIPASS", install_dir())) if frozen() else install_dir()) / "assets"


def home() -> Path:
    custom = os.environ.get("FAB_VOICE_HOME")
    base = Path(custom) if custom else Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "FabVoiceStudio"
    base.mkdir(parents=True, exist_ok=True)
    return base


def folder(name: str) -> Path:
    path = home() / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_output() -> Path:
    return Path(os.environ.get("USERPROFILE") or Path.home()) / "Music" / "Fab Voice Studio"
