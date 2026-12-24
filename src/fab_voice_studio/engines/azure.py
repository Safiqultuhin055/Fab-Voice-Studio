"""Azure Speech: the official route to the same Microsoft voices, for commercial releases."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any
from xml.sax.saxutils import escape, quoteattr

import httpx

from .. import __version__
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
    StudioError,
    Voice,
)
from .base import NetworkGate, http_problem, network_problem, run_cancellable

_CAPS = Capabilities(
    controls=(Control("speed", "Speed", 0.5, 1.5, 0.01, 1.0, "x"), Control("pitch_hz", "Pitch", -40, 40, 1, 0, "Hz")),
    languages=frozenset(LANGUAGES), timing="none", needs_key=True, paid=True, parallel=3,
    note="Azure’s web service sends no word timings, so playback highlights whole paragraphs and each paragraph becomes one caption.",
)  # fmt: skip


class AzureEngine:
    key = "azure"
    name = "Azure Speech"

    def __init__(
        self,
        gate: NetworkGate,
        secret: Callable[[], str | None],
        region: Callable[[], str],
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._gate, self._secret, self._region, self._transport = gate, secret, region, transport

    def has_key(self) -> bool:
        return bool(self._secret() and self._region())

    def models(self) -> list[Model]:
        return []

    def capabilities(self, model: str | None = None) -> Capabilities:
        return _CAPS

    def status(self) -> EngineStatus:
        if not self.has_key():
            return EngineStatus("needs_key", "No key or region")
        try:
            return EngineStatus("ready", f"Connected, {len(self.voices())} Bangla and English voices")
        except EngineUnavailable as e:
            return EngineStatus("blocked" if not self._gate.is_open() else "unreachable", str(e))
        except StudioError as e:
            return EngineStatus("needs_key", str(e))

    def voices(self) -> list[Voice]:
        if not self.has_key():
            return []
        rows: list[dict[str, Any]] = self._call("GET", "voices/list", CancelToken(), timeout=20).json()
        out = []
        for r in rows:
            if r["Locale"][:2] in LANGUAGES:
                region = r.get("LocaleName", "").partition("(")[2].rstrip(")") or r["Locale"][3:]
                out.append(
                    Voice(
                        "azure",
                        r["ShortName"],
                        r.get("DisplayName") or r["ShortName"],
                        r["Locale"][:2],
                        region,
                        r.get("Gender"),
                        tuple(r.get("StyleList") or ()),
                        "Covered by your Azure agreement.",
                        "yes",
                    )
                )
        return out

    def synthesize(self, request: SpeechRequest, cancel: CancelToken) -> SpeechResult:
        v = _CAPS.settle(request.values)
        locale = "-".join(request.voice_id.split("-")[:2])
        ssml = (
            f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang={quoteattr(locale)}><voice name={quoteattr(request.voice_id)}>'
            f'<prosody rate="{round((v["speed"] - 1) * 100):+d}%" pitch="{round(v["pitch_hz"]):+d}Hz">{escape(request.spoken)}</prosody></voice></speak>'
        )
        r = self._call("POST", "v1", cancel, body=ssml.encode("utf8"))
        out = request.out_dir / f"{request.stem}.wav"
        out.write_bytes(r.content)
        return SpeechResult(out, (), "none", self.key, billed_chars=len(request.spoken))

    def _call(
        self, method: str, path: str, cancel: CancelToken, *, body: bytes | None = None, timeout: float = 120
    ) -> httpx.Response:
        self._gate.check()
        secret, region = self._secret(), self._region()
        if not secret or not re.fullmatch(r"[a-z0-9]{3,40}", region):
            raise EngineRejected("Add your Azure Speech key and region, such as southeastasia, in Settings first.")
        headers = {"Ocp-Apim-Subscription-Key": secret, "User-Agent": f"FabVoiceStudio/{__version__}"}
        if body:
            headers |= {"Content-Type": "application/ssml+xml", "X-Microsoft-OutputFormat": "riff-48khz-16bit-mono-pcm"}
        base = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/"

        async def send() -> httpx.Response:
            async with httpx.AsyncClient(
                base_url=base, transport=self._transport, timeout=httpx.Timeout(timeout, connect=10)
            ) as c:
                return await c.request(method, path, content=body, headers=headers)

        try:
            r = run_cancellable(send(), cancel, timeout + 5)
        except (httpx.HTTPError, OSError) as e:
            raise network_problem(self.name, e) from None
        if r.status_code >= 400:
            raise http_problem(self.name, r.status_code)
        return r
