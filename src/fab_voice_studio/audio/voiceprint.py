"""Measured facts about a voice: the shape of its preview clip and its median pitch."""

from __future__ import annotations

import numpy as np

from ..domain.models import VoiceFacts
from .ffmpeg import RATE

BARS = 9


def peaks(pcm: np.ndarray, count: int) -> np.ndarray:
    """Loudest sample in each of `count` slices, scaled so the loudest slice is 1."""
    if count < 1 or len(pcm) == 0:
        return np.zeros(max(0, count), "float32")
    edges = np.linspace(0, len(pcm), count, endpoint=False).astype(int)
    top = np.maximum.reduceat(np.abs(pcm), np.unique(edges))
    top = np.interp(np.linspace(0, len(top) - 1, count), np.arange(len(top)), top)
    return top / max(0.01, float(top.max()))


def pitch(pcm: np.ndarray, rate: int = RATE) -> int | None:
    step = 3  # 16 kHz is plenty for speech pitch
    x, sr = pcm[: len(pcm) // step * step].reshape(-1, step).mean(axis=1), rate // step
    n, found = int(sr * 0.04), []
    for s in range(0, len(x) - n, n):
        w = x[s : s + n] - x[s : s + n].mean()
        if np.sqrt((w**2).mean()) < 0.02:
            continue
        r = np.correlate(w, w, "full")[n - 1 :]
        lo, hi = sr // 350, sr // 70
        k = lo + int(r[lo:hi].argmax())
        if r[k] > 0.5 * r[0]:
            found.append(sr / k)
    return round(float(np.median(found))) if found else None


def facts(pcm: np.ndarray) -> VoiceFacts:
    return VoiceFacts(pitch(pcm), [round(float(p) * 99) for p in peaks(pcm, BARS)])
