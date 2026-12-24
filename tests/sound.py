"""Test tones."""

from __future__ import annotations

import numpy as np

from fab_voice_studio.audio import ffmpeg


def tone(seconds: float = 1.5, hz: float = 140, volume: float = 0.3) -> np.ndarray:
    """Buzzy, speech-like: harmonics with a slow swell."""
    t = np.arange(int(seconds * ffmpeg.RATE)) / ffmpeg.RATE
    x = sum(np.sin(2 * np.pi * hz * k * t) / k for k in range(1, 9))
    return (x / 2.5 * volume * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))).astype("float32")
