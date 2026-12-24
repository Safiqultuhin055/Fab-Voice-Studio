"""The script a user edits: paragraphs, takes and the settings that apply to them."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path

from .models import Timing, TimingKind, VoiceRef

LOUDNESS = {
    "youtube": ("YouTube, −14 LUFS", -14.0),
    "podcast": ("Podcast, −16 LUFS", -16.0),
    "broadcast": ("Broadcast, −23 LUFS", -23.0),
    "off": ("Off, leave as rendered", None),
}
MAX_PAUSE_MS = 5000
# Longest silence kept inside a paragraph. Edge's Bangla voices leave about a second after every sentence.
NATURAL = -1
INNER_PAUSES = {
    0: "As the voice makes them",
    NATURAL: "Like a person talking",
    800: "0.8 s at most",
    600: "0.6 s at most",
    400: "0.4 s at most",
    300: "0.3 s at most",
}


def new_id() -> str:
    return uuid.uuid4().hex


@dataclass
class Take:
    id: str
    block_id: str
    text: str
    spoken_text: str
    key: str  # what was asked for; compared with the current request to spot stale audio
    voice: VoiceRef
    model: str | None
    values: dict[str, float]
    timings: list[Timing]
    kind: TimingKind
    duration: float
    lufs: float | None
    path: Path
    source: str = ""  # e.g. "MP3, 24 kHz, 48 kbps"


@dataclass
class Block:
    id: str
    text: str = ""
    voice: VoiceRef | None = None
    pause_ms: int = 600
    take_id: str | None = None
    pinned: bool = False


@dataclass
class Script:
    id: str
    title: str
    language: str
    voice: VoiceRef
    blocks: list[Block] = field(default_factory=list)
    models: dict[str, str] = field(default_factory=dict)  # engine -> chosen model
    values: dict[str, float] = field(default_factory=dict)
    preset: str = ""
    loudness: str = "podcast"
    skipped: list[str] = field(default_factory=list)  # helper suggestions the user does not want

    def voice_of(self, block: Block) -> VoiceRef:
        return block.voice or self.voice

    def find(self, block_id: str) -> Block | None:
        return next((b for b in self.blocks if b.id == block_id), None)

    def index(self, block_id: str) -> int:
        return next(i for i, b in enumerate(self.blocks) if b.id == block_id)

    def snapshot(self) -> Script:
        return replace(
            self,
            blocks=[replace(b) for b in self.blocks],
            models=dict(self.models),
            values=dict(self.values),
            skipped=list(self.skipped),
        )

    def split(self, block_id: str, texts: list[str]) -> list[Block]:
        """Replace one paragraph by several. The first keeps its takes; returns the new ones."""
        i = self.index(block_id)
        first = self.blocks[i]
        first.text = texts[0]
        added = [Block(new_id(), t, first.voice, first.pause_ms) for t in texts[1:]]
        self.blocks[i + 1 : i + 1] = added
        return added

    def join_previous(self, block_id: str) -> tuple[Block, int] | None:
        """Append a paragraph to the one above. Returns that block and the caret position."""
        i = self.index(block_id)
        if i == 0:
            return None
        above, gone = self.blocks[i - 1], self.blocks.pop(i)
        glue = " " if gone.text and above.text else ""
        at = len(above.text) + len(glue)
        above.text += glue + gone.text
        return above, at

    def remove(self, block_id: str) -> None:
        if len(self.blocks) == 1:
            self.blocks[0] = Block(new_id(), pause_ms=self.blocks[0].pause_ms)
        else:
            self.blocks.pop(self.index(block_id))

    def move(self, block_id: str, step: int) -> bool:
        i = self.index(block_id)
        j = i + step
        if not 0 <= j < len(self.blocks):
            return False
        self.blocks[i], self.blocks[j] = self.blocks[j], self.blocks[i]
        return True


@dataclass
class Segment:
    """One paragraph's place in a finished track."""

    block_id: str
    text: str
    voice: str
    engine: str
    kind: TimingKind
    start: float
    end: float
    words: list[Timing]


@dataclass
class Preset:
    id: str
    name: str
    values: dict[str, float]  # control key -> value, plus "pause_ms" and "gap_ms" (one of INNER_PAUSES)
    built_in: bool = False
    voices: dict[str, tuple[VoiceRef, ...]] = field(default_factory=dict)  # language -> voices, best first; empty: any voice

    def fits(self, language: str) -> bool:
        return not self.voices or language in self.voices


BUILT_IN_PRESETS = [
    Preset(
        "documentary", "Documentary", {"speed": 0.94, "pitch_hz": -6, "pause_ms": 900, "gap_ms": NATURAL, "stability": 0.55}, True
    ),
    # Fitted to a narration the studio likes: median pitch 151 Hz, 4.9 syllables a second, pauses near 0.35 s.
    Preset(
        "content",
        "Bangla content audio",
        {"speed": 0.87, "pitch_hz": 34, "pause_ms": 500, "gap_ms": NATURAL, "stability": 0.4},
        True,
        {"bn": (VoiceRef("edge", "bn-BD-PradeepNeural"), VoiceRef("piper", "bn_BD-google-medium#0"))},
    ),
    # The free voice that came closest to a person: clearest Bangla of the lively ones, with uneven pauses.
    Preset(
        "talk",
        "Bangla conversation",
        {"speed": 0.95, "pitch_hz": 0, "pause_ms": 500, "gap_ms": NATURAL, "stability": 0.35},
        True,
        {"bn": (VoiceRef("edge", "en-US-BrianMultilingualNeural"), VoiceRef("piper", "bn_BD-google-medium#0"))},
    ),
    Preset("news", "News", {"speed": 1.06, "pitch_hz": 0, "pause_ms": 400, "gap_ms": NATURAL, "stability": 0.7}, True),
    Preset(
        "storyteller", "Storyteller", {"speed": 0.88, "pitch_hz": 0, "pause_ms": 1200, "gap_ms": NATURAL, "stability": 0.4}, True
    ),
    Preset("corporate", "Corporate", {"speed": 1.0, "pitch_hz": 0, "pause_ms": 600, "gap_ms": NATURAL, "stability": 0.65}, True),
    Preset("teacher", "Teacher", {"speed": 0.92, "pitch_hz": 4, "pause_ms": 800, "gap_ms": NATURAL, "stability": 0.6}, True),
    Preset("social", "Social media", {"speed": 1.15, "pitch_hz": 6, "pause_ms": 300, "gap_ms": NATURAL, "stability": 0.4}, True),
    Preset("advert", "Advertisement", {"speed": 1.1, "pitch_hz": 3, "pause_ms": 300, "gap_ms": NATURAL, "stability": 0.35}, True),
]
