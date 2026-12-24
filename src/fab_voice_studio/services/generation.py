"""Turns paragraphs into takes: caching, retries, limits per engine, Stop."""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np

from ..audio import ffmpeg, process
from ..domain.documents import Block, Script, Take, new_id
from ..domain.models import (
    Cancelled,
    CancelToken,
    EngineUnavailable,
    SpeechRequest,
    SpeechResult,
    StudioError,
    Timing,
    TimingKind,
    Token,
    VoiceRef,
)
from ..engines.base import SpeechEngine
from ..storage.repositories import Takes
from ..text.normalizer import VERSION, Lexicon, tokenize
from ..text.sentences import sentences
from .voices import WAITS, retry

log = logging.getLogger(__name__)
SPOKEN = 0.9


@dataclass(frozen=True)
class Job:
    block_id: str
    text: str
    tokens: tuple[Token, ...]
    language: str
    voice: VoiceRef
    model: str | None
    values: dict[str, float]
    before: str = ""
    after: str = ""

    @property
    def spoken(self) -> str:
        return " ".join(t.spoken for t in self.tokens if t.spoken)

    @property
    def key(self) -> str:
        return _key(self.voice, self.model, self.values, self.tokens)


def _key(voice: VoiceRef, model: str | None, values: dict[str, float], tokens: tuple[Token, ...]) -> str:
    raw = json.dumps(
        [VERSION, voice, model, sorted((k, round(v, 4)) for k, v in values.items()), [t.spoken for t in tokens]],
        ensure_ascii=False,
    )
    return hashlib.sha256(raw.encode()).hexdigest()


class Listener(Protocol):
    def started(self, block_id: str) -> None: ...
    def finished(self, block_id: str, take: Take) -> None: ...
    def failed(self, block_id: str, message: str) -> None: ...
    def progress(self, block_id: str, part: float) -> None: ...  # 0 to 1 of this paragraph
    def retrying(self, block_id: str, attempt: int, most: int) -> None: ...  # the engine failed for now


@dataclass
class Outcome:
    made: int = 0
    failed: dict[str, str] = field(default_factory=dict)
    waiting: list[str] = field(default_factory=list)  # not tried, because their engine went down
    unreachable: tuple[str, str] | None = None  # engine, reason
    stopped: bool = False
    billed_chars: int = 0


class Generator:
    def __init__(
        self, engines: dict[str, SpeechEngine], takes: Takes, takes_dir: Path, cache_dir: Path, down: dict[str, str]
    ) -> None:
        self.engines, self._takes, self._dir, self._cache, self._down = engines, takes, takes_dir, cache_dir, down
        self.waits = WAITS

    def job(self, script: Script, block: Block, lexicon: Lexicon) -> Job:
        """The exact request this paragraph would make now."""
        voice = script.voice_of(block)
        engine = self.engines[voice.engine]
        model = self.model_for(script, voice.engine)
        caps = engine.capabilities(model)

        def said(b: Block | None) -> str:
            return " ".join(t.spoken for t in tokenize(b.text, script.language, lexicon) if t.spoken) if b else ""

        i = script.index(block.id)
        near = caps.paid and caps.timing == "word"  # only ElevenLabs reads the neighbours
        return Job(
            block.id, block.text.strip(), tuple(tokenize(block.text.strip(), script.language, lexicon, caps.delivery_tags)), script.language, voice, model, caps.settle(script.values),
            said(script.blocks[i - 1]) if near and i else "", said(script.blocks[i + 1]) if near and i + 1 < len(script.blocks) else "",
        )  # fmt: skip

    def model_for(self, script: Script, engine: str) -> str | None:
        models = self.engines[engine].models()
        if not models:
            return None
        chosen = script.models.get(engine)
        if any(m.id == chosen and script.language in m.languages for m in models):
            return chosen
        return next((m.id for m in models if script.language in m.languages), None)

    def run(self, jobs: list[Job], listener: Listener, cancel: CancelToken, fresh: bool = False) -> Outcome:
        out = Outcome()
        lock = threading.Lock()
        lost: dict[str, str] = {}

        def one(job: Job) -> None:
            with lock:
                if cancel.cancelled:
                    return
                if job.voice.engine in lost:
                    out.waiting.append(job.block_id)
                    return
            listener.started(job.block_id)
            try:
                take, billed = self.make(
                    job,
                    cancel,
                    fresh,
                    lambda part: listener.progress(job.block_id, part),
                    lambda n, most: listener.retrying(job.block_id, n, most),
                )
            except Cancelled:
                return
            except EngineUnavailable as e:
                with lock:
                    lost[job.voice.engine] = self._down[job.voice.engine] = str(e)
                    out.unreachable = out.unreachable or (job.voice.engine, str(e))
                    out.waiting.append(job.block_id)
                return
            except StudioError as e:
                message = str(e)
            except Exception:
                log.exception("unexpected fault in paragraph %s", job.block_id)
                message = "Something went wrong inside the app. Details are in the log file."
            else:
                with lock:
                    out.made += 1
                    out.billed_chars += billed
                    self._down.pop(job.voice.engine, None)
                listener.finished(job.block_id, take)
                return
            with lock:
                out.failed[job.block_id] = message
            listener.failed(job.block_id, message)

        pools: dict[str, ThreadPoolExecutor] = {}
        tasks: list[Future[None]] = []
        try:
            for job in jobs:
                e = job.voice.engine
                pool = pools.setdefault(e, ThreadPoolExecutor(self.engines[e].capabilities(job.model).parallel, f"speak-{e}"))
                tasks.append(pool.submit(one, job))
            for t in tasks:
                t.result()
        finally:
            for pool in pools.values():
                pool.shutdown(wait=True)
        out.stopped = cancel.cancelled
        return out

    def make(
        self,
        job: Job,
        cancel: CancelToken,
        fresh: bool = False,
        progress: Callable[[float], None] = lambda part: None,
        again: Callable[[int, int], None] = lambda attempt, most: None,
    ) -> tuple[Take, int]:
        """progress hears 0 to 1. The engine's share ends at SPOKEN; checking and measuring the audio is the rest."""
        if not job.spoken.strip():
            raise StudioError("There is nothing to say in this paragraph.")
        pcm_parts: list[np.ndarray] = []
        timings: list[Timing] = []
        kind: TimingKind = self.engines[job.voice.engine].capabilities(job.model).timing
        at, billed, source = 0.0, 0, ""
        chunks = self._chunks(job)
        sizes = [sum(len(t.spoken) for t in c) or 1 for c in chunks]
        for n, tokens in enumerate(chunks):
            before, size = sum(sizes[:n]), sizes[n]

            def heard(part: float, before: int = before, size: int = size) -> None:
                progress(SPOKEN * (before + part * size) / sum(sizes))

            result, paid = self._speak(job, tokens, cancel, fresh, heard, again)
            heard(1.0)
            cancel.check()
            info, pcm = ffmpeg.probe(result.path), ffmpeg.decode(result.path)
            pcm, times = process.trim(pcm, list(result.timings))
            if result.kind == "none":
                kind = "none"
            timings += [Timing(t.start + at, t.end + at) for t in times]
            pcm_parts.append(pcm)
            at += len(pcm) / ffmpeg.RATE
            billed, source = billed + paid, info.label
        pcm = np.concatenate(pcm_parts)
        cancel.check()
        take_id = new_id()
        path = self._dir / f"{take_id}.wav"
        process.write_wav(path, pcm)
        take = Take(
            take_id,
            job.block_id,
            job.text,
            job.spoken,
            job.key,
            job.voice,
            job.model,
            job.values,
            timings if kind != "none" else [],
            kind,
            at,
            ffmpeg.measure(pcm)[0],
            path,
            source,
        )
        self._takes.add(take)
        return take, billed

    def _chunks(self, job: Job) -> list[tuple[Token, ...]]:
        limit = self.engines[job.voice.engine].capabilities(job.model).max_chars
        if not limit or len(job.spoken) <= limit:
            return [job.tokens]
        chunks: list[list[Token]] = [[]]
        for group in sentences(job.tokens):
            part = [job.tokens[i] for i in group]
            if chunks[-1] and sum(len(t.spoken) + 1 for t in chunks[-1] + part) > limit:
                chunks.append([])
            chunks[-1] += part
        return [tuple(c) for c in chunks]

    def _speak(
        self,
        job: Job,
        tokens: tuple[Token, ...],
        cancel: CancelToken,
        fresh: bool,
        heard: Callable[[float], None],
        again: Callable[[int, int], None],
    ) -> tuple[SpeechResult, int]:
        key = _key(job.voice, job.model, job.values, tokens)
        if not fresh and (hit := self._cached(key)):
            return hit, 0
        engine = self.engines[job.voice.engine]
        work = self._cache / f"work-{new_id()}"
        work.mkdir(parents=True)
        try:
            request = SpeechRequest(
                tokens, job.language, job.voice.id, job.values, work, key, job.model, job.before, job.after, heard
            )
            result = retry(lambda: engine.synthesize(request, cancel), cancel, self.waits, again)
            ffmpeg.probe(result.path)
            kept = self._cache / result.path.name
            result.path.replace(kept)
            meta = {
                "file": kept.name,
                "timings": result.timings,
                "kind": result.kind,
                "engine": result.engine,
                "model": result.model,
            }
            (self._cache / f"{key}.json").write_text(json.dumps(meta), "utf8")
            return SpeechResult(kept, result.timings, result.kind, result.engine, result.model), result.billed_chars or 0
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _cached(self, key: str) -> SpeechResult | None:
        try:
            m = json.loads((self._cache / f"{key}.json").read_text("utf8"))
            path = self._cache / m["file"]
            return (
                SpeechResult(path, tuple(Timing(*t) for t in m["timings"]), m["kind"], m["engine"], m["model"])
                if path.exists()
                else None
            )
        except (OSError, ValueError, KeyError):
            return None
