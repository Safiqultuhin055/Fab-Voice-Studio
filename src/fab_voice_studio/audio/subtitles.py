"""SRT and VTT. One caption per sentence; long sentences split into even parts."""

from __future__ import annotations

from dataclasses import dataclass

from ..domain.documents import Segment
from ..text.graphemes import width
from ..text.normalizer import tokenize
from ..text.sentences import sentences

MAX_LETTERS, MAX_SECONDS = 42, 5.0


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


def cues(segments: list[Segment], language: str) -> list[Cue]:
    out: list[Cue] = []
    for seg in segments:
        tokens = tokenize(seg.text, language)
        if not tokens:
            continue
        if len(seg.words) != len(tokens):  # the engine gave no timing: one caption for the paragraph is the honest answer
            out.append(Cue(seg.start, seg.end, " ".join(t.written for t in tokens if t.rule != "tag")))
            continue
        for group in sentences(tokens):
            words = [(tokens[i].written, seg.words[i]) for i in group if tokens[i].rule != "tag"]
            if words:
                out += _split(words, seg.kind == "word")
    return out


def _split(words: list[tuple[str, tuple[float, float]]], can_split: bool) -> list[Cue]:
    full = width(" ".join(w for w, _ in words))
    parts = max(-(-full // MAX_LETTERS), int(-(-(words[-1][1][1] - words[0][1][0]) // MAX_SECONDS)), 1) if can_split else 1
    out: list[Cue] = []
    first = so_far = part = 0
    for i, (w, _) in enumerate(words):
        so_far += width(w) + 1
        now = int(so_far / (full + 1) * parts + 1e-9)
        if now > part or i == len(words) - 1:
            piece = words[first : i + 1]
            out.append(Cue(piece[0][1][0], max(piece[-1][1][1], piece[0][1][0] + 0.1), " ".join(p for p, _ in piece)))
            first, part = i + 1, now
    return out


def _stamp(t: float, comma: str) -> str:
    ms = round(t * 1000)
    return f"{ms // 3_600_000:02}:{ms // 60_000 % 60:02}:{ms // 1000 % 60:02}{comma}{ms % 1000:03}"


def srt(found: list[Cue]) -> str:
    return "\n".join(f"{n}\n{_stamp(c.start, ',')} --> {_stamp(c.end, ',')}\n{c.text}\n" for n, c in enumerate(found, 1))


def vtt(found: list[Cue]) -> str:
    return "WEBVTT\n\n" + "\n".join(f"{_stamp(c.start, '.')} --> {_stamp(c.end, '.')}\n{c.text}\n" for c in found)
