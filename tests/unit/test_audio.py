from itertools import pairwise

import numpy as np
import pytest

from fab_voice_studio.audio import ffmpeg, process, subtitles, voiceprint
from fab_voice_studio.audio.ffmpeg import RATE
from fab_voice_studio.domain.documents import Segment
from fab_voice_studio.domain.models import BadAudio, Timing
from fab_voice_studio.services.export import export, free_path, safe_name
from fab_voice_studio.text.normalizer import tokenize
from sound import tone


def test_trim_moves_timings():
    pcm = np.concatenate([np.zeros(RATE // 2, "float32"), tone(1), np.zeros(RATE, "float32")])
    cut, times = process.trim(pcm, [Timing(0.5, 1.0), Timing(1.0, 1.5)])
    assert 1.1 < len(cut) / RATE < 1.25
    assert times[0].start == pytest.approx(0.06, abs=0.02) and times[1].end == pytest.approx(1.06, abs=0.02)


def test_tighten_shortens_long_silences_and_keeps_words_in_place():
    quiet = lambda s: np.zeros(int(s * RATE), "float32")  # noqa: E731
    pcm = np.concatenate([tone(1), quiet(1.0), tone(1, 200), quiet(0.2), tone(1, 170), quiet(0.7), tone(1)])
    words = [Timing(0, 1), Timing(2, 3), Timing(3.2, 4.2), Timing(4.9, 5.9)]
    out, times = process.tighten(pcm, words, 0.4)
    assert len(out) / RATE == pytest.approx(5.9 - 0.6 - 0.3, abs=0.03)
    assert [t.start for t in times] == pytest.approx([0, 1.4, 2.6, 4.0], abs=0.03)
    assert [t.end - t.start for t in times] == pytest.approx([1, 1, 1, 1], abs=0.03)
    for t in times:  # the sound is where the times say, and it is the same sound
        a = round(t.start * RATE)
        assert np.abs(out[a : a + RATE]).max() > 0.2
    assert np.abs(out[round(1.05 * RATE) : round(1.35 * RATE)]).max() < 0.01
    same, kept = process.tighten(pcm, words, 1.5)
    assert same is pcm and kept is words


def spoken(words, gaps, each=0.5):
    """One tone per word and the given silence after each, with exact times."""
    parts, times, at = [], [], 0.0
    for _w, g in zip(words, [*gaps, 0], strict=True):
        parts += [tone(each), np.zeros(round(g * RATE), "float32")]
        times.append(Timing(at, at + each))
        at += each + g
    return np.concatenate(parts), times


def silences(times):
    return [round(b.start - a.end, 2) for a, b in pairwise(times)]


def test_natural_pauses_follow_the_marks():
    words = [
        "শুনুন,",
        "কী",
        "হয়েছে",
        "জানেন?",
        "সব",
        "দোকান",
        "বন্ধ।",
        "আমি",
        "তো",
        "সকালে",
        "উঠে",
        "বাজারে",
        "গিয়ে",
        "অবাক",
        "হলাম।",
        "তাই",
        "“ফিরলাম।”",
        "পরে",
    ]
    marked = [w[-1] in ",?।”" for w in words[:-1]]
    pcm, times = spoken(words, [1.0 if m else 0.05 for m in marked])
    out, new = process.tighten(pcm, times, process.natural(words, times))
    rests = [s for s, m in zip(silences(new), marked, strict=True) if m]
    comma, asked, short, long, quoted = rests
    assert comma < 0.25 < short < long < 0.62 and asked > short and 0.25 < quoted < 0.5, rests
    assert len(set(rests)) == 5 and all(s <= 0.06 for s, m in zip(silences(new), marked, strict=True) if not m)
    assert len(out) / RATE == pytest.approx(new[-1].end, abs=0.03)
    again = process.tighten(pcm, times, process.natural(words, times))[1]
    slow = process.tighten(pcm, times, process.natural(words, times, 0.8))[1]
    assert again == new and slow[-1].end > new[-1].end


def test_natural_pauses_never_add_silence_and_cope_without_word_times():
    words = ["ঠিক", "আছে।", "চলুন", "যাই।"]
    pcm, times = spoken(words, [0.02, 0.1, 0.02])
    assert process.tighten(pcm, times, process.natural(words, times))[0] is pcm
    pcm, times = spoken(words, [0.02, 1.0, 0.02])
    assert len(process.tighten(pcm, [], process.natural(words, []))[0]) / RATE == pytest.approx(2.0 + 0.6 + 0.04, abs=0.03)
    # one time for a whole sentence, with a pause at a comma inside it
    whole = [Timing(0, 1.8), Timing(0, 1.8), Timing(2.8, 3.3), Timing(2.8, 3.3)]
    pcm, _ = spoken(words, [0.8, 1.0, 0.0])
    _, new = process.tighten(pcm, whole, process.natural(words, whole))
    assert new[0].end == pytest.approx(1.25, abs=0.03) and 0.25 < new[2].start - new[1].end < 0.45


@pytest.mark.parametrize("pcm", [np.zeros(RATE, "float32"), np.zeros(0, "float32"), np.full(200, 0.5, "float32")])
def test_silence_and_scraps_are_refused(pcm):
    with pytest.raises(BadAudio):
        process.trim(pcm, [])


@pytest.mark.parametrize("target", [-14.0, -16.0, -23.0])
@pytest.mark.parametrize("volume", [0.05, 0.9])
def test_levelling_hits_target_and_peak_limit(target, volume):
    pcm = tone(2.5, volume=volume)
    pcm[RATE : RATE + 300] *= 0.95 / float(np.abs(pcm[RATE : RATE + 300]).max())  # one sharp peak
    out = process.level(pcm, ffmpeg.measure(pcm)[0], target)
    loud, peak = ffmpeg.measure(out)
    assert loud == pytest.approx(target, abs=1.0) and peak <= -1.0 and len(out) == len(pcm)


def test_pitch_and_print():
    f = voiceprint.facts(tone(2, hz=210))
    assert f.hz == pytest.approx(210, abs=6) and len(f.print) == 9 and max(f.print) == 99
    assert len(voiceprint.peaks(tone(0.01), 900)) == 900


def segment(text, kind="word", language="bn", step=0.4, start=0.0):
    words = [Timing(start + i * step, start + (i + 0.9) * step) for i in range(len(tokenize(text, language)))]
    return Segment("b", text, "Pradeep", "edge", kind, start, words[-1].end, words)


def test_captions_split_evenly_without_leftovers():
    found = subtitles.cues(
        [segment("প্রায় ১০,০০০ বর্গকিলোমিটার জুড়ে ছড়িয়ে থাকা এই বন পৃথিবীর সবচেয়ে বড় ম্যানগ্রোভ অরণ্য। এর প্রায় ৬০% বাংলাদেশে।")], "bn"
    )
    assert len(found) >= 3 and all(len(c.text.split()) > 1 for c in found) and found[-1].text == "এর প্রায় ৬০% বাংলাদেশে।"
    assert all(a.end <= b.start + 1e-6 for a, b in pairwise(found))
    assert subtitles.srt(found).startswith("1\n00:00:00,000 --> ") and subtitles.vtt(found).startswith(
        "WEBVTT\n\n00:00:00.000 --> "
    )


def test_captions_never_invent_timing():
    long = "এই বাক্যটি অনেক বড় হলেও এক সঙ্গে থাকবে কারণ শব্দের সময় জানা নেই আমাদের কাছে মোটেও এখন।"
    assert len(subtitles.cues([segment(long, "sentence")], "bn")) == 1
    s = segment("এক। দুই।", "none")
    s.words = []
    assert [c.text for c in subtitles.cues([s], "bn")] == ["এক। দুই।"]


def test_tags_do_not_appear_in_captions():
    assert [c.text for c in subtitles.cues([segment("[sighs] Fine then.", language="en")], "en")] == ["Fine then."]


@pytest.mark.parametrize(
    ("title", "want"),
    [
        ("সুন্দরবন: পর্ব ১?", "সুন্দরবন পর্ব ১"),
        ("CON", "_CON"),
        ("com1.txt", "_com1.txt"),
        (" a.. ", "a"),
        ('<>:"/\\|?*', "audio"),
        ("x" * 200, "x" * 80),
    ],
)
def test_safe_names(title, want):
    assert safe_name(title) == want


def test_export_checks_and_never_overwrites(tmp_path):
    a, b = tone(1.2), tone(0.8, 200)
    pcm = np.concatenate([a, np.zeros(RATE // 2, "float32"), b])
    s1, s2 = segment("এক দুই।"), segment("তিন চার।", start=1.7)
    s1.end, s2.end = 1.2, 2.5
    track = process.Track("পরীক্ষা", "bn", pcm, [s1, s2])
    first, second = export(track, tmp_path, "mp3", kbps=128)[0], export(track, tmp_path, "mp3", kbps=320)[0]
    assert (first.name, second.name) == ("পরীক্ষা.mp3", "পরীক্ষা (2).mp3") and ffmpeg.probe(second).kbps == 320
    wav = export(track, tmp_path, "wav", wav_rate=44100)[0]
    assert ffmpeg.probe(wav).rate == 44100 and ffmpeg.probe(wav).duration == pytest.approx(2.5, abs=0.02)
    parts = export(track, tmp_path, "srt", per_paragraph=True)
    assert [p.name for p in parts] == ["পরীক্ষা 01.srt", "পরীক্ষা 02.srt"] and "00:00:00,000" in parts[1].read_text("utf8")
    assert not list(tmp_path.glob("*.part")) and free_path(tmp_path, "new", "wav").name == "new.wav"


def test_early_word_times_are_lined_up_with_the_sound():
    """Four words in two groups with a pause between, reported 110 ms early."""
    quiet = np.zeros(int(0.4 * ffmpeg.RATE), "float32")
    pcm = np.concatenate([tone(1.0), quiet, tone(1.0)])
    true = [(0.0, 0.5), (0.5, 1.0), (1.4, 1.9), (1.9, 2.4)]
    found = process.settle(pcm, [Timing(a - 0.11, b - 0.11) for a, b in true])
    assert all(abs(f.start - a) < 0.03 and abs(f.end - b) < 0.03 for f, (a, b) in zip(found, true, strict=True))


def test_a_sentence_time_moves_as_one():
    pcm = np.concatenate([tone(1.0), np.zeros(int(0.5 * ffmpeg.RATE), "float32"), tone(1.0)])
    first, second = Timing(0.0, 1.2), Timing(1.25, 2.5)
    found = process.settle(pcm, [first, first, second, second, second])
    assert found[0] == found[1] and found[2] == found[3] == found[4]
    assert abs(found[0].end - 1.0) < 0.03 and abs(found[2].start - 1.5) < 0.03


def test_correct_times_stay_put():
    pcm = np.concatenate([tone(1.0), np.zeros(int(0.4 * ffmpeg.RATE), "float32"), tone(1.0)])
    true = [Timing(0.0, 0.3), Timing(0.3, 1.0), Timing(1.4, 2.0), Timing(2.0, 2.4)]
    found = process.settle(pcm, true)
    assert all(abs(f.start - t.start) < 0.02 and abs(f.end - t.end) < 0.02 for f, t in zip(found, true, strict=True))
