"""Google Gemini TTS through the Interactions API. The key comes from Windows Credential Manager on every call and is never kept or logged.

The API takes the words and the way of speaking apart, so directions are never read aloud. It gives no word times.
"""

from __future__ import annotations

import base64
import binascii
import re
from collections.abc import Callable
from typing import Any

import httpx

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
    TryAgain,
    Voice,
)
from .base import NetworkGate, http_problem, network_problem, run_cancellable

HOST = "https://generativelanguage.googleapis.com"
MODELS = {"gemini-3.8-flash-tts": "Gemini 3.8 Flash", "gemini-3.8-flash-lite-tts": "Gemini 3.8 Flash-Lite"}
DEFAULT_MODEL = "gemini-3.8-flash-tts"
LOCALES = {"bn": ("bn-BD", "bn-IN"), "en": ("en-US", "en-GB", "en-IN", "en-AU")}
REGIONS = {"BD": "Bangladesh", "IN": "India", "US": "United States", "GB": "United Kingdom", "AU": "Australia"}
LICENCE = "Google’s Gemini API terms. On the free tier Google may use your text and audio, and people may read it."
# Google's own advice: no direction first, then short ones. Saved scripts keep the position, so only add at the end.
SAYING = (
    ("Natural", ""),
    ("Chatting with a friend", "casual, friendly"),
    ("Lively presenter", "energetic, engaging, talking to viewers"),
    ("Storyteller", "warm, unhurried storytelling"),
    ("Documentary", "calm, informative narration"),
    ("News", "clear, neutral news reading"),
    ("Excited", "excited, joyful"),
    ("Soft and calm", "soft, calm"),
    ("Sad", "sad, quiet"),
)
PACES = (("Normal", ""), ("Slower", "speaking slowly"), ("Faster", "speaking rapidly"))
# The studio voices Google lists for every language, with Google's one-word description.
STUDIO_VOICES = {
    "Achird": "Friendly", "Sulafat": "Warm", "Zubenelgenubi": "Casual", "Sadachbia": "Lively", "Puck": "Upbeat", "Laomedeia": "Upbeat",
    "Callirrhoe": "Easy-going", "Umbriel": "Easy-going", "Aoede": "Breezy", "Vindemiatrix": "Gentle", "Achernar": "Soft", "Algieba": "Smooth",
    "Despina": "Smooth", "Charon": "Informative", "Rasalgethi": "Informative", "Sadaltager": "Knowledgeable", "Gacrux": "Mature", "Schedar": "Even",
    "Kore": "Firm", "Orus": "Firm", "Alnilam": "Firm", "Zephyr": "Bright", "Autonoe": "Bright", "Leda": "Youthful", "Fenrir": "Excitable",
    "Enceladus": "Breathy", "Iapetus": "Clear", "Erinome": "Clear", "Algenib": "Gravelly", "Pulcherrima": "Forward",
}  # fmt: skip
_CAPS = Capabilities(
    controls=(
        Control("saying", "Way of speaking", 0, len(SAYING) - 1, 1, 0, "choice", choices=tuple(n for n, _ in SAYING)),
        Control("saying_pace", "Pace", 0, len(PACES) - 1, 1, 0, "choice", choices=tuple(n for n, _ in PACES)),
    ),
    languages=frozenset(LANGUAGES),
    timing="none",
    delivery_tags=True,
    needs_key=True,
    paid=True,
    max_chars=2500,  # the model takes 8,192 tokens, and Bangla can need more than one per letter
    parallel=2,
    note="Write [laugh], [sigh], [breath] or [short pause] where you want one.",
)


class GeminiEngine:
    key = "gemini"
    name = "Google Gemini"

    def __init__(
        self, gate: NetworkGate, secret: Callable[[], str | None], transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._gate, self._secret, self._transport = gate, secret, transport

    def has_key(self) -> bool:
        return bool(self._secret())

    def models(self) -> list[Model]:
        return [Model(k, name, frozenset(LANGUAGES)) for k, name in MODELS.items()]

    def capabilities(self, model: str | None = None) -> Capabilities:
        return _CAPS

    def status(self) -> EngineStatus:
        if not self.has_key():
            return EngineStatus("needs_key", "No key")
        try:
            self._call("GET", "/v1beta/voices", CancelToken(), params={"page_size": 1}, timeout=20)
            return EngineStatus("ready", "Connected")
        except EngineUnavailable as e:
            return EngineStatus("blocked" if not self._gate.is_open() else "unreachable", str(e))
        except StudioError as e:
            return EngineStatus("needs_key", str(e))

    def voices(self) -> list[Voice]:
        if not self.has_key():
            return []
        found: dict[tuple[str, str], Voice] = {}
        for lang, locales in LOCALES.items():
            for v in self._catalog({"language_code": list(locales)}):
                own = v.get("type") in ("prompted", "replicated")
                for spoken in LANGUAGES if own else (lang,):
                    found.setdefault((v["id"], spoken), self._voice(v, spoken))
            for name, sound in STUDIO_VOICES.items():
                found.setdefault((name, lang), Voice(self.key, name, name, lang, None, None, (sound, "Studio voice"), LICENCE))
        return list(found.values())

    def _catalog(self, wanted: dict[str, Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        page = ""
        while True:
            params = {**wanted, "page_size": 1000, **({"page_token": page} if page else {})}
            data = self._call("GET", "/v1beta/voices", CancelToken(), params=params, timeout=30)
            out += [v for v in data.get("voices") or [] if v.get("id")]
            page = data.get("next_page_token") or ""
            if not page:
                return out

    def _voice(self, v: dict[str, Any], lang: str) -> Voice:
        code = str(v.get("region_code") or str(v.get("language_code") or "").partition("-")[2]).upper()
        tags = [str(v[k]) for k in ("persona", "context") if v.get(k)]
        gender = str(v.get("gender") or "").capitalize() or None
        region = REGIONS.get(code) or v.get("accent") or None
        return Voice(self.key, v["id"], v.get("display_name") or v["id"], lang, region, gender, tuple(tags), LICENCE)

    def synthesize(self, request: SpeechRequest, cancel: CancelToken) -> SpeechResult:
        model = request.model or DEFAULT_MODEL
        v = _CAPS.settle(request.values)
        style = ", ".join(x for x in (SAYING[round(v["saying"])][1], PACES[round(v["saying_pace"])][1]) if x)
        # Script tags are written [sigh]; Google wants <sigh>. Any other angle bracket would be taken for a tag.
        text = re.sub(r"\[([^\[\]]+)\]", r"<\1>", re.sub(r"[<>]", " ", request.spoken))
        part: dict[str, Any] = {"type": "text", "text": text}
        if style:
            part["annotations"] = [{"type": "speech_metadata", "style": style}]
        body = {
            "model": model,
            "input": [{"type": "user_input", "content": [part]}],
            "response_format": {"type": "audio", "mime_type": "audio/wav"},
            "generation_config": {"speech_config": [{"voice": request.voice_id}]},
            "store": False,  # otherwise Google keeps the script and the audio
        }
        data = self._call("POST", "/v1beta/interactions", cancel, body=body)
        found = [
            c["data"]
            for step in data.get("steps") or []
            if step.get("type") == "model_output"
            for c in step.get("content") or []
            if c.get("type") == "audio" and c.get("data")
        ]
        if not found:
            raise TryAgain("Google Gemini sent an answer without audio.")
        try:
            audio = base64.b64decode(found[-1], validate=True)
        except (TypeError, binascii.Error):
            raise TryAgain("Google Gemini sent audio that could not be read.") from None
        out = request.out_dir / f"{request.stem}.wav"
        out.write_bytes(audio)
        return SpeechResult(out, (), "none", self.key, model, len(text))

    def _call(
        self,
        method: str,
        path: str,
        cancel: CancelToken,
        *,
        params: dict[str, Any] | None = None,
        body: Any = None,
        timeout: float = 180,
    ) -> dict[str, Any]:
        self._gate.check()
        secret = self._secret()
        if not secret:
            raise EngineRejected("Add your Google Gemini key in Settings first.")

        async def send() -> httpx.Response:
            async with httpx.AsyncClient(
                base_url=HOST, transport=self._transport, timeout=httpx.Timeout(timeout, connect=10)
            ) as c:
                return await c.request(method, path, params=params, json=body, headers={"x-goog-api-key": secret})

        try:
            r = run_cancellable(send(), cancel, timeout + 5)
        except (httpx.HTTPError, OSError) as e:
            raise network_problem(self.name, e) from None
        if r.status_code >= 400:
            raise self._problem(r)
        try:
            data = r.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise TryAgain("Google Gemini sent an answer that could not be read.")
        return data

    def _problem(self, r: httpx.Response) -> StudioError:
        code, message = "", ""
        try:
            data = r.json()
            e = (data[0] if isinstance(data, list) else data)["error"]  # a refused key comes back inside a list
            code, message = str(e.get("code", "")), str(e.get("message", ""))[:200]
        except (ValueError, KeyError, TypeError, IndexError, AttributeError):
            pass
        if code == "quota_exceeded":  # trying again a few seconds later can't help
            return EngineRejected(
                "Today’s Google Gemini allowance is used up. Wait until tomorrow, or turn on billing at Google."
            )
        if r.status_code == 400 and "api key" in message.lower():
            return EngineRejected("Google Gemini did not accept the key. Check it in Settings.")
        return http_problem(self.name, r.status_code, message)
