"""Finished audio, with its script and settings, kept for later."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from ..audio import process
from ..audio.process import Track
from ..domain.documents import Script, new_id
from ..domain.models import StudioError
from ..storage.database import now
from ..storage.repositories import Render, Renders

log = logging.getLogger(__name__)


class Library:
    def __init__(self, renders: Renders, folder: Path, to_recycle_bin: Callable[[Path], None]) -> None:
        self.renders, self._folder, self._recycle = renders, folder, to_recycle_bin

    def add(self, track: Track, script: Script, preset: str) -> Render:
        render_id = new_id()
        path = self._folder / f"{render_id}.wav"
        process.write_wav(path, track.pcm)
        blocks = [
            {"text": b.text, "voice": list(script.voice_of(b)), "pause_ms": b.pause_ms} for b in script.blocks if b.text.strip()
        ]
        names = list(dict.fromkeys(s.voice for s in track.segments))
        engines = list(dict.fromkeys(s.engine for s in track.segments))
        models = ", ".join(script.models[e] for e in engines if e in script.models)
        r = Render(
            render_id,
            track.title,
            track.language,
            ", ".join(names),
            ", ".join(engines),
            models,
            preset,
            track.duration,
            path,
            now(),
            blocks,
            track.segments,
            track.sources,
        )
        self.renders.add(r)
        return r

    def track(self, r: Render) -> Track:
        if not r.path.exists():
            raise StudioError("File not found.")
        return Track(r.title, r.language, process.read_wav(r.path), r.segments, 0, r.sources)

    def delete(self, render_id: str) -> None:
        """Hide it now; the file goes to the Recycle Bin once Undo is no longer offered."""
        self.renders.mark_deleted(render_id, True)

    def restore(self, render_id: str) -> None:
        self.renders.mark_deleted(render_id, False)

    def empty(self, keep: set[str] | None = None) -> None:
        for render_id, path in self.renders.marked():
            if render_id in (keep or set()):
                continue
            try:
                if path.exists():
                    self._recycle(path)
                self.renders.purge(render_id)
            except OSError:
                log.warning("could not recycle a library file; will try again next time")
