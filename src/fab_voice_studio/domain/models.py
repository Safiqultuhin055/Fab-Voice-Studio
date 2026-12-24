"""Shared types. No Qt, no network, no files opened here."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, NamedTuple

TimingKind = Literal["word", "sentence", "none"]
Commercial = Literal["yes", "credit", "check", "no"]
Mode = Literal["hybrid", "online", "offline"]
LANGUAGES = {"bn": "Bangla", "en": "English"}


class VoiceRef(NamedTuple):
    engine: str
    id: str

    @property
    def key(self) -> str:
        return f"{self.engine}:{self.id}"


@dataclass(frozen=True)
class Control:
    key: str
    label: str
    minimum: float
    maximum: float
    step: float
    default: float
    unit: str  # "x", "Hz", "%", "s", "switch" or "choice"
    note: str = ""
    choices: tuple[str, ...] = ()  # for "choice": the value is the position in this list

    def clamp(self, value: float) -> float:
        return min(self.maximum, max(self.minimum, value))

    def show(self, value: float) -> str:
        if self.choices:
            return self.choices[round(value)]
        if self.unit == "x":
            return f"{value:.2f}×"
        if self.unit == "Hz":
            return f"{'+' if value > 0 else '−' if value < 0 else ''}{abs(value):.0f} Hz"
        if self.unit == "%":
            return f"{value * 100:.0f}%"
        return f"{value:.1f} s" if self.unit == "s" else ("On" if value else "Off")


@dataclass(frozen=True)
class Capabilities:
    controls: tuple[Control, ...]
    languages: frozenset[str]
    timing: TimingKind
    delivery_tags: bool = False
    needs_network: bool = True
    needs_key: bool = False
    paid: bool = False
    max_chars: int | None = None
    parallel: int = 1
    note: str = ""

    def settle(self, values: dict[str, float]) -> dict[str, float]:
        """Only supported controls, each inside its range."""
        return {c.key: c.clamp(values.get(c.key, c.default)) for c in self.controls}


@dataclass(frozen=True)
class Model:
    id: str
    name: str
    languages: frozenset[str]


@dataclass(frozen=True)
class Voice:
    engine: str
    id: str
    name: str
    language: str
    region: str | None = None  # None: the source does not say. Never guess.
    gender: str | None = None
    tags: tuple[str, ...] = ()
    licence: str = ""
    commercial_use: Commercial = "check"

    @property
    def ref(self) -> VoiceRef:
        return VoiceRef(self.engine, self.id)


class Timing(NamedTuple):
    start: float
    end: float


@dataclass(frozen=True)
class Token:
    """One written word: where it is in the script and what the voice is given."""

    start: int
    end: int
    written: str
    spoken: str
    rule: str | None = None


def _ignore(_: float) -> None:
    pass


@dataclass(frozen=True)
class SpeechRequest:
    tokens: tuple[Token, ...]
    language: str
    voice_id: str
    values: dict[str, float]
    out_dir: Path
    stem: str
    model: str | None = None
    before: str = ""
    after: str = ""
    progress: Callable[[float], None] = _ignore  # engines that hear back while speaking report 0 to 1 here

    @property
    def spoken(self) -> str:
        return " ".join(t.spoken for t in self.tokens if t.spoken)


@dataclass(frozen=True)
class SpeechResult:
    path: Path
    timings: tuple[Timing, ...]  # one per token, or empty when kind is "none"
    kind: TimingKind
    engine: str
    model: str | None = None
    billed_chars: int | None = None


@dataclass(frozen=True)
class EngineStatus:
    state: Literal["ready", "unreachable", "needs_key", "not_installed", "blocked", "unknown"]
    message: str


class CancelToken:
    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def wait(self, seconds: float) -> None:
        """Sleep, but wake and raise the moment the user presses Stop."""
        if self._event.wait(seconds):
            raise Cancelled()

    def check(self) -> None:
        if self.cancelled:
            raise Cancelled()


class StudioError(Exception):
    """Carries a message a user can act on."""


class Cancelled(StudioError):
    def __init__(self) -> None:
        super().__init__("Stopped.")


class EngineUnavailable(StudioError):
    """The engine could not be reached. Worth retrying, and Hybrid mode may offer another voice."""


class TryAgain(EngineUnavailable):
    """A passing fault: timeout, 429 or 5xx."""


class EngineRejected(StudioError):
    """The engine answered and said no. Retrying the same request will not help."""


class BadAudio(StudioError):
    pass


@dataclass
class VoiceFacts:
    """Measured from the voice's own preview clip."""

    hz: int | None = None
    print: list[int] = field(default_factory=list)
