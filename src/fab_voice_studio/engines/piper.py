"""Piper: offline voices, spoken by a separate worker process."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import paths
from ..domain.models import (
    LANGUAGES,
    Cancelled,
    CancelToken,
    Capabilities,
    Commercial,
    Control,
    EngineRejected,
    EngineStatus,
    EngineUnavailable,
    Model,
    SpeechRequest,
    SpeechResult,
    Timing,
    Voice,
)
from ..text.sentences import sentences

SENTENCE_GAP = 0.28
_CAPS = Capabilities(
    controls=(Control("speed", "Speed", 0.6, 1.6, 0.01, 1.0, "x"), Control("variation", "Variation", 0, 1, 0.01, 0.5, "%", "Lower is steadier, higher is livelier.")),
    languages=frozenset(LANGUAGES), timing="sentence", needs_network=False, parallel=1,
    note="Piper has no pitch control. Pick a voice with the pitch you want: each one shows its measured pitch.",
)  # fmt: skip


def worker_command() -> list[str] | None:
    packed = paths.install_dir() / "piper_worker" / "piper_worker.exe"
    if packed.exists():
        return [str(packed)]
    python, script = (
        paths.install_dir() / ".venv-piper/Scripts/python.exe",
        paths.install_dir() / "workers/piper_worker/worker.py",
    )
    return [str(python), "-u", str(script)] if python.exists() and script.exists() else None


class PiperEngine:
    key = "piper"
    name = "Piper"

    def __init__(self, catalog: dict[str, dict[str, Any]], models_dir: Path) -> None:
        self._catalog, self._dir = catalog, models_dir
        self._process: subprocess.Popen[str] | None = None
        self._answers: queue.Queue[str | None] = queue.Queue()
        self._busy = threading.Lock()

    def models(self) -> list[Model]:
        return []

    def capabilities(self, model: str | None = None) -> Capabilities:
        return _CAPS

    def model_path(self, model: str) -> Path:
        return self._dir / f"{model}.onnx"

    def installed(self) -> list[str]:
        return [m for m in self._catalog if self.model_path(m).exists() and self.model_path(m).with_suffix(".onnx.json").exists()]

    def status(self) -> EngineStatus:
        if worker_command() is None:
            return EngineStatus("not_installed", "The offline component is not installed")
        n = len(self.installed())
        return (
            EngineStatus("ready", f"{n} model{'s' * (n != 1)} installed")
            if n
            else EngineStatus("not_installed", "No offline voice downloaded yet")
        )

    def voices(self) -> list[Voice]:
        if worker_command() is None:
            return []
        out = []
        for m in self.installed():
            info = self._catalog[m]
            for s in info["speakers"]:
                name = info["name"] if len(info["speakers"]) == 1 else f"{info['name']} {s['id']}"
                commercial: Commercial = info["commercial_use"]
                out.append(
                    Voice(
                        "piper",
                        f"{m}#{s['id']}",
                        name,
                        info["language"],
                        info.get("region"),
                        info.get("gender"),
                        tuple(info.get("tags", ())),
                        info["licence_note"],
                        commercial,
                    )
                )
        return out

    def synthesize(self, request: SpeechRequest, cancel: CancelToken) -> SpeechResult:
        model, _, speaker = request.voice_id.partition("#")
        if model not in self.installed():
            raise EngineRejected("This offline voice is not installed. Download it in Settings.")
        v = _CAPS.settle(request.values)
        groups = sentences(request.tokens)
        texts = [" ".join(request.tokens[i].spoken for i in g if request.tokens[i].spoken) for g in groups]
        spoken = [(g, t) for g, t in zip(groups, texts, strict=True) if t]
        if not spoken:
            raise EngineRejected("There is nothing to say in this paragraph.")
        info = self._catalog[model]
        out = request.out_dir / f"{request.stem}.wav"
        query = {
            "model": str(self.model_path(model)), "speaker": int(speaker) if len(info["speakers"]) > 1 else None, "length_scale": 1 / v["speed"],
            "noise_scale": round(info["noise_scale"] * v["variation"] * 2, 3), "noise_w_scale": info["noise_w"], "sentences": [t for _, t in spoken], "gap": SENTENCE_GAP, "out": str(out),
        }  # fmt: skip
        answer = self._ask(query, cancel, request.progress)
        if not answer.get("ok"):
            raise EngineRejected(f"Piper could not speak this paragraph. It said: {answer.get('error', 'nothing')}")
        timings = [Timing(0, 0)] * len(request.tokens)
        for (group, _), (start, end) in zip(spoken, answer["sentences"], strict=True):
            for i in group:
                timings[i] = Timing(round(start, 3), round(end, 3))
        return SpeechResult(out, tuple(timings), "sentence", self.key)

    def _ask(self, query: dict[str, Any], cancel: CancelToken, progress: Callable[[float], None]) -> dict[str, Any]:
        while not self._busy.acquire(timeout=0.1):
            cancel.check()
        try:
            process = self._start()
            assert process.stdin
            process.stdin.write(json.dumps(query) + "\n")
            process.stdin.flush()
            return self._answer(cancel, progress)
        except (OSError, ValueError):
            self.close()
            raise EngineUnavailable("The offline voice engine stopped working.") from None
        finally:
            self._busy.release()

    def _answer(self, cancel: CancelToken, progress: Callable[[float], None]) -> dict[str, Any]:
        while True:
            try:
                line = self._answers.get(timeout=0.1)
            except queue.Empty:
                if cancel.cancelled:  # Piper cannot be interrupted, so its process is ended; the next request starts a new one
                    self.close()
                    raise Cancelled() from None
                continue
            if line is None:
                self.close()
                raise EngineUnavailable("The offline voice engine stopped working.")
            answer: dict[str, Any] = json.loads(line)
            if "progress" in answer:
                progress(answer["progress"])
            elif not answer.get("ready"):
                return answer

    def _start(self) -> subprocess.Popen[str]:
        if self._process and self._process.poll() is None:
            return self._process
        command = worker_command()
        if command is None:
            raise EngineUnavailable("The offline component is not installed.")
        self._answers = answers = queue.Queue()
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self._process = p = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf8",
            creationflags=flags,
            bufsize=1,
        )

        def read() -> None:
            assert p.stdout
            for line in p.stdout:
                answers.put(line)
            answers.put(None)

        threading.Thread(target=read, daemon=True, name="piper-reader").start()
        return p

    def close(self) -> None:
        p, self._process = self._process, None
        if p:
            p.kill()
            p.wait(timeout=5)
            for stream in (p.stdin, p.stdout):
                if stream:
                    try:
                        stream.close()
                    except OSError:
                        pass
