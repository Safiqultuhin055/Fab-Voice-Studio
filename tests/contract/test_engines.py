"""One set of expectations for every engine, no network."""

from __future__ import annotations

import base64
import json
import sys
import threading
import time
from dataclasses import replace

import aiohttp
import httpx
import pytest

from fab_voice_studio.domain.models import Cancelled, CancelToken, EngineRejected, EngineUnavailable, SpeechRequest, TryAgain
from fab_voice_studio.engines import edge as edge_module
from fab_voice_studio.engines import piper as piper_module
from fab_voice_studio.engines.azure import AzureEngine
from fab_voice_studio.engines.base import NetworkGate
from fab_voice_studio.engines.edge import EdgeEngine
from fab_voice_studio.engines.elevenlabs import ElevenLabsEngine
from fab_voice_studio.engines.gemini import STUDIO_VOICES, GeminiEngine
from fab_voice_studio.engines.piper import PiperEngine
from fab_voice_studio.services.offline_models import catalog
from fab_voice_studio.text.normalizer import tokenize

TEXT = "১৯৭১ সালে দাম ছিল ৳৫০০। এখন বেশি।"
KEY = "sk_secret0123456789"

WORKER = """
import json, sys, time, shutil
print(json.dumps({"ok": True, "ready": True}), flush=True)
for line in sys.stdin:
    q = json.loads(line)
    if MODE == "slow": time.sleep(30)
    if MODE == "crash": sys.exit(3)
    if MODE == "refuse": print(json.dumps({"ok": False, "error": "bad model"}), flush=True); continue
    shutil.copy(CLIP, q["out"])
    open(LOG, "a", encoding="utf8").write(line)
    n = len(q["sentences"])
    print(json.dumps({"ok": True, "sentences": [[0.2 + i * 1.5 / n, 0.2 + (i + 1) * 1.5 / n] for i in range(n)]}), flush=True)
"""


class Rig:
    """Builds an engine whose far side behaves as told: ok, slow, or an HTTP status."""

    def __init__(self, name, clips, tmp_path, monkeypatch):
        self.name, self.clips, self.tmp, self.patch, self.sent = name, clips, tmp_path, monkeypatch, []

    def __call__(self, mode="ok", gate=True):
        return getattr(self, self.name)(mode, NetworkGate(lambda: gate))

    def edge(self, mode, gate):
        rig = self

        class Communicate:
            def __init__(self, text, voice, **k):
                rig.sent.append({"text": text, "voice": voice, **k})

            async def stream(self):
                import asyncio

                if mode == "slow":
                    await asyncio.sleep(30)
                if mode == "offline":
                    raise aiohttp.ClientConnectionError()
                if mode == "empty":
                    raise edge_module.NoAudioReceived("x")
                if isinstance(mode, int):
                    raise aiohttp.WSServerHandshakeError(None, (), status=mode)
                yield {"type": "audio", "data": rig.clips["mp3"]}
                for i, w in enumerate(rig.sent[-1]["text"].split()):
                    yield {"type": "WordBoundary", "text": w.strip("।"), "offset": (0.2 + i * 0.12) * 1e7, "duration": 0.1e7}

        self.patch.setattr(edge_module.edge_tts, "Communicate", Communicate)
        return EdgeEngine(gate)

    def _http(self, mode, ok):
        async def answer(request):
            import asyncio

            self.sent.append(request)
            if mode == "slow":
                await asyncio.sleep(30)
            if mode == "offline":
                raise httpx.ConnectError("no route")
            if mode == "timeout":
                raise httpx.ReadTimeout("late")
            if isinstance(mode, int):
                return httpx.Response(mode, json={"detail": {"code": "x", "message": "Because."}})
            return ok(request)

        return httpx.MockTransport(answer)

    def elevenlabs(self, mode, gate):
        def ok(request):
            text = json.loads(request.content)["text"]
            step = 1.4 / len(text)
            a = {
                "characters": list(text),
                "character_start_times_seconds": [0.2 + i * step for i in range(len(text))],
                "character_end_times_seconds": [0.2 + (i + 1) * step for i in range(len(text))],
            }
            return httpx.Response(
                200,
                headers={"character-cost": str(len(text))},
                json={"audio_base64": base64.b64encode(self.clips["mp3"]).decode() if mode != "empty" else None, "alignment": a},
            )

        return ElevenLabsEngine(gate, lambda: KEY, self._http(mode, ok))

    def gemini(self, mode, gate):
        audio = {"type": "audio", "mime_type": "audio/wav", "data": base64.b64encode(self.clips["wav"]).decode()}
        steps = [{"type": "model_output", "content": [] if mode == "empty" else [audio]}]
        return GeminiEngine(
            gate, lambda: KEY, self._http(mode, lambda r: httpx.Response(200, json={"status": "completed", "steps": steps}))
        )

    def azure(self, mode, gate):
        return AzureEngine(
            gate, lambda: KEY, lambda: "southeastasia", self._http(mode, lambda r: httpx.Response(200, content=self.clips["wav"]))
        )

    def piper(self, mode, gate):
        clip, log, worker = self.tmp / "clip.wav", self.tmp / "asked.jsonl", self.tmp / "worker.py"
        clip.write_bytes(self.clips["wav"])
        worker.write_text(f"MODE={mode!r}; CLIP={str(clip)!r}; LOG={str(log)!r}\n{WORKER}", "utf8")
        self.patch.setattr(piper_module, "worker_command", lambda: [sys.executable, "-u", str(worker)])
        for s in (".onnx", ".onnx.json"):
            (self.tmp / f"bn_BD-google-medium{s}").write_text("x")
        self.log = log
        e = self.last = PiperEngine(catalog(), self.tmp)
        return e


VOICE = {
    "edge": "bn-BD-PradeepNeural",
    "elevenlabs": "voice123",
    "gemini": "Achird",
    "azure": "bn-BD-PradeepNeural",
    "piper": "bn_BD-google-medium#9",
}


@pytest.fixture(params=list(VOICE))
def rig(request, clips, tmp_path, monkeypatch):
    r = Rig(request.param, clips, tmp_path, monkeypatch)
    yield r
    if hasattr(r, "last"):
        r.last.close()


def ask(rig, tmp_path, text=TEXT, model=None, **values):
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    return SpeechRequest(tuple(tokenize(text, "bn")), "bn", VOICE[rig.name], values, out, "take", model)


def test_success(rig, tmp_path):
    e, q = rig(), ask(rig, tmp_path, speed=1.1, pitch_hz=-6, nonsense=9)
    r = e.synthesize(q, CancelToken())
    kind = e.capabilities(None).timing
    assert r.path.exists() and r.kind == kind and len(r.timings) == (0 if kind == "none" else len(q.tokens))
    assert all(a.start <= b.start and a.end >= a.start for a, b in zip(r.timings, r.timings[1:], strict=False))


def test_stop_within_a_second(rig, tmp_path):
    e, c = rig("slow"), CancelToken()
    threading.Timer(0.3, c.cancel).start()
    t = time.monotonic()
    with pytest.raises(Cancelled):
        e.synthesize(ask(rig, tmp_path), c)
    assert time.monotonic() - t < 1.3 and not list((tmp_path / "out").iterdir())


@pytest.mark.parametrize(
    ("status", "error"),
    [(400, EngineRejected), (401, EngineRejected), (402, EngineRejected), (429, TryAgain), (500, TryAgain), (503, TryAgain)],
)
def test_http_status(rig, tmp_path, status, error):
    if rig.name == "piper":
        pytest.skip("no HTTP")
    with pytest.raises(error) as caught:
        rig(status).synthesize(ask(rig, tmp_path), CancelToken())
    assert KEY not in str(caught.value)


def test_no_network(rig, tmp_path):
    if rig.name == "piper":
        pytest.skip("needs none")
    with pytest.raises(TryAgain, match="reached"):
        rig("offline").synthesize(ask(rig, tmp_path), CancelToken())
    rig.sent.clear()
    with pytest.raises(EngineUnavailable, match="Offline mode"):
        rig(gate=False).synthesize(ask(rig, tmp_path), CancelToken())
    assert not rig.sent


@pytest.fixture
def one(clips, tmp_path, monkeypatch):
    rigs = []

    def make(name):
        rigs.append(Rig(name, clips, tmp_path, monkeypatch))
        return rigs[-1]

    yield make
    for r in rigs:
        if hasattr(r, "last"):
            r.last.close()


def test_edge_voices_that_also_speak_bangla(monkeypatch):
    row = {
        "Gender": "Male",
        "LocaleName": "English (United States)",
        "Locale": "en-US",
        "VoiceTag": {"VoicePersonalities": ["Casual"]},
    }
    names = [
        "en-US-BrianMultilingualNeural",
        "en-US-NewMultilingualNeural",
        "en-US-ChristopherNeural",
        "de-DE-FlorianMultilingualNeural",
    ]

    async def rows():
        return [row | {"ShortName": n, "Locale": n[:5]} for n in names]

    monkeypatch.setattr(edge_module.edge_tts, "list_voices", rows)
    e = EdgeEngine(NetworkGate())
    found = e.voices()
    assert [(v.name, v.tags) for v in found if v.language == "bn"] == [("Brian (multilingual)", ("Speaks Bangla", "Casual"))]
    assert len([v for v in found if v.language == "en"]) == 3 and "3 Bangla and English" in e.status().message


def test_edge_request(one, tmp_path):
    r = one("edge")
    r().synthesize(ask(r, tmp_path, speed=0.94, pitch_hz=-6), CancelToken())
    q = r.sent[0]
    assert (
        q["rate"] == "-6%" and q["pitch"] == "-6Hz" and q["boundary"] == "WordBoundary" and q["text"].startswith("উনিশশো একাত্তর")
    )
    with pytest.raises(EngineRejected):
        r("empty").synthesize(ask(r, tmp_path), CancelToken())
    with pytest.raises(TryAgain):
        r(403).synthesize(ask(r, tmp_path), CancelToken())


def test_elevenlabs_request(one, tmp_path):
    r = one("elevenlabs")
    got = r().synthesize(ask(r, tmp_path, stability=0.3, style=0.9, speed=1.1), CancelToken())
    q, body = r.sent[0], json.loads(r.sent[0].content)
    assert (
        q.headers["xi-api-key"] == KEY and KEY not in str(q.url) and q.url.path == "/v1/text-to-speech/voice123/with-timestamps"
    )
    assert body["model_id"] == "eleven_v4" and body["voice_settings"] == {
        "stability": 0.3,
        "similarity_boost": 0.75,
    }  # v4 has no style or speed
    assert got.billed_chars == len(body["text"])
    r.sent.clear()
    with pytest.raises(EngineRejected, match="Bangla"):
        r().synthesize(ask(r, tmp_path, model="eleven_multilingual_v2"), CancelToken())
    assert not r.sent
    with pytest.raises(TryAgain):
        r("empty").synthesize(ask(r, tmp_path), CancelToken())


def test_gemini_request(one, tmp_path):
    r = one("gemini")
    q = ask(r, tmp_path, saying=1, saying_pace=2)
    q = replace(q, tokens=tuple(tokenize("আরে! [laugh] কী খবর <ভাই>?", "bn", delivery_tags=True)))
    got = r().synthesize(q, CancelToken())
    sent, body = r.sent[0], json.loads(r.sent[0].content)
    assert sent.headers["x-goog-api-key"] == KEY and KEY not in str(sent.url) and sent.url.path == "/v1beta/interactions"
    part = body["input"][0]["content"][0]
    assert part["text"].split() == ["আরে!", "<laugh>", "কী", "খবর", "ভাই", "?"]
    assert part["annotations"] == [{"type": "speech_metadata", "style": "casual, friendly, speaking rapidly"}]
    assert body["model"] == "gemini-3.8-flash-tts" and body["store"] is False
    assert (
        body["generation_config"]["speech_config"] == [{"voice": "Achird"}] and got.kind == "none" and got.path.suffix == ".wav"
    )
    r().synthesize(ask(r, tmp_path), CancelToken())
    assert "annotations" not in json.loads(r.sent[-1].content)["input"][0]["content"][0]  # Google advises no direction at first
    with pytest.raises(TryAgain, match="without audio"):
        r("empty").synthesize(ask(r, tmp_path), CancelToken())


@pytest.mark.parametrize(
    ("status", "code", "message", "error", "match"),
    [
        (429, "rate_limit_exceeded", "Slow down", TryAgain, "busy"),
        (429, "quota_exceeded", "Daily", EngineRejected, "tomorrow"),
        (400, "invalid_request", "API key not valid", EngineRejected, "did not accept the key"),
        (401, "authentication", "Bad", EngineRejected, "did not accept the key"),
        (400, "language", "Blocked", EngineRejected, "Blocked"),
    ],
)
def test_gemini_problems(status, code, message, error, match, tmp_path):
    said = {"error": {"code": code, "message": message}}
    q = SpeechRequest(tuple(tokenize(TEXT, "bn")), "bn", "Achird", {}, tmp_path, "take")
    for body in (said, [said]):  # Google sends both shapes
        answer = httpx.MockTransport(lambda _, body=body: httpx.Response(status, json=body))
        with pytest.raises(error, match=match):
            GeminiEngine(NetworkGate(), lambda: KEY, answer).synthesize(q, CancelToken())


def test_gemini_voices():
    asked = []

    def answer(q):
        asked.append(q.url.params)
        if q.url.params.get("page_token"):
            return httpx.Response(200, json={"voices": [{"type": "prompted", "id": "voice_1", "display_name": "Mine"}]})
        if "bn-BD" in q.url.params.get_list("language_code"):
            v = {
                "type": "prebuilt",
                "id": "bn1",
                "display_name": "Rafi",
                "region_code": "BD",
                "gender": "male",
                "persona": "Warm",
            }
            return httpx.Response(200, json={"voices": [v], "next_page_token": "p2"})
        return httpx.Response(200, json={})

    e = GeminiEngine(NetworkGate(), lambda: KEY, httpx.MockTransport(answer))
    found = e.voices()
    bangla = [v for v in found if v.language == "bn"]
    assert (bangla[0].name, bangla[0].region, bangla[0].gender, bangla[0].tags) == ("Rafi", "Bangladesh", "Male", ("Warm",))
    assert {v.language for v in found if v.id == "voice_1"} == {"bn", "en"} and "bn1" not in {
        v.id for v in found if v.language == "en"
    }
    assert set(STUDIO_VOICES) <= {v.id for v in bangla} and len(found) == len({(v.id, v.language) for v in found})
    assert asked[0].get_list("language_code") == ["bn-BD", "bn-IN"] == asked[1].get_list("language_code")
    assert e.status().state == "ready" and GeminiEngine(NetworkGate(), lambda: None).voices() == []


def test_elevenlabs_voices_and_models(clips):
    pages = [
        {
            "voices": [
                {
                    "voice_id": "a",
                    "name": "Rina",
                    "category": "professional",
                    "labels": {"gender": "female", "accent": "bangladeshi"},
                }
            ],
            "has_more": True,
            "next_page_token": "p2",
        },
        {"voices": [{"voice_id": "b", "labels": None}], "has_more": False},
    ]

    def answer(q):
        if q.url.path == "/v1/models":
            return httpx.Response(
                200,
                json=[
                    {
                        "model_id": "eleven_v9",
                        "name": "Eleven v9",
                        "can_do_text_to_speech": True,
                        "can_use_style": True,
                        "languages": [{"language_id": "bn"}],
                        "maximum_text_length_per_request": 7,
                    },
                    {"model_id": "sts", "can_do_text_to_speech": False},
                ],
            )
        if q.url.path == "/v1/user/subscription":
            return httpx.Response(
                200, json={"tier": "creator", "character_count": 10, "character_limit": 100, "status": "active"}
            )
        return httpx.Response(200, json=pages[1] if "next_page_token=p2" in str(q.url) else pages[0])

    e = ElevenLabsEngine(NetworkGate(), lambda: KEY, httpx.MockTransport(answer))
    v = e.voices()
    assert [(x.id, x.language, x.gender) for x in v] == [
        ("a", "bn", "Female"),
        ("a", "en", "Female"),
        ("b", "bn", None),
        ("b", "en", None),
    ]
    e.refresh_models()
    c = e.capabilities("eleven_v9")
    assert (
        c.max_chars == 7
        and [x.key for x in c.controls] == ["stability", "similarity_boost", "style"]
        and "90 characters left" in e.status().message
    )
    assert ElevenLabsEngine(NetworkGate(), lambda: None).status().state == "needs_key"


def test_azure_request_escapes_text(one, tmp_path):
    r = one("azure")
    r().synthesize(ask(r, tmp_path, text='<b> & "ক"', speed=1.2, pitch_hz=5), CancelToken())
    q = r.sent[0]
    body = q.content.decode()
    assert q.url.host == "southeastasia.tts.speech.microsoft.com" and q.headers["ocp-apim-subscription-key"] == KEY
    assert "&lt;b&gt; &amp;" in body and 'rate="+20%" pitch="+5Hz"' in body and 'xml:lang="bn-BD"' in body
    bad = AzureEngine(NetworkGate(), lambda: KEY, lambda: "evil.com/", r._http("ok", None))
    r.sent.clear()
    with pytest.raises(EngineRejected, match="region"):
        bad.synthesize(ask(r, tmp_path), CancelToken())
    assert not r.sent


def test_piper_worker_protocol(one, tmp_path):
    r = one("piper")
    e = r()
    got = e.synthesize(ask(r, tmp_path, speed=1.25), CancelToken())
    q = json.loads(r.log.read_text("utf8"))
    assert q["speaker"] == 9 and q["length_scale"] == 0.8 and len(q["sentences"]) == 2 and q["noise_scale"] == 0.5
    assert got.timings[0] == got.timings[4] != got.timings[5]
    e.close()
    with pytest.raises(EngineRejected, match="bad model"):
        r("refuse").synthesize(ask(r, tmp_path), CancelToken())
    r.last.close()
    with pytest.raises(EngineUnavailable, match="stopped working"):
        r("crash").synthesize(ask(r, tmp_path), CancelToken())
