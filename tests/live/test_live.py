"""Real services, one or two short lines each. Run by hand:  pytest -m live
ElevenLabs and Azure run only when a key is saved in Windows Credential Manager."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from fab_voice_studio import paths
from fab_voice_studio.audio.ffmpeg import measure
from fab_voice_studio.context import Context
from fab_voice_studio.domain.documents import Block, new_id
from fab_voice_studio.domain.models import CancelToken, VoiceRef

pytestmark = pytest.mark.live
LINES = {
    "bn": ["১৯৯৭ সালে ইউনেস্কো একে বিশ্ব ঐতিহ্য ঘোষণা করে।", "এর প্রায় ৬০% বাংলাদেশে। দাম ৳৫০০।"],
    "en": ["In 1997, UNESCO named it a World Heritage Site.", "About 60 percent lies in Bangladesh."],
}


class Quiet:
    def __init__(self):
        self.takes, self.problems, self.heard = {}, {}, {}

    def started(self, b): ...
    def finished(self, b, t):
        self.takes[b] = t

    def failed(self, b, m):
        self.problems[b] = m

    def progress(self, b, part):
        self.heard.setdefault(b, []).append(part)

    def retrying(self, b, attempt, most): ...


@pytest.fixture
def ctx(home):
    models = os.environ.get("FAB_LIVE_MODELS")
    if models:
        for f in Path(models).glob("*.onnx*"):
            shutil.copy(f, paths.folder("models"))
    c = Context(lambda p: None)
    yield c
    c.close()


def speak(ctx, language, voice, **models):
    s = ctx.new_script(language, "Live", [Block(new_id(), t) for t in LINES[language]])
    s.voice, s.models = voice, models
    log = Quiet()
    out = ctx.generator.run([ctx.generator.job(s, b, {}) for b in s.blocks], log, CancelToken())
    assert out.made == 2, (out, log.problems)
    if voice.engine in ("edge", "piper"):  # they tell how far they are while still speaking
        assert all(h == sorted(h) and len(h) >= 2 and h[-1] == pytest.approx(0.9) for h in log.heard.values()), log.heard
    track = ctx.build_track(s, log.takes)
    assert measure(track.pcm)[0] == pytest.approx(-16, abs=1) and track.duration > 3
    return track


@pytest.mark.parametrize(
    ("language", "voice"),
    [("bn", "bn-BD-PradeepNeural"), ("bn", "en-US-BrianMultilingualNeural"), ("en", "en-US-ChristopherNeural")],
)
def test_edge(ctx, language, voice):
    t = speak(ctx, language, VoiceRef("edge", voice))
    assert all(s.kind == "word" and len(s.words) == len(s.text.split()) for s in t.segments)


def test_edge_catalog(ctx):
    assert ctx.book.refresh("edge") > 40 and ctx.book.get(VoiceRef("edge", "bn-BD-PradeepNeural"))


@pytest.mark.parametrize(("language", "voice"), [("bn", "bn_BD-google-medium#9"), ("en", "en_GB-cori-high#0")])
def test_piper_without_network(ctx, language, voice):
    if not ctx.book.get(VoiceRef("piper", voice)):
        pytest.skip("set FAB_LIVE_MODELS to a folder with the downloaded models")
    ctx.set_mode("offline")
    t = speak(ctx, language, VoiceRef("piper", voice))
    assert t.segments[0].kind == "sentence" and t.segments[0].words[0].end > 1


@pytest.mark.parametrize("engine", ["elevenlabs", "azure", "gemini"])
def test_keyed_engines(ctx, engine):
    if not ctx.engines[engine].has_key():
        pytest.skip("no key saved")
    ctx.book.refresh(engine)
    speak(ctx, "bn", ctx.book.all("bn")[-1].ref)
