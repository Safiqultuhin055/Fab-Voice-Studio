"""A small engine for service and interface tests: real audio files, no network."""

from __future__ import annotations

import threading
import time

from fab_voice_studio.audio import process
from fab_voice_studio.domain.models import Capabilities, Control, EngineStatus, Model, SpeechResult, Timing, Voice
from sound import tone

SPEED, PITCH = Control("speed", "Speed", 0.5, 1.5, 0.01, 1, "x"), Control("pitch_hz", "Pitch", -40, 40, 1, 0, "Hz")


class FakeEngine:
    def __init__(
        self,
        key="edge",
        *,
        network=True,
        paid=False,
        max_chars=None,
        timing="word",
        voices=None,
        models=(),
        parallel=3,
        delay=0.0,
    ):
        self.key, self.name = key, key.title()
        self.caps = Capabilities(
            (SPEED, PITCH) if network else (SPEED,),
            frozenset({"bn", "en"}),
            timing,
            needs_network=network,
            paid=paid,
            max_chars=max_chars,
            parallel=parallel,
        )
        self._voices = voices or [
            ("bn-BD-PradeepNeural", "Pradeep", "bn"),
            ("bn-BD-NabanitaNeural", "Nabanita", "bn"),
            ("en-US-ChristopherNeural", "Christopher", "en"),
            ("en-US-BrianMultilingualNeural", "Brian", "bn"),
            ("en-US-BrianMultilingualNeural", "Brian", "en"),
        ]
        self._models = [Model(*m) for m in models]
        self.delay, self.error, self.calls, self.active, self.most = delay, None, [], 0, 0
        self._lock = threading.Lock()

    def status(self):
        return EngineStatus("ready", "Working")

    def models(self):
        return self._models

    def capabilities(self, model=None):
        return self.caps

    def voices(self):
        return [
            Voice(
                self.key,
                i,
                n,
                lang,
                "Bangladesh",
                "Male",
                ("Friendly",),
                "Test licence",
                "credit" if not self.caps.needs_network else "check",
            )
            for i, n, lang in self._voices
        ]

    def synthesize(self, request, cancel):
        with self._lock:
            self.calls.append(request)
            self.active += 1
            self.most = max(self.most, self.active)
            n = len(self.calls)
        try:
            end = time.monotonic() + self.delay
            while time.monotonic() < end:
                cancel.check()
                request.progress(1 - max(0.0, end - time.monotonic()) / self.delay)
                time.sleep(0.01)
            error = self.error(request, n) if callable(self.error) else self.error
            if error:
                raise error
            words = len(request.tokens)
            seconds = 0.4 + 0.12 * words / request.values.get("speed", 1)
            path = request.out_dir / f"{request.stem}.wav"
            process.write_wav(path, tone(seconds, 120 + 10 * (n % 5)))
            step = seconds / max(1, words)
            times = tuple(Timing(i * step, (i + 1) * step) for i in range(words)) if self.caps.timing != "none" else ()
            return SpeechResult(
                path, times, self.caps.timing, self.key, request.model, len(request.spoken) if self.caps.paid else None
            )
        finally:
            with self._lock:
                self.active -= 1


def engines(**edge):
    offline = [
        ("bn_BD-google-medium#9", "Offline speaker 9", "bn"),
        ("bn_BD-google-medium#12", "Offline speaker 12", "bn"),
        ("en_GB-cori-high#0", "Cori", "en"),
    ]
    return {
        "edge": FakeEngine(**edge),
        "piper": FakeEngine("piper", network=False, timing="sentence", voices=offline, parallel=1),
    }
