"""ffmpeg and ffprobe as separate programs, always called with argument lists."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from .. import paths
from ..domain.models import BadAudio, StudioError

RATE = 48_000  # everything is mixed at this rate, mono
_QUIET = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


@lru_cache(maxsize=4)
def program(name: str) -> str:
    local = paths.install_dir() / "ffmpeg" / f"{name}.exe"
    found = str(local) if local.exists() else shutil.which(name)
    if not found:
        raise StudioError(f"{name} is missing. Reinstall Fab Voice Studio, or install ffmpeg and start the app again.")
    return found


def run(name: str, *args: str, data: bytes | None = None, timeout: float = 120) -> subprocess.CompletedProcess[bytes]:
    source: dict[str, object] = {"stdin": subprocess.DEVNULL} if data is None else {"input": data}
    return subprocess.run(
        [program(name), *args], capture_output=True, creationflags=_QUIET, timeout=timeout, check=False, **source
    )  # type: ignore[call-overload,no-any-return]


@dataclass(frozen=True)
class AudioInfo:
    codec: str
    rate: int
    channels: int
    duration: float
    kbps: int

    @property
    def label(self) -> str:
        name = {"mp3": "MP3", "pcm_s16le": "WAV"}.get(self.codec, self.codec.upper())
        return f"{name}, {self.rate / 1000:g} kHz" + (f", {self.kbps} kbps" if self.codec == "mp3" else "")


def probe(path: Path) -> AudioInfo:
    r = run(
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "a:0",
        "-show_entries",
        "stream=codec_name,sample_rate,channels,bit_rate:format=duration",
        "-of",
        "json",
        str(path),
    )
    try:
        found = json.loads(r.stdout or b"{}")
        s = found["streams"][0]
        return AudioInfo(
            s["codec_name"],
            int(s["sample_rate"]),
            int(s["channels"]),
            float(found["format"]["duration"]),
            round(int(s.get("bit_rate") or 0) / 1000),
        )
    except (KeyError, IndexError, ValueError):
        raise BadAudio("The engine sent a file that is not playable audio.") from None


def decode(path: Path, rate: int = RATE) -> np.ndarray:
    r = run("ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(rate), "-f", "f32le", "-")
    if r.returncode or len(r.stdout) < 4:
        raise BadAudio("The engine sent a file that is not playable audio.")
    return np.frombuffer(r.stdout, "<f4").copy()


def _raw(rate: int = RATE) -> list[str]:
    return ["-f", "f32le", "-ar", str(rate), "-ac", "1", "-i", "-"]


def measure(pcm: np.ndarray, rate: int = RATE) -> tuple[float, float]:
    """Integrated loudness in LUFS and true peak in dBTP."""
    if len(pcm) < rate * 0.5:  # too short for a gated reading: loop it
        pcm = np.tile(pcm, int(np.ceil(rate / max(1, len(pcm)))))
    r = run(
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        *_raw(rate),
        "-af",
        "ebur128=peak=true:framelog=quiet",
        "-f",
        "null",
        "-",
        data=pcm.astype("<f4").tobytes(),
    )
    text = r.stderr.decode("utf8", "ignore")
    loud, peak = re.findall(r"I:\s+(-?[\d.]+|-inf) LUFS", text), re.findall(r"Peak:\s+(-?[\d.]+|-inf) dBFS", text)
    if not loud:
        raise StudioError("ffmpeg could not measure loudness.")
    return float(loud[-1]), float(peak[-1]) if peak else 0.0


def filtered(pcm: np.ndarray, chain: str, rate: int = RATE) -> np.ndarray:
    r = run(
        "ffmpeg", "-v", "error", *_raw(rate), "-af", chain, "-f", "f32le", "-ar", str(rate), "-", data=pcm.astype("<f4").tobytes()
    )
    if r.returncode:
        raise StudioError("ffmpeg could not process the audio: " + r.stderr.decode("utf8", "ignore")[-200:])
    return np.frombuffer(r.stdout, "<f4").copy()


def encode(pcm: np.ndarray, out: Path, kind: str, *, kbps: int = 192, out_rate: int = RATE, rate: int = RATE) -> None:
    codec = (
        ["-c:a", "libmp3lame", "-b:a", f"{kbps}k", "-ar", str(out_rate)]
        if kind == "mp3"
        else ["-c:a", "pcm_s16le", "-ar", str(out_rate)]
    )
    r = run("ffmpeg", "-v", "error", "-y", *_raw(rate), *codec, "-f", kind, str(out), data=pcm.astype("<f4").tobytes())
    if r.returncode or not out.exists():
        raise StudioError("Could not write the audio file: " + r.stderr.decode("utf8", "ignore")[-200:])
