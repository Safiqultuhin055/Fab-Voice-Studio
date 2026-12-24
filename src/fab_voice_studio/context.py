"""Builds the app's parts once and hands them to the interface. Still no Qt."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import paths
from .audio import process
from .audio.process import Track
from .domain.documents import BUILT_IN_PRESETS, LOUDNESS, NATURAL, Block, Preset, Script, Take, new_id
from .domain.models import VoiceRef
from .engines.azure import AzureEngine
from .engines.base import NetworkGate, SpeechEngine
from .engines.edge import EdgeEngine
from .engines.elevenlabs import ElevenLabsEngine
from .engines.gemini import GeminiEngine
from .engines.piper import PiperEngine
from .services.generation import Generator
from .services.hybrid import Policy
from .services.library import Library
from .services.offline_models import OfflineModels, catalog
from .services.secrets import Secrets
from .services.voices import VoiceBook
from .settings import SettingsStore
from .storage.database import Database
from .storage.repositories import Renders, Scripts, Shelf, Takes
from .text.normalizer import Lexicon, written

log = logging.getLogger(__name__)
# What a new script starts with: preset and voice. The owner chose Brian for Bangla after hearing samples.
START = {
    "bn": ("talk", VoiceRef("edge", "en-US-BrianMultilingualNeural")),
    "en": ("documentary", VoiceRef("edge", "en-US-ChristopherNeural")),
}


class Context:
    def __init__(self, to_recycle_bin: Callable[[Path], None], engines: dict[str, SpeechEngine] | None = None) -> None:
        self.store = SettingsStore(paths.home() / "settings.json")
        self.settings = self.store.now
        self.db = Database(paths.home() / "studio.db")
        self.scripts, self.takes, self.shelf = Scripts(self.db), Takes(self.db), Shelf(self.db)
        self.secrets = Secrets()
        self.gate = NetworkGate(lambda: self.settings.mode != "offline")
        models_dir = paths.folder("models")
        self.offline_models = OfflineModels(models_dir, self.gate)
        self.engines: dict[str, SpeechEngine] = engines or {
            "edge": EdgeEngine(self.gate),
            "piper": PiperEngine(catalog(), models_dir),
            "gemini": GeminiEngine(self.gate, lambda: self.secrets.get("gemini")),
            "elevenlabs": ElevenLabsEngine(self.gate, lambda: self.secrets.get("elevenlabs")),
            "azure": AzureEngine(self.gate, lambda: self.secrets.get("azure"), lambda: self.settings.azure_region),
        }
        self.book = VoiceBook(self.engines, paths.folder("catalog"), paths.folder("previews"), self.shelf)
        self.policy = Policy(self.engines, self.book, self.settings.mode)  # type: ignore[arg-type]
        self.cache_dir, self.takes_dir = paths.folder("cache"), paths.folder("takes")
        self.generator = Generator(self.engines, self.takes, self.takes_dir, self.cache_dir, self.policy.down)
        self.library = Library(Renders(self.db), paths.folder("library"), to_recycle_bin)
        self.lexicons: dict[str, Lexicon] = {}
        self.reload_lexicon()

    # scripts
    def open_script(self, language: str) -> Script:
        wanted = self.settings.open_scripts.get(language)
        found = self.scripts.load(wanted) if wanted else None
        if found and found.language == language:
            return found
        recent = self.scripts.recent(language, 1)
        script = (self.scripts.load(recent[0][0]) if recent else None) or self.new_script(language)
        self.settings.open_scripts[language] = script.id
        return script

    def new_script(self, language: str, title: str = "", blocks: list[Block] | None = None) -> Script:
        preset, voice = START[language]
        p = next(p for p in BUILT_IN_PRESETS if p.id == preset)
        values = {k: v for k, v in p.values.items() if k != "pause_ms"}
        s = Script(
            new_id(),
            title or {"bn": "নতুন স্ক্রিপ্ট", "en": "New script"}[language],
            language,
            voice,
            blocks or [Block(new_id(), pause_ms=int(p.values["pause_ms"]))],
            values=values,
            preset=p.name,
            loudness=self.settings.loudness,
        )
        self.scripts.save(s)
        return s

    # settings
    def set_mode(self, mode: str) -> None:
        self.settings.mode = mode
        self.policy.mode = mode  # type: ignore[assignment]
        self.store.save()

    def presets(self, language: str = "") -> list[Preset]:
        return [p for p in (*BUILT_IN_PRESETS, *self.shelf.presets()) if not language or p.fits(language)]

    def reload_lexicon(self) -> None:
        rows = self.shelf.lexicon()
        self.lexicons = {lang: {w: s for la, w, s in rows if la == lang} for lang in ("bn", "en")}

    # audio
    def build_track(
        self, script: Script, active: dict[str, Take], progress: Callable[[float], None] = lambda part: None
    ) -> Track | None:
        """Join every paragraph whose take still matches its text."""
        target, gap = LOUDNESS[script.loudness][1], script.values.get("gap_ms", 0)
        parts, missing = [], 0
        for n, b in enumerate(script.blocks):
            progress(n / len(script.blocks))
            if not b.text.strip():
                continue
            take = active.get(b.id)
            if take is None or take.text != b.text.strip():
                missing += 1
                continue
            pcm = process.levelled(take, script.loudness, target)
            if gap:
                pace = take.values.get("speed", 1.0)
                rest = process.natural(written(take.text), take.timings, pace) if gap == NATURAL else gap / 1000
                pcm, times = process.tighten(pcm, take.timings, rest)
                take = replace(take, timings=times)
            parts.append((take, pcm, self.book.name(take.voice), b.pause_ms / 1000))
        return process.join(parts, script.title, script.language, missing) if parts else None

    def output_dir(self) -> Path:
        return Path(self.settings.output_dir) if self.settings.output_dir else paths.default_output()

    # housekeeping
    def cache_size(self) -> int:
        return sum(f.stat().st_size for d in (self.cache_dir, paths.folder("previews")) for f in d.rglob("*") if f.is_file())

    def clear_cache(self) -> None:
        for d in (self.cache_dir, paths.folder("previews")):
            for f in d.iterdir():
                if f.is_file():
                    f.unlink(missing_ok=True)

    def tidy(self) -> None:
        """Recycle deleted renders and drop takes of paragraphs deleted more than a day ago."""
        self.library.empty()
        for path in self.takes.drop_orphans((datetime.now(UTC) - timedelta(days=1)).isoformat(timespec="milliseconds")):
            for f in path.parent.glob(f"{path.stem}*.wav"):
                f.unlink(missing_ok=True)

    def close(self) -> None:
        self.store.save()
        piper = self.engines.get("piper")
        if isinstance(piper, PiperEngine):
            piper.close()
        self.db.close()
