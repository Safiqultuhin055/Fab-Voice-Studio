import json
import logging
import random
import threading
import time

import httpx
import numpy as np
import pytest

from fab_voice_studio import logs, paths
from fab_voice_studio.audio import process
from fab_voice_studio.audio.ffmpeg import RATE, measure
from fab_voice_studio.context import Context
from fab_voice_studio.domain.documents import BUILT_IN_PRESETS, INNER_PAUSES, NATURAL, Block, Preset, Segment, new_id
from fab_voice_studio.domain.models import CancelToken, EngineRejected, EngineUnavailable, StudioError, Timing, TryAgain, VoiceRef
from fab_voice_studio.engines.base import NetworkGate
from fab_voice_studio.services.offline_models import OfflineModels
from fab_voice_studio.services.voices import FORM, VoiceBook
from fab_voice_studio.settings import SettingsStore
from fab_voice_studio.storage.database import now
from fab_voice_studio.storage.repositories import Render
from fab_voice_studio.text.normalizer import tokenize, written
from fakes import FakeEngine, engines
from sound import tone


class Log:
    def __init__(self):
        self.events, self.takes = [], {}
        self.heard = {}

    def started(self, b):
        self.events.append(("start", b))

    def finished(self, b, t):
        self.takes[b] = t

    def failed(self, b, m):
        self.events.append(("fail", b, m))

    def progress(self, b, part):
        self.heard.setdefault(b, []).append(part)

    def retrying(self, b, attempt, most):
        self.events.append(("again", b, attempt, most))


@pytest.fixture
def ctx(home):
    c = Context(lambda p: p.unlink(), engines())
    c.generator.waits = (0.01, 0.01, 0.01)
    yield c
    c.close()


def script(ctx, *texts, language="bn"):
    s = ctx.new_script(language, "পরীক্ষা", [Block(new_id(), t, pause_ms=500) for t in texts])
    return s


def run(ctx, s, cancel=None, fresh=False, blocks=None):
    log = Log()
    return ctx.generator.run([ctx.generator.job(s, b, {}) for b in blocks or s.blocks], log, cancel or CancelToken(), fresh), log


def test_generate_join_and_level(ctx):
    s = script(ctx, "এক দুই তিন।", "চার পাঁচ।")
    out, log = run(ctx, s)
    assert out.made == 2 and not out.failed
    track = ctx.build_track(s, log.takes)
    assert measure(track.pcm)[0] == pytest.approx(-16, abs=1)
    a, b = track.segments
    assert (
        b.start - a.end == pytest.approx(0.5, abs=0.01)
        and b.words[0].start >= b.start
        and track.duration == pytest.approx(b.end, abs=0.01)
    )


def test_progress_covers_every_piece_of_a_split_paragraph(home):
    c = Context(lambda p: None, engines(max_chars=30, delay=0.05))
    s = script(c, "এক দুই তিন চার পাঁচ। ছয় সাত আট নয় দশ। আম জাম কলা লিচু পেয়ারা।")
    out, log = run(c, s)
    heard = log.heard[s.blocks[0].id]
    assert out.made == 1 and len(c.engines["edge"].calls) == 3
    assert heard == sorted(heard) and 0 <= heard[0] < 0.1 and heard[-1] == pytest.approx(0.9)
    c.close()


def test_cache_is_reused_and_new_take_skips_it(ctx):
    s, e = script(ctx, "এক দুই।"), ctx.engines["edge"]
    run(ctx, s)
    _, log = run(ctx, s)
    assert len(e.calls) == 1 and log.takes
    run(ctx, s, fresh=True)
    assert len(e.calls) == 2
    s.values["speed"] = 1.2
    run(ctx, s)
    assert len(e.calls) == 3 and len(ctx.takes.of([s.blocks[0].id])[s.blocks[0].id]) == 4


def test_key_changes_with_voice_settings_and_reading_but_not_loudness(ctx):
    s = script(ctx, "AI ৫০")
    b, g = s.blocks[0], ctx.generator
    base = g.job(s, b, {}).key
    s.loudness = "youtube"
    assert g.job(s, b, {}).key == base
    assert g.job(s, b, {"AI": "এআই"}).key != base
    b.voice = VoiceRef("edge", "bn-BD-NabanitaNeural")
    assert g.job(s, b, {}).key != base


def test_passing_faults_are_retried(ctx):
    s = script(ctx, "এক।")
    ctx.engines["edge"].error = lambda r, n: TryAgain("busy") if n < 4 else None
    assert run(ctx, s)[0].made == 1 and len(ctx.engines["edge"].calls) == 4


def test_refusals_are_not_retried(ctx):
    s = script(ctx, "এক।", "দুই।")
    ctx.engines["edge"].error = lambda r, n: EngineRejected("no credits") if "এক" in r.spoken else None
    out, _ = run(ctx, s)
    assert out.made == 1 and out.failed == {s.blocks[0].id: "no credits"} and len(ctx.engines["edge"].calls) == 2


def test_engine_going_down_halfway_keeps_finished_and_waits(ctx):
    ctx.engines["edge"] = ctx.generator.engines["edge"] = ctx.policy.engines["edge"] = e = FakeEngine(parallel=1)
    s = script(ctx, "এক।", "দুই।", "তিন।", "চার।")
    e.error = lambda r, n: None if n == 1 else EngineUnavailable("Edge TTS can’t be reached.")
    out, log = run(ctx, s)
    assert (
        out.made == 1
        and list(log.takes) == [s.blocks[0].id]
        and len(out.waiting) == 3
        and out.unreachable[0] == "edge"
        and len(e.calls) == 2
    )
    ref = s.voice
    assert "reached" in ctx.policy.reason(ref, "bn")
    offer = ctx.policy.suggest(ref, "bn")
    assert offer.name == "Offline speaker 9"  # 127 Hz, closest to Pradeep; not the 256 Hz one
    e.error = None
    run(ctx, s, blocks=s.blocks[1:])
    assert not ctx.policy.down


def test_stop_is_quick_and_leaves_no_scraps(ctx):
    ctx.engines["edge"].delay = 5
    s, cancel = script(ctx, *(f"অনুচ্ছেদ {i}।" for i in range(8))), CancelToken()
    threading.Timer(0.2, cancel.cancel).start()
    t = time.monotonic()
    out, _ = run(ctx, s, cancel)
    assert (
        time.monotonic() - t < 1
        and out.stopped
        and out.made == 0
        and not list(ctx.cache_dir.iterdir())
        and not list(ctx.takes_dir.iterdir())
    )


def test_parallel_limits(ctx):
    for key, most in (("edge", 3), ("piper", 1)):
        e = ctx.engines[key]
        e.delay = 0.05
        s = script(ctx, *(f"অনুচ্ছেদ {i}।" for i in range(7)))
        s.voice = e.voices()[0].ref
        run(ctx, s)
        assert e.most == most


def test_long_text_is_split_at_sentence_ends(ctx):
    ctx.engines["edge"] = ctx.generator.engines["edge"] = e = FakeEngine(max_chars=40)
    s = script(ctx, "এই হলো প্রথম বাক্য এখানে। এই হলো দ্বিতীয় বাক্য এখানে। শেষ।")
    out, log = run(ctx, s)
    take = log.takes[s.blocks[0].id]
    assert out.made == 1 and len(e.calls) == 2 and all(len(c.spoken) <= 40 and c.spoken.endswith("।") for c in e.calls)
    assert len(take.timings) == len(s.blocks[0].text.split()) and all(
        a.start <= b.start for a, b in zip(take.timings, take.timings[1:], strict=False)
    )


def test_hybrid_rules(ctx):
    edge, piper = VoiceRef("edge", "bn-BD-PradeepNeural"), VoiceRef("piper", "bn_BD-google-medium#9")
    assert ctx.policy.reason(edge, "bn") == ctx.policy.reason(piper, "bn") == ""
    ctx.set_mode("offline")
    assert "offline only" in ctx.policy.reason(edge, "bn") and not ctx.policy.reason(piper, "bn")
    ctx.set_mode("online")
    assert "online only" in ctx.policy.reason(piper, "bn") and ctx.policy.suggest(piper, "bn").name == "Pradeep"
    assert "installed" in Context.__init__.__globals__["Policy"](ctx.engines, ctx.book).reason(VoiceRef("piper", "gone#1"), "bn")


def test_offline_mode_opens_no_socket(home, monkeypatch):
    import socket

    def refuse(*a, **k):
        raise AssertionError("network used in Offline mode")

    c = Context(lambda p: None)
    c.set_mode("offline")
    c.secrets.get = lambda engine: "k" * 32
    c.settings.azure_region = "eastus"
    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, name, refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    for key in ("edge", "elevenlabs", "azure", "gemini"):
        assert c.engines[key].status().state == "blocked"
        with pytest.raises(EngineUnavailable):
            c.book.refresh(key)
    with pytest.raises(EngineUnavailable):
        c.offline_models.download("en_GB-cori-high", lambda a, b: None, CancelToken())
    c.close()


def test_scripts_survive_reopening(ctx):
    s = script(ctx, "এক।", "দুই।")
    s.blocks[1].voice, s.blocks[1].pinned, s.models["elevenlabs"], s.preset = VoiceRef("piper", "x#1"), True, "eleven_v4", "News"
    ctx.scripts.save(s)
    assert ctx.scripts.load(s.id) == s
    s.blocks.reverse()
    ctx.scripts.save(s)
    assert [b.text for b in ctx.scripts.load(s.id).blocks] == ["দুই।", "এক।"]


def test_library_search_delete_and_missing_file(ctx, tmp_path):
    s = script(ctx, "সুন্দরবনের বাঘ দেখা যায়।")
    _, log = run(ctx, s)
    r = ctx.library.add(ctx.build_track(s, log.takes), s, "News")
    find = ctx.library.renders.search
    assert (
        [x.id for x in find("সুন্দর")] == [r.id] == [x.id for x in find("বাঘ দেখা", "bn")]
        and not find("সিংহ")
        and not find("", "en")
        and not find("???")
    )
    assert ctx.library.track(find("")[0]).segments == r.segments
    ctx.library.renders.rename(r.id, "নতুন নাম")
    assert find("নতুন")[0].title == "নতুন নাম"
    ctx.library.delete(r.id)
    assert not find("")
    ctx.library.restore(r.id)
    ctx.library.delete(r.id) if not find("") else None
    r.path.unlink()
    with pytest.raises(StudioError, match="not found"):
        ctx.library.track(find("")[0])
    ctx.library.delete(r.id)
    ctx.library.empty()
    assert ctx.library.renders.get(r.id) is None


def test_thousand_items_search_under_200_ms(ctx):
    words, rnd = ["নদী", "বন", "পাখি", "মাঝি", "ভোর", "কুয়াশা", "শহর", "গ্রাম", "বাজার", "নৌকা"], random.Random(1)
    with ctx.db.write():
        pass
    for i in range(1000):
        text = " ".join(rnd.choices(words, k=60))
        seg = [Segment("b", text, "Pradeep", "edge", "word", 0, 9, [Timing(0, 1)] * 60)]
        ctx.library.renders.add(
            Render(
                new_id(),
                f"পর্ব {i}",
                "bn",
                "Pradeep",
                "edge",
                "",
                "News",
                9.0,
                paths.home() / f"{i}.wav",
                now(),
                [{"text": text}],
                seg,
            )
        )
    t = time.perf_counter()
    found = ctx.library.renders.search("কুয়াশা নৌ", "bn")
    spent = time.perf_counter() - t
    assert len(found) == 100 and spent < 0.2, spent


def test_pause_limit_changes_the_track_and_not_the_take(ctx):
    s = script(ctx, "এক দুই তিন।", "চার পাঁচ ছয়।")
    _, log = run(ctx, s)
    take = log.takes[s.blocks[0].id]
    pcm = np.concatenate([tone(0.6), np.zeros(RATE, "float32"), tone(0.6)])
    process.write_wav(take.path, pcm)
    take.timings = [Timing(0, 0.3), Timing(0.3, 0.6), Timing(1.6, 2.2)]
    key = ctx.generator.job(s, s.blocks[0], {}).key
    s.values["gap_ms"] = 0
    long = ctx.build_track(s, log.takes)
    s.values["gap_ms"] = 400
    short = ctx.build_track(s, log.takes)
    assert long.duration - short.duration == pytest.approx(0.6, abs=0.03)
    assert short.segments[0].words[2].start == pytest.approx(1.0, abs=0.03) and take.timings[2].start == 1.6
    assert short.segments[1].start == pytest.approx(long.segments[1].start - 0.6, abs=0.03)
    assert ctx.generator.job(s, s.blocks[0], {}).key == key
    s.values["gap_ms"] = NATURAL
    person = ctx.build_track(s, log.takes)
    assert short.duration > person.duration > long.duration - 1.0 and ctx.generator.job(s, s.blocks[0], {}).key == key


@pytest.mark.parametrize("text", ["ড. রহমান ৫,০০০ টাকা দিলেন – সত্যি? [laugh] হ্যাঁ।", "  a  b\n c ", "", "“AI” ২০২৬ সালে…"])
def test_written_words_match_tokens(text):
    for lang in ("bn", "en"):
        assert written(text) == [text[t.start : t.end] for t in tokenize(text, lang, {"AI": "এআই", "c d": "x"})]


def test_a_voice_list_saved_by_an_older_version_does_not_hide_new_voices(ctx):
    brian = VoiceRef("edge", "en-US-BrianMultilingualNeural")
    saved = paths.folder("catalog") / "edge.json"
    old = {"checked": "2026-12-24T08:51:58+00:00", "voices": []}
    saved.write_text(json.dumps(old), "utf8")
    book = VoiceBook(ctx.engines, saved.parent, paths.folder("previews"), ctx.shelf)
    assert "Speaks Bangla" in book.get(brian, "bn").tags and book.get(brian, "en") and book.facts(brian).hz
    saved.write_text(json.dumps(old | {"form": FORM}), "utf8")
    assert VoiceBook(ctx.engines, saved.parent, paths.folder("previews"), ctx.shelf).get(brian) is None


def test_every_preset_voice_exists_and_values_are_in_range():
    offline = json.loads((paths.assets() / "offline_models.json").read_text("utf8"))["models"]
    online = {(v["id"], v["language"]) for v in json.loads((paths.assets() / "edge_catalog.json").read_text("utf8"))["voices"]}
    for p in BUILT_IN_PRESETS:
        assert p.values.get("gap_ms", 0) in INNER_PAUSES and 0.5 <= p.values["speed"] <= 1.5 and -40 <= p.values["pitch_hz"] <= 40
        for lang, refs in p.voices.items():
            for r in refs:
                model, _, speaker = r.id.partition("#")
                if r.engine == "edge":
                    assert (r.id, lang) in online
                else:
                    assert offline[model]["language"] == lang and {"id": int(speaker)} in offline[model]["speakers"]


def test_new_scripts_start_with_the_chosen_voice(ctx):
    bangla, english = ctx.new_script("bn"), ctx.new_script("en")
    assert bangla.voice == VoiceRef("edge", "en-US-BrianMultilingualNeural") and bangla.preset == "Bangla conversation"
    assert bangla.values["speed"] == 0.95 and bangla.values["gap_ms"] == NATURAL and bangla.blocks[0].pause_ms == 500
    assert english.voice == VoiceRef("edge", "en-US-ChristopherNeural") and english.preset == "Documentary"
    for s in (bangla, english):
        assert ctx.policy.reason(s.voice, s.language) == "" and s.preset in [p.name for p in ctx.presets(s.language)]


def test_presets_lexicon_favourites(ctx):
    ctx.shelf.save_preset(Preset("a", "Mine", {"speed": 1.1}))
    ctx.shelf.save_preset(Preset("b", "Mine", {"speed": 1.3}))
    assert [p.values for p in ctx.presets() if p.name == "Mine"] == [{"speed": 1.3}]
    ctx.shelf.set_lexicon([("bn", "AI", "এআই"), ("bn", "", "x"), ("en", "BRTC", "B R T C")])
    ctx.reload_lexicon()
    assert ctx.lexicons == {"bn": {"AI": "এআই"}, "en": {"BRTC": "B R T C"}}
    v = VoiceRef("edge", "x")
    ctx.shelf.set_favourite(v, True)
    ctx.shelf.set_favourite(v, True)
    assert ctx.shelf.favourites() == {v}


def test_catalog_falls_back_to_the_cached_list(ctx):
    n = len(ctx.book.all())
    ctx.engines["edge"].voices = lambda: (_ for _ in ()).throw(EngineUnavailable("x"))
    with pytest.raises(EngineUnavailable):
        ctx.book.refresh("edge")
    assert len(ctx.book.all()) == n > 40


def test_preview_is_cached_and_measured(ctx):
    v = ctx.engines["edge"].voices()[1]
    first = ctx.book.preview(v, CancelToken())
    assert ctx.book.preview(v, CancelToken()) == first and len(ctx.engines["edge"].calls) == 1 and ctx.book.facts(v.ref).hz


def test_settings_survive_damage(home):
    store = SettingsStore(paths.home() / "s.json")
    store.now.mode, store.now.volume = "offline", 0.4
    store.save()
    assert SettingsStore(paths.home() / "s.json").now.mode == "offline"
    (paths.home() / "s.json").write_text('{"mode": 5, "volume": 0.2, "strange": 1}')
    again = SettingsStore(paths.home() / "s.json").now
    assert again.mode == "hybrid" and again.volume == 0.2
    (paths.home() / "s.json").write_text("{broken")
    assert SettingsStore(paths.home() / "s.json").now.volume == 0.9


def test_logs_hide_keys(tmp_path):
    root = logging.getLogger()
    before = list(root.handlers)
    path = logs.start(tmp_path)
    key = "sk_0123456789abcdef0123"
    logging.error("headers {'xi-api-key': '%s', 'accept': 'x'}", key)
    logging.error("Ocp-Apim-Subscription-Key: abcdef0123456789abcdef")
    try:
        raise ValueError(f"xi-api-key={key}")
    except ValueError:
        logging.exception("fault")
    for h in [h for h in root.handlers if h not in before]:
        h.close()
        root.removeHandler(h)
    text = path.read_text("utf8")
    assert key not in text and "abcdef0123456789" not in text and text.count("[removed]") >= 3


def test_model_download_checks_everything(home, tmp_path):
    import hashlib

    good = b"model" * 1000

    def answer(request):
        return httpx.Response(200, content=good) if "good" in str(request.url) else httpx.Response(200, content=b"evil" * 1250)

    m = OfflineModels(tmp_path, NetworkGate(), httpx.MockTransport(answer))
    f = {"name": "a.onnx", "size": len(good), "sha256": hashlib.sha256(good).hexdigest()}
    m.catalog = {
        "ok": {"files": [{**f, "url": "https://x/good"}]},
        "bad": {"files": [{**f, "name": "b.onnx", "url": "https://x/evil"}]},
        "http": {"files": [{**f, "url": "http://x/good"}]},
    }
    seen = []
    m.download("ok", lambda a, b: seen.append((a, b)), CancelToken())
    assert m.installed("ok") and seen[-1] == (len(good), len(good))
    for name in ("bad", "http"):
        with pytest.raises(StudioError):
            m.download(name, lambda a, b: None, CancelToken())
    assert not m.installed("bad") and not list(tmp_path.glob("*.part"))
    m.remove("ok")
    assert not m.installed("ok")


def test_data_files_are_sound():
    from fab_voice_studio.services.offline_models import catalog

    for m in catalog().values():
        assert all(
            f["url"].startswith("https://huggingface.co/rhasspy/piper-voices/resolve/97f2183") and len(f["sha256"]) == 64
            for f in m["files"]
        )
        assert "NC" not in m["licence_note"] and m["commercial_use"] in ("yes", "credit")
    assert json.loads((paths.assets() / "elevenlabs_models.json").read_text("utf8"))["models"]["eleven_multilingual_v2"][
        "languages"
    ] == ["en"]
