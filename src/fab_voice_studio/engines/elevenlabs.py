"""ElevenLabs through its public HTTP API. The key comes from Windows Credential Manager on every call and is never kept or logged."""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Callable
from typing import Any

import httpx

from .. import paths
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
from ..text.align import Event, align
from .base import NetworkGate, http_problem, network_problem, run_cancellable

HOST = "https://api.elevenlabs.io"
DEFAULT_MODEL = "eleven_v4"  # the API's own default has no Bangla, so a model is always sent
CONTROLS = {
    "stability": Control("stability", "Stability", 0, 1, 0.01, 0.5, "%"),
    "similarity_boost": Control("similarity_boost", "Similarity", 0, 1, 0.01, 0.75, "%"),
    "style": Control("style", "Style", 0, 1, 0.01, 0, "%"),
    "speed": Control("speed", "Speed", 0.7, 1.2, 0.01, 1, "x"),
    "use_speaker_boost": Control("use_speaker_boost", "Speaker boost", 0, 1, 1, 1, "switch"),
}


class ElevenLabsEngine:
    key = "elevenlabs"
    name = "ElevenLabs"

    def __init__(
        self, gate: NetworkGate, secret: Callable[[], str | None], transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._gate, self._secret, self._transport = gate, secret, transport
        self._known: dict[str, dict[str, Any]] = json.loads((paths.assets() / "elevenlabs_models.json").read_text("utf8"))[
            "models"
        ]

    def has_key(self) -> bool:
        return bool(self._secret())

    def models(self) -> list[Model]:
        return [Model(k, m["name"], frozenset(m["languages"])) for k, m in self._known.items()]

    def capabilities(self, model: str | None = None) -> Capabilities:
        m = self._known.get(model or DEFAULT_MODEL) or self._known[DEFAULT_MODEL]
        return Capabilities(
            controls=tuple(CONTROLS[c] for c in m["controls"]), languages=frozenset(m["languages"]), timing="word", delivery_tags=m["tags"],
            needs_key=True, paid=True, max_chars=m["max_chars"], parallel=2, note=m.get("note", ""),
        )  # fmt: skip

    def status(self) -> EngineStatus:
        if not self.has_key():
            return EngineStatus("needs_key", "No key")
        try:
            s = self._get("/v1/user/subscription")
            left = max(0, int(s["character_limit"]) - int(s["character_count"]))
            return EngineStatus("ready", f"Connected, {s['tier']} plan, {left:,} characters left")
        except EngineUnavailable as e:
            return EngineStatus("blocked" if not self._gate.is_open() else "unreachable", str(e))
        except StudioError as e:
            return EngineStatus("needs_key", str(e))

    def refresh_models(self) -> None:
        """Learn limits, languages and switches from the account's live model list."""
        for m in self._get("/v1/models"):
            if not m.get("can_do_text_to_speech"):
                continue
            spoken = sorted({str(x["language_id"])[:2] for x in m.get("languages", [])} & set(LANGUAGES))
            old = self._known.get(m["model_id"])
            if old is None:
                controls = [
                    "stability",
                    "similarity_boost",
                    *(["style"] if m.get("can_use_style") else []),
                    *(["use_speaker_boost"] if m.get("can_use_speaker_boost") else []),
                ]
                old = {
                    "name": m.get("name", m["model_id"]),
                    "languages": spoken,
                    "tags": False,
                    "controls": controls,
                    "max_chars": None,
                }
            self._known[m["model_id"]] = {
                **old,
                "languages": spoken or old["languages"],
                "max_chars": m.get("maximum_text_length_per_request") or old["max_chars"],
            }

    def voices(self) -> list[Voice]:
        if not self.has_key():
            return []
        found: list[Voice] = []
        page: str | None = None
        while True:
            data = self._get("/v2/voices", {"page_size": 100, **({"next_page_token": page} if page else {})})
            for v in data["voices"]:
                found += self._voice(v)
            page = data.get("next_page_token")
            if not data.get("has_more") or not page:
                return found

    @staticmethod
    def _voice(v: dict[str, Any]) -> list[Voice]:
        labels = {k: str(x) for k, x in (v.get("labels") or {}).items() if x}
        tags = tuple(dict.fromkeys(x for x in (labels.get("descriptive"), labels.get("use_case"), v.get("category")) if x))
        gender = (labels.get("gender") or "").capitalize() or None
        # Any ElevenLabs voice can be used with a multilingual model, so each is listed once per language.
        return [
            Voice(
                "elevenlabs",
                v["voice_id"],
                v.get("name") or "Unnamed voice",
                lang,
                labels.get("accent"),
                gender,
                tags,
                "Your ElevenLabs plan decides commercial use.",
                "check",
            )
            for lang in LANGUAGES
        ]

    def synthesize(self, request: SpeechRequest, cancel: CancelToken) -> SpeechResult:
        model = request.model or DEFAULT_MODEL
        caps = self.capabilities(model)
        if request.language not in caps.languages:
            raise EngineRejected(
                f"{self._known[model]['name']} does not speak {LANGUAGES[request.language]}. Choose another model."
            )
        settings: dict[str, Any] = dict(caps.settle(request.values))
        if "use_speaker_boost" in settings:
            settings["use_speaker_boost"] = bool(settings["use_speaker_boost"])
        body: dict[str, Any] = {"text": request.spoken, "model_id": model, "voice_settings": settings}
        if request.before:
            body["previous_text"] = request.before[-500:]
        if request.after:
            body["next_text"] = request.after[:500]
        data, headers = self._call(
            "POST",
            f"/v1/text-to-speech/{request.voice_id}/with-timestamps",
            cancel,
            params={"output_format": "mp3_44100_128"},
            body=body,
        )
        try:
            audio = base64.b64decode(data["audio_base64"], validate=True)
        except (KeyError, TypeError, binascii.Error):
            raise TryAgain("ElevenLabs sent an answer without audio.") from None
        out = request.out_dir / f"{request.stem}.mp3"
        out.write_bytes(audio)
        timings = align(request.tokens, _events(data.get("alignment")))
        cost = headers.get("character-cost", "")
        return SpeechResult(
            out, tuple(timings or ()), "word" if timings else "none", self.key, model, int(cost) if cost.isdigit() else None
        )

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return self._call("GET", path, CancelToken(), params=params, timeout=20)[0]

    def _call(
        self,
        method: str,
        path: str,
        cancel: CancelToken,
        *,
        params: dict[str, Any] | None = None,
        body: Any = None,
        timeout: float = 180,
    ) -> tuple[Any, httpx.Headers]:
        self._gate.check()
        secret = self._secret()
        if not secret:
            raise EngineRejected("Add your ElevenLabs key in Settings first.")

        async def send() -> httpx.Response:
            async with httpx.AsyncClient(
                base_url=HOST, transport=self._transport, timeout=httpx.Timeout(timeout, connect=10)
            ) as c:
                return await c.request(method, path, params=params, json=body, headers={"xi-api-key": secret})

        try:
            r = run_cancellable(send(), cancel, timeout + 5)
        except (httpx.HTTPError, OSError) as e:
            raise network_problem(self.name, e) from None
        if r.status_code >= 400:
            raise http_problem(self.name, r.status_code, _why(r))
        try:
            return r.json(), r.headers
        except ValueError:
            raise TryAgain("ElevenLabs sent an answer that could not be read.") from None


def _why(r: httpx.Response) -> str:
    try:
        d = r.json()["detail"]
        return str(d.get("message", "") if isinstance(d, dict) else d[0].get("msg", ""))[:200]
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return ""


def _events(found: dict[str, Any] | None) -> list[Event]:
    if not found:
        return []
    return list(
        zip(found["characters"], found["character_start_times_seconds"], found["character_end_times_seconds"], strict=False)
    )
