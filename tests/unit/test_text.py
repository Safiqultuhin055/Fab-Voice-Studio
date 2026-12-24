import time
import unicodedata
from itertools import pairwise

import pytest

from fab_voice_studio.domain.models import StudioError, Timing
from fab_voice_studio.text import lexicon
from fab_voice_studio.text.align import align
from fab_voice_studio.text.graphemes import width
from fab_voice_studio.text.normalizer import number, spoken, tokenize
from fab_voice_studio.text.sentences import paragraphs, sentences
from fab_voice_studio.text.spoken import suggest

CASES = [
    ("১৯৭১ সালে", "উনিশশো একাত্তর সালে"), ("১৯৭১ জন", "এক হাজার নয়শো একাত্তর জন"), ("২০২৬ সালের", "দুই হাজার ছাব্বিশ সালের"), ("১০,০০০ বর্গকিলোমিটার", "দশ হাজার বর্গকিলোমিটার"),
    ("১,২৫,০০০", "এক লাখ পঁচিশ হাজার"), ("২,৫০,০০,০০০ টাকা", "দুই কোটি পঞ্চাশ লাখ টাকা"), ("৳৫০০", "পাঁচশো টাকা"), ("৳১,২৫০.৫০", "এক হাজার দুইশো পঞ্চাশ দশমিক পাঁচ শূন্য টাকা"),
    ("৬০%।", "ষাট শতাংশ।"), ("৩.৫", "তিন দশমিক পাঁচ"), ("১৬/১২/১৯৭১", "ষোলো ডিসেম্বর উনিশশো একাত্তর"), ("১০:৩০", "দশটা ত্রিশ মিনিট"), ("২১শে", "একুশে"), ("১ম", "প্রথম"), ("২য়", "দ্বিতীয়"),
    ("৫টি", "পাঁচটি"), ("০১৭১২৩৪৫৬৭৮", "শূন্য এক সাত এক দুই তিন চার পাঁচ ছয় সাত আট"), ("ডা. রহমান", "ডাক্তার রহমান"), ("99", "নিরানব্বই"), ("৩২/১৩/২০২৬", "৩২/১৩/২০২৬"), ("“১৯৭১” সালে", "“উনিশশো একাত্তর” সালে"),
]  # fmt: skip


def n(s):
    return unicodedata.normalize("NFC", s)


@pytest.mark.parametrize(("written", "want"), CASES)
def test_reading_rules(written, want):
    assert spoken(written) == n(want)
    assert spoken(unicodedata.normalize("NFD", written)) == n(want)  # either encoding of য়, ড়, ঢ়


def test_number_words_are_all_different():
    assert len({number(i) for i in range(100)}) == 100


def test_english_is_left_to_the_engine():
    assert spoken("In 1997, 60% of 10,000", "en") == "In 1997, 60% of 10,000"


def test_offsets_point_into_the_original_text():
    text = "  দাম ৳৫০০,\n[whispers] ঠিক আছে।"
    for t in tokenize(text, "bn"):
        assert n(text[t.start : t.end]) == t.written


def test_user_words_win_and_phrases_keep_one_token_per_word():
    out = tokenize("AI, রয়েল বেঙ্গল টাইগার ৫০০", "bn", {"AI": "এআই", "রয়েল বেঙ্গল": "রয়াল বেঙ্গল", "৫০০": "পাঁচ শত"})
    assert [t.spoken for t in out] == [n(x) for x in ("এআই,", "রয়াল বেঙ্গল", "", "টাইগার", "পাঁচ শত")]


def test_delivery_tags_only_reach_engines_that_know_them():
    assert spoken("[laughs harder] হ্যাঁ") == n("হ্যাঁ")
    assert tokenize("[laughs harder] হ্যাঁ", "bn", delivery_tags=True)[0].spoken == "[laughs harder]"
    assert spoken("[১] সূত্র") == n("[এক] সূত্র")  # a footnote is not a tag


@pytest.mark.parametrize(("word", "count"), [("স্ক্রিপ্ট", 2), ("ক্ষুদ্র", 2), ("বাংলাদেশ", 4), ("কুয়াশার", 4), ("Sunday", 6), ("রহমান্", 4)])
def test_letters_as_a_reader_counts_them(word, count):
    assert width(word) == count


def test_sentences_ignore_short_forms():
    assert len(sentences(tokenize("ডা. রহমান এলেন। তিনি বসলেন।", "bn"))) == 2
    assert len(sentences(tokenize("Dr. Rahman paid 3.5 dollars. He left.", "en"))) == 2
    assert paragraphs("ক\n\nখ\r\n \r\nগ\nঘ\n\n\n") == ["ক", "খ", "গ\nঘ"]


def test_align_one_event_over_several_words():
    got = align(
        tokenize("In 1997, UNESCO named it", "en"), [("In 1997", 0, 1), ("UNESCO", 1, 2), ("named", 2, 2.5), ("it", 2.5, 3)]
    )
    assert got[0].start == 0 and 0.2 < got[0].end < 0.5 and got[1] == Timing(got[0].end, 1) and got[4] == Timing(2.5, 3)


def test_align_one_word_over_several_events():
    got = align(
        tokenize("৬০% মানুষ — ভালো", "bn"), [(n("ষাট"), 0, 0.5), (n("শতাংশ"), 0.5, 1), (n("মানুষ"), 1.1, 1.5), (n("ভালো"), 2, 2.4)]
    )
    assert got == [Timing(0, 1), Timing(1.1, 1.5), Timing(1.5, 1.5), Timing(2, 2.4)]


def test_align_refuses_text_that_does_not_match():
    assert align(tokenize("completely different words", "en"), [("zzz", 0, 1), ("qqq", 1, 2)]) is None
    assert align(tokenize("hello", "en"), []) is None


def test_lexicon_round_trip_and_bad_rows():
    rows = [("bn", "BRTC", n("বিআরটিসি")), ("en", "a,b", 'say "x"')]
    assert lexicon.from_csv("\ufeff" + lexicon.to_csv(rows)) == rows
    with pytest.raises(StudioError, match="Row 1"):
        lexicon.from_csv("fr,a,b")


def changed(text):
    """The text with every suggestion used."""
    for s in reversed(suggest(text)):
        if s.new is not None:
            assert text[s.start : s.end] == s.old
            text = text[: s.start] + s.new + text[s.end :]
    return text


@pytest.mark.parametrize(
    ("written_text", "said"),
    [
        ("জলের মাছকে ডাঙায় তুলিলে যেরকম হয়, পোস্টমাস্টারেরও সেই দশা হইয়াছে।", "জলের মাছকে ডাঙায় তুললে যেরকম হয়, পোস্টমাস্টারেরও সেই দশা হয়েছে।"),
        ("তাহারা ভদ্রলোকের সহিত মিশিবার উপযুক্ত নহে।", "তারা ভদ্রলোকের সঙ্গে মেশার উপযুক্ত নয়।"),
        ("কাজ আরম্ভ করিয়াই সে চলিয়া গেল।", "কাজ শুরু করেই সে চলে গেল।"),
        ("কাল হইতে স্কুল খুলিবে, সে ডাক্তার হইতে চায়।", "কাল থেকে স্কুল খুলবে, সে ডাক্তার হতে চায়।"),
        ("আমি কাজ করি নাই। ঘরে চাল নাই। সে বাড়ি নাই।", "আমি কাজ করিনি। ঘরে চাল নেই। সে বাড়ি নেই।"),
        ("সেবা প্রদান করা হবে, সিদ্ধান্ত গ্রহণ করা হয়েছে।", "সেবা দেওয়া হবে, সিদ্ধান্ত নেওয়া হয়েছে।"),
        ("সরকার ভাতা প্রদান করে। টাকা প্রদান করে তিনি চলে গেলেন।", "সরকার ভাতা দেয়। টাকা দিয়ে তিনি চলে গেলেন।"),
        ("আমরা কাজটি করতে সক্ষম হয়েছি।", "আমরা কাজটি করতে পেরেছি।"),
        ("চালের মূল্য বৃদ্ধি পেয়েছে, আর হ্রাস পাবে না।", "চালের দাম বেড়েছে, আর কমবে না।"),
        ("ঢাকায় সভা অনুষ্ঠিত হবে।", "ঢাকায় সভা হবে।"),
        ("যাই হোক চলুন শুরু করি।", "যাই হোক, চলুন শুরু করি।"),
        ("আপনি কেন আসেননি। তারা কোথায় গেল।", "আপনি কেন আসেননি? তারা কোথায় গেল?"),
        ("এত পাখি আসে কোথা থেকে।", "এত পাখি আসে কোথা থেকে?"),
        ("“তাহার (উক্ত) বই”, এখানে আছে।", "“তার (ওই) বই”, এখানে আছে।"),
        ("এক কাপ চা খেয়ে বাড়ি ফিরলাম", "এক কাপ চা খেয়ে বাড়ি ফিরলাম।"),
    ],
)
def test_helper_turns_written_bangla_into_speech(written_text, said):
    composed = unicodedata.normalize("NFC", said)
    assert unicodedata.normalize("NFC", changed(written_text)) == composed
    other = written_text.replace("\u09af\u09bc", "\u09df").replace("\u09a1\u09bc", "\u09dc")  # the other way to type য় and ড়
    assert unicodedata.normalize("NFC", changed(other)) == composed


@pytest.mark.parametrize(
    "text",
    [
        "আরে ভাই, শুনুন না! আজ সকালে কী হয়েছে জানেন? বাজারে গিয়ে দেখি, সব দোকান বন্ধ।",
        "সত্যি বলতে কী, সকালটা খারাপ কাটেনি।",
        "জাতির পিতা বঙ্গবন্ধু শেখ মুজিবুর রহমান। ক্ষুদ্র ঋণ ও মূল্য সংযোজন কর।",
        "আমি জানি না কেন সে এলো। তিনি বললেন কীভাবে যেতে হয়।",
        "নিকট আত্মীয় এসেছে। দিয়া আজ গান গাইবে। লিখিত পরীক্ষা কাল।",
        "ড. রহমান ৫,০০০ টাকা দিলেন। [laugh] ভালো!",
        "",
        "১৯৯৭",
        "😀 … — ।",
        "কোথা থেকে যেন একটা পাখি এল।",
    ],
)
def test_helper_leaves_speech_names_and_set_phrases_alone(text):
    assert suggest(text) == ()


def test_helper_breaks_long_sentences_only_where_a_statement_is_over():
    a = "আগামীকাল সকালে ঢাকায় একটি বড় সভা হবে এবং সেখানে সবার জন্য দরকারি সেবা দেওয়ার বিষয়ে নতুন একটি সিদ্ধান্ত নেওয়া হবে।"
    assert [(s.kind, s.old, s.new, s.words) for s in suggest(a)] == [("long", " এবং", "। আর", 20)]
    b = "এই বন প্রায় দশ হাজার বর্গকিলোমিটার জুড়ে ছড়িয়ে আছে, যেখানে বাঘ, হরিণ, কুমির আর শত শত রকমের পাখি একসঙ্গে থাকে।"
    assert "আছে। সেখানে বাঘ" in changed(b)
    # a list, a quote and "when …, then …" have no safe place, so the writer decides
    for text in (
        "বাজারে আজ আম, জাম, কাঁঠাল, লিচু, পেঁপে, কলা, আনারস, পেয়ারা, তরমুজ, বাঙ্গি, লেবু, কমলা, আঙুর, আপেল, ডালিম, নারকেল, তাল, বেল, খেজুর আছে।",
        "কলেজের অধ্যক্ষ আবুল কালাম গতকাল বিকেলে সবার সামনে বলেন, এই অনুষ্ঠানে প্রথম বর্ষের সব শিক্ষার্থী আর তাদের মা বাবা আসতে পারবেন।",
        "যখন সকালে সূর্য ওঠে এবং পাখিরা ডাকতে শুরু করে, তখন গ্রামের মানুষ একে একে মাঠে যায় আর সারা দিন ধরে কাজ করে।",
    ):
        found = suggest(text)
        assert [(s.kind, s.new) for s in found] == [("long", None)] and found[0].words > 18, found
    assert not suggest(changed(a))


def test_helper_suggestions_never_overlap_and_are_quick():
    text = ("তাহার পিতা গৃহ নির্মাণ করিয়াছিলেন এবং সকলের জন্য খাদ্য প্রদান করিতেন কিন্তু অধিকাংশ মানুষ তাহা গ্রহণ করে নাই। " * 60).strip()
    began = time.perf_counter()
    found = [s for s in suggest(text) if s.new is not None]
    assert time.perf_counter() - began < 1.0 and len(found) > 300
    assert all(a.end <= b.start for a, b in pairwise(found))
