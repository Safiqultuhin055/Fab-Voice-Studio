"""Edge TTS: Microsoft's read-aloud voices through the unofficial edge-tts library."""

from __future__ import annotations

from dataclasses import replace

import aiohttp
import edge_tts
from edge_tts.exceptions import ConnectionClosedBeforeAudio, EdgeTTSException, IncompleteAudio, NoAudioReceived, WebSocketError

from ..domain.models import (
    LANGUAGES,
    CancelToken,
    Capabilities,
    Control,
    EngineRejected,
    EngineStatus,
    EngineUnavailable,
    Model,
    SpeechRequest,
    SpeechResult,
    TryAgain,
    Voice,
)
from ..text.align import Event, align
from .base import NetworkGate, http_problem, run_cancellable

LICENCE = "Unofficial online service. Use Azure Speech for a commercial release."
# English voices that also speak clear Bangla. Checked 2026-12-24: a Bangla recogniser misread 0.8 to 2.7% of their letters,
# and 0.8 to 1.9% of those of Microsoft's own Bangla voices. Microsoft's list does not mention it, so only checked ones are here.
ALSO_BANGLA = {
    "en-US-AndrewMultilingualNeural",
    "en-US-AvaMultilingualNeural",
    "en-US-BrianMultilingualNeural",
    "en-US-EmmaMultilingualNeural",
    "en-AU-WilliamMultilingualNeural",
}
_CAPS = Capabilities(
    controls=(Control("speed", "Speed", 0.5, 1.5, 0.01, 1.0, "x"), Control("pitch_hz", "Pitch", -40, 40, 1, 0, "Hz")),
    languages=frozenset(LANGUAGES),
    timing="word",
    parallel=2,  # Edge starts dropping connections when many arrive close together
)


class EdgeEngine:
    key = "edge"
    name = "Edge TTS"

    def __init__(self, gate: NetworkGate) -> None:
        self._gate = gate

    def models(self) -> list[Model]:
        return []

    def capabilities(self, model: str | None = None) -> Capabilities:
        return _CAPS

    def status(self) -> EngineStatus:
        try:
            found = self.voices()
            return EngineStatus("ready", f"Working, {len({v.id for v in found})} Bangla and English voices")
        except EngineUnavailable as e:
            return EngineStatus("blocked" if not self._gate.is_open() else "unreachable", str(e))

    def voices(self) -> list[Voice]:
        self._gate.check()
        rows = self._call(edge_tts.list_voices(), CancelToken(), 20)
        found = [self._voice(r) for r in rows if r["Locale"][:2] in LANGUAGES]
        both = [replace(v, language="bn", tags=("Speaks Bangla", *v.tags)) for v in found if v.id in ALSO_BANGLA]
        return found + both

    @staticmethod
    def _voice(r: dict) -> Voice:
        name = r["ShortName"].split("-", 2)[2].removesuffix("Neural")
        tag = r.get("VoiceTag") or {}
        words = [*tag.get("VoicePersonalities", []), *(c for c in tag.get("ContentCategories", []) if c != "General")]
        if name.endswith("Multilingual"):
            name = name.removesuffix("Multilingual") + " (multilingual)"
        region = r.get("LocaleName", "").partition("(")[2].rstrip(")") or r["Locale"][3:]
        return Voice("edge", r["ShortName"], name, r["Locale"][:2], region, r.get("Gender"), tuple(words), LICENCE, "check")

    def synthesize(self, request: SpeechRequest, cancel: CancelToken) -> SpeechResult:
        self._gate.check()
        v = _CAPS.settle(request.values)
        rate, pitch = round((v["speed"] - 1) * 100), round(v["pitch_hz"])
        out = request.out_dir / f"{request.stem}.mp3"

        async def speak() -> tuple[bytes, list[Event]]:
            audio, events = bytearray(), []
            said, letters = 0, max(1, len(request.spoken.replace(" ", "")))
            stream = edge_tts.Communicate(
                request.spoken,
                request.voice_id,
                rate=f"{rate:+d}%",
                pitch=f"{pitch:+d}Hz",
                boundary="WordBoundary",
                max_retries=0,
            )
            async for part in stream.stream():
                if part["type"] == "audio":
                    audio += part["data"]
                elif part["type"] == "WordBoundary":
                    events.append((part["text"], part["offset"] / 1e7, (part["offset"] + part["duration"]) / 1e7))
                    said += len(part["text"].replace(" ", ""))
                    request.progress(min(1.0, said / letters))
            return bytes(audio), events

        audio, events = self._call(speak(), cancel)
        out.write_bytes(audio)
        timings = align(request.tokens, events)
        return SpeechResult(out, tuple(timings or ()), "word" if timings else "none", self.key)

    def _call(self, work, cancel: CancelToken, timeout: float = 120):  # type: ignore[no-untyped-def]
        try:
            return run_cancellable(work, cancel, timeout)
        except (ConnectionClosedBeforeAudio, IncompleteAudio, WebSocketError):  # happens now and then on healthy connections
            raise TryAgain(
                "Edge TTS keeps dropping the connection. It may be limiting traffic from this PC, so wait a few minutes."
            ) from None
        except NoAudioReceived:
            raise EngineRejected(
                "Edge TTS returned no audio. The text may hold nothing to say, or not suit this voice’s language."
            ) from None
        except aiohttp.ClientResponseError as e:
            # 403 here means the service is throttling or has changed, not that the user did something wrong
            raise (
                TryAgain("Edge TTS turned the request away. It may be limiting traffic.")
                if e.status == 403
                else http_problem(self.name, e.status)
            ) from None
        except (aiohttp.ClientError, OSError, TimeoutError):
            raise TryAgain("Edge TTS can’t be reached. Check the internet connection.") from None
        except (EdgeTTSException, ValueError, TypeError) as e:
            raise EngineRejected(f"Edge TTS refused the request. It said: {e}") from None
