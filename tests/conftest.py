from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["FAB_VOICE_HOME"] = tempfile.mkdtemp(prefix="fab-voice-tests-")  # also covers what runs before the first test

from fab_voice_studio.audio import ffmpeg
from sound import tone


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """No test touches the user's real data."""
    monkeypatch.setenv("FAB_VOICE_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture(scope="session")
def clips(tmp_path_factory) -> dict[str, bytes]:
    d = tmp_path_factory.mktemp("clips")
    padded = np.concatenate([np.zeros(9600, "float32"), tone(), np.zeros(24000, "float32")])
    ffmpeg.encode(padded, d / "a.mp3", "mp3", kbps=64)
    ffmpeg.encode(padded, d / "a.wav", "wav")
    ffmpeg.encode(np.zeros(48000, "float32"), d / "s.mp3", "mp3", kbps=64)
    return {"mp3": (d / "a.mp3").read_bytes(), "wav": (d / "a.wav").read_bytes(), "silence": (d / "s.mp3").read_bytes()}
