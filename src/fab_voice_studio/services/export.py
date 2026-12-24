"""Writes MP3, WAV, SRT and VTT with safe names, checks the result, and never overwrites."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from ..audio import ffmpeg, subtitles
from ..audio.process import Track
from ..domain.documents import Segment
from ..domain.models import StudioError, Timing

_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"{d}{n}" for d in ("COM", "LPT") for n in range(1, 10))}


def safe_name(title: str) -> str:
    """Keeps Bangla letters; drops what Windows forbids."""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "", unicodedata.normalize("NFC", title))
    s = re.sub(r"\s+", " ", s).strip()[:80].rstrip(". ")
    if s.partition(".")[0].strip().upper() in _RESERVED:
        s = f"_{s}"
    return s or "audio"


def free_path(folder: Path, stem: str, suffix: str) -> Path:
    path, n = folder / f"{stem}.{suffix}", 2
    while path.exists():
        path, n = folder / f"{stem} ({n}).{suffix}", n + 1
    return path


def _alone(s: Segment) -> Segment:
    return Segment(
        s.block_id,
        s.text,
        s.voice,
        s.engine,
        s.kind,
        0,
        s.end - s.start,
        [Timing(w.start - s.start, w.end - s.start) for w in s.words],
    )


def export(
    track: Track, folder: Path, kind: str, *, kbps: int = 192, wav_rate: int = 48000, per_paragraph: bool = False
) -> list[Path]:
    if not track.segments:
        raise StudioError("There is no audio to export yet.")
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise StudioError(f"The folder {folder} can’t be used. Choose another one in Settings.") from None
    stem = safe_name(track.title)
    if not per_paragraph:
        return [_write(track, track.segments, 0, track.duration, folder, stem, kind, kbps, wav_rate)]
    return [
        _write(track, [_alone(s)], s.start, s.end, folder, f"{stem} {n:02}", kind, kbps, wav_rate)
        for n, s in enumerate(track.segments, 1)
    ]


def _write(
    track: Track, segments: list[Segment], start: float, end: float, folder: Path, stem: str, kind: str, kbps: int, wav_rate: int
) -> Path:
    path = free_path(folder, stem, kind)
    part = path.with_name(path.name + ".part")
    try:
        if kind in ("srt", "vtt"):
            found = subtitles.cues(segments, track.language)
            part.write_text(subtitles.srt(found) if kind == "srt" else subtitles.vtt(found), "utf8", newline="\n")
        else:
            pcm = track.pcm[round(start * ffmpeg.RATE) : round(end * ffmpeg.RATE)]
            ffmpeg.encode(pcm, part, kind, kbps=kbps, out_rate=wav_rate if kind == "wav" else ffmpeg.RATE)
            if abs(ffmpeg.probe(part).duration - (end - start)) > 0.15:
                raise StudioError("The exported file came out with the wrong length, so it was not kept.")
        part.replace(path)
    except OSError as e:
        raise StudioError(f"Could not save to {folder}: {e.strerror or e}") from None
    finally:
        part.unlink(missing_ok=True)
    return path
