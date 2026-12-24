"""Which engine may speak now, and which voice to offer when one can't. Never switches by itself."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..domain.models import Mode, Voice, VoiceRef
from ..engines.base import SpeechEngine
from .voices import VoiceBook


@dataclass
class Policy:
    engines: dict[str, SpeechEngine]
    book: VoiceBook
    mode: Mode = "hybrid"
    down: dict[str, str] = field(default_factory=dict)  # engine -> why the last attempt failed

    def online(self, engine: str) -> bool:
        return self.engines[engine].capabilities(None).needs_network

    def reason(self, ref: VoiceRef, language: str, faults: bool = True) -> str:
        """Why this voice can't speak now. Empty when it can. Without faults, a passing outage does not count."""
        if ref.engine not in self.engines:
            return "Its engine is not part of this version."
        if self.online(ref.engine) and self.mode == "offline":
            return "Mode is set to offline only."
        if not self.online(ref.engine) and self.mode == "online":
            return "Mode is set to online only."
        if faults and ref.engine in self.down:
            return self.down[ref.engine]
        if self.book.get(ref, language) is None:
            return "It is not installed on this PC." if ref.engine == "piper" else "It is not in the engine’s voice list."
        return ""

    def suggest(self, ref: VoiceRef, language: str) -> Voice | None:
        """The usable voice closest in measured pitch. Offline voices come first, since the network may be the problem."""
        usable = [v for v in self.book.all(language) if v.ref != ref and not self.reason(v.ref, language)]
        usable = [v for v in usable if not self.engines[v.engine].capabilities(None).paid]
        if self.mode != "online":
            usable = [v for v in usable if not self.online(v.engine)]
        want = self.book.facts(ref).hz
        measured = [v for v in usable if self.book.facts(v.ref).hz]
        if want and measured:
            return min(measured, key=lambda v: abs((self.book.facts(v.ref).hz or 0) - want))
        return next(iter(measured or usable), None)
