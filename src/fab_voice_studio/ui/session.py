"""Everything Studio knows: the open script in each language, its takes, undo, autosave, generation and the current track."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QTimer, Signal
from PySide6.QtGui import QUndoCommand, QUndoStack

from ..audio.process import Track
from ..context import Context
from ..domain.documents import Block, Script, Take
from ..domain.models import Capabilities, StudioError, VoiceRef
from ..i18n import clock, tr
from ..services.generation import Outcome
from ..storage.repositories import Render
from ..text.normalizer import nfc
from ..text.spoken import Suggestion, suggest
from . import bridge


class _Change(QUndoCommand):
    def __init__(self, studio: Studio, doc: Doc, before: Script, after: Script, text: str, merge: str) -> None:
        super().__init__(text)
        self._studio, self._doc, self._before, self._after, self._merge, self._at, self._fresh = (
            studio,
            doc,
            before,
            after,
            merge,
            time.monotonic(),
            True,
        )

    def id(self) -> int:
        return 1 if self._merge else -1

    def mergeWith(self, other: QUndoCommand) -> bool:
        if not isinstance(other, _Change) or other._merge != self._merge or other._at - self._at > 1.2:
            return False
        self._after, self._at = other._after, other._at
        return True

    def redo(self) -> None:
        if self._fresh:  # the change is already on screen the first time
            self._fresh = False
            return
        self._studio.restore(self._doc, self._after)

    def undo(self) -> None:
        self._studio.restore(self._doc, self._before)


@dataclass
class Doc:
    script: Script
    takes: dict[str, list[Take]]
    undo: QUndoStack
    track: Track | None = None
    failed: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Status:
    kind: str  # ready, stale, empty, none, queued, making, failed
    text: str


@dataclass
class Progress:
    """How far one run is. Paragraphs count by length, so a long one moves the total more than a short one."""

    letters: dict[str, int]
    parts: dict[str, float] = field(default_factory=dict)
    again: dict[str, tuple[int, int]] = field(default_factory=dict)  # paragraphs being tried again: attempt, most
    ready: int = 0
    stage: str = "speaking"  # then "joining", then "done"
    joined: float = 0.0

    SPEAKING = 0.9  # measured: joining and levelling takes about a tenth of the time

    @property
    def percent(self) -> int:
        if self.stage == "done":
            return 100
        spoken = sum(n * self.parts.get(b, 0.0) for b, n in self.letters.items()) / max(1, sum(self.letters.values()))
        return min(99, int(100 * (self.SPEAKING * spoken + (1 - self.SPEAKING) * self.joined) + 1e-6))


class Studio(QObject):
    rebuilt = Signal()  # paragraphs were added, removed or reordered, or another script was opened
    block_changed = Signal(str)
    settings_changed = Signal()  # voice, engine, model, preset, values, mode, engine health
    track_changed = Signal(object, bool)  # track or None, play it now
    busy_changed = Signal()
    progressed = Signal(str)  # paragraph id, or "" when only the total moved
    said = Signal(str)
    rendered = Signal(object)

    def __init__(self, ctx: Context) -> None:
        super().__init__()
        self.ctx = ctx
        self.docs: dict[str, Doc] = {}
        self.language = ctx.settings.language if ctx.settings.language in ("bn", "en") else "bn"
        self.bridge = bridge.GenerationBridge(ctx.generator)
        self.bridge.started.connect(self._started)
        self.bridge.finished.connect(self._finished)
        self.bridge.failed.connect(self._failed)
        self.bridge.progress.connect(self._heard)
        self.bridge.retrying.connect(self._retrying)
        self.bridge.done.connect(self._done)
        self.making: set[str] = set()
        self._running: Doc | None = None
        self.progress: Progress | None = None
        self._save = QTimer(self, singleShot=True, interval=800)
        self._save.timeout.connect(self.save)
        self._build_no = 0
        self._doc(self.language)

    # documents
    def _doc(self, language: str) -> Doc:
        if language not in self.docs:
            self.docs[language] = self._open(self.ctx.open_script(language))
        return self.docs[language]

    def _open(self, script: Script) -> Doc:
        takes = self.ctx.takes.of([b.id for b in script.blocks])
        return Doc(script, takes, QUndoStack(self))

    @property
    def doc(self) -> Doc:
        return self._doc(self.language)

    @property
    def script(self) -> Script:
        return self.doc.script

    def switch(self, language: str) -> None:
        if language == self.language or self.bridge.busy:
            return
        self.save()
        self.language = self.ctx.settings.language = language
        self.ctx.store.save()
        self.rebuilt.emit()
        self.settings_changed.emit()
        self.rebuild_track()

    def open(self, script: Script) -> None:
        self.save()
        self.language = self.ctx.settings.language = script.language
        self.ctx.settings.open_scripts[script.language] = script.id
        self.ctx.store.save()
        self.docs[script.language] = self._open(script)
        self.rebuilt.emit()
        self.settings_changed.emit()
        self.rebuild_track()

    def save(self) -> None:
        self._save.stop()
        for d in self.docs.values():
            self.ctx.scripts.save(d.script)

    def _touch(self) -> None:
        if not self._save.isActive():  # not restarted by typing, so a save is never more than a second away
            self._save.start()

    # changes
    def change(self, text: str, work: Callable[[Script], object], merge: str = "", rebuild: bool = False) -> object:
        before = self.script.snapshot()
        result = work(self.script)
        self.doc.undo.push(_Change(self, self.doc, before, self.script.snapshot(), text, merge))
        self._touch()
        if rebuild:
            self.rebuilt.emit()
        return result

    def restore(self, doc: Doc, to: Script) -> None:
        doc.script = to.snapshot()
        missing = [b.id for b in doc.script.blocks if b.id not in doc.takes]
        doc.takes |= self.ctx.takes.of(missing) if missing else {}
        for b in doc.script.blocks:  # audio made since then is still good if it matches
            t = self.take(b, doc)
            if t is None or t.text != b.text.strip():
                want = nfc(b.text.strip())
                b.take_id = next((x.id for x in reversed(doc.takes.get(b.id, [])) if nfc(x.text) == want), b.take_id)
        self._touch()
        if doc is self.doc:
            self.rebuilt.emit()
            self.settings_changed.emit()
            self.rebuild_track()

    def set_text(self, block_id: str, text: str) -> None:
        def work(s: Script) -> None:
            b = s.find(block_id)
            assert b
            b.text = text

        self.doc.failed.pop(block_id, None)
        self.change(tr("typing"), work, merge=f"text:{block_id}")
        self.block_changed.emit(block_id)

    # script helper
    def suggestions(self) -> list[tuple[str, Suggestion]]:
        """What the helper would change, in script order, without what the user skipped. Bangla only."""
        if self.language != "bn":
            return []
        skipped = set(self.script.skipped)
        return [(b.id, s) for b in self.script.blocks for s in suggest(b.text) if _mark(b, s) not in skipped]

    def use_suggestions(self, chosen: list[tuple[str, Suggestion]]) -> int:
        """Put suggestions into the script as one step for Undo. One that no longer fits the text is left out."""
        now = set(self.suggestions())
        good = sorted({c for c in chosen if c in now and c[1].new is not None}, key=lambda c: -c[1].start)
        if not good:
            return 0

        def work(s: Script) -> None:
            for block_id, x in good:  # from the end, so earlier places stay right
                b = s.find(block_id)
                assert b
                b.text = b.text[: x.start] + (x.new or "") + b.text[x.end :]

        self.change(tr("suggestion"), work)
        for block_id in dict.fromkeys(b for b, _ in good):
            self.doc.failed.pop(block_id, None)
            self.block_changed.emit(block_id)
        return len(good)

    def skip_suggestion(self, block_id: str, suggestion: Suggestion) -> None:
        b = self.script.find(block_id)
        assert b
        mark = _mark(b, suggestion)

        def work(s: Script) -> None:
            here = {x.id for x in s.blocks}
            s.skipped = [*(m for m in s.skipped if m.split("|", 1)[0] in here), mark]

        self.change(tr("skipped suggestion"), work)

    def set_pause(self, block_id: str, ms: int) -> None:
        def work(s: Script) -> None:
            b = s.find(block_id)
            assert b
            b.pause_ms = ms

        self.change(tr("pause"), work, merge=f"pause:{block_id}")
        self.block_changed.emit(block_id)
        self.rebuild_track()

    def set_title(self, title: str) -> None:
        self.script.title = title
        if self.doc.track:
            self.doc.track.title = title
        self._touch()

    def set_voice(self, ref: VoiceRef, block_id: str = "") -> None:
        def work(s: Script) -> None:
            if block_id:
                b = s.find(block_id)
                assert b
                b.voice, b.pinned = (None if ref == s.voice else ref), False
            else:
                s.voice = ref
                for b in s.blocks:
                    b.voice, b.pinned = None, False

        self.change(tr("voice"), work)
        self.settings_changed.emit()

    def swap_voice(self, old: VoiceRef, new: VoiceRef) -> None:
        def work(s: Script) -> None:
            for b in s.blocks:
                if s.voice_of(b) == old and not self._good(b):
                    b.voice, b.pinned = new, False
            if s.voice == old and all(b.voice == new or not b.text.strip() for b in s.blocks):
                s.voice = new
                for b in s.blocks:
                    b.voice = None if b.voice == new else b.voice

        self.change(tr("voice"), work)
        self.settings_changed.emit()

    def set_value(self, key: str, value: float) -> None:
        def work(s: Script) -> None:
            s.values[key], s.preset = value, ""

        self.change(tr("setting"), work, merge=f"value:{key}")
        self.settings_changed.emit()

    def set_model(self, engine: str, model: str) -> None:
        self.change(tr("model"), lambda s: s.models.__setitem__(engine, model))
        self.settings_changed.emit()

    def set_loudness(self, key: str) -> None:
        def work(s: Script) -> None:
            s.loudness = key

        self.change(tr("loudness"), work)
        self.settings_changed.emit()
        self.rebuild_track()

    def set_gap(self, ms: int) -> None:
        """Longest silence inside a paragraph. Changes the joined audio only, so nothing has to be generated again."""

        def work(s: Script) -> None:
            s.values["gap_ms"], s.preset = ms, ""

        self.change(tr("pauses"), work)
        self.settings_changed.emit()
        self.rebuild_track()

    def apply_preset(self, name: str) -> None:
        preset = next(p for p in self.ctx.presets(self.language) if p.name == name)
        wanted = preset.voices.get(self.language, ())
        voice = next((r for r in wanted if not self.ctx.policy.reason(r, self.language, faults=False)), None)
        if wanted and voice is None:
            self.said.emit(tr("The voice of this preset is not available here, so only its settings were used."))
        caps = self.capabilities((voice or self.script.voice).engine)

        def work(s: Script) -> None:
            if voice:
                s.voice = voice
            if "gap_ms" not in preset.values:
                s.values.pop("gap_ms", None)
            for c in caps.controls:
                if c.key in preset.values:
                    s.values[c.key] = c.clamp(preset.values[c.key])
            for key, value in preset.values.items():  # kept for engines that do support them
                if key != "pause_ms" and key not in {c.key for c in caps.controls}:
                    s.values[key] = value
            for b in s.blocks:
                b.pause_ms = int(preset.values.get("pause_ms", b.pause_ms))
            s.preset = name

        self.change(tr("preset"), work)
        self.rebuilt.emit()
        self.settings_changed.emit()
        self.rebuild_track()

    def pick_take(self, block_id: str, step: int) -> None:
        takes = self.doc.takes.get(block_id, [])
        b = self.script.find(block_id)
        assert b
        now = next((i for i, t in enumerate(takes) if t.id == b.take_id), len(takes) - 1)
        chosen = takes[max(0, min(len(takes) - 1, now + step))]

        def work(s: Script) -> None:
            b = s.find(block_id)
            assert b
            b.take_id, b.pinned = chosen.id, True

        self.change(tr("take"), work)
        self.block_changed.emit(block_id)
        self.rebuild_track()

    # questions the interface asks
    def capabilities(self, engine: str = "") -> Capabilities:
        engine = engine or self.script.voice.engine
        return self.ctx.engines[engine].capabilities(self.ctx.generator.model_for(self.script, engine))

    def take(self, b: Block, doc: Doc | None = None) -> Take | None:
        return next((t for t in (doc or self.doc).takes.get(b.id, []) if t.id == b.take_id), None)

    def _good(self, b: Block) -> bool:
        return self.status(b).kind == "ready"

    def status(self, b: Block) -> Status:
        if b.id in self.making:
            if self.progress and (tried := self.progress.again.get(b.id)):
                return Status("making", tr("Trying again, {} of {}").format(*tried))
            part = self.progress.parts.get(b.id, 0.0) if self.progress else 0.0
            return Status("making", tr("Generating {}%").format(int(part * 100)))
        if self.bridge.busy and self.progress and b.id in self.progress.letters and b.id not in self.progress.parts:
            return Status("queued", tr("Waiting"))
        if not b.text.strip():
            return Status("empty", tr("Empty"))
        if message := self.doc.failed.get(b.id):
            return Status("failed", message)
        t = self.take(b)
        if t is None:
            return Status("none", tr("Not generated"))
        if t.text != b.text.strip():
            return Status("stale", tr("Text changed, needs a new take"))
        if not b.pinned and t.key != self.ctx.generator.job(self.script, b, self.lexicon).key:
            return Status("stale", tr("Settings changed, needs a new take"))
        return Status("ready", tr("Ready, {}").format(clock(t.duration)))

    @property
    def lexicon(self) -> dict[str, str]:
        return self.ctx.lexicons[self.language]

    def todo(self) -> list[Block]:
        return [b for b in self.script.blocks if self.status(b).kind in ("none", "stale", "failed")]

    def blocked(self) -> tuple[VoiceRef, str] | None:
        """The first voice in use that can't speak now, and why."""
        for ref in dict.fromkeys(self.script.voice_of(b) for b in self.script.blocks if b.text.strip()):
            if why := self.ctx.policy.reason(ref, self.language):
                return ref, why
        return None

    # generation
    def generate(self, blocks: list[Block], fresh: bool = False) -> None:
        if self.bridge.busy or not blocks:
            return
        for b in blocks:
            b.pinned = False
            self.doc.failed.pop(b.id, None)
        jobs = [self.ctx.generator.job(self.script, b, self.lexicon) for b in blocks]
        self._running = self.doc
        self.progress = Progress({j.block_id: max(1, len(j.spoken)) for j in jobs})
        self.bridge.start(jobs, fresh)
        self.busy_changed.emit()
        self.progressed.emit("")

    def stop(self) -> None:
        self.bridge.stop()

    def _started(self, block_id: str) -> None:
        self.making.add(block_id)
        self.block_changed.emit(block_id)

    def _heard(self, block_id: str, part: float) -> None:
        if p := self.progress:
            p.parts[block_id] = max(part, p.parts.get(block_id, 0.0))  # a retry starts over; the bar waits for it
            p.again.pop(block_id, None)
            self.progressed.emit(block_id)

    def _retrying(self, block_id: str, attempt: int, most: int) -> None:
        if p := self.progress:
            p.again[block_id] = attempt, most
            self.progressed.emit(block_id)

    def _finished(self, block_id: str, take: Take) -> None:
        self.making.discard(block_id)
        if self.progress:
            self.progress.ready += 1
        self._heard(block_id, 1.0)
        doc = self._running or self.doc
        doc.takes.setdefault(block_id, []).append(take)
        if b := doc.script.find(block_id):
            b.take_id = take.id
        self._touch()
        self.block_changed.emit(block_id)

    def _failed(self, block_id: str, message: str) -> None:
        self.making.discard(block_id)
        self._heard(block_id, 1.0)
        (self._running or self.doc).failed[block_id] = message
        self.block_changed.emit(block_id)

    def _done(self, out: Outcome) -> None:
        self.bridge.busy = False
        self.making.clear()
        self._running = None
        if out.made and not out.stopped and self.progress:
            self.progress.stage = "joining"
        else:
            self.progress = None
        self.progressed.emit("")
        self.busy_changed.emit()
        self.settings_changed.emit()
        if out.stopped:
            self.said.emit(tr("Stopped. Finished paragraphs are kept."))
        elif out.billed_chars:
            self.said.emit(tr("{} characters charged by the engine.").format(f"{out.billed_chars:,}"))
        self.save()
        if out.made:
            complete = not (out.stopped or out.waiting or out.failed)
            self.rebuild_track(keep=True, play=complete)

    def rebuild_track(self, keep: bool = False, play: bool = False) -> None:
        """Join current takes on a worker thread. A newer request replaces an older one."""
        self._build_no += 1
        number, doc, script = self._build_no, self.doc, self.script.snapshot()
        active = {b.id: t for b in script.blocks if (t := self.take(b))}
        title, run = script.title, self.progress if keep else None

        def joined(part: float) -> None:
            if run and run is self.progress:
                run.joined, run.stage = part, "done" if part >= 1 else "joining"
                self.progressed.emit("")

        def work(task: bridge.Task) -> tuple[Track | None, Render | None]:
            track = self.ctx.build_track(script, active, task.report if run else lambda part: None)
            if track is not None:
                _ = track.envelope
            return track, self.ctx.library.add(track, script, script.preset or tr("Custom")) if track and keep else None

        def ready(found: tuple[Track | None, Render | None]) -> None:
            joined(1.0)
            if found[1]:
                self.rendered.emit(found[1])
            if number != self._build_no:
                return
            doc.track = found[0]
            if doc.track and doc.script.title != title:
                doc.track.title = doc.script.title
            self.track_changed.emit(found[0], play)

        def failed(message: str) -> None:
            if run and run is self.progress:
                self.progress = None
                self.progressed.emit("")
            self.said.emit(message)

        bridge.run(self, work, ready, failed, joined)

    # library
    def reuse(self, r: Render) -> None:
        blocks = [Block(id=_new(), text=b["text"], voice=VoiceRef(*b["voice"]), pause_ms=b["pause_ms"]) for b in r.blocks]
        s = self.ctx.new_script(r.language, r.title, blocks)
        if blocks and blocks[0].voice:
            s.voice = blocks[0].voice
            for b in s.blocks:
                b.voice = None if b.voice == s.voice else b.voice
        self.ctx.scripts.save(s)
        self.open(s)

    def close(self) -> None:
        self.bridge.close()
        QCoreApplication.sendPostedEvents(self, QEvent.Type.MetaCall.value)  # paragraphs that finished a moment ago still count
        self.bridge.blockSignals(True)
        self.save()


def _mark(b: Block, s: Suggestion) -> str:
    """Names a suggestion by its paragraph, its words and the letters beside it, so edits elsewhere do not bring it back."""
    if s.kind == "long":
        return f"{b.id}|long|{s.new}|{b.text[max(0, s.start - 24) : s.start + 24]}"
    return f"{b.id}|{s.old}|{s.new}|{b.text[max(0, s.start - 8) : s.start]}|{b.text[s.end : s.end + 8]}"


def _new() -> str:
    from ..domain.documents import new_id

    return new_id()


__all__ = ["Doc", "Status", "Studio", "StudioError"]
