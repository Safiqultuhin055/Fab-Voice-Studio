"""All voices from all engines, with cached catalogs, previews and measured pitch."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .. import paths
from ..audio import ffmpeg, process, voiceprint
from ..domain.models import CancelToken, SpeechRequest, StudioError, TryAgain, Voice, VoiceFacts, VoiceRef
from ..engines.base import SpeechEngine
from ..storage.database import now
from ..storage.repositories import Shelf
from ..text.normalizer import tokenize

log = logging.getLogger(__name__)
FORM = 2  # raised when saved voice lists from older versions lack something; 2: English voices that also speak Bangla
PREVIEW = {"bn": "প্রতিটি গল্পের একটি কণ্ঠ আছে। আপনার গল্পটি শোনা যাক।", "en": "Every story has a voice. Let’s hear yours."}


class VoiceBook:
    def __init__(self, engines: dict[str, SpeechEngine], folder: Path, previews: Path, shelf: Shelf) -> None:
        self._engines, self._folder, self._previews, self._shelf = engines, folder, previews, shelf
        self._voices: dict[str, list[Voice]] = {}
        self.dates: dict[str, str] = {}
        self._lock = threading.Lock()
        seeds = json.loads((paths.assets() / "voice_facts.json").read_text("utf8"))["voices"]
        self._facts = {k: VoiceFacts(v["hz"], v["print"]) for k, v in seeds.items()} | shelf.facts()
        for key in engines:
            self._read(key)
        if "piper" in engines:
            self._voices["piper"] = engines["piper"].voices()

    def _read(self, key: str) -> None:
        saved, shipped = self._folder / f"{key}.json", paths.assets() / f"{key}_catalog.json"
        for path in (saved, shipped):
            try:
                raw = json.loads(path.read_text("utf8"))
                if path == saved and raw.get("form", 1) < FORM and shipped.exists():
                    continue
                self._voices[key] = [Voice(**{**v, "tags": tuple(v["tags"])}) for v in raw["voices"]]
                self.dates[key] = raw["checked"]
                return
            except (OSError, ValueError, KeyError, TypeError):
                continue

    def refresh(self, key: str) -> int:
        """Ask the engine for its live list. On failure the cached list stays and the error goes to the caller."""
        found = self._engines[key].voices()
        with self._lock:
            self._voices[key] = found
            self.dates[key] = now()
        if key != "piper":
            write_catalog(self._folder / f"{key}.json", found)
        return len({v.id for v in found})

    def forget(self, key: str) -> None:
        with self._lock:
            self._voices[key] = []
        (self._folder / f"{key}.json").unlink(missing_ok=True)

    def all(self, language: str = "") -> list[Voice]:
        with self._lock:
            return [v for vs in self._voices.values() for v in vs if not language or v.language == language]

    def get(self, ref: VoiceRef, language: str = "") -> Voice | None:
        return next((v for v in self.all(language) if v.ref == ref), None)

    def name(self, ref: VoiceRef) -> str:
        v = self.get(ref)
        return v.name if v else ref.id.rpartition("-")[2].removesuffix("Neural").replace("#", " ")

    def facts(self, ref: VoiceRef) -> VoiceFacts:
        return self._facts.get(ref.key) or VoiceFacts()

    def preview(self, voice: Voice, cancel: CancelToken, model: str | None = None) -> Path:
        """The same line for every voice, so comparisons are fair. Kept on disk after the first time."""
        name = hashlib.sha256(f"{voice.ref.key}|{voice.language}|{model}|{PREVIEW[voice.language]}".encode()).hexdigest()[:24]
        path = self._previews / f"{name}.wav"
        if not path.exists():
            engine = self._engines[voice.engine]
            request = SpeechRequest(
                tuple(tokenize(PREVIEW[voice.language], voice.language)),
                voice.language,
                voice.id,
                {},
                self._previews,
                f"{name}.raw",
                model,
            )
            result = retry(lambda: engine.synthesize(request, cancel), cancel)
            try:
                pcm, _ = process.trim(ffmpeg.decode(result.path), [])
                facts = voiceprint.facts(pcm)
                self._facts[voice.ref.key] = facts
                self._shelf.save_facts(voice.ref.key, facts)
                process.write_wav(path, process.level(pcm, ffmpeg.measure(pcm)[0], -18.0))
            finally:
                result.path.unlink(missing_ok=True)
        return path


def write_catalog(path: Path, voices: list[Voice]) -> None:
    body: dict[str, Any] = {"form": FORM, "checked": now(), "voices": [asdict(v) for v in voices]}
    path.write_text(json.dumps(body, ensure_ascii=False, indent=0), "utf8")


WAITS = (0.6, 1.6, 3.5, 8.0)


def retry[T](
    work: Callable[[], T],
    cancel: CancelToken,
    waits: tuple[float, ...] = WAITS,
    again: Callable[[int, int], None] = lambda attempt, most: None,
) -> T:
    """Repeat passing faults with growing, slightly random waits. Refusals are raised at once."""
    import random

    for attempt, wait in enumerate((*waits, None), 1):
        try:
            return work()
        except TryAgain as e:
            log.info("engine fault, %s: %s", "giving up" if wait is None else f"retry in {wait} s", e)
            if wait is None:
                raise
            again(attempt + 1, len(waits) + 1)
            cancel.wait(wait * random.uniform(0.8, 1.3))
    raise StudioError("unreachable")
