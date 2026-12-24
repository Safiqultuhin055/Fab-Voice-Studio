"""Checking, trimming and levelling one paragraph; joining paragraphs into a track."""

from __future__ import annotations

import wave
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import numpy as np

from ..domain.documents import Segment, Take
from ..domain.models import BadAudio, Timing
from . import ffmpeg
from .ffmpeg import RATE

_LEAD, _TAIL = 0.06, 0.12
PEAK_DBTP = -1.0


def trim(pcm: np.ndarray, timings: list[Timing]) -> tuple[np.ndarray, list[Timing]]:
    """Cut silence at both ends and move the timings with it."""
    loud = np.flatnonzero(np.abs(pcm) > max(0.004, float(np.abs(pcm).max(initial=0)) * 0.01))
    if len(loud) == 0 or float(np.abs(pcm).max()) < 0.01:
        raise BadAudio("The engine returned silence.")
    a, b = max(0, int(loud[0] - _LEAD * RATE)), min(len(pcm), int(loud[-1] + _TAIL * RATE))
    cut = pcm[a:b]
    length, shift = len(cut) / RATE, a / RATE
    if length < 0.2:
        raise BadAudio("The engine returned almost no audio.")
    return cut, settle(cut, [Timing(t.start - shift, t.end - shift) for t in timings])


_REACH = 0.6  # s, the furthest a reported time may be moved; Piper leaves up to 0.35 s of silence after a sentence


def settle(pcm: np.ndarray, timings: list[Timing]) -> list[Timing]:
    """Line the engine's times up with the sound it sent.

    Edge reports Bangla words 75 to 120 ms early, and every engine is loose around pauses. A shift that word starts
    and word ends agree on is taken out of the whole clip. Words beside a pause are then moved to where the sound
    really stops and starts. Words that share one time (a sentence) move together.
    """
    spans = [list(s) for s in dict.fromkeys((t.start, t.end) for t in timings)]
    hop = RATE // 200
    if not spans:
        return timings
    energy = np.sqrt(np.mean(pcm[: len(pcm) // hop * hop].reshape(-1, hop) ** 2, axis=1))
    edges = np.flatnonzero(np.diff(np.concatenate([[0], (energy > energy.max() * 0.01).astype(np.int8), [0]]))) / 200
    first, last = float(edges[0]), float(edges[-1])
    pauses = [(float(a), float(b)) for a, b in zip(edges[1:-1:2], edges[2:-1:2], strict=True) if b - a >= 0.08]

    def beside(a: float, b: float, reach: float) -> int | None:
        """The word after which this pause falls."""
        best, most = None, 0.0
        for i in range(len(spans) - 1):
            shared = min(b, spans[i + 1][0] + reach) - max(a, spans[i][1] - reach)
            if shared > most and abs(spans[i + 1][0] - b) < _REACH and abs(spans[i][1] - a) < _REACH:
                best, most = i, shared
        return best

    starts, ends = [first - spans[0][0]], [last - spans[-1][1]]
    for a, b in pauses:
        if b - a >= 0.2 and (i := beside(a, b, 0.0)) is not None:
            starts.append(b - spans[i + 1][0])
            ends.append(a - spans[i][1])
    s, e = float(np.median(starts)), float(np.median(ends))
    move = (min(s, e) if s > 0 else max(s, e)) if s * e > 0 and max(abs(s), abs(e)) < 0.3 else 0.0
    old = [tuple(x) for x in spans]
    for x in spans:
        x[0] += move
        x[1] += move
    if abs(first - spans[0][0]) < _REACH:
        spans[0][0] = first
    if abs(last - spans[-1][1]) < _REACH:
        spans[-1][1] = last
    for a, b in pauses:
        i = beside(a, b, 0.06)
        if i is not None and a > spans[i][0] and b < spans[i + 1][1]:
            spans[i][1], spans[i + 1][0] = a, b
    length = len(pcm) / RATE
    new = {
        o: Timing(round(min(length, max(0.0, x[0])), 3), round(min(length, max(0.0, x[0], x[1])), 3))
        for o, x in zip(old, spans, strict=True)
    }
    return [new[(t.start, t.end)] for t in timings]


def natural(words: Sequence[str], timings: list[Timing], pace: float = 1.0) -> Callable[[float], float]:
    """How long a person talking would stay silent from a given moment, in seconds.

    Voices made for reading leave the same second after every sentence, and that is what gives them away. People rest
    briefly at a comma, longer after a long sentence than after a short one, and longest after a question. Measured on a
    narration the studio likes: middle value 0.33 s, one pause in seven longer than 0.43 s. `pace` is the chosen speed.
    """
    known = len(words) == len(timings) and bool(words)

    def rest(at: float) -> float:
        if not known:  # no word times, so no telling a comma from a full stop
            return 0.6 / pace
        i = max((n for n, t in enumerate(timings) if t.end <= at + 0.06), default=None)
        if i is None or (i + 1 < len(words) and timings[i + 1].start < at - 0.06):
            return 0.25 / pace  # inside a sentence that has only one time for all its words
        marks = words[i][len(words[i].rstrip(_MARKS)) :]
        first = next((n for n in range(i, 0, -1) if words[n - 1].rstrip(_CLOSING).endswith(_STOPS)), 0)
        said = min(6.0, max(0.0, timings[i].end - timings[first].start))
        if "?" in marks:
            base = 0.36 + 0.03 * said
        elif "…" in marks or "..." in marks:
            base = 0.55
        elif any(m in marks for m in _STOPS):
            base = 0.24 + 0.035 * said
        else:
            base = 0.18 + 0.01 * said
        uneven = zlib.crc32(f"{i}{words[i]}".encode()) % 21 / 100 - 0.1  # up to a tenth either way, the same on every run
        return base * (1 + uneven) / pace

    return rest


_CLOSING = "\"'”’)]}»"
_STOPS = ("।", "॥", ".", "!", "?", "…")
_MARKS = _CLOSING + "".join(_STOPS) + ",;:—–-"


def tighten(pcm: np.ndarray, timings: list[Timing], longest: float | Callable[[float], float]) -> tuple[np.ndarray, list[Timing]]:
    """Shorten silences inside the clip to `longest` seconds, one length for all or one for the moment each starts.

    The middle goes, so breaths beside words stay.
    """
    hop = RATE // 200
    energy = np.sqrt(np.mean(pcm[: len(pcm) // hop * hop].reshape(-1, hop) ** 2, axis=1))
    edges = np.flatnonzero(np.diff(np.concatenate([[0], (energy > energy.max(initial=0) * 0.01).astype(np.int8), [0]]))) * hop
    cuts = []
    for a, b in zip(edges[1:-1:2].tolist(), edges[2:-1:2].tolist(), strict=True):
        keep = round((longest(a / RATE) if callable(longest) else longest) * RATE)
        if b - a > keep + hop:
            cuts.append((a + keep // 2, b - keep + keep // 2))
    if not cuts:
        return pcm, timings
    pieces, at, ramp = [], 0, np.linspace(0, 1, hop, dtype="float32")
    for a, b in cuts:
        pieces.append(pcm[at:a])
        after = pcm[b : b + hop]
        pieces.append(pcm[a : a + hop] * (1 - ramp) + after * ramp)  # a short blend, so room noise does not click
        at = b + hop
    pieces.append(pcm[at:])

    def moved(t: float) -> float:
        return round(t - sum(min(max(t - a / RATE, 0.0), (b - a) / RATE) for a, b in cuts), 3)

    return np.concatenate(pieces), [Timing(moved(t.start), moved(t.end)) for t in timings]


def level(pcm: np.ndarray, lufs: float, target: float | None) -> np.ndarray:
    """Bring speech to a target loudness with true peaks at or below −1 dBTP, then measure and correct."""
    if target is None:
        return pcm
    gain = min(24.0, max(-24.0, target - lufs))
    out = pcm
    for _ in range(3):
        # the limiter works at four times the rate, so it sees peaks between samples
        out = ffmpeg.filtered(
            pcm,
            f"volume={gain:.3f}dB,aresample={RATE * 4},alimiter=limit=0.86:attack=2:release=60:level=0:latency=1,aresample={RATE}",
        )
        out = np.pad(out, (0, max(0, len(pcm) - len(out))))[: len(pcm)]
        miss = target - ffmpeg.measure(out)[0]
        if abs(miss) < 0.3:
            break
        gain = min(30.0, gain + miss)
    return out


def write_wav(path: Path, pcm: np.ndarray, rate: int = RATE) -> None:
    part = path.with_suffix(".part")
    with wave.open(str(part), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(pcm, -1, 1) * 32767).astype("<i2").tobytes())
    part.replace(path)


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, RATE):
            return ffmpeg.decode(path)
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype("float32") / 32767


@dataclass
class Track:
    """Finished audio plus the map from time to words."""

    title: str
    language: str
    pcm: np.ndarray
    segments: list[Segment]
    missing: int = 0  # paragraphs with text but no current audio
    sources: tuple[str, ...] = ()

    @property
    def duration(self) -> float:
        return len(self.pcm) / RATE

    @cached_property
    def envelope(self) -> np.ndarray:
        """200 peaks a second: enough to draw from, small enough to redraw while resizing."""
        step = RATE // 200
        whole = np.abs(self.pcm[: len(self.pcm) // step * step]).reshape(-1, step)
        return whole.max(axis=1) if len(whole) else np.zeros(1, "float32")


def levelled(take: Take, loudness: str, target: float | None) -> np.ndarray:
    if target is None:
        return read_wav(take.path)
    cached = take.path.with_name(f"{take.path.stem}.{loudness}.wav")
    if not cached.exists():
        pcm = read_wav(take.path)
        write_wav(cached, level(pcm, take.lufs if take.lufs is not None else ffmpeg.measure(pcm)[0], target))
    return read_wav(cached)


def join(parts: list[tuple[Take, np.ndarray, str, float]], title: str, language: str, missing: int = 0) -> Track:
    """parts: take, its levelled audio, the voice's display name, and the pause after it in seconds."""
    pieces: list[np.ndarray] = []
    segments: list[Segment] = []
    at = 0
    for n, (take, pcm, voice, pause) in enumerate(parts):
        t0 = at / RATE
        segments.append(
            Segment(
                take.block_id,
                take.text,
                voice,
                take.voice.engine,
                take.kind,
                t0,
                t0 + len(pcm) / RATE,
                [Timing(t.start + t0, t.end + t0) for t in take.timings],
            )
        )
        pieces.append(pcm)
        at += len(pcm)
        if n < len(parts) - 1 and pause > 0:
            gap = np.zeros(round(pause * RATE), "float32")
            pieces.append(gap)
            at += len(gap)
    pcm_all = np.concatenate(pieces) if pieces else np.zeros(0, "float32")
    return Track(title, language, pcm_all, segments, missing, tuple(dict.fromkeys(t.source for t, *_ in parts if t.source)))
